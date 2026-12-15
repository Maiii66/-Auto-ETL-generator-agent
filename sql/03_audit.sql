-- 03_audit.sql: audit/lineage tables for notifications, runs, approvals, quarantine, and query log.
-- Safe to re-run. Owned by etl_loader; no access for it_reader/sales_reader.

SET ROLE etl_loader;

CREATE TABLE IF NOT EXISTS audit.notifications (
  id          serial PRIMARY KEY,
  source_type text,
  source_name text,
  object_name text,
  fingerprint text UNIQUE,
  row_count   int,
  columns     jsonb,
  status      text DEFAULT 'new' CHECK (status IN (
                'new', 'started', 'processing', 'awaiting_approval',
                'loaded', 'rejected', 'failed', 'needs_help'
              )),
  received_at timestamptz DEFAULT now(),
  started_at  timestamptz
);

CREATE TABLE IF NOT EXISTS audit.runs (
  id              serial PRIMARY KEY,
  notification_id int REFERENCES audit.notifications(id),
  status          text,
  attempt_count   int DEFAULT 0,
  generated_code  text,
  qa_report       jsonb,
  error_log       jsonb,
  started_at      timestamptz DEFAULT now(),
  finished_at     timestamptz
);

CREATE TABLE IF NOT EXISTS audit.approvals (
  id          serial PRIMARY KEY,
  run_id      int REFERENCES audit.runs(id),
  stage       text CHECK (stage IN ('start', 'load')),
  decision    text CHECK (decision IN ('approved', 'rejected')),
  approved_by text,
  decided_at  timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit.quarantine (
  id           serial PRIMARY KEY,
  run_id       int REFERENCES audit.runs(id),
  target_table text,
  row_data     jsonb,
  reason       text,
  created_at   timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit.query_log (
  id         serial PRIMARY KEY,
  department text,
  question   text,
  sql_used   text,
  row_count  int,
  created_at timestamptz DEFAULT now()
);

-- Ensure IT and Sales readers have no access to the audit schema or its objects.
REVOKE ALL ON SCHEMA audit FROM it_reader, sales_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA audit FROM it_reader, sales_reader;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA audit FROM it_reader, sales_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA audit REVOKE ALL ON TABLES FROM it_reader, sales_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA audit REVOKE ALL ON SEQUENCES FROM it_reader, sales_reader;

RESET ROLE;

-- Data-catalog comments.

COMMENT ON TABLE audit.notifications IS
  'Inbox of detected source data events waiting to be processed by the ETL agent. One row per detected source object or file.';
COMMENT ON TABLE audit.runs IS
  'One record per ETL agent attempt to process a notification, including generated code, QA results, and errors.';
COMMENT ON TABLE audit.approvals IS
  'Human approval decisions for an ETL run, recorded at the start and before final load.';
COMMENT ON TABLE audit.quarantine IS
  'Rows that could not be loaded into a target table, kept with the reason for review.';
COMMENT ON TABLE audit.query_log IS
  'Log of natural-language questions asked through the Query Agent and the SQL that was run.';
