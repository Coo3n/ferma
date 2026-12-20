BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS root_jobs (
 id_uuid TEXT PRIMARY KEY, serial TEXT NOT NULL, avd_name TEXT, identity_digest TEXT,
 action TEXT NOT NULL, state TEXT NOT NULL, requested_profile TEXT NOT NULL,
 dry_run INTEGER NOT NULL CHECK(dry_run IN (0,1)), confirm INTEGER NOT NULL CHECK(confirm IN (0,1)),
 request_id TEXT NOT NULL, payload_digest TEXT NOT NULL, created_at REAL NOT NULL,
 updated_at REAL NOT NULL, deadline_at REAL NOT NULL, baseline_snapshot_id TEXT,
 recovery_snapshot_id TEXT, error_code TEXT, error_message TEXT,
 active INTEGER NOT NULL CHECK(active IN (0,1)), result_json TEXT NOT NULL,
 preview_used INTEGER NOT NULL DEFAULT 0, connection_digest TEXT, request_json TEXT NOT NULL,
 UNIQUE(serial, request_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS root_active ON root_jobs(serial) WHERE active=1;
CREATE INDEX IF NOT EXISTS root_latest ON root_jobs(serial,created_at);
CREATE TABLE IF NOT EXISTS root_devices (
 serial TEXT NOT NULL, avd_name TEXT, identity_digest TEXT NOT NULL, last_action TEXT,
 adb_root_status TEXT NOT NULL, app_root_status TEXT NOT NULL, mask_status TEXT NOT NULL,
 adb_uid_at_check INTEGER, method_used TEXT, compatibility_reason_code TEXT,
 quarantine INTEGER NOT NULL CHECK(quarantine IN (0,1)), quarantined_at REAL,
 baseline_snapshot_id TEXT, updated_at REAL NOT NULL, PRIMARY KEY(serial,identity_digest)
);
CREATE TABLE IF NOT EXISTS root_events (
 id_sequence INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL REFERENCES root_jobs(id_uuid),
 serial TEXT NOT NULL, event_type TEXT NOT NULL, timestamp REAL NOT NULL, json_payload TEXT NOT NULL,
 snapshot_id TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS root_events_serial ON root_events(serial,id_sequence);
CREATE TABLE IF NOT EXISTS root_commands (
 command_id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES root_jobs(id_uuid),
 argv_json TEXT NOT NULL, started_at REAL NOT NULL, finished_at REAL,
 timeout_ms INTEGER NOT NULL, exit_code_if_known INTEGER, result_state TEXT NOT NULL,
 stdout_bounded TEXT NOT NULL DEFAULT '', stderr_bounded TEXT NOT NULL DEFAULT '',
 ambiguity_flag INTEGER NOT NULL DEFAULT 0, mutating INTEGER NOT NULL,
 event_sequence INTEGER REFERENCES root_events(id_sequence)
);
CREATE INDEX IF NOT EXISTS root_command_cursor ON root_commands(event_sequence);
PRAGMA user_version=1;
COMMIT;
