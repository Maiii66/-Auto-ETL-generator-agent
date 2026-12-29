\getenv loader_pw LOADER_PASSWORD
\getenv it_reader_pw IT_READER_PASSWORD
\getenv sales_reader_pw SALES_READER_PASSWORD

SELECT 'CREATE ROLE etl_loader LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'etl_loader')
\gexec
ALTER ROLE etl_loader PASSWORD :'loader_pw';

SELECT 'CREATE ROLE it_reader LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'it_reader')
\gexec
ALTER ROLE it_reader PASSWORD :'it_reader_pw';

SELECT 'CREATE ROLE sales_reader LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_reader')
\gexec
ALTER ROLE sales_reader PASSWORD :'sales_reader_pw';

CREATE SCHEMA IF NOT EXISTS staging AUTHORIZATION etl_loader;
CREATE SCHEMA IF NOT EXISTS it AUTHORIZATION etl_loader;
CREATE SCHEMA IF NOT EXISTS sales AUTHORIZATION etl_loader;
CREATE SCHEMA IF NOT EXISTS audit AUTHORIZATION etl_loader;

GRANT USAGE ON SCHEMA it TO it_reader;
GRANT USAGE ON SCHEMA sales TO sales_reader;

ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA it
  GRANT SELECT ON TABLES TO it_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA sales
  GRANT SELECT ON TABLES TO sales_reader;
