-- Run first: CREATE DATABASE hr_source;
-- Run as postgres connected to hr_source:
-- psql -d hr_source -U postgres -v pw='...' -f sql/11_hr_source_role.sql

SELECT format('CREATE ROLE hr_reader LOGIN PASSWORD %L', :'pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hr_reader')
\gexec

GRANT CONNECT ON DATABASE hr_source TO hr_reader;
GRANT USAGE ON SCHEMA public TO hr_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO hr_reader;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT ON TABLES TO hr_reader;
