\getenv loader_pw LOADER_PASSWORD
\getenv it_reader_pw IT_READER_PASSWORD
\getenv sales_reader_pw SALES_READER_PASSWORD

SELECT format('CREATE ROLE etl_loader LOGIN PASSWORD %L', :'loader_pw')
\gexec
SELECT format('CREATE ROLE it_reader LOGIN PASSWORD %L', :'it_reader_pw')
\gexec
SELECT format('CREATE ROLE sales_reader LOGIN PASSWORD %L', :'sales_reader_pw')
\gexec

CREATE SCHEMA staging AUTHORIZATION etl_loader;
CREATE SCHEMA it AUTHORIZATION etl_loader;
CREATE SCHEMA sales AUTHORIZATION etl_loader;
CREATE SCHEMA audit AUTHORIZATION etl_loader;

GRANT USAGE ON SCHEMA it TO it_reader;
GRANT USAGE ON SCHEMA sales TO sales_reader;

ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA it
  GRANT SELECT ON TABLES TO it_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA sales
  GRANT SELECT ON TABLES TO sales_reader;
