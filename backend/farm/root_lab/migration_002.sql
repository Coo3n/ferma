BEGIN IMMEDIATE;
-- Old receipts have unknown truncation, not a proven complete stream.
ALTER TABLE root_commands ADD COLUMN stdout_truncated INTEGER CHECK(stdout_truncated IN (0,1));
ALTER TABLE root_commands ADD COLUMN stderr_truncated INTEGER CHECK(stderr_truncated IN (0,1));
CREATE INDEX root_event_kind ON root_events(serial,event_type,id_sequence);
UPDATE root_devices SET adb_root_status='verified_adb_scope' WHERE adb_root_status='verified_adb_root';
UPDATE root_devices SET mask_status='provider_absent' WHERE mask_status='not_implemented';
PRAGMA user_version=2;
COMMIT;
