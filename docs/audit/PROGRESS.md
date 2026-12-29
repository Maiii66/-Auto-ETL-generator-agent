# Audit Implementation Progress

## 2026-12-28 - Phase 0
- Added: `docs/audit/PLAN.md`
- Changed: no implementation files
- New SQL: none
- New environment variables: none
- Test: directory listing only
- Known gaps: implementation has not started

## 2026-12-28 - Phase 1
- Changed: `src/filetypes.py`, `src/watcher/notify.py`, `src/watcher/csv_watcher.py`,
  `src/watcher/pg_watcher.py`, `src/agents/profiler.py`, `src/agents/coder.py`,
  `src/pipeline.py`, `src/worker.py`, `src/ui/db.py`, `src/ui/pipeline_pages.py`,
  `src/loader/final_load.py`
- Added: shared file/Postgres snapshot path support and stale-run requeue.
- SQL: `sql/10_snapshots_and_results.sql` (already present)
- New environment variables: none
- Test: compile and pytest only
- Known gaps: snapshot export connection cleanup and UI stale health need runtime verification

## 2026-12-28 - Phase 2
- Changed: `src/config.py`, `src/query/agent.py`, `src/ui/ask_page.py`,
  `eval/questions.yaml`, `src/query/evaluate.py`, `tests/test_sql_validator.py`
- Added: General reader department, General SQL/catalog answers, three UI examples,
  and six evaluation questions.
- New SQL: none
- New environment variables: `GENERAL_READER_PASSWORD`
- Test: focused SQL validator tests
- Known gaps: runtime role privileges and LLM answer quality require database execution

## 2026-12-28 - Phase 3
- Changed: `src/config.py`, `src/data_gen/build_sources.py`,
  `src/data_gen/make_csv_batches.py`, `docker-compose.yml`, `.env.example`,
  source-database UI hints
- Added: `sql/11_hr_source_role.sql`
- New environment variables: SOURCE_DB_HOST, SOURCE_DB_PORT, SOURCE_DB_NAME,
  SOURCE_DB_USER, SOURCE_ADMIN_USER, SOURCE_ADMIN_PASSWORD
- Test: compile all only; no database commands
- Known gaps: normal local PostgreSQL provisioning remains manual

## 2026-12-28 - Phase 4
- Changed: `src/filetypes.py`
- Added: workbook sheet listing and explicit sheet selection to `read_table`
- New SQL: none
- New environment variables: none
- Test: existing Excel filetype tests; add lock/sheet tests in Phase 7
- Known gaps: connected workbook support is intentionally deferred to Phase 8

## 2026-12-28 - Phase 5
- Changed: added `scripts/preflight.py`, `scripts/start_all.ps1`, `scripts/stop_all.ps1`,
  `scripts/reset_demo.py`, `scripts/reset_demo.ps1`, `scripts/ingestion_report.py`,
  `README.md`, and `docs/DEMO_SCRIPT.md`
- New SQL: none
- New environment variables: none
- Test: scripts compile; database-dependent scripts were not executed
- Known gaps: PowerShell stop-all process matching and runtime preflight need Windows verification

## 2026-12-28 - Phase 6
- Changed: `src/ui/app.py`, `src/ui/styles.py`, `src/ui/db.py`, `src/ui/pipeline_pages.py`,
  `src/ui/sources_page.py`, `src/ui/ask_page.py`
- Added: optional UI password gate, unified status labels, toasts, Inbox sections, snapshot
  caption, report result counts, cache decorators, and amber refusal styling.
- New SQL: none
- New environment variables: `UI_PASSWORD`
- Test: compile only
- Known gaps: UI authentication is a shared-password gate, not multi-user identity

## 2026-12-28 - Phase 7
- Changed: `tests/test_filetypes.py`, `tests/test_sql_validator.py`
- Added: `tests/test_stability.py`, `tests/test_status_and_reset.py`,
  `tests/test_worker.py`, `tests/test_excel_connector.py`
- Test: compile passed; focused stability/worker/connector tests passed.
- Known gaps: full pytest is blocked in this interpreter by missing `sqlglot` and `openpyxl`;
  database tests and Excel runtime round-trips need the demo venv packages.

## 2026-12-28 - Phase 8
- Added: `sql/12_connected_excel.sql`, `src/connectors/excel_connector.py`,
  `src/watcher/excel_watcher.py`
- Changed: `src/watcher/run_watchers.py`, `src/agents/profiler.py`, `src/ui/app.py`,
  `src/ui/sources_page.py`, `.gitignore`
- Test: connector diff tests passed; live workbook/database checks require Windows and PostgreSQL.
- Known gaps: no Excel automation and no live database/lock-file runtime validation.

## 2026-12-28 - Phase 9
- Added: `sql/13_unrecognized_targets.sql`, `src/agents/suggest.py`
- Changed: `src/agents/profiler.py`, `src/ui/db.py`, `src/ui/app.py`,
  `tests/test_stability.py`
- Test: mapping override test passed.
- Known gaps: AI suggestion quality requires provider keys and live database data.

## 2026-12-29 - Task 2 Phase 1: Warehouse connection settings
- Changed: `src/config.py`, `scripts/setup_warehouse.py`, `scripts/preflight.py`,
  `scripts/check_gemini.py`, `.env.example`, `sql/01_warehouse_setup.sql`, `sql/09_general_role.sql`,
  `sql/11_hr_source_role.sql`, `tests/test_stability.py`
- New SQL: none. Existing role/schema setup was made rerunnable; warehouse and source database
  grants now use the configured database name.
- New environment variables: `WAREHOUSE_HOST`, `WAREHOUSE_PORT`, `WAREHOUSE_DB`,
  `WAREHOUSE_ADMIN_USER`, `WAREHOUSE_ADMIN_PASSWORD`, `ENABLE_POSTGRES_SOURCE`,
  `ENABLE_CUSTOM_DATASETS`.
- How to test: `python -m compileall -q src scripts tests` and `pytest -q tests`.
- Known gaps: PostgreSQL client/server setup and role smoke checks are implemented but not run
  in this task because database commands are prohibited.

## 2026-12-29 - Task 2 Phase 2: Files-only mode
- Changed: `src/config.py`, `src/watcher/run_watchers.py`, `src/ui/sources_page.py`,
  `src/ui/dashboard.py`, `src/ui/settings_page.py`, `config/source_mapping.yaml`,
  `scripts/preflight.py`, `tests/test_source_mapping.py`
- Added CSV mappings for applications, employees, and assignments; the existing PostgreSQL
  mappings remain unchanged. The watcher, preflight, and UI keep the PostgreSQL source connector
  available only when `ENABLE_POSTGRES_SOURCE` is enabled.
- New SQL: none. New environment variables: none beyond Phase 1.
- How to test: `python -m compileall -q src scripts tests` and `pytest -q tests`.
- Known gaps: UI rendering and watcher thread behavior cannot be exercised against Streamlit or a
  live database under the requested command restrictions.

## 2026-12-29 - Task 2 Phase 3: One-click upload and clearer problems
- Changed: `src/ui/sources_page.py`, `src/ui/db.py`, `src/ui/app.py`,
  `src/ui/pipeline_pages.py`, `tests/test_source_mapping.py`, `tests/test_ui_db.py`
- Added explicit Upload and start processing / Upload only actions, dependency-ordered starts,
  database-side unmapped notification refusal, and audited problem-run dismissal.
- New SQL: none. New environment variables: none.
- How to test: `python -m compileall -q src scripts tests` and `pytest -q tests`.
- Known gaps: UI database writes and approval rows are covered structurally but require the
  prohibited live PostgreSQL run for end-to-end confirmation.

## 2026-12-29 - Task 2 Phase 4: Excel review and fixes
- Added: `docs/audit/EXCEL_REVIEW.md`
- Changed: `src/agents/profiler.py`, `src/agents/coder.py`, `src/pipeline.py`,
  `src/connectors/excel_connector.py`, `src/watcher/csv_watcher.py`,
  `src/ui/sources_page.py`, `src/ui/pipeline_pages.py`, `src/loader/final_load.py`,
  `tests/test_excel_connector.py`, `tests/test_source_mapping.py`
- New SQL: none. New environment variables: none.
- How to test: `python -m compileall -q src scripts tests` and `pytest -q tests`.
- Known gaps: Excel/Windows locking behavior, live warehouse loading, and sub-10-second polling
  timing require desktop/database verification and were not run.

## 2026-12-29 - Task 2 Phase 5: Documentation
- Changed: `README.md`, `docs/DEMO_SCRIPT.md`, `docs/audit/PROGRESS.md`
- Documented files-only source mode, warehouse configuration/setup commands, upload approvals,
  manual source CSV export, and the ten-minute demo sequence.
- New SQL: none. New environment variables: none beyond Phase 1.
- How to test: documentation-only; final validation commands are
  `python -m compileall -q src scripts tests` and `pytest -q tests`.
- Known gaps: `scripts/export_hr_to_files.py` is absent in this checkout; README documents manual
  psql exports instead. Live UI/warehouse/Excel timing verification remains unperformed.

## Task 2 final validation
- `python -m compileall -q src scripts tests`: passed.
- `pytest -q tests`: blocked during collection because `sqlglot` is not installed in the
  current interpreter; no package installation was attempted under the command restrictions.
- `git status --short` and `git diff --stat`: completed. No database, Docker, UI, worker, watcher,
  or project script was run.
