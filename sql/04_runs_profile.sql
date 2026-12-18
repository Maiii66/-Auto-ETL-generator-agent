ALTER TABLE audit.runs ADD COLUMN IF NOT EXISTS profile jsonb;
COMMENT ON COLUMN audit.runs.profile IS 'Schema Profiler output: column stats, issues and proposed mapping to the target table.';
