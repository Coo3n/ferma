BEGIN IMMEDIATE;
-- Installed root providers per device. Configuration only selects a compiled
-- adapter; it never installs code and never widens a provider's contract.
CREATE TABLE IF NOT EXISTS root_provider_config (
 serial TEXT PRIMARY KEY,
 acquisition_provider TEXT,
 acquisition_json TEXT NOT NULL DEFAULT '{}',
 hiding_provider TEXT,
 hiding_json TEXT NOT NULL DEFAULT '{}',
 updated_at REAL NOT NULL
);
PRAGMA user_version=3;
COMMIT;
