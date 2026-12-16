"""One shared research simulation. No Streamlit sessions, keys or order APIs."""

from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from threading import Event, Lock
from time import monotonic

import atlas_fomo as radar
from atlas_fomo_file import FileCheckpoint
from atlas_worker import supervise_worker
import bloodhunt_engine as paper


class PoolFeed:
    """Share discovery, not mutable accounts, between the worker and local tabs."""
    def __init__(self):
        self.lock = Lock()
        self.watch = []
        self.batch = None
        self.expires = 0

    def scan(self):
        with self.lock:
            if self.batch is None or monotonic() >= self.expires:
                self.batch = radar.discover(self.watch)
                pools, _ = self.batch
                if pools:
                    self.watch = radar.watch_next(pools)
                self.expires = monotonic() + min(45, radar.INTERVAL)
            return self.batch


class Checkpoint:
    """One versioned row. Never fall back to a fresh account on connection failure."""
    schema = """CREATE TABLE IF NOT EXISTS atlas_fomo_checkpoint (
        id INTEGER PRIMARY KEY CHECK (id = 1), revision BIGINT NOT NULL, payload TEXT NOT NULL)"""

    def __init__(self, get=os.environ.get):
        # Scanning every minute must not depend on or spend Oracle's DB quota.
        # Choose the store before any scans; never switch ledgers on an error.
        self.dsn = (get("ATLAS_FOMO_DATABASE_URL") or "").strip()
        directory = get("ATLAS_FOMO_DATA_DIR") or get("ATLAS_ORACLE_DATA_DIR")
        root = Path(directory) if directory else Path.home() / ".atlas"
        self.legacy = root / "fomo.sqlite3"
        self.file = FileCheckpoint(root / "fomo.json")
        mode = (get("ATLAS_FOMO_STORAGE") or "auto").strip().lower()
        self.file_only = str(get("ATLAS_TEMPORARY_FILE_MODE", "")).strip().lower() == "true"
        if self.file_only:
            if self.dsn:
                raise ValueError("A separate PostgreSQL FOMO account needs an explicit migration")
            mode = "json"
        if mode not in ("auto", "json", "sqlite", "postgres"):
            raise ValueError("Invalid FOMO storage mode")
        if (mode == "postgres" and not self.dsn or
                mode in ("json", "sqlite") and self.dsn):
            raise ValueError("Conflicting FOMO storage settings; migrate the existing account first")
        if mode == "auto":
            mode = ("postgres" if self.dsn else "json" if self.file.path.exists() or not self.legacy.exists()
                    else "sqlite")
        if mode == "json" and not self.file_only and self.legacy.exists() and not self.file.path.exists():
            raise ValueError("Migrate the existing SQLite checkpoint before enabling JSON")
        if mode == "sqlite" and self.file.path.exists():
            raise ValueError("JSON already owns this FOMO account; refusing to fork it")
        self.mode = mode
        self.path = self.legacy if mode == "sqlite" else self.file.path
        self.label = "PostgreSQL" if self.dsn else ("Local volume" if directory else "Temporary disk · may reset")
        if not self.dsn:
            self.label += " · JSON" if mode == "json" else " · legacy SQLite"
        self.managed = bool(self.dsn and str(get("ATLAS_ORACLE_MANAGED_SCHEMA")).lower() == "true")
        self.initialized = False

    @contextmanager
    def connection(self):
        if self.mode == "json":
            raise ValueError("JSON checkpoints do not open SQL connections")
        if self.dsn:
            import psycopg
            db = psycopg.connect(self.dsn, connect_timeout=5, prepare_threshold=None)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            db = sqlite3.connect(self.path, timeout=5)
        with closing(db), db:
            if self.dsn:
                db.execute("SET LOCAL statement_timeout = '8s'")
            yield db

    def initialize(self):
        if self.mode != "json":
            with self.connection() as db:
                db.execute(self.schema)
        self.initialized = True

    @staticmethod
    def _decode(state):
        if (not isinstance(state, dict) or not {"cash", "positions", "history", "last_scan", "traded"} <= state.keys()
                or not isinstance(state["traded"], list)
                or not isinstance(state["positions"], dict) or not isinstance(state["history"], list)
                or not paper.numeric(state["cash"]) or state["cash"] < 0):
            raise ValueError("Invalid FOMO account state")
        return dict(state, traded=set(state["traded"]))

    def load(self, *, read_only=False):
        if self.mode == "json":
            row = self.file.read()
            # Refuse to seed a new balance if an old SQLite account exists.
            if row is None and self.legacy.exists():
                if not self.file_only or read_only:
                    raise ValueError("Legacy FOMO account requires migration")
                # This is an explicit hosted cutover, enabled only on restart of
                # the single embedded writer, after the old writer stops.
                try:
                    migrate_sqlite(self.legacy.parent)
                except ValueError:
                    if self.file.read() is None:
                        raise
                row = self.file.read()
                if row is None:
                    raise OSError("Legacy FOMO migration could not be verified")
            return (row[0], self._decode(row[1])) if row is not None else (0, paper.fresh())
        if not self.initialized and not self.managed and not read_only:
            self.initialize()
        with self.connection() as db:
            row = db.execute("SELECT revision, payload FROM atlas_fomo_checkpoint WHERE id=1").fetchone()
        if row is None:
            return 0, paper.fresh()
        return row[0], self._decode(json.loads(row[1]))

    def save(self, revision, state):
        # A second dashboard process may have completed this exact scan first.
        encoded = dict(state, traded=sorted(state["traded"]))
        if self.mode == "json":
            return self.file.save(revision, encoded)
        payload = json.dumps(encoded, allow_nan=False, separators=(",", ":"))
        if revision == 0:
            sql = "INSERT INTO atlas_fomo_checkpoint (id,revision,payload) VALUES (1,1,?) ON CONFLICT (id) DO NOTHING"
            params = (payload,)
        else:
            sql = "UPDATE atlas_fomo_checkpoint SET revision=revision+1, payload=? WHERE id=1 AND revision=?"
            params = (payload, revision)
        with self.connection() as db:
            return db.execute(sql.replace("?", "%s") if self.dsn else sql, params).rowcount == 1


def migrate_sqlite(directory):
    """Use only with all of the dashboard/worker writers stopped."""
    root = Path(directory)
    legacy = root / "fomo.sqlite3"
    if not legacy.is_file() or legacy.is_symlink():
        raise ValueError("No legacy FOMO SQLite checkpoint")
    with closing(sqlite3.connect(legacy.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT revision, payload FROM atlas_fomo_checkpoint WHERE id=1").fetchone()
    if row is None:
        raise ValueError("Legacy SQLite checkpoint has no saved account")
    state = json.loads(row[1])
    Checkpoint._decode(state)
    file = FileCheckpoint(root / "fomo.json")
    file.seed(row[0], state)
    if file.read() != (row[0], state):
        raise OSError("FOMO migration verification failed")
    return row[0]


def recover_local_checkpoint(old, directory):
    """Resume the same account from disk or its last committed worker snapshot."""
    if getattr(old.store, "dsn", None):
        raise ValueError("A remote account cannot be recovered into a local ledger automatically")
    root = Path(directory)
    target = Checkpoint({"ATLAS_FOMO_DATA_DIR": str(root), "ATLAS_FOMO_STORAGE": "json"}.get)
    if target.file.read() is not None:
        return target
    snapshot, _ = old.snapshot()
    try:
        revision, durable = old.store.load(read_only=True)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        revision, durable = 0, None
    if durable and durable.get("last_scan") and (not snapshot or
            str(durable["last_scan"]) >= str(snapshot.get("last_scan") or "")):
        state = durable
        source = "the saved checkpoint"
    elif snapshot and snapshot.get("last_scan"):
        state = snapshot
        source = "the last saved worker snapshot"
    else:
        raise ValueError("No known saved FOMO account was available to recover")
    encoded = dict(state, traded=sorted(state["traded"]))
    Checkpoint._decode(encoded)
    # Prior persisted balances/positions/history are retained; never seed a fresh account.
    target.file.seed(max(1, revision, int(state.get("scans", 0))), encoded)
    target.label = "Temporary disk · JSON · recovered from " + source
    return target


def seconds_left(state, now):
    if not state["last_scan"]:
        return 0
    elapsed = (now - datetime.fromisoformat(state["last_scan"])).total_seconds()
    return max(0, radar.INTERVAL - elapsed)


def tick(store, feed, *, armed=True, adaptive=False, clock=radar.utc_now, quotes=radar.get_quotes):
    """At most one committed scan per interval. No transactions held across HTTP."""
    revision, state = store.load()
    if seconds_left(state, clock()):
        return state
    pools, errors = feed.scan()
    radar.cycle(state, pools, errors, armed=armed, adaptive=adaptive, clock=clock, quotes=quotes)
    state["armed"] = armed
    state["scans"] = state.get("scans", 0) + 1
    state["activity"][0]["UTC"] = state["last_scan"][:19].replace("T", " ")
    del state["history"][:-100]
    if not store.save(revision, state):
        return store.load()[1]
    return state


def auto_enabled(get=os.environ.get):
    return str(get("ATLAS_FOMO_AUTO", "true")).lower() == "true"


def adaptive_enabled(get=os.environ.get):
    return str(get("ATLAS_FOMO_ADAPTIVE", "false")).lower() == "true"


class Worker:
    def __init__(self, store, feed, armed, adaptive=False):
        self.store, self.feed, self.armed = store, feed, armed
        self.adaptive = adaptive
        self.stop = Event()
        self.lock = Lock()
        self.state, self.failed = None, False

    def snapshot(self):
        with self.lock:
            return deepcopy(self.state), self.failed

    def run(self):
        while not self.stop.is_set():
            try:
                state = tick(self.store, self.feed, armed=self.armed, adaptive=self.adaptive)
                delay = seconds_left(state, radar.utc_now())
                with self.lock:
                    self.state, self.failed = state, False
            except Exception as exc:
                # Provider/DB errors can include connection strings. Never log the message.
                print(f"FOMO cycle failed: {type(exc).__name__}; retrying", flush=True)
                with self.lock:
                    self.failed = True
                delay = radar.INTERVAL
            self.stop.wait(max(1, min(delay, radar.INTERVAL)))

    def start(self, name="atlas-fomo"):
        self.thread = supervise_worker(name, self.run, self.stop)
        return self


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Atlas FOMO Radar · paper only")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init-db", action="store_true", help="Create the optional checkpoint table and exit")
    mode.add_argument("--migrate-sqlite", type=Path, metavar="DATA_DIR")
    parser.add_argument("--writers-stopped", action="store_true",
                        help="Confirm all workers and dashboard writers are stopped")
    args = parser.parse_args()
    if args.migrate_sqlite:
        if not args.writers_stopped:
            parser.error("Stop all FOMO writers before migrating the checkpoint")
        try:
            revision = migrate_sqlite(args.migrate_sqlite)
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            raise SystemExit("FOMO migration failed: " + type(exc).__name__) from None
        print(f"Verified JSON checkpoint at revision {revision}. SQLite source kept.")
        raise SystemExit(0)
    storage = Checkpoint()
    if args.init_db:
        try:
            storage.initialize()
        except Exception as exc:
            raise SystemExit("FOMO initialization failed: " + type(exc).__name__) from None
    else:
        print("Starting FOMO paper worker · " + storage.label, flush=True)
        Worker(storage, PoolFeed(), auto_enabled(), adaptive_enabled()).run()
