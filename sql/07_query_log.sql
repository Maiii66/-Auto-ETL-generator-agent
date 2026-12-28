ALTER TABLE audit.query_log
  ADD COLUMN IF NOT EXISTS ok boolean,
  ADD COLUMN IF NOT EXISTS error text,
  ADD COLUMN IF NOT EXISTS duration_ms int,
  ADD COLUMN IF NOT EXISTS attempts int;

COMMENT ON COLUMN audit.query_log.ok IS
  'Whether the Query Agent answered the request successfully.';
COMMENT ON COLUMN audit.query_log.error IS
  'Error or refusal reason returned by the Query Agent, if any.';
COMMENT ON COLUMN audit.query_log.duration_ms IS
  'Total Query Agent request duration in milliseconds.';
COMMENT ON COLUMN audit.query_log.attempts IS
  'Number of SQL generation and execution attempts made by the Query Agent.';
