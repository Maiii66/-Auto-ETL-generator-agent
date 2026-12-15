-- 02_tables.sql: core/it/sales warehouse tables, masked view, and data-catalog comments.
-- Safe to re-run.

CREATE SCHEMA IF NOT EXISTS core AUTHORIZATION etl_loader;
GRANT USAGE ON SCHEMA core TO it_reader, sales_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE etl_loader IN SCHEMA core
  GRANT SELECT ON TABLES TO it_reader, sales_reader;

SET ROLE etl_loader;

-- c. Tables (owned by etl_loader)
CREATE TABLE IF NOT EXISTS core.applications (
  app_id     int PRIMARY KEY,                       -- app_id comes from the HR system, not serial
  app_name   text UNIQUE NOT NULL,
  category   text,
  created_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS it.employees (
  employee_id int PRIMARY KEY,
  username    text,
  full_name   text NOT NULL,
  email       text,
  phone       text,
  role        text,
  join_date   date,
  is_active   boolean DEFAULT true
);

CREATE TABLE IF NOT EXISTS it.assignments (
  employee_id    int REFERENCES it.employees(employee_id),
  app_id         int REFERENCES core.applications(app_id),
  role_on_app    text,
  allocation_pct int CHECK (allocation_pct BETWEEN 0 AND 100),
  PRIMARY KEY (employee_id, app_id)
);

CREATE TABLE IF NOT EXISTS sales.app_performance (
  app_id          int PRIMARY KEY REFERENCES core.applications(app_id),
  category        text,
  rating          numeric(2,1) CHECK (rating BETWEEN 0 AND 5),
  reviews_count   bigint,
  installs        bigint,
  price           numeric(8,2),
  size_mb         numeric(8,2),
  content_rating  text,
  last_updated    date,
  current_version text
);

CREATE TABLE IF NOT EXISTS sales.app_feedback (
  feedback_id           serial PRIMARY KEY,
  app_id                int NOT NULL REFERENCES core.applications(app_id),
  comment               text,
  sentiment             text CHECK (sentiment IN ('Positive', 'Negative', 'Neutral')),
  sentiment_polarity    numeric(4,3),
  sentiment_subjectivity numeric(4,3)
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_app_feedback_app_comment
  ON sales.app_feedback (app_id, md5(coalesce(comment, '')));

-- d. Masked view for the IT reader (NULL-safe masking).
CREATE OR REPLACE VIEW it.employees_masked AS
SELECT
  employee_id,
  username,
  full_name,
  role,
  join_date,
  is_active,
  CASE
    WHEN email IS NULL THEN NULL
    ELSE regexp_replace(email, '(^.).*(@.*$)', '\1***\2')
  END AS email,
  CASE
    WHEN phone IS NULL THEN NULL
    ELSE regexp_replace(phone, '^(.*)(.{4})$', '******\2')
  END AS phone
FROM it.employees;

-- e. The default privileges grant SELECT automatically, so the REVOKE is required
--    to hide raw email/phone (personal data) from the IT reader.
REVOKE SELECT ON it.employees FROM it_reader;
GRANT SELECT ON it.employees_masked TO it_reader;

RESET ROLE;

-- g. Data-catalog comments (plain English; read by the Query Agent).

COMMENT ON TABLE core.applications IS
  'Master list of software applications from the HR system. One row per application; other tables refer to this by app_id.';
COMMENT ON COLUMN core.applications.app_id IS
  'Application identifier assigned by the HR system (primary key). Not auto-generated.';
COMMENT ON COLUMN core.applications.app_name IS
  'The official name of the application. Must be unique.';
COMMENT ON COLUMN core.applications.category IS
  'The business or product category the application belongs to.';
COMMENT ON COLUMN core.applications.created_at IS
  'The date and time this record was first added to the warehouse.';

COMMENT ON TABLE it.employees IS
  'IT employees. Contains personal data (email, phone); direct access is restricted and the IT reader must use it.employees_masked.';
COMMENT ON COLUMN it.employees.employee_id IS
  'Employee identifier from the HR system (primary key).';
COMMENT ON COLUMN it.employees.username IS
  'The employee''s login or user name in company systems.';
COMMENT ON COLUMN it.employees.full_name IS
  'The employee''s full display name.';
COMMENT ON COLUMN it.employees.email IS
  'The employee''s work email address. Personal data; masked in it.employees_masked.';
COMMENT ON COLUMN it.employees.phone IS
  'The employee''s mobile phone number. Personal data; masked in it.employees_masked.';
COMMENT ON COLUMN it.employees.role IS
  'The employee''s job title or role in the company.';
COMMENT ON COLUMN it.employees.join_date IS
  'The date the employee joined the company.';
COMMENT ON COLUMN it.employees.is_active IS
  'Whether the employee is currently active (true) or no longer active (false).';

COMMENT ON TABLE it.assignments IS
  'Which IT employees worked on which applications, and in what capacity. One row per employee-application pairing.';
COMMENT ON COLUMN it.assignments.employee_id IS
  'The employee assigned to the application (references it.employees).';
COMMENT ON COLUMN it.assignments.app_id IS
  'The application the employee worked on (references core.applications).';
COMMENT ON COLUMN it.assignments.role_on_app IS
  'The role the employee performed on this application (for example developer or tester).';
COMMENT ON COLUMN it.assignments.allocation_pct IS
  'The percentage of the employee''s time allocated to this application, from 0 to 100.';

COMMENT ON TABLE sales.app_performance IS
  'Sales and store performance metrics for each application (sourced from Google Play data). One row per application.';
COMMENT ON COLUMN sales.app_performance.app_id IS
  'The application these metrics belong to (primary key, references core.applications).';
COMMENT ON COLUMN sales.app_performance.category IS
  'The store or product category reported for the application.';
COMMENT ON COLUMN sales.app_performance.rating IS
  'The average user rating for the application, on a scale from 0 to 5.';
COMMENT ON COLUMN sales.app_performance.reviews_count IS
  'The total number of user reviews the application has received.';
COMMENT ON COLUMN sales.app_performance.installs IS
  'The total number of times the application has been installed.';
COMMENT ON COLUMN sales.app_performance.price IS
  'The listed price of the application in US dollars (0 means free).';
COMMENT ON COLUMN sales.app_performance.size_mb IS
  'The download size of the application in megabytes.';
COMMENT ON COLUMN sales.app_performance.content_rating IS
  'The content rating label for the application (for example Everyone or Teen).';
COMMENT ON COLUMN sales.app_performance.last_updated IS
  'The date the application was last updated in the store.';
COMMENT ON COLUMN sales.app_performance.current_version IS
  'The current version string of the application.';

COMMENT ON TABLE sales.app_feedback IS
  'Individual customer review comments and sentiment for applications. One row per review comment.';
COMMENT ON COLUMN sales.app_feedback.feedback_id IS
  'Auto-generated identifier for this feedback row (primary key).';
COMMENT ON COLUMN sales.app_feedback.app_id IS
  'The application this feedback is about (references core.applications).';
COMMENT ON COLUMN sales.app_feedback.comment IS
  'The text of the customer review comment.';
COMMENT ON COLUMN sales.app_feedback.sentiment IS
  'The overall sentiment of the comment: Positive, Negative, or Neutral.';
COMMENT ON COLUMN sales.app_feedback.sentiment_polarity IS
  'A numeric sentiment polarity score from -1 (negative) to 1 (positive).';
COMMENT ON COLUMN sales.app_feedback.sentiment_subjectivity IS
  'A numeric subjectivity score from 0 (objective) to 1 (subjective).';
