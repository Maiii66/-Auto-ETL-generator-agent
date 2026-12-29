-- General department: read-only role that sees both departments' business data
-- but never raw personal data (it.employees) and never audit or staging.
\getenv general_reader_pw GENERAL_READER_PASSWORD

SELECT format('CREATE ROLE general_reader LOGIN PASSWORD %L', :'general_reader_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'general_reader')
\gexec
ALTER ROLE general_reader PASSWORD :'general_reader_pw';

\getenv warehouse_db WAREHOUSE_DB
GRANT CONNECT ON DATABASE :"warehouse_db" TO general_reader;
GRANT USAGE ON SCHEMA core, it, sales TO general_reader;

GRANT SELECT ON ALL TABLES IN SCHEMA core TO general_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA sales TO general_reader;
GRANT SELECT ON it.assignments TO general_reader;
GRANT SELECT ON it.employees_masked TO general_reader;

REVOKE ALL ON it.employees FROM general_reader;
REVOKE ALL ON SCHEMA audit, staging FROM general_reader;

ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA core GRANT SELECT ON TABLES TO general_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA sales GRANT SELECT ON TABLES TO general_reader;

ALTER ROLE general_reader SET default_transaction_read_only = on;
ALTER ROLE general_reader SET statement_timeout = '5s';
