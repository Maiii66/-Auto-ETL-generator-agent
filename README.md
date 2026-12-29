# AutoETL Agent — AI-Powered Automated ETL Pipeline Generator

AutoETL Agent is a human-in-the-loop data engineering application. Its default intake is CSV and
Excel files, including connected Excel workbooks. An optional PostgreSQL source connector is
available but disabled by default. The app prepares candidate transformations with an LLM, runs
generated code in an isolated Docker container, validates the result, and requires explicit
approval before loading data into a PostgreSQL warehouse.

The project also includes a Streamlit workspace for source registration, inbox review, run
monitoring, warehouse browsing, audit history, and department-scoped natural-language analytics.
It is a local development/demo application, not a hosted multi-tenant service.

## Features

- Detects CSV/XLSX file changes; the optional PostgreSQL source poller is off by default.
- Stores snapshots of detected file and database inputs so later processing does not depend on
  the original file remaining in place.
- Supports connected Excel workbooks, change summaries, and retained workbook versions after the
  connected-Excel database migration has been applied.
- Records the first human approval before a worker starts pipeline processing.
- Profiles source data and asks a configured Gemini or Groq model to generate a transformation.
- Applies an AST-based code guard, then executes generated code in a non-root Docker container
  with no network, read-only input, resource limits, and a writable output mount.
- Performs deterministic QA and allows at most three self-healing attempts.
- Waits for a second human approval before transactional warehouse loading. Rejected rows are
  recorded in the audit quarantine table.
- Supports upsert and insert-ignore mappings; it does not delete warehouse rows missing from a
  later source snapshot.
- Restricts natural-language SQL to catalog-visible, schema-qualified SELECT queries, applies row
  limits, uses read-only department roles, and records query outcomes in the audit database.
- Provides eight Streamlit destinations: Overview, Data Sources, Inbox, Pipeline Runs (including
  Final Approval), Data Warehouse, Ask Your Data, Audit Logs, and Settings.

## Architecture

```mermaid
flowchart LR
  subgraph Sources
    F[CSV and Excel files] --> FW[File and workbook watchers]
    P[Optional source PostgreSQL] --> PW[Disabled unless enabled]
  end
  FW --> S[Input snapshots]
  PW --> S
  S --> N[Audit inbox]
  N --> A1{Approval 1}
  A1 --> W[Background worker]
  W --> PR[Data profiling]
  PR --> LLM[AI pipeline generation]
  LLM --> G[AST code guard]
  G --> D[Docker sandbox]
  D --> QA[QA validation]
  QA -->|Failure: retry up to 3 times| LLM
  QA -->|Pass| A2{Approval 2}
  A2 --> LD[Transactional final loader]
  LD --> ST[Warehouse staging]
  ST --> WH[(PostgreSQL warehouse)]
  WH --> Q[Ask Your Data]
  Q --> V[SQL validation and read-only role]
  V --> WH
  N --> AUD[Audit history]
  W --> AUD
  A1 --> AUD
  A2 --> AUD
  Q --> AUD
```

## Workflow

1. **Source monitoring:** file watchers wait for stable CSV/XLSX files and copy detected inputs
   into snapshots. Connected Excel workbooks are polled for cell changes. The legacy PostgreSQL
   source watcher polls `applications`, `employees`, and `assignments` only when
   `ENABLE_POSTGRES_SOURCE` is enabled.
2. **Inbox and approval 1:** a notification and its source details appear in the Inbox. The
   approver's sidebar name is recorded when they start a mapped file; dismissals are also audited.
3. **Profiling:** the worker loads the saved input and records a profile and mapping context.
4. **Pipeline generation:** the configured LLM receives the task, catalog/mapping context, and
   limited sample data, then returns a `transform(df, lookups)` function.
5. **Guard and sandbox:** generated code is checked before execution. The sandbox container runs
   without network access, as a non-root user, with resource limits and a read-only input mount.
6. **QA and self-healing:** deterministic checks validate the generated output. Failed attempts
   can be sent back for repair, with a hard maximum of three attempts.
7. **Approval 2:** a passing result remains in `awaiting_approval`. No final warehouse load occurs
   until an approver confirms the result.
8. **Warehouse loading:** the loader stages rows and applies the mapping's upsert or insert-ignore
   behavior in a transaction. Rejected rows and reasons are retained in quarantine.
9. **Natural-language analytics:** the query agent builds a department-specific catalog, asks an
   LLM for a query, validates it with SQLGlot, executes using a read-only role, caps results, and
   records query history.

## Technology stack

- Python 3.13 (the repository virtual environment was verified with Python 3.13.2)
- Streamlit for the application UI
- PostgreSQL, SQLAlchemy, and psycopg2 for source and warehouse access
- pandas and openpyxl for CSV/Excel processing
- Docker and the Docker Python SDK for isolated generated-code execution
- watchdog for file monitoring
- SQLGlot for PostgreSQL query parsing and validation
- Gemini (`google-genai`) and Groq as optional LLM providers
- PyYAML for source mappings and evaluation fixtures
- pytest for automated tests

## Repository layout

```text
.
├── config/                 # Source-to-warehouse mapping
├── data/                   # Local runtime data; ignored except incoming_csv/.gitkeep
├── docker/sandbox/         # Restricted transformation container
├── docs/                   # Demo guide and retained audit documents
├── eval/                   # Query evaluation questions and reports
├── scripts/                # Warehouse setup, preflight, startup, and maintenance utilities
├── sql/                    # Warehouse, audit, reader-role, and feature migrations
├── src/
│   ├── agents/             # Profiler, code generator, QA, and target suggestions
│   ├── connectors/         # Connected Excel workbook integration
│   ├── data_gen/           # Optional local demo-source and CSV-batch generators
│   ├── loader/             # Final approved warehouse load
│   ├── query/              # Natural-language query agent and SQL validator
│   ├── sandbox/            # Code guard and Docker runner
│   ├── ui/                 # Streamlit pages, DB helpers, and shared design system
│   └── watcher/            # CSV/Excel and PostgreSQL watchers
└── tests/                  # Unit and regression tests
```

Runtime snapshots, LLM cache entries, uploaded files, and sandbox outputs are local data and are
not committed. The larger source datasets used by optional data-generation scripts are not
bundled; obtain and use those datasets under their applicable terms.

## Requirements

- Windows PowerShell
- Python 3.13 (or a compatible Python version supported by the installed dependencies)
- PostgreSQL 15+ for the warehouse, at the configured `WAREHOUSE_HOST` and `WAREHOUSE_PORT`
- A source PostgreSQL database only if `ENABLE_POSTGRES_SOURCE=true`
- Docker Desktop for ETL sandbox execution
- A Gemini or Groq API key for LLM-backed profiling/code/query features
- PostgreSQL 15+ client tools (`psql` and `createdb`) on `PATH` for warehouse setup

The warehouse uses `etl_loader` and reads its host, port, and database from `WAREHOUSE_HOST`,
`WAREHOUSE_PORT`, and `WAREHOUSE_DB` (defaults: `localhost`, `5432`, and `warehouse`). The source
host, port, database, and user are configurable through `SOURCE_DB_*` variables when the optional
PostgreSQL source connector is enabled.

## Windows setup

Run these commands from PowerShell:

```powershell
git clone --branch feature/query-agent https://github.com/Maiii66/-Auto-ETL-generator-agent.git
Set-Location -LiteralPath .\-Auto-ETL-generator-agent
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` with local connection settings and secrets. `.env.example` contains only empty values
and safe local defaults; never commit `.env` or paste real credentials into source files.

### Warehouse PostgreSQL setup

Use dedicated local development databases. Do not point setup or demo scripts at a production or
shared database.

1. Provision a PostgreSQL 15+ server and set `WAREHOUSE_HOST`, `WAREHOUSE_PORT`, `WAREHOUSE_DB`,
   `WAREHOUSE_ADMIN_USER`, `WAREHOUSE_ADMIN_PASSWORD`, `LOADER_PASSWORD`, `IT_READER_PASSWORD`,
   `SALES_READER_PASSWORD`, and `GENERAL_READER_PASSWORD` in `.env`. The admin password falls
   back to `WAREHOUSE_PASSWORD`.
2. Ensure PostgreSQL client tools 15+ (`psql` and `createdb`) are on `PATH`. From the repository
   root, create the warehouse if missing and apply its migrations:

   ```powershell
   python scripts/setup_warehouse.py --create-db
   ```

   The setup script applies, in fixed order, SQL files `01`, `02`, `03`, `04`, `07`, `09`, `10`,
   `12`, and `13`. It is safe to rerun. It checks that `it_reader` cannot read raw employees and
   `general_reader` can read masked employees but cannot read audit data. Role passwords are
   passed through the process environment using psql `\getenv`; they are not put in SQL files or
   printed.
3. Only if the optional HR source database exists and its role script is needed, set
   `SOURCE_DB_HOST`, `SOURCE_DB_PORT`, `SOURCE_DB_NAME`, and `SOURCE_DB_PASSWORD`, ensure the
   configured admin user can connect, then run:

   ```powershell
   python scripts/setup_warehouse.py --with-hr-source
   ```

   This additionally applies `sql/11_hr_source_role.sql` to `SOURCE_DB_NAME`; it does not create
   that source database. Leave `ENABLE_POSTGRES_SOURCE` unset/false for files-only mode.
4. Build the sandbox image:

   ```powershell
   docker build -t etl-sandbox docker/sandbox
   ```

5. Run preflight:

   ```powershell
   python scripts/preflight.py --no-llm
   ```

   Preflight prints the warehouse host, port, database, server version, and role connection
   failures. It skips all `SOURCE_DB_*` checks when the optional source connector is disabled.

The setup and application load `.env` through `python-dotenv`. Secrets are read from environment
variables; never add passwords to SQL files or command-line arguments.

### File-only intake and demo files

- The default source mode is files-only: drop CSV/XLSX files in `data/incoming_csv`, upload them
  in **Data Sources → Upload files**, or connect a workbook in **Connected Excel workbooks**.
- Set `ENABLE_POSTGRES_SOURCE=true` only to show and run the optional PostgreSQL source connector.
  With it off, PostgreSQL source cards/checks are hidden while CSV, Excel-file, and connected
  workbook watchers continue to run.
- **Upload and start processing** records Approval 1 with the sidebar approver, starts mapped
  files in mapping dependency order, and reports run numbers. **Upload only** registers files
  without starting them. Unmapped files must be assigned an existing target in the Inbox first.
- `python -m src.data_gen.make_csv_batches` writes `app_performance_*.csv` and
  `app_feedback_*.csv` into `data/raw/batches`. It requires local Play Store input datasets and an
  existing source database, and does not copy files into `data/incoming_csv`.
- `scripts/export_hr_to_files.py` is absent from this checkout and was not created or changed.
  To export the legacy demo source tables manually, connect to the configured disposable source
  database from the repository root with `psql`, then run:

  ```sql
  \copy (SELECT app_id, app_title AS app_name, genre AS category FROM public.applications ORDER BY app_id) TO 'data/incoming_csv/applications.csv' WITH (FORMAT CSV, HEADER)
  \copy (SELECT emp_id, login, display_name, work_email, mobile, job_title, hired_on FROM public.employees ORDER BY emp_id) TO 'data/incoming_csv/employees.csv' WITH (FORMAT CSV, HEADER)
  \copy (SELECT emp_id, app_id, role_on_app, pct_time FROM public.assignments ORDER BY emp_id, app_id) TO 'data/incoming_csv/assignments.csv' WITH (FORMAT CSV, HEADER)
  ```

  These commands require the optional source tables to have been provisioned separately; the
  files-only application itself does not connect to that database.

### Environment variables

| Variable | Purpose |
|---|---|
| `SOURCE_DB_HOST`, `SOURCE_DB_PORT`, `SOURCE_DB_NAME`, `SOURCE_DB_USER`, `SOURCE_DB_PASSWORD` | Source PostgreSQL connection |
| `SOURCE_ADMIN_USER`, `SOURCE_ADMIN_PASSWORD` | Optional source database administration for local data setup; if the admin user matches `SOURCE_DB_USER`, an empty admin password reuses `SOURCE_DB_PASSWORD` |
| `ENABLE_POSTGRES_SOURCE` | Optional legacy PostgreSQL source connector; only `1`, `true`, or `yes` enables it |
| `WAREHOUSE_HOST`, `WAREHOUSE_PORT`, `WAREHOUSE_DB` | Warehouse endpoint; defaults to `localhost`, `5432`, and `warehouse` |
| `WAREHOUSE_ADMIN_USER`, `WAREHOUSE_ADMIN_PASSWORD` | Warehouse setup administrator; password falls back to `WAREHOUSE_PASSWORD` |
| `WAREHOUSE_PASSWORD` | Fallback for warehouse setup administration |
| `LOADER_PASSWORD` | Warehouse `etl_loader` connection and setup role |
| `IT_READER_PASSWORD`, `SALES_READER_PASSWORD`, `GENERAL_READER_PASSWORD` | Read-only query roles |
| `ENABLE_CUSTOM_DATASETS` | Reserved feature switch; no custom-dataset behavior is currently wired to it |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Optional Gemini provider |
| `GROQ_API_KEY`, `GROQ_MODEL` | Optional Groq provider |
| `GITHUB_TOKEN` | Optional token used by the public GitHub contributor data generator |
| `SANDBOX_DB_PASSWORD` | Optional legacy Compose database only |
| `UI_PASSWORD` | Optional shared Streamlit access gate; not user identity/authentication |
| `LLM_CACHE` | Optional local response cache switch; defaults to `on` |

## Running the application

From the repository root, activate `.venv` and run the worker and watcher in separate terminals:

```powershell
python -m src.worker
python -m src.watcher.run_watchers
```

Start the Streamlit UI:

```powershell
streamlit run src/ui/app.py
```

Alternatively, `.\scripts\start_all.ps1` checks Docker and the project virtual environment,
performs a no-LLM preflight, then launches the worker, watchers, and UI in separate PowerShell
windows. It requires the local database setup above.

## Tests

Run the suite from the repository root using the project virtual environment:

```powershell
pytest -q tests
```

The automated tests cover file reading and snapshots, Excel change detection, worker recovery
query construction, SQL validation, status labels, and selected failure paths. They do not prove
connectivity to a PostgreSQL server or availability of Docker/LLM services.

## Docker sandbox

The sandbox is for execution of AI-generated transformation code; it is not a source database.
The image is based on `python:3.12-slim`. The runner mounts input read-only and output writable,
uses a non-root container user, disables networking, drops Linux capabilities, enables
`no-new-privileges`, and sets memory, CPU, PID, and execution-time limits. Docker Desktop must be
running and the `etl-sandbox` image must be built before a pipeline run can execute.

These controls reduce risk but are not a substitute for reviewing generated code and maintaining
an up-to-date Docker installation.

## Demo workflow

1. Configure a disposable local warehouse; the default demo source path is files-only.
2. Start the watcher, worker, and Streamlit UI.
3. Follow `docs/DEMO_SCRIPT.md` to upload ordered files, connect Excel, approve, and query.

No sample input files are included in the repository. The optional generator under
`src/data_gen/` expects separately obtained source datasets. `build_sources.py` drops and
recreates tables in the configured source database; use it only with a disposable local database.
`scripts/reset_demo.py` truncates audit and warehouse tables and removes local runtime data. It is
not part of normal setup and must never be run against a shared or production database.

## Safety and data handling

- The first approval gates processing; the second approval gates the warehouse load.
- The final loader only accepts runs in `awaiting_approval` and commits its load transactionally.
- Source file snapshots and connected-workbook versions are retained separately from originals.
- Department query roles have read access only to their configured schemas; the query agent also
  validates allowed tables and applies a statement timeout and row limit.
- LLM prompts include source metadata and limited sample values; query summaries may include
  returned rows. Those prompts/results can be sent to the configured third-party provider. Use
  non-sensitive data for demos and review provider privacy terms.
- `.env`, local databases, generated runtime data, and caches are excluded from Git.
- The optional `UI_PASSWORD` is a shared access gate, not per-user authentication. Approver names
  are audit labels, not verified identities.

## Current limitations

- This repository provides a local Streamlit app, not an HTTP API or hosted deployment.
- The UI password is optional and does not provide SSO, per-user authorization, or verified
  approver identity.
- The worker processes one run at a time; the optional PostgreSQL watcher monitors three fixed
  tables when enabled.
- Connected Excel paths are local to the machine running the watcher; changes are polled rather
  than detected through Excel automation.
- Warehouse loading supports mapped upsert/insert-ignore behavior, not source-to-target delete
  reconciliation.
- The HR file export helper `scripts/export_hr_to_files.py` is absent from this checkout, so the
  demo's applications/employees/assignments CSVs must be supplied separately.
- Dataset files are not included. The optional source-data builder needs local input datasets,
  GitHub API access, and a disposable source database.
- LLM-backed features require a provider key/model and may be rate-limited.
- Database and Docker integration must be verified in the target local environment; unit tests do
  not run migrations or modify a database.
- There is no `LICENSE` file yet. Reuse and redistribution terms have not been selected.

## Screenshots

Screenshots are not included yet. Add reviewed UI captures under `docs/images/` and link them
here, for example `docs/images/overview.png` and `docs/images/data-sources.png`.

## Future improvements

- Add verified user identity and role-based approver authorization.
- Add configurable source/warehouse endpoints and managed secret storage.
- Add integration tests against disposable PostgreSQL and Docker test services.
- Add source schema discovery, more connectors, and configurable monitoring schedules.
- Add explicit retention policies for snapshots, generated code, cache, and audit data.
- Add deployment automation and operational monitoring for hosted environments.

## Author

GitHub: [Maiii66](https://github.com/Maiii66)

The local Google Play Store dataset used by optional demo generation is credited under CC BY 3.0
where applicable; the dataset is not bundled with this repository.
