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
        self.dsn = get("ATLAS_FOMO_DATABASE_URL")
        directory = get("ATLAS_FOMO_DATA_DIR") or get("ATLAS_ORACLE_DATA_DIR")
        self.path = (Path(directory) if directory else Path.home() / ".atlas") / "fomo.sqlite3"
        self.label = "PostgreSQL" if self.dsn else ("Local volume" if directory else "Temporary disk · may reset")
        self.managed = bool(self.dsn and str(get("ATLAS_ORACLE_MANAGED_SCHEMA")).lower() == "true")
        self.initialized = False

    @contextmanager
    def connection(self):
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
        with self.connection() as db:
            db.execute(self.schema)
        self.initialized = True

    def load(self, *, read_only=False):
        if not self.initialized and not self.managed and not read_only:
            self.initialize()
        with self.connection() as db:
            row = db.execute("SELECT revision, payload FROM atlas_fomo_checkpoint WHERE id=1").fetchone()
        if row is None:
            return 0, paper.fresh()
        state = json.loads(row[1])
        state["traded"] = set(state["traded"])
        return row[0], state

    def save(self, revision, state):
        # A second dashboard process may have completed this exact scan first.
        payload = json.dumps(dict(state, traded=sorted(state["traded"])),
                             allow_nan=False, separators=(",", ":"))
        if revision == 0:
            sql = "INSERT INTO atlas_fomo_checkpoint (id,revision,payload) VALUES (1,1,?) ON CONFLICT (id) DO NOTHING"
            params = (payload,)
        else:
            sql = "UPDATE atlas_fomo_checkpoint SET revision=revision+1, payload=? WHERE id=1 AND revision=?"
            params = (payload, revision)
        with self.connection() as db:
            return db.execute(sql.replace("?", "%s") if self.dsn else sql, params).rowcount == 1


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

    def start(self):
        supervise_worker("atlas-fomo", self.run, self.stop)
        return self


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Atlas FOMO Radar · paper only")
    parser.add_argument("--init-db", action="store_true", help="Create the checkpoint table and exit")
    args = parser.parse_args()
    storage = Checkpoint()
    if args.init_db:
        try:
            storage.initialize()
        except Exception as exc:
            raise SystemExit("FOMO initialization failed: " + type(exc).__name__) from None
    else:
        print("Starting FOMO paper worker · " + storage.label, flush=True)
        Worker(storage, PoolFeed(), auto_enabled(), adaptive_enabled()).run()
