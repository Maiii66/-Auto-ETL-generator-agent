SET ROLE etl_loader;
ALTER TABLE audit.notifications ADD COLUMN IF NOT EXISTS details jsonb;
ALTER TABLE audit.runs ADD COLUMN IF NOT EXISTS rows_loaded integer;
ALTER TABLE audit.runs ADD COLUMN IF NOT EXISTS quarantined integer;
COMMENT ON COLUMN audit.notifications.details IS 'Extra facts about the notification, including snapshot_path: the immutable copy of the source taken when it was detected.';
COMMENT ON COLUMN audit.runs.rows_loaded IS 'Number of rows written to the warehouse table by the final load.';
COMMENT ON COLUMN audit.runs.quarantined IS 'Number of rejected rows stored in audit.quarantine for this run.';
RESET ROLE;