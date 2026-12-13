-- Run as the owner after python -m oracle_admin init, on a dedicated Atlas database.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'atlas_oracle_app') THEN
        CREATE ROLE atlas_oracle_app LOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'atlas_oracle_backup') THEN
        CREATE ROLE atlas_oracle_backup LOGIN;
    END IF;
END
$$;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO atlas_oracle_app, atlas_oracle_backup;
GRANT SELECT, INSERT ON oracle_live_forecasts, oracle_live_outcomes, oracle_collection_failures TO atlas_oracle_app;
GRANT SELECT, INSERT, UPDATE ON oracle_collector_health TO atlas_oracle_app;
GRANT SELECT ON oracle_live_forecasts, oracle_live_outcomes, oracle_collection_failures,
    oracle_collector_health TO atlas_oracle_backup;

GRANT SELECT, INSERT ON oracle_contract_journal TO atlas_oracle_app;
GRANT USAGE, SELECT ON SEQUENCE oracle_contract_journal_seq_seq TO atlas_oracle_app;
GRANT SELECT ON oracle_contract_journal TO atlas_oracle_backup;
GRANT SELECT ON SEQUENCE oracle_contract_journal_seq_seq TO atlas_oracle_backup;
