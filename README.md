# Auto ETL Generator Agent

Auto ETL Generator Agent is a human-in-the-loop ingestion system that detects CSV, Excel, and HR
PostgreSQL changes, proposes pandas transformations with an LLM, validates and executes them in a
Docker sandbox, and awaits human approval before loading into a warehouse.

The system also provides department-scoped natural-language SQL for IT, Sales, and General users.
Every source is profiled, guarded, and audited. The UI records both the start approval and final
load approval, and the reader roles enforce warehouse access.

```mermaid
flowchart LR
  A[CSV / Excel / HR Postgres] --> B[Watchers]
  B --> C[Audit Inbox]
  C -->|Approval 1| D[Worker]
  D --> E[Profiler + Coder]
  E --> F[Guard + Docker Sandbox]
  F --> G[QA + Healing]
  G -->|Approval 2| H[Warehouse]
  H --> I[Ask Data]
```

## Prerequisites

- Windows 11
- Python 3.12 or 3.13
- Docker Desktop
- PostgreSQL with databases `warehouse` and `hr_source`
- Gemini and/or Groq API key

## First-time setup

1. Install and clone the project.
2. Create a virtual environment and install dependencies:
   `python -m venv .venv`
   `.\\.venv\\Scripts\\Activate.ps1`
   `pip install -r requirements.txt`
3. Create the warehouse database and run:
   `psql -d warehouse -U postgres -f sql/01_warehouse_setup.sql`
   `psql -d warehouse -U postgres -f sql/02_tables.sql`
   `psql -d warehouse -U postgres -f sql/03_audit.sql`
   `psql -d warehouse -U postgres -f sql/04_runs_profile.sql`
   `psql -d warehouse -U postgres -f sql/07_query_log.sql`
   `psql -d warehouse -U postgres -v pw="GENERAL_PASSWORD" -f sql/09_general_role.sql`
   `psql -d warehouse -U postgres -f sql/10_snapshots_and_results.sql`
4. Create the HR source:
   `psql -d postgres -U postgres -c "CREATE DATABASE hr_source;"`
   `psql -d hr_source -U postgres -v pw="HR_READER_PASSWORD" -f sql/11_hr_source_role.sql`
5. Copy `.env.example` to `.env` and fill only the names in the table below.
6. Build the sandbox: `docker build -t etl-sandbox docker/sandbox`
7. Run `python scripts/preflight.py --no-llm` first, then `scripts\start_all.ps1`.

| Variable | Purpose |
|---|---|
| SOURCE_DB_HOST | HR source host |
| SOURCE_DB_PORT | HR source port |
| SOURCE_DB_NAME | HR source database |
| SOURCE_DB_USER | HR source reader |
| SOURCE_DB_PASSWORD | HR source password |
| SOURCE_ADMIN_USER | HR provisioning role |
| SOURCE_ADMIN_PASSWORD | HR provisioning password |
| WAREHOUSE_PASSWORD | Warehouse setup password |
| LOADER_PASSWORD | `etl_loader` role password |
| IT_READER_PASSWORD | IT reader password |
| SALES_READER_PASSWORD | Sales reader password |
| GENERAL_READER_PASSWORD | General reader password |
| GEMINI_API_KEY | Gemini provider key |
| GEMINI_MODEL | Gemini model name |
| GROQ_API_KEY | Groq provider key |
| GROQ_MODEL | Groq model name |
| GITHUB_TOKEN | Optional source-data builder token |
| UI_PASSWORD | Optional Streamlit access password |

## 10-minute demo

1. Run preflight and start all.
2. Upload or drop `app_performance_*.csv`.
3. Approve it in Inbox.
4. Open Processing and watch the profile/code/sandbox/healing steps.
5. Approve the final load on Reports.
6. Ask Sales questions.
7. Ask IT questions.
8. Ask a General cross-department question.
9. Show the audit history and quarantine.
10. Explain the safety boundary and known limits.

## Safety and approvals

Two approvals are required: one to start processing and one to load. AI-written code runs in an
isolated Docker container with no network. Database roles are read-only for querying.

## Known limits

- Deletes are not synced; loader uses upsert or insert-ignore.
- Postgres watcher watches only applications, employees, and assignments.
- Free-tier LLMs may be rate-limited.
- Source, profile samples, and prompts may be sent to third-party LLM providers.
- Demo SQL passwords are for local demo use only.
- The UI gate is optional; there is no full multi-user identity system.
- Connected Excel is a later optional phase.

## Troubleshooting

| Problem | Next action |
|---|---|
| Docker not running | Start Docker Desktop |
| Worker not running | Run `python -m src.worker` |
| Connection refused | Check SOURCE_DB_* or warehouse host/role settings |
| LLM key error | Set one provider key and model in `.env` |
| File locked in Excel | Close the workbook or save as a new file |
| Unrecognized file | Rename to a mapped pattern or add a source mapping |

## Credits

Google Play Store Apps dataset, used under CC BY 3.0.
