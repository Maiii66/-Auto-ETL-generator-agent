-- Optional read-only role template for a source database named hr_source.
-- Set SOURCE_DB_NAME=hr_source, SOURCE_DB_USER=hr_reader, and SOURCE_DB_PASSWORD.
-- Run as a database administrator connected to hr_source.
\getenv hr_reader_pw SOURCE_DB_PASSWORD
\getenv source_db_name SOURCE_DB_NAME

SELECT format('CREATE ROLE hr_reader LOGIN PASSWORD %L', :'hr_reader_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hr_reader')
\gexec

GRANT CONNECT ON DATABASE :"source_db_name" TO hr_reader;
GRANT USAGE ON SCHEMA public TO hr_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO hr_reader;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT ON TABLES TO hr_reader;
