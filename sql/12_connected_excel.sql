SET ROLE etl_loader;

CREATE TABLE IF NOT EXISTS audit.connected_sources (
  id serial PRIMARY KEY,
  kind text NOT NULL DEFAULT 'excel',
  name text,
  path text NOT NULL,
  sheet_name text,
  target_table text,
  key_column text,
  active boolean NOT NULL DEFAULT true,
  last_content_hash text,
  last_mtime double precision,
  last_checked timestamptz,
  last_change_at timestamptz,
  last_error text,
  created_at timestamptz DEFAULT now(),
  CONSTRAINT uq_connected_excel_path_sheet UNIQUE (path, sheet_name)
);

COMMENT ON TABLE audit.connected_sources IS 'Configured external workbook connections monitored for saved changes.';
COMMENT ON COLUMN audit.connected_sources.path IS 'Absolute workbook path on the demo laptop.';
COMMENT ON COLUMN audit.connected_sources.last_error IS 'Friendly last check error without credentials or secrets.';

RESET ROLE;
