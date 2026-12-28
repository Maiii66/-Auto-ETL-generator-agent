# Implementation Plan

## Phase 0 - Plan
- Files: this document and `docs/audit/PROGRESS.md`.
- Risk: the remaining work is broad; phase boundaries will be kept and progress recorded after each phase.

## Phase 1 - Stability
- Files: `src/filetypes.py`, `src/watcher/notify.py`, `src/watcher/csv_watcher.py`, `src/watcher/pg_watcher.py`, `src/agents/profiler.py`, `src/pipeline.py`, `src/worker.py`, `src/ui/pipeline_pages.py`, `src/loader/final_load.py`, `src/ui/db.py`, `sql/10_snapshots_and_results.sql`.
- Create: shared snapshot helpers in `src/filetypes.py`.
- Risks: binary Excel copying, source table streaming, and stale worker requeue logic must preserve existing signatures.

## Phase 2 - General department
- Files: `src/config.py`, `src/query/agent.py`, `src/ui/ask_page.py`, `eval/questions.yaml`, `src/query/evaluate.py`, `tests/test_sql_validator.py`.
- Risk: catalog/role behavior must be enforced by PostgreSQL and LLM refusals must remain deterministic.

## Phase 3 - Local PostgreSQL source
- Files: `src/config.py`, `src/data_gen/build_sources.py`, `src/data_gen/make_csv_batches.py`, `docker-compose.yml`, `.env.example`, `sql/11_hr_source_role.sql`.
- Risks: preserve legacy Docker profile support and avoid exposing credentials.

## Phase 4 - Excel first class
- Files: `src/filetypes.py`, `src/watcher/csv_watcher.py`, `src/ui/sources_page.py`, `src/agents/profiler.py`, `src/agents/coder.py`, `src/pipeline.py`, `src/ui/styles.py`, `src/ui/app.py`, `src/ui/pipeline_pages.py`, `requirements.txt`, tests.
- Risk: locked files and OneDrive temp files require bounded retries.

## Phase 5 - Operations
- Files: `scripts/preflight.py`, `scripts/start_all.ps1`, `scripts/stop_all.ps1`, `scripts/reset_demo.py`, `scripts/reset_demo.ps1`, `scripts/ingestion_report.py`, `README.md`, `docs/DEMO_SCRIPT.md`.
- Risks: scripts must not run database services and must never print secrets.

## Phase 6 - UI gate and polish
- Files: `src/ui/app.py`, `src/ui/styles.py`, `src/ui/db.py`, `src/ui/pipeline_pages.py`, `src/ui/sources_page.py`, `src/ui/ask_page.py`.
- Risks: duplicate UI modules and cache/fragment behavior.

## Phase 7 - Tests
- Files: `tests/test_filetypes.py`, `tests/test_sql_validator.py`, new snapshot/worker/status/reset tests.
- Risk: database calls must remain monkeypatched and tests must not touch PostgreSQL.

## Phase 8 - Connected Excel
- Gate: implement only if phases 1-7 are complete and no blocking gap remains.

## Phase 9 - Unrecognized files
- Gate: implement only if phase 8 is complete.
