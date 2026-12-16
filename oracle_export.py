"""Snapshot Atlas's Oracle PostgreSQL ledger into a new private JSONL store."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from oracle_jsonl import prediction_id, utc
from oracle_quota import oracle_connect
from oracle_sql_archive import JOURNALS

MANIFEST = "oracle-export-manifest.json"
CORE = ("predictions.jsonl", "results.jsonl", "failures.jsonl", "workers.jsonl")
NAMES = frozenset(CORE + JOURNALS)


def _iso(value):
    if not isinstance(value, datetime):
        raise TypeError("Expected a timestamp")
    return utc(value).isoformat()


def _encode(data):
    return (json.dumps(data, allow_nan=False, default=_iso, sort_keys=True,
                       separators=(",", ":")) + "\n").encode("utf-8")


def _write(target, lines):
    digest, count = sha256(), 0
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        for line in lines:
            stream.write(line)
            digest.update(line)
            count += 1
        stream.flush()
        os.fsync(stream.fileno())
    return {"rows": count, "sha256": digest.hexdigest()}


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _private_directory(path):
    if not path.is_dir() or path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("Choose an existing private directory (mode 0700)")


def _core_record(name, row):
    if name in CORE[:2]:
        identity = prediction_id(row["asset"], row["issued_at"], row["target_at"])
        if name == "results.jsonl":
            row = {key: row[key] for key in ("resolved_at", "actual_usd", "reason")}
    elif name == "failures.jsonl":
        identity = f'{row["asset"]}:{utc(row["minute_at"]).isoformat()}:{row["stage"]}'
    else:
        identity = row["worker_id"]
    return _encode({"id": identity, "data": row})


def _records(db, name, sql, params=()):
    # One streamed SELECT per journal; avoid loading the complete ledger in RAM.
    with db.cursor() as cursor:
        for row in cursor.stream(sql, params):
            yield (_core_record(name, row) if name in CORE else
                   _encode({"id": row["entry_id"], "data": row["data"]}))


def verify_snapshot(root):
    """Verify a sealed snapshot before using it as a ledger, not after new writes."""
    root = Path(root)
    _private_directory(root)
    meta = root / MANIFEST
    if meta.is_symlink() or not meta.is_file() or meta.stat().st_mode & 0o077:
        raise ValueError("Missing private snapshot manifest")
    manifest = json.loads(meta.read_bytes())
    stats = manifest["files"]
    if manifest["format"] != 1 or set(stats) != NAMES:
        raise ValueError("Unexpected snapshot file set")
    for name, expected in stats.items():
        source = root / name
        if source.is_symlink() or not source.is_file() or source.stat().st_mode & 0o077:
            raise ValueError("Missing or non-private journal")
        digest, count = sha256(), 0
        with source.open("rb") as stream:
            for line in stream:
                if not line.endswith(b"\n"):
                    raise ValueError("Incomplete journal record")
                record = json.loads(line)
                if (not isinstance(record["id"], str) or not record["id"]
                        or not isinstance(record["data"], dict)):
                    raise ValueError("Invalid journal record")
                digest.update(line)
                count += 1
        if expected != {"rows": count, "sha256": digest.hexdigest()}:
            raise ValueError("Journal checksum or count mismatch")
    return {name: expected["rows"] for name, expected in stats.items()}


def export_snapshot(dsn, parent):
    """Read only Oracle tables. Publish files atomically after checksum verification."""
    parent = Path(parent)
    _private_directory(parent)
    staging = Path(tempfile.mkdtemp(prefix=".oracle-export-", dir=parent))
    target = parent / (f"oracle-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-"
                       f"{uuid4().hex[:12]}")
    try:
        with oracle_connect(dsn, connect_timeout=5, row_factory=dict_row) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout = '10min'")
            queries = {
                "predictions.jsonl": "SELECT * FROM oracle_live_forecasts ORDER BY asset, issued_at, target_at",
                "results.jsonl": "SELECT * FROM oracle_live_outcomes ORDER BY asset, issued_at, target_at",
                "failures.jsonl": "SELECT * FROM oracle_collection_failures ORDER BY asset, minute_at, stage",
                "workers.jsonl": "SELECT * FROM oracle_collector_health ORDER BY worker_id",
            }
            files = {name: _write(staging / name, _records(db, name, sql))
                     for name, sql in queries.items()}
            for name in JOURNALS:
                rows = _records(db, name, """SELECT entry_id, data FROM oracle_contract_journal
                    WHERE journal=%s ORDER BY seq""", (name,))
                files[name] = _write(staging / name, rows)
        _write(staging / MANIFEST, [_encode({
            "format": 1, "exported_at": datetime.now(timezone.utc), "files": files})])
        counts = verify_snapshot(staging)
        _sync_directory(staging)
        staging.rename(target)
        _sync_directory(parent)
        return target, counts
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export-to", type=Path, metavar="PRIVATE_PARENT")
    mode.add_argument("--verify", type=Path, metavar="SNAPSHOT")
    args = parser.parse_args()
    try:
        if args.verify:
            print(json.dumps({"rows": verify_snapshot(args.verify)}, sort_keys=True))
            return
        dsn = os.environ.get("ATLAS_ORACLE_DATABASE_URL", "").strip()
        if not dsn:
            parser.error("Configure ATLAS_ORACLE_DATABASE_URL through the environment.")
        target, counts = export_snapshot(dsn, args.export_to)
        print(json.dumps({"snapshot": target.name, "rows": counts}, sort_keys=True))
    except (OSError, psycopg.Error, TypeError, KeyError, ValueError) as exc:
        # Never print provider errors/connection strings or any journal content.
        parser.exit(1, f"Oracle snapshot failed ({type(exc).__name__}). Live data was not changed.\n")


if __name__ == "__main__":
    main()
