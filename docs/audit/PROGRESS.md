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
