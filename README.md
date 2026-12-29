# AutoETL Agent

**AI-powered, human-in-the-loop ETL pipeline generator for CSV and Excel data.**

![Python](https://img.shields.io/badge/Python-3.13-blue)
![Streamlit](https://img.shields.io/badge/UI-Streamlit-ff4b4b)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15%2B-336791)
![Docker](https://img.shields.io/badge/Sandbox-Docker-2496ed)

AutoETL Agent detects incoming files, profiles them, asks an LLM to write the transformation, tests it in an isolated container and loads it into a PostgreSQL warehouse only after a person approves. It is a local development and demo application, not a hosted multi-tenant service.

## Contents
[Features](#features) · [Architecture](#architecture) · [Quick start](#quick-start) · [Configuration](#configuration) · [Usage](#usage) · [Project structure](#project-structure) · [Testing](#testing) · [Security](#security) · [Troubleshooting](#troubleshooting) · [Limitations](#limitations) · [Roadmap](#roadmap)

## Features
- **File intake:** CSV/XLSX uploads, folder watching and connected Excel workbooks
- **AI code generation:** Gemini or Groq writes a `transform(df, lookups)` function
- **Safe execution:** AST code guard plus a network-less, non-root Docker sandbox
- **Self-healing:** QA checks with up to three repair attempts
- **Two approvals:** before processing and before loading
- **Traceability:** quarantine for rejected rows and full audit history
- **Ask Your Data:** natural-language questions answered through read-only roles
- **Optional:** PostgreSQL source polling (off by default)

## Architecture
```mermaid
flowchart LR
  F[CSV / Excel] --> W[Watchers] --> I[Inbox] --> A1{Approval 1}
  A1 --> P[Profile] --> L[LLM code] --> G[Code guard] --> S[Docker sandbox] --> Q[QA]
  Q -- fail, max 3 --> L
  Q -- pass --> A2{Approval 2} --> LD[Loader] --> DB[(Warehouse)]
  DB --> ASK[Ask Your Data]
```

| Layer | Technology |
|---|---|
| UI | Streamlit |
| Data processing | pandas, openpyxl |
| Database | PostgreSQL, SQLAlchemy, psycopg2 |
| AI | Gemini (`google-genai`), Groq |
| Isolation | Docker |
| SQL validation | SQLGlot |
| Testing | pytest |

## Quick start

### Prerequisites
- Windows with PowerShell
- Python 3.13
- PostgreSQL 15+ with `psql` and `createdb` on `PATH`
- Docker Desktop (running)
- A Gemini or Groq API key

### Install
```powershell
git clone https://github.com/Maiii66/-Auto-ETL-generator-agent.git
Set-Location -LiteralPath .\-Auto-ETL-generator-agent
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Fill in `.env` (see [Configuration](#configuration)), then:

```powershell
python scripts/setup_warehouse.py --create-db
docker build -t etl-sandbox docker/sandbox
python scripts/preflight.py --no-llm
.\scripts\start_all.ps1
```

Open http://localhost:8501.

To run services by hand, use three terminals: `python -m src.worker`, `python -m src.watcher.run_watchers` and `streamlit run src/ui/app.py`.

## Configuration

| Variable | Purpose |
|---|---|
| `WAREHOUSE_HOST`, `WAREHOUSE_PORT`, `WAREHOUSE_DB` | Defaults: `localhost`, `5432`, `warehouse` |
| `WAREHOUSE_ADMIN_USER`, `WAREHOUSE_ADMIN_PASSWORD` | Used by setup |
| `LOADER_PASSWORD` | Loader role |
| `IT_READER_PASSWORD`, `SALES_READER_PASSWORD`, `GENERAL_READER_PASSWORD` | Read-only query roles |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini provider |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq provider |
| `UI_PASSWORD` | Optional shared access gate |
| `LLM_CACHE` | `on` by default |
| `ENABLE_POSTGRES_SOURCE` | `true` enables the source connector (needs `SOURCE_DB_*`) |

## Usage
1. Upload files in **Data Sources**. Load `applications` and `employees` before files that refer to them.
2. Choose **Upload and start processing** (first approval).
3. Follow the run in **Pipeline Runs** and give final approval.
4. Explore **Data Warehouse**, **Ask Your Data** and **Audit Logs**.

See [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) for a guided demo. Sample input files are not included.

## Project structure
```text
config/          Source-to-warehouse mapping
docker/sandbox/  Restricted execution container
docs/            Demo guide and audit documents
eval/            Query evaluation questions
scripts/         Setup, preflight, start/stop, maintenance
sql/             Warehouse, audit and role migrations
src/
  agents/        Profiler, coder, QA, suggestions
  connectors/    Excel integration
  loader/        Approved warehouse load
  query/         Natural-language query agent
  sandbox/       Code guard and runner
  ui/            Streamlit pages
  watcher/       File and database watchers
tests/           Unit and regression tests
```

## Testing
```powershell
pytest -q tests
```
Unit tests do not verify live PostgreSQL, Docker or LLM connectivity.

## Security
- Never commit `.env` or real credentials.
- Generated code runs without network access, with read-only input and resource limits. This reduces risk but does not remove it.
- Sample values and query results may be sent to the LLM provider, so use non-sensitive data.
- `UI_PASSWORD` is not per-user authentication, and approver names are not verified.
- `scripts/reset_demo.py` **deletes** audit data, warehouse data and local runtime files. Use it only on a disposable database.

## Troubleshooting
| Problem | Check |
|---|---|
| "Docker Desktop is not running" | Start Docker Desktop and retry |
| `psql` not found | Add PostgreSQL's `bin` folder to `PATH` |
| Code changes have no effect | Run `.\scripts\stop_all.ps1`, close old terminals, start again |
| App opens on port 8502 | An older copy is still running |
| Foreign key errors | Load parent files first |

## Limitations
- Local application only, with no HTTP API or hosted deployment
- One run is processed at a time
- Loading supports upsert and insert-ignore, not delete synchronization

## Roadmap
- Verified user identity and role-based approvals
- Managed secret storage
- Integration tests for PostgreSQL and Docker
- More connectors and scheduling

## License
No license has been selected yet.

## Author
[Maiii66](https://github.com/Maiii66)