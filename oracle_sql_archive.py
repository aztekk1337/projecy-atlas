"""PostgreSQL-backed immutable Kalshi journals, sharing the configured Oracle database."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
import json
from pathlib import Path
from threading import RLock
import time

import psycopg
from oracle_quota import archive_error, oracle_connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

SCHEMA = """
CREATE TABLE IF NOT EXISTS oracle_contract_journal (
    journal TEXT NOT NULL, entry_id TEXT NOT NULL,
    seq BIGINT GENERATED ALWAYS AS IDENTITY,
    data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object'),
    stored_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (journal, entry_id)
);
CREATE INDEX IF NOT EXISTS oracle_contract_journal_replay
    ON oracle_contract_journal (journal, seq);
CREATE OR REPLACE TRIGGER oracle_contract_journal_immutable
BEFORE UPDATE OR DELETE ON oracle_contract_journal
FOR EACH ROW EXECUTE FUNCTION oracle_reject_ledger_mutation();
"""
JOURNALS = (
    "kalshi-inputs.jsonl", "kalshi-settlements.jsonl", "kalshi-forecasts.jsonl",
    "kalshi-coinbase-research.jsonl", "btc-pick-contracts.jsonl", "btc-locked-picks.jsonl",
    "confirmed-btc-contracts.jsonl", "confirmed-btc-calls.jsonl", "quant-shadow-forecasts.jsonl",
    "quant-shadow-coverage.jsonl", "quant-book-samples.jsonl",
    "confirmed-btc-decisions.jsonl", "btc-scalp-entries.jsonl", "btc-scalp-exits.jsonl",
)

SETTLEMENT_SOURCES = (
    "btc-pick-contracts.jsonl", "confirmed-btc-contracts.jsonl", "confirmed-btc-calls.jsonl",
    "btc-scalp-entries.jsonl", "quant-shadow-forecasts.jsonl", "kalshi-coinbase-research.jsonl",
    "kalshi-inputs.jsonl", "kalshi-forecasts.jsonl",
)


@dataclass(frozen=True)
class SqlArchive:
    dsn: str = field(repr=False)
    local_root: str | None = None

    def journal(self, name):
        return SqlJournal(self.dsn, name)

    def live_view(self, ticker, version):
        """One bounded query shared by chart sessions; no mutation or writer lock."""
        try:
            with oracle_connect(self.dsn, connect_timeout=3, row_factory=dict_row, autocommit=True) as db:
                rows = db.execute("""
                    WITH recent AS (
                        SELECT entry_id, data FROM oracle_contract_journal
                        WHERE journal='confirmed-btc-contracts.jsonl'
                        ORDER BY seq DESC LIMIT 192
                    ), selected AS (
                        SELECT * FROM recent
                        UNION
                        SELECT entry_id, data FROM oracle_contract_journal
                        WHERE journal='confirmed-btc-contracts.jsonl' AND entry_id=%s
                    ), live AS (
                        SELECT (SELECT data FROM oracle_contract_journal
                                WHERE journal='quant-shadow-forecasts.jsonl' AND entry_id=%s) AS opening,
                               (SELECT data FROM oracle_contract_journal
                                WHERE journal='kalshi-settlements.jsonl' AND entry_id=%s) AS current_settlement
                    )
                    SELECT c.data AS contract, p.data AS call, s.data AS settlement,
                           live.opening, live.current_settlement
                    FROM live LEFT JOIN selected c ON TRUE
                    LEFT JOIN oracle_contract_journal p ON p.journal='confirmed-btc-calls.jsonl' AND p.entry_id=c.entry_id
                    LEFT JOIN oracle_contract_journal s ON s.journal='kalshi-settlements.jsonl' AND s.entry_id=c.entry_id
                """, (ticker, f"{ticker}:15m:{version}", ticker)).fetchall()
            return {"contracts": [{k: row[k] for k in ("contract", "call", "settlement")}
                                  for row in rows if row["contract"] is not None],
                    "opening": rows[0]["opening"], "settlement": rows[0]["current_settlement"]}
        except psycopg.Error as exc:
            raise archive_error(exc) from None

    def pending_settlements(self, now):
        """Resolve from all persisted call sources, even when raw capture is sparse."""
        try:
            with oracle_connect(self.dsn, connect_timeout=5, row_factory=dict_row, autocommit=True) as db:
                rows = db.execute("""
                    SELECT data FROM (
                        SELECT DISTINCT ON (j.data->>'ticker') j.data
                        FROM oracle_contract_journal j
                        WHERE j.journal = ANY(%s) AND (j.data->>'close')::timestamptz <= %s
                          AND NOT EXISTS (
                              SELECT 1 FROM oracle_contract_journal s
                              WHERE s.journal='kalshi-settlements.jsonl' AND s.entry_id=j.data->>'ticker')
                        ORDER BY j.data->>'ticker', j.seq DESC
                    ) due ORDER BY (data->>'close')::timestamptz, data->>'ticker'
                """, (list(SETTLEMENT_SOURCES), now)).fetchall()
            return [row["data"] for row in rows]
        except psycopg.Error as exc:
            raise archive_error(exc) from None

    def record_sample(self, key, data):
        # Same writer lock as SqlJournal.open, acquired before allocating seq.
        # This keeps the incremental replay cursor safe across connections.
        payload = json.loads(json.dumps(data, allow_nan=False, default=lambda value: value.isoformat()))
        try:
            with oracle_connect(self.dsn, connect_timeout=3, autocommit=True) as db:
                db.execute("""
                    WITH gate AS MATERIALIZED (
                        SELECT pg_advisory_xact_lock(hashtextextended('kalshi-inputs.jsonl', 538195429))
                    )
                    INSERT INTO oracle_contract_journal (journal, entry_id, data)
                    SELECT 'kalshi-inputs.jsonl', %s, %s FROM gate
                    ON CONFLICT DO NOTHING
                """, (key, Jsonb(payload)))
        except psycopg.Error as exc:
            raise archive_error(exc) from None

    def record_decision(self, key, data):
        """Idempotent minute aggregate, without replaying the growing journal."""
        try:
            with oracle_connect(self.dsn, connect_timeout=3, autocommit=True) as db:
                db.execute("""INSERT INTO oracle_contract_journal (journal, entry_id, data)
                    VALUES ('confirmed-btc-decisions.jsonl', %s, %s) ON CONFLICT DO NOTHING""", (key, Jsonb(data)))
        except psycopg.Error as exc:
            raise archive_error(exc) from None

    def experiment_view(self):
        """Only recent research rows, without replaying growing decision logs."""
        try:
            with oracle_connect(self.dsn, connect_timeout=3, row_factory=dict_row) as db:
                db.execute("SET LOCAL statement_timeout = '3s'")
                decisions = db.execute("""
                    SELECT data FROM oracle_contract_journal
                    WHERE journal='confirmed-btc-decisions.jsonl' ORDER BY seq DESC LIMIT 2880
                """).fetchall()
                trades = db.execute("""
                    WITH recent AS (SELECT entry_id, data FROM oracle_contract_journal
                        WHERE journal='btc-scalp-entries.jsonl' ORDER BY seq DESC LIMIT 192)
                    SELECT e.data AS entry, x.data AS exit, s.data AS settlement FROM recent e
                    LEFT JOIN oracle_contract_journal x ON x.journal='btc-scalp-exits.jsonl' AND x.entry_id=e.entry_id
                    LEFT JOIN oracle_contract_journal s ON s.journal='kalshi-settlements.jsonl' AND s.entry_id=e.entry_id
                """).fetchall()
            return [row["data"] for row in decisions], trades
        except psycopg.Error as exc:
            raise archive_error(exc) from None

    def status(self):
        try:
            with oracle_connect(self.dsn, connect_timeout=5, row_factory=dict_row) as db:
                db.execute("SET LOCAL statement_timeout = '5s'")
                rows = db.execute(
                    "SELECT journal, count(*) AS records, max(stored_at) AS latest_write FROM oracle_contract_journal GROUP BY journal ORDER BY journal"
                ).fetchall()
                size = db.execute("SELECT pg_total_relation_size('oracle_contract_journal') AS bytes").fetchone()
            return rows, size["bytes"]
        except psycopg.Error as exc:
            raise archive_error(exc) from None


def journal(root, name):
    if isinstance(root, SqlArchive):
        return root.journal(name)
    from oracle_jsonl import Journal
    path = Path(root)
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    return Journal(path / name)


def archive_label(root):
    return "PostgreSQL" if isinstance(root, SqlArchive) else "persistent JSONL"


class SqlJournal:
    """Journal interface with transaction-scoped cross-process locking and incremental replay."""
    def __init__(self, dsn, name):
        if name not in JOURNALS:
            raise ValueError("Unknown contract journal")
        self.dsn, self.name = dsn, name
        self.lock = RLock()
        self.entries, self.keys, self.offset = {}, [], 0
        self.last_read = float("-inf")

    @contextmanager
    def open(self):
        with self.lock:
            try:
                with oracle_connect(self.dsn, connect_timeout=5, row_factory=dict_row) as db:
                    db.execute("SET LOCAL statement_timeout = '5s'")
                    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 538195429))", (self.name,))
                    for row in db.execute(
                        "SELECT entry_id, seq, data FROM oracle_contract_journal WHERE journal=%s AND seq>%s ORDER BY seq",
                        (self.name, self.offset),
                    ):
                        self.entries[row["entry_id"]] = row["data"]
                        self.keys.append(row["entry_id"])
                        self.offset = row["seq"]
                    yield db
                self.last_read = time.monotonic()
            except BaseException as exc:
                # A rolled-back append must not remain in the process cache.
                self.entries.clear()
                self.keys.clear()
                self.offset = 0
                self.last_read = float("-inf")
                if isinstance(exc, psycopg.Error):
                    raise archive_error(exc) from None
                raise

    def append(self, db, key, data, importing=False):
        from oracle_jsonl import utc
        payload = json.loads(json.dumps(data, allow_nan=False, default=lambda value: value.isoformat()))
        deadline = None
        if not importing:
            if self.name == "confirmed-btc-calls.jsonl":
                deadline = utc(data["close"]) - timedelta(minutes=5)
            elif self.name == "btc-scalp-entries.jsonl":
                deadline = utc(data["close"]) - timedelta(seconds=75)
            elif self.name == "btc-scalp-exits.jsonl":
                deadline = utc(data["close"])
            elif self.name == "btc-locked-picks.jsonl":
                deadline = utc(data["close"]) - timedelta(minutes=5) + timedelta(seconds=15)
            elif self.name in ("kalshi-forecasts.jsonl", "quant-shadow-forecasts.jsonl", "kalshi-coinbase-research.jsonl"):
                deadline = utc(data["close"])
        row = db.execute(
            """INSERT INTO oracle_contract_journal (journal, entry_id, data)
               SELECT %s, %s, %s WHERE %s::timestamptz IS NULL OR clock_timestamp() < %s::timestamptz
               ON CONFLICT DO NOTHING RETURNING seq""",
            (self.name, key, Jsonb(payload), deadline, deadline),
        ).fetchone()
        if row is None:
            return False
        self.entries[key] = payload
        self.keys.append(key)
        self.offset = row["seq"]
        return True

    def put(self, key, data, replace=False):
        if replace:
            raise ValueError("Contract journals are immutable")
        with self.lock:
            # Committed immutable entries cannot change. Avoid a network round trip
            # for repeated checkpoint samples from the same worker.
            if key in self.entries:
                return False
            with self.open() as db:
                if key in self.entries:
                    return False
                return self.append(db, key, data)

    def values(self):
        with self.lock:
            if time.monotonic() - self.last_read < 2:
                return list(self.entries.values())
            with self.open():
                return list(self.entries.values())


def import_local(root):
    """Copy existing complete local records by immutable identity; never delete source files."""
    from oracle_jsonl import Journal
    if not isinstance(root, SqlArchive) or not root.local_root:
        raise ValueError("Configure both PostgreSQL and the existing local contract directory")
    counts = {}
    for name in JOURNALS:
        path = Path(root.local_root) / name
        if not path.is_file():
            continue
        source = Journal(path)
        with source.open():
            rows = list(source.entries.items())
        destination = root.journal(name)
        count = 0
        with destination.open() as db:
            for key, data in rows:
                if key in destination.entries:
                    if destination.entries[key] != data:
                        raise ValueError("Existing contract journal identity has conflicting content")
                    continue
                count += int(destination.append(db, key, data, importing=True))
        counts[name] = count
    return counts
