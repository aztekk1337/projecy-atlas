"""Persistent Oracle forecasts, shared by sessions on the same app instance."""

from contextlib import closing
from pathlib import Path
import os
import sqlite3

from oracle_model import record, resolve

SCHEMA = """
CREATE TABLE IF NOT EXISTS forecasts (
    asset TEXT NOT NULL,
    at TEXT NOT NULL,
    target TEXT NOT NULL,
    reference REAL NOT NULL,
    p_up REAL NOT NULL,
    version TEXT NOT NULL,
    status TEXT NOT NULL,
    outcome INTEGER,
    actual REAL,
    PRIMARY KEY (asset, at)
)
"""


class ForecastLog:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute(SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def save(self, asset, model):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute(
                "SELECT * FROM forecasts WHERE asset = ? ORDER BY at DESC LIMIT 1",
                (asset,),
            ).fetchone()
            entries = [dict(latest)] if latest else []
            if not record(entries, asset, model):
                return False
            db.execute(
                """INSERT INTO forecasts (asset, at, target, reference, p_up, version, status)
                   VALUES (:asset, :at, :target, :reference, :p_up, :version, :status)""",
                entries[-1],
            )
            return True

    def settle(self, asset, closes, now):
        with closing(self.connect()) as db, db:
            pending = [dict(row) for row in db.execute(
                "SELECT * FROM forecasts WHERE asset = ? AND status = 'pending' AND target <= ?",
                (asset, now.isoformat()),
            )]
            if pending:
                resolve(pending, asset, closes, now)
                db.executemany(
                    """UPDATE forecasts SET status = :status, outcome = :outcome, actual = :actual
                       WHERE asset = :asset AND at = :at AND status = 'pending'""",
                    [entry for entry in pending if entry["status"] != "pending"],
                )

    def history(self, asset):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM forecasts WHERE asset = ? ORDER BY at", (asset,)
            )]


def configured_log_path():
    return os.environ.get("ATLAS_ORACLE_LOG_PATH", ".atlas/oracle.sqlite3")
