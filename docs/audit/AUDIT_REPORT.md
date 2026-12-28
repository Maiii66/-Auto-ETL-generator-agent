# Auto ETL Generator Agent - Senior Read-Only Audit

Date: 2026-12-28  
Branch: feature/query-agent  
Last commit: `0030f78 Add general_reader role`  
Audit scope: repository implementation, tracked files, and read-only static checks.

> Historical audit snapshot. Its estimates, findings, and backlog describe the repository at the
> time of that review and may not reflect later implementation work. Use the current README and
> source tree for release/setup guidance; the report is retained as an audit trail.

## 0. Header and Method

The audit was read-only. The only commands run were:
- `git status --short`
- `git branch -a`
- `git log --oneline -40`
- `git ls-files`
- `python -m compileall -q src docker scripts tests`
- Directory listings and targeted read-only ripgrep searches

The Python compile completed with no syntax errors. The audit did not run the application, Docker, database commands, or pytest.

## 1. Executive Summary

The project has substantial end-to-end implementation for an Inbox, worker, profiler/coder, Docker sandbox, QA, healing, two-stage approval, final loader, and IT/Sales Query Agent. It is not a clean demo-ready system yet.

| Component | Estimated completion |
|---|---:|
| Watchers | 70% |
| Notifications | 80% |
| UI | 75% |
| Profiler | 70% |
| Coder | 70% |
| Sandbox | 75% |
| QA | 70% |
| Healing loop | 70% |
| Worker | 55% |
| Final loader | 75% |
| Query agent | 65% |
| Excel support | 25% |
| Real Postgres source | 60% |
| Tests | 25% |
| Docs | 10% |

Top 10 findings:

1. **Critical**: no immutable source snapshot means the pipeline can lose or transform changed files after detection.
2. **Critical**: startup/provisioning is incomplete for a clean laptop; there is no warehouse compose service or one-command setup.
3. **High**: Excel support is file-level only, not a connected workbook with save/cell-change detection.
4. **High**: crashed/stalled workers leave runs with no reliable stale-run recovery.
5. **High**: the General department exists only in SQL, not in the reader configuration or UI.
6. **High**: permanent fingerprint deduplication suppresses repeat notifications with identical historical content.
7. **High**: SQL has demo passwords and the General migration is not a normal standalone variable-free script.
8. **Medium**: UI approval identity is free text and there is no authentication/authorization.
9. **Medium**: only filetype and validator test modules cover implementation; worker, loader, watcher, UI, and integration paths are untested.
10. **Medium**: no README, demo reset, or startup script is tracked.

**Can the owner run the planned 10-minute demo today? PARTLY.** CSV/XLSX file read, Inbox, worker, sandbox, QA, approval, and IT/Sales query flows exist. The demo stops being reliable if Docker/image/Postgres/LLM credentials are not already provisioned, if a file is moved or changed after Inbox detection, or if the owner wants real Excel connection or General department behavior.

## 2. As Built vs As Planned

| Plan item | Exists? | Where | Gaps |
|---|---|---|---|
| Phase 1 plumbing | Partial | `docker-compose.yml`, `src/config.py`, `sql/*.sql` | Warehouse is external at localhost:5432; no source schema provisioning |
| CSV watcher | Yes | `src/watcher/csv_watcher.py` | No snapshot |
| Postgres watcher | Yes | `src/watcher/pg_watcher.py` | Fixed tables; no source snapshot |
| Excel ingestion | Partial | `src/filetypes.py`, Sources upload | No live workbook connection or cell-level diff |
| Notification Inbox | Yes | `src/ui/app.py`, `src/ui/db.py` | No auth and permanent fingerprint dedupe |
| Approval 1 | Yes | `src/ui/db.py:start_processing` | Free-text approver |
| Schema profiler | Yes | `src/agents/profiler.py` | Sends raw samples to external LLM |
| Transform coder | Yes | `src/agents/coder.py`, `src/pipeline.py` | Pipeline and standalone implementations overlap |
| AST guard | Yes | `src/sandbox/guard.py` | AST alone does not fully isolate adversarial code |
| Docker sandbox | Yes | `src/sandbox/runner.py`, `docker/sandbox/` | Image build/Docker daemon required |
| QA | Yes | `src/agents/qa.py` | Limited tests and approximate reconciliation |
| Healing | Yes | `src/pipeline.py` | Max 3; no stale process recovery |
| Approval 2 | Yes | `src/loader/final_load.py`, `src/ui/pipeline_pages.py` | Free-text approver |
| Final loader | Yes | `src/loader/final_load.py` | No deletes |
| IT/Sales query | Yes | `src/query/agent.py`, `catalog.py`, `validator.py` | General missing |
| UI | Yes | `src/ui/app.py` | Duplicate report/processing modules |
| Evaluation | Partial | `eval/questions.yaml`, `src/query/evaluate.py` | No run results checked in |

## 3. Architecture as Implemented

### Components and communication

- Watchdog scans `data/incoming_csv`; it writes notifications to `audit.notifications`.
- The Postgres watcher polls the source database every 15 seconds and writes notifications.
- Streamlit reads and updates notifications/runs using the warehouse loader role.
- Approval 1 inserts `audit.runs(status='started')` and creates an approval record.
- The worker atomically changes the oldest started run to `profiling`.
- The pipeline writes only `audit.*`, `data/sandbox_runs`, and local final CSVs until approval.
- Approval 2 calls `load_run`, creates a staging table, then inserts/upserts core/IT/Sales tables.
- Ask data uses department reader roles and read-only SQL engines.

### External dependencies

- Docker Desktop/daemon and `etl-sandbox` image.
- Source Postgres on `localhost:5433/source_db`.
- Warehouse Postgres on `localhost:5432/warehouse`.
- Gemini and/or Groq APIs.
- Files under `data/incoming_csv`, `data/sandbox_runs`, `data/cache/llm`.
- Windows Docker bind mounts and the Docker SDK.

## 4. Per-Source End-to-End Trace

### A. CSV dropped in folder

1. `start_csv_watcher` and `_CsvHandler` call `process_csv_file` (`src/watcher/csv_watcher.py:75,120,140`).
2. `_wait_for_stable_size` waits 2 seconds of stable size (`src/watcher/csv_watcher.py:49`).
3. `fingerprint_file` hashes bytes and `read_table` reads it (`src/filetypes.py:36,66`).
4. `_match_source_name` maps `app_performance_*.csv` or `app_feedback_*.csv`; otherwise returns `unmapped`.
5. `create_notification` inserts `source_type='csv'` and a SHA-256 fingerprint (`src/watcher/notify.py:23`).
6. Approval creates a run (`src/ui/db.py:45`).
7. Worker claims it (`src/worker.py:27`).
8. Profiling reloads `INCOMING_DIR/object_name`; it is not copied (`src/agents/profiler.py:12`).
9. Mapping, coder, guard, sandbox, QA, and approval then follow the pipeline.

**First break:** step 8. If the file was moved/deleted or changed, processing fails or processes different bytes.

### B. CSV uploaded in UI

1. `_sanitize_filename` replaces unsafe characters (`src/ui/sources_page.py:181`).
2. `save_and_register` fingerprints bytes and writes the file to `INCOMING_DIR` (`src/ui/sources_page.py:192`).
3. `process_csv_file` registers it.
4. The rest is the same as dropped CSV.

**Risk:** if a different file has the same name, the UI timestamp-renames it. The data may still map based on stem.

### C. Excel .xlsx dropped/uploaded

1. `_read_excel` opens the workbook and reads the first sheet containing columns (`src/filetypes.py:58`).
2. Source type is `excel` (`src/filetypes.py:28`).
3. `_match_source_name` converts the stem to a CSV name, so Excel names can match CSV patterns (`src/watcher/csv_watcher.py:35`; `src/filetypes.py:32`).
4. Notification, approval, and pipeline proceed if the mapping matches.

**Break:** no workbook connection or cell-level diff. The “watcher” is only a file event/periodic directory scan.

### D. Connected Excel workbook

**MISSING.** No connector code or `connected_sources` table exists. This trace ends at the missing implementation.

### E. Postgres table change

1. `_compute_fingerprint` counts rows and md5-concats `t::text` (`src/watcher/pg_watcher.py:29`).
2. Fingerprint is `pg:hr_postgres:<table>:<md5>`.
3. `create_notification` writes `source_type='postgres'` and `source_name='hr_postgres'` (`src/watcher/pg_watcher.py:44`).
4. Mapping entries use `source_type='hr_postgres'` and table names as `source_name` (`config/source_mapping.yaml:5,10,15`).
5. `find_mapping_entry` explicitly supports both `postgres` and `hr_postgres` (`src/agents/profiler.py:260`).
6. Profiling reads the table live with `SELECT * FROM public."<object_name>"` (`src/agents/profiler.py:34`), so no table snapshot is retained.

**Break:** source changes between notification and processing can change the processed rows.

### F. Unrecognized file

Unsupported files or temp files are ignored. Supported files without mapping still receive a notification and stop at `needs_help`:

```python
reason = f"No mapping in config/source_mapping.yaml for {notification['object_name']}"
```

`src/pipeline.py:123`

### Fingerprints and repeated data

- CSV fingerprint is raw SHA-256 bytes (`src/filetypes.py:36`).
- Excel fingerprint is raw workbook bytes.
- Postgres fingerprint is row count plus deterministic md5 of row text.
- Notifications use permanent `ON CONFLICT (fingerprint) DO NOTHING`, so identical historical content is never notified again.
- Editing an Excel/CSV changes the fingerprint and, for files, the watcher key also includes size/mtime (`src/watcher/csv_watcher.py:77`).
- Editing data and reverting to an earlier fingerprint remains permanently suppressed.

### Load order

The mapping YAML declares `core.applications`, `it.employees`, `it.assignments`, then Sales tables (`config/source_mapping.yaml:38`). The UI explains prerequisites and checks tables for zero-row/missing data, but approval does not enforce global order. Foreign-key/load failure is reported transactionally.

## 5. Database Audit

### SQL execution order

1. `01_warehouse_setup.sql`
2. `02_tables.sql`
3. `03_audit.sql`
4. `04_runs_profile.sql`
5. `07_query_log.sql`
6. `09_general_role.sql`

### Tables and objects

- `core.applications`: `app_id`, `app_name`, `category`, `created_at`
- `it.employees`: `employee_id`, `username`, `full_name`, `email`, `phone`, `role`, `join_date`, `is_active`
- `it.assignments`: `employee_id`, `app_id`, `role_on_app`, `allocation_pct`
- `sales.app_performance`: `app_id`, `category`, `rating`, `reviews_count`, `installs`, `price`, `size_mb`, `content_rating`, `last_updated`, `current_version`
- `sales.app_feedback`: `feedback_id`, `app_id`, `comment`, `sentiment`, `sentiment_polarity`, `sentiment_subjectivity`
- `it.employees_masked` view masks email/phone
- `audit.notifications`: id, source_type, source_name, object_name, fingerprint, row_count, columns, status, received_at, started_at
- `audit.runs`: id, notification_id, status, attempt_count, generated_code, qa_report, error_log, started_at, finished_at, profile
- `audit.approvals`: id, run_id, stage, decision, approved_by, decided_at
- `audit.quarantine`: id, run_id, target_table, row_data, reason, created_at
- `audit.query_log`: id, department, question, sql_used, row_count, created_at, ok, error, duration_ms, attempts

Roles/grants:
- `etl_loader`: owns warehouse schemas and writes tables/audit.
- `it_reader`: core, assignments, masked employees.
- `sales_reader`: core and Sales.
- `general_reader`: core, Sales, assignments, masked employees only.

### Code/SQL mismatches

- No code reads `audit.notifications.target_override` or `details`; they are not created by SQL.
- `audit.runs.profile` is created by `04_runs_profile.sql` and read by profiler/coder.
- `audit.query_log` extra columns are created by `07_query_log.sql`.
- `audit.runs.status` has no constraint. Code writes `started`, `profiling`, `profiled`, `coding`, `coded`, `healing`, `sandbox_failed`, `awaiting_approval`, `loaded`, `rejected`, `failed`, `needs_help`, `load_failed`.
- Notification status CHECK includes `new`, `started`, `processing`, `awaiting_approval`, `loaded`, `rejected`, `failed`, `needs_help`; code does not write `processing` from a run before approval? It does.
- `staging.run_N` is dynamically created but not listed in SQL migration files.
- `03_audit.sql` is not fully idempotent for status constraint changes or base table changes.
- `01_warehouse_setup.sql` hard-codes passwords.
- `09_general_role.sql` is interactive psql syntax and is not runnable without `-v pw=...`.

### Migration order

Fresh warehouse:
1. Create database `warehouse` and an admin role.
2. Run `01_warehouse_setup.sql`.
3. Run `02_tables.sql`.
4. Run `03_audit.sql`.
5. Run `04_runs_profile.sql`.
6. Run `07_query_log.sql`.
7. Run `09_general_role.sql` only with `-v pw=<password>`.

## 6. Status Machines

### Notifications

Values: `new`, `started`, `processing`, `awaiting_approval`, `loaded`, `rejected`, `failed`, `needs_help`.

- `new` -> `started` at Inbox approval (`src/ui/db.py:45`)
- `new` -> `rejected` at Inbox dismiss (`src/ui/db.py:82`)
- `started` -> `processing` in profiler/coder (`src/agents/profiler.py:487`, `src/pipeline.py:146`)
- `processing` -> `awaiting_approval` after QA (`src/pipeline.py:206`)
- `awaiting_approval` -> `loaded/rejected/load_failed` at final stage
- `processing` -> `needs_help/failed`

### Runs

`started`, `profiling`, `profiled`, `coding`, `coded`, `healing`, `sandbox_failed`, `awaiting_approval`, `loaded`, `rejected`, `failed`, `needs_help`, `load_failed`.

Standalone coder/profiler functions write legacy values `profiled`, `coded`, `sandbox_failed`, while the worker pipeline primarily writes `coding`, `healing`, `needs_help`, `failed`, `awaiting_approval`. UI retry accepts `failed`, `needs_help`, and `load_failed`, but not `profiling`, `coding`, or `healing`.

Runs can get stuck in `profiling`, `coding`, or `healing` if the worker dies, and `started` if no worker is running. There is no stale-run reclaim and no run lease.

## 7. Pipeline Quality

### Profiler

- Reads the full source into pandas and sends stats plus up to five distinct sample values per column to the profiler LLM.
- Missing mapping stops before profiling/coding.
- Drift compares current profile columns to the previous run for the same object name.
- `run_profiler` catches exceptions and marks failed.

### Coder

- Prompt includes notification metadata, mapping, target catalog, profile, five sample rows, and constraints (`src/agents/coder.py:136`).
- `previous_code` and `error_feedback` are appended on retry.
- It returns only a ` ```python ` block or raw text extracted defensively.
- Standalone coder increments `attempt_count` for generated code; the worker pipeline stores attempts in `error_log` and separate QA report.

### Guard

Allowed imports: `pandas`, `numpy`, `re`, `datetime`, `math`, `json`, `decimal`, `string`, `collections`.

Forbidden names include `open`, `eval`, `exec`, `compile`, `__import__`, `globals`, `locals`, `vars`, `setattr`, `delattr`, `getattr`, `hasattr`, and dunder attributes/subscripts.

Realistic bypass concerns:
1. Import allowlist may be abused through broad modules in `pandas`/`numpy`.
2. Dynamic attribute access can use names not visibly forbidden.
3. Third-party LLM output is not proven restricted by AST only.
4. Resource exhaustion outside memory/PID limits may occur.
5. Container escape or host-path access depends on Docker daemon/kernel hardening.

The container is the stronger boundary: no network, read-only root, 512 MB RAM, 1 CPU, 64 PIDs, no capabilities, no-new-privileges.

### Sandbox

Container options in `src/sandbox/runner.py:104`:
- detached
- `network_mode="none"`
- `mem_limit="512m"`
- `memswap_limit="512m"`
- `nano_cpus=1_000_000_000`
- `pids_limit=64`
- `read_only=True`
- `cap_drop=["ALL"]`
- `security_opt=["no-new-privileges"]`
- `/tmp` tmpfs
- input bind mounted read-only
- output bind mounted read/write
- no environment variables

Windows path bind mounts may be reported by Docker differently and require Docker Desktop file sharing. Containers are force-removed in `finally`.

### QA

Checks:
- Required/unknown/serial columns
- Data types
- NOT NULL columns
- Placeholder strings
- Natural-key uniqueness
- Foreign keys against `core.applications`
- Range/allowed-value rules
- Reconciliation
- Reject ratio

`>60%` reject ratio fails; `>30%` warns. Warnings do not fail QA. False negatives include generated null/invalid values in unrecognized text fields or missing `NOT NULL`/range coverage. False positives include overstrict `0-5`/sentiment assumptions and placeholder detection.

### Healing

Attempts are numbered 1-3. LLM failure records an attempt and advances; guard/sandbox/QA failures send feedback into the next Coder prompt. On exhaustion it sets `needs_help`. Docker and provider exceptions are caught in the pipeline and recorded as failed/healing, but Docker daemon recovery is manual.

### Worker

- One process claims one run at a time.
- Heartbeat every 3 seconds.
- No process lease, stale claim, retry backoff, or supervisor.
- Database reachability exceptions are printed and retried every 5 seconds.

## 8. Final Loader

- Approval load begins one warehouse transaction.
- Run status must be `awaiting_approval`.
- `clean.csv` becomes text columns in `staging.run_<id>`.
- Target columns are cast dynamically using information_schema types.
- Upsert uses key-column conflict update.
- `insert_ignore` uses `ON CONFLICT DO NOTHING`.
- Rejected rows become `audit.quarantine`.
- Staging table is dropped before transaction completion.
- Approval is recorded and notification/run are marked loaded.
- All insert/staging/approval operations roll back together; load failure is recorded in a second transaction.
- Re-approval is blocked because status is no longer `awaiting_approval`.
- No deletes are generated for missing source rows.
- Row count is `rowcount` from the INSERT/UPSERT and is returned in the UI.
- Foreign key failures are translated with a parent-load hint.

## 9. Query Agent

- Departments supported in code: IT and Sales.
- IT role: core plus assignments and masked employees.
- Sales role: core plus Sales.
- General role exists in SQL but not in `get_reader_engine` or UI.
- Catalog reads all tables the reader can SELECT and includes comments.
- Validator allows one `SELECT` or `UNION`, one statement only, schema-qualified tables, and an allowed-table allowlist.
- Default LIMIT is 100; explicit LIMIT >500 is capped to 500.
- It blocks DML/DDL/SELECT INTO/locking and selected PostgreSQL/dynamic functions.
- It does not block arbitrary expensive expressions, large CTE work, recursive queries, or every PostgreSQL function.
- SQL generation retries at most once after a validation/execution error.
- Query results use a 100-row fetch and 20-row summary input.
- Summary is generated from question, SQL, and up to 20 rows.
- `audit.query_log` records result/error/duration/attempts.
- Unanswerable and off-topic questions return refusal text for expected data/permission cases.
- Evaluation has 24 questions: 12 IT, 12 Sales.
- No evaluation results file is tracked.

## 10. Security Review

- `.env` is ignored and should remain untracked.
- Secret-like values in SQL and source docs must be rotated if exposed.
- The audit did not print secret values. `.env.example` is a variable template.
- Tracked `.env` is absent. There are no README tracked files.
- `.gitignore` covers `.env`, `data/cache`, `data/sandbox_runs`, `data/raw`, `data/clean`, scripts, `__pycache__`, `.vscode`, `.idea`, and heartbeat files.
- SQL identifiers in the loader come from fixed mapping/table names or schema/table fields from catalog, while `_q` quotes names.
- Postgres watcher table names are fixed `DEFAULT_TABLES`.
- Sources page filename sanitization removes unsafe characters but does not enforce file size.
- User questions and file/column sample values enter LLM prompts; prompt-injection defenses are present in SQL system text but source file content can also influence prompts.
- UI has no login; approver name is UI text only.
- Docker SDK uses the Docker daemon socket; it is not exposed in the containers but host Docker daemon access is a privilege.
- Hard-coded SQL role passwords are weak demo passwords.
- Query readers are no-write/read-only at connection and database privileges.

## 11. Configuration Audit

| Environment variable | Default | Required | .env.example | Used |
|---|---|---:|---:|---|
| SOURCE_DB_PASSWORD | None | Yes | Yes | Source Postgres |
| SANDBOX_DB_PASSWORD | None | In compose | Yes | Sandbox DB |
| WAREHOUSE_PASSWORD | None | SQL/setup context | Yes | Listed but no runtime Python use found |
| LOADER_PASSWORD | None | Yes | Yes | Warehouse loader |
| IT_READER_PASSWORD | None | Yes | Yes | IT query role |
| SALES_READER_PASSWORD | None | Yes | Yes | Sales query role |
| GENERAL_READER_PASSWORD | None | For General role | Yes | No Python reader mapping |
| GITHUB_TOKEN | None | Data generator | Yes | Source data generator |
| GEMINI_API_KEY | None | At least provider | Yes | Gemini |
| GEMINI_MODEL | None | Gemini | Yes | Gemini |
| GROQ_API_KEY | None | At least provider | Yes | Groq fallback |
| GROQ_MODEL | None | Groq | Yes | Groq fallback |
| LLM_CACHE | `"on"` | No | No | `src/llm.py` |

Hard-coded hosts/ports:
- source Postgres: `localhost:5433`
- warehouse: `localhost:5432`
- source role/database: `source_user/source_db`
- sandbox role/database: `sandbox_user/sandbox_db`
- warehouse role: `etl_loader`

## 12. UI Audit

### Inbox
- Features: notification cards, status tags, column expander, approver name, Start, Dismiss.
- Refresh: 10-second fragment.
- Issues: no auth, no duplicate handling explanation beyond status, free-text approver.

### Sources
- Features: upload previews, Postgres status, connection cards, worker/watcher heartbeat, Docker check.
- Refresh: 6-second connections fragment.
- Issues: no size limit, upload preview does not show all rows, no real workbook connection.

### Processing
- Features: active-run list, 5-step tracker, attempt log.
- Refresh: 5 seconds.
- Issues: stuck active run only inferred after 20 seconds at health level, no real lease.

### Reports
- Features: QA report, samples, code view, prerequisites, approve/reject.
- Issues: there are duplicate `src/ui/reports.py` and `src/ui/pipeline_pages.py` implementations; app actually uses `pipeline_pages.py`.

### Ask data
- Features: IT/Sales radio, examples, text box, summary, rows, SQL expander.
- Issues: no General department, no loading indication around LLM beyond spinner, history is session-only.

The design uses the correct forest-green primary `#15803D`, Plus Jakarta Sans headings, Instrument Sans body, and Source Code Pro values. Mobile/narrow-window behavior is not explicitly designed, long tables depend on Streamlit, and slow database fragments are not isolated.

## 13. Excel Readiness

Existing:
- `SUPPORTED_EXTENSIONS` includes `.xlsx`.
- `openpyxl` is installed.
- Watcher detects `.xlsx`.
- Upload preview and registration support `.xlsx`.
- Profile and sandbox read first-sheet pandas data.

Missing:
- connected workbook
- detect each save
- file-lock-safe version snapshot
- cell-level changed range
- changed-cell diff
- approval for workbook updates
- `~$` and OneDrive temporary-file handling is partly present

Windows risks:
- Excel lock files and transient `.tmp` files
- `~$` temp workbook names
- OneDrive/cloud sync paths
- Docker Desktop bind-mount path conversion

## 14. Real Postgres Readiness

- Source is hard-coded to Docker published port 5433 and `source_user/source_db`.
- Docker compose creates source/sandbox databases but no warehouse database.
- `build_sources.py` provisions source tables but not a normal local source without Docker.
- To use normal local PostgreSQL, make source host/port/user/database/password environment variables.
- Docker remains needed for sandbox execution, not for a normal warehouse/source database.
- Normal source tables must still match `applications`, `employees`, `assignments`.

## 15. Tests and Quality

Tests:
- `tests/test_filetypes.py`: UTF-8/Latin-1 CSV, XLSX, temp files, filename mapping, unsupported extension.
- `tests/test_sql_validator.py`: accepted SELECT, unsafe SQL, functions, LIMIT, nested LIMIT, evaluation department counts.

Not covered:
- watcher notification behavior
- worker claiming
- profiler
- LLM fallback
- guard bypasses
- sandbox
- QA
- healing
- final loader
- UI
- end-to-end database flow
- Excel workbook connection

Compileall: `python -m compileall -q src docker scripts tests` returned no output and exit success.

Dead/duplicated code:
- `src/ui/processing.py` and `src/ui/reports.py` are not imported by `app.py`.
- `src/agents/coder.py` duplicates pipeline helpers and status behavior.
- `src/db_utils/__init__.py` is empty.
- `scripts/` exists locally but is ignored and untracked.
- Generated `__pycache__` directories exist and are ignored.

## 16. Git and Repository Hygiene

Branches exist for feature work and `main`. The active branch is `feature/query-agent`.

Latest 40 commits:

`0030f78 Add general_reader role`
`3452384  query agent is working`
`037f91c Merge pull request #9 from Maiii66/feature/final-load`
`3da8787 Final load, UI pages, sources page, heartbeat`
`8b61528 Merge pull request #8 from Maiii66/feature/qa-healing-2`
`c5e93eb Add QA agent, healing loop and worker`
`32e86c6 Harden guard and stop profiler on unmapped sources`
`f82733d Merge pull request #7 from Maiii66/feature/qa-healing`
`dbb254c Add QA agent, healing loop and worker`
`6ee3461 Merge pull request #6 from Maiii66/feature/coder-sandbox`
`20d01aa Merge main into feature/coder-sandbox`
`b505939 Merge pull request #5 from Maiii66/feature/agents-profiler`
`ce9c0e1 Add Transform Coder and Docker sandbox runner`
`8851224 Add LLM wrapper and Schema Profiler`
`55a1aec Merge pull request #4 from Maiii66/feature/ui-inbox`
`c6c38cc the watcher is working and basic design of the ui is ready`
`51bbc8b Merge pull request #3 from Maiii66/feature/watchers`
`6767bbb Add CSV and Postgres watchers with notifications`
`4506bee Merge pull request #2 from Maiii66/feature/source-data`
`07c2e1a Add source data builders (HR Postgres from GitHub + Play Store CSV batches)`
`7f7282a Merge pull request #1 from Maiii66/feature/data-and-warehouse`
`2a6bb2d Add warehouse tables, audit tables, source mapping`
`d20d1b9 Add requirements and env example`
`5860d40 Update gitignore`
`61d2569 Initial setup: docker compose, folders, warehouse SQL`

No README is tracked. `data/` runtime state is mostly ignored. `scripts/` is ignored despite tracked source references? scripts are not in `git ls-files`.

## 17. Deployment Readiness

- Moving components into containers changes `localhost` database and host file paths.
- Source DB/warehouse must use container network DNS and a secrets manager.
- Docker socket access must not be given to the Streamlit container unless sandbox execution is intentionally external.
- Bind-mount permissions require Windows/Docker Desktop configuration.
- Watchdog events are host-filesystem-specific and do not work without shared mount propagation.
- UI needs authentication, TLS, persistent session, and approver identity.
- Demo laptop simplest: local warehouse/source, local watcher/worker/UI, Docker Desktop for sandbox only.

## 18. Evaluation Readiness

- Measurable goals: 24 query questions exist, but no ingestion success-rate, repair-attempt baseline, or no-repair baseline report exists.
- Evaluation code exists and can write `eval/results.json`.
- No results file is currently tracked.
- The test suite validates the question count and expected-query syntax, not real execution accuracy.
- Missing: 20-30 working answers by data department and checked-in measured results.

## 19. Demo Readiness Checklist

1. Start Docker/source databases and warehouse. **RISKY**: source/sandbox compose exists but warehouse is external.
2. Build `etl-sandbox`. **RISKY**: image must exist.
3. Run Streamlit. **PASS** if dependencies and warehouse credentials exist.
4. Start watcher and worker in terminals. **RISKY**: manual and no supervisor.
5. Drop or upload `app_performance_*.csv`. **PASS** for basic file upload; snapshot risk.
6. Observe Inbox and start processing. **PASS** if approver name set.
7. View Processing. **PASS** for UI status.
8. Wait for QA and approval. **RISKY**: provider/Docker/cache dependencies.
9. Approve load. **RISKY**: parent data must be loaded and keys must match.
10. Ask Sales/IT questions. **PASS** if warehouse and reader roles exist.

## 20. Bugs and Risks

See `findings.csv` for the complete machine-readable finding table.

## 21. Recommended Backlog

### Must fix before demo

1. **Snapshot input data** - 3h - touch watcher, profiler, pipeline, run storage - acceptance: processing uses immutable detected bytes.
2. **Add one-command startup** - 4h - touch Docker, SQL, scripts, README - acceptance: clean laptop reaches UI/watcher/worker.
3. **Fix/verify warehouse provisioning** - 4h - touch compose, SQL, config - acceptance: warehouse roles/tables migrate once.
4. **Add stale-run recovery** - 4h - touch worker, heartbeat, pipeline - acceptance: crashed run can be reclaimed/retried.
5. **Run and check in evaluation** - 3h - touch evaluate, eval - acceptance: 24 cases report PASS/FAIL.
6. **Remove secret/SQL password risk** - 2h - touch SQL/.env docs - acceptance: no plaintext hardcoded production passwords.
7. **Add demo data reset** - 3h - touch scripts, docs - acceptance: reset warehouse/source and seed known demo rows.

### Should fix

8. **Add Excel connected mode or explicitly exclude** - 16h - acceptance: real workbook save updates or workbook capability is removed from claims.
9. **Wire General department** - 4h - acceptance: role, config, UI, catalog, evaluation.
10. **Add loader/delete semantics** - 4h - acceptance: owner chooses upsert/full sync.
11. **Improve test coverage** - 8h - acceptance: loader, pipeline, watcher, retry tests pass.
12. **Add UI auth** - 6h - acceptance: named authorized approver.

### Could fix

13. Cache retention/privacy, mobile layout, duplicate module cleanup, and README design.

## 22. Open Questions

1. Is the source database still Docker-only or is a normal local PostgreSQL used?
2. Is Excel connected-workbook support required for the submission deadline?
3. Is General department required, or can the demo remain IT/Sales?
4. Which table mappings and demo data are final?
5. Are deletes in warehouse scope, or is upsert/insert-ignore sufficient?
6. Which LLM providers can the demo laptop use and are keys permitted for the submission?
7. Who is authorized to approve starts and loads?
8. Is `data/` allowed to contain demo data and PII for the written submission?

## Appendix A: Environment Table

See Section 11.

## Appendix B: SQL Migration Order

```text
01_warehouse_setup.sql
02_tables.sql
03_audit.sql
04_runs_profile.sql
07_query_log.sql
09_general_role.sql  # requires psql variable pw
```

## Appendix C: Status Glossary

| Status | Plain-English meaning |
|---|---|
| new | Detected, waiting for human start |
| started | Human approved start; run exists |
| profiling | Worker is loading and profiling source |
| profiled | Standalone profiler completed; legacy/alternate path |
| coding | Worker is generating transform code |
| coded | Standalone coder completed; alternate path |
| healing | Coder/guard/sandbox/QA retry loop active |
| sandbox_failed | Standalone sandbox/guard failed |
| awaiting_approval | QA passed and final load needs approval |
| loaded | Final warehouse load completed |
| rejected | Human or system rejected run |
| failed | Unexpected infrastructure or pipeline failure |
| needs_help | Missing mapping or 3-attempt healing exhausted |
| load_failed | Approval-stage warehouse load failed |

