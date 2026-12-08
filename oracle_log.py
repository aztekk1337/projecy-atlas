"""Append-only PostgreSQL ledger for forecasts issued before their target time."""

import psycopg
from psycopg.rows import dict_row

SCHEMA = """
CREATE TABLE IF NOT EXISTS oracle_live_forecasts (
    asset TEXT NOT NULL CHECK (asset IN ('BTC','ETH','SOL','XRP')),
    issued_at TIMESTAMPTZ NOT NULL,
    target_at TIMESTAMPTZ NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL CHECK (recorded_at >= issued_at AND recorded_at < target_at),
    model_version TEXT NOT NULL,
    probability_up DOUBLE PRECISION NOT NULL CHECK (probability_up BETWEEN 0 AND 1),
    reference_usd DOUBLE PRECISION NOT NULL CHECK (reference_usd > 0 AND reference_usd < 'Infinity'),
    predicted_usd DOUBLE PRECISION NOT NULL CHECK (predicted_usd > 0 AND predicted_usd < 'Infinity'),
    base_rate_up DOUBLE PRECISION NOT NULL CHECK (base_rate_up BETWEEN 0 AND 1),
    PRIMARY KEY (asset, issued_at, target_at),
    CHECK (target_at = issued_at + INTERVAL '15 minutes')
);
CREATE TABLE IF NOT EXISTS oracle_live_outcomes (
    asset TEXT NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL,
    target_at TIMESTAMPTZ NOT NULL,
    resolved_at TIMESTAMPTZ NOT NULL CHECK (resolved_at >= target_at),
    actual_usd DOUBLE PRECISION CHECK (actual_usd > 0 AND actual_usd < 'Infinity'),
    reason TEXT,
    PRIMARY KEY (asset, issued_at, target_at),
    FOREIGN KEY (asset, issued_at, target_at)
        REFERENCES oracle_live_forecasts (asset, issued_at, target_at),
    CHECK ((actual_usd IS NULL) <> (reason IS NULL))
);
CREATE TABLE IF NOT EXISTS oracle_collection_failures (
    asset TEXT NOT NULL,
    minute_at TIMESTAMPTZ NOT NULL,
    stage TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (asset, minute_at, stage)
);
CREATE INDEX IF NOT EXISTS oracle_live_due ON oracle_live_forecasts (asset, target_at);
CREATE OR REPLACE FUNCTION oracle_reject_ledger_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Oracle ledger rows are immutable';
END;
$$;
CREATE OR REPLACE TRIGGER oracle_forecast_immutable
BEFORE UPDATE OR DELETE ON oracle_live_forecasts
FOR EACH ROW EXECUTE FUNCTION oracle_reject_ledger_mutation();
CREATE OR REPLACE TRIGGER oracle_outcome_immutable
BEFORE UPDATE OR DELETE ON oracle_live_outcomes
FOR EACH ROW EXECUTE FUNCTION oracle_reject_ledger_mutation();
"""
JOIN = """FROM oracle_live_forecasts f LEFT JOIN oracle_live_outcomes o
          USING (asset, issued_at, target_at)"""


class ForecastLog:
    def __init__(self, dsn):
        self.dsn = dsn
        with self.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(538195429)")
            db.execute(SCHEMA)

    def connect(self):
        return psycopg.connect(self.dsn, connect_timeout=5, row_factory=dict_row,
                               options="-c statement_timeout=5000 -c timezone=UTC")

    def save(self, asset, model):
        values = (asset, model["at"], model["target"], model["version"], model["p_up"],
                  model["reference"], model["predicted_usd"], model["base_rate_up"])
        key = values[:3]
        with self.connect() as db:
            db.execute(
                """INSERT INTO oracle_live_forecasts
                   (asset, issued_at, target_at, model_version, probability_up,
                    reference_usd, predicted_usd, base_rate_up, recorded_at)
                   SELECT %s, %s, %s, %s, %s, %s, %s, %s, captured.at
                   FROM (SELECT clock_timestamp() AS at) captured
                   WHERE captured.at >= %s::timestamptz AND captured.at < %s::timestamptz
                   ON CONFLICT DO NOTHING""",
                (*values, *key[1:]),
            )
            return db.execute(
                """SELECT * FROM oracle_live_forecasts
                   WHERE asset = %s AND issued_at = %s AND target_at = %s""", key,
            ).fetchone()

    def due(self, asset, now):
        with self.connect() as db:
            return db.execute(
                f"""SELECT f.asset, f.issued_at, f.target_at {JOIN}
                    WHERE f.asset = %s AND f.target_at <= %s AND o.asset IS NULL
                    ORDER BY f.target_at""", (asset, now),
            ).fetchall()

    def settle(self, outcomes):
        if outcomes:
            with self.connect() as db, db.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO oracle_live_outcomes
                       (asset, issued_at, target_at, resolved_at, actual_usd, reason)
                       VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    outcomes,
                )

    def failure(self, asset, minute, stage, reason):
        with self.connect() as db:
            db.execute(
                """INSERT INTO oracle_collection_failures
                   (asset, minute_at, stage, reason) VALUES (%s, %s, %s, %s)
                   ON CONFLICT DO NOTHING""", (asset, minute, stage, reason),
            )

    def history(self, asset, start=None):
        with self.connect() as db:
            return db.execute(
                f"""SELECT f.*, o.resolved_at, o.actual_usd, o.reason {JOIN}
                    WHERE f.asset = %s AND (%s::timestamptz IS NULL OR f.issued_at >= %s)
                    ORDER BY f.issued_at""", (asset, start, start),
            ).fetchall()

    def failures(self, asset, start=None):
        with self.connect() as db:
            return db.execute(
                """SELECT minute_at, stage, reason FROM oracle_collection_failures
                   WHERE asset = %s AND (%s::timestamptz IS NULL OR minute_at >= %s)
                   ORDER BY minute_at DESC LIMIT 500""", (asset, start, start),
            ).fetchall()
