from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from src.config import (  # noqa: E402
    get_reader_engine,
    get_source_engine,
    get_warehouse_engine,
    postgres_source_enabled,
    warehouse_target,
)
from src.heartbeat import age  # noqa: E402
from src.llm import call_llm  # noqa: E402


def check(name: str, ok: bool, fix: str, detail: str = "") -> tuple[str, str, str]:
    state = "PASS" if ok else "FAIL"
    return name, state, detail if ok and detail else fix


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-llm", action="store_true")
    args = parser.parse_args()

    rows: list[tuple[str, str, str]] = []
    target = warehouse_target()
    print(
        f"Warehouse target: {target['host']}:{target['port']}/{target['db']}"
    )

    required = [
        "LOADER_PASSWORD",
        "IT_READER_PASSWORD",
        "SALES_READER_PASSWORD",
        "GENERAL_READER_PASSWORD",
    ]
    source_enabled = postgres_source_enabled()
    if source_enabled:
        required.append("SOURCE_DB_PASSWORD")
    missing = [name for name in required if not os.getenv(name)]
    rows.append(check(
        "Environment names",
        not missing,
        "Add missing names to .env: " + ", ".join(missing),
        "Required names are present",
    ))

    try:
        engine = get_warehouse_engine()
        with engine.connect() as conn:
            version_num = int(conn.execute(text("SHOW server_version_num")).scalar_one())
        engine.dispose()
        version = f"{version_num // 10000}.{version_num % 10000}"
        print(f"Warehouse server version: {version}")
        if version_num < 150000:
            rows.append(("Warehouse version", "WARN", "PostgreSQL 15 or newer is recommended"))
        rows.append(check("Warehouse", True, "Set LOADER_PASSWORD and start the warehouse"))
    except Exception as exc:
        rows.append(check(
            "Warehouse",
            False,
            f"Start PostgreSQL and verify LOADER_PASSWORD and {target['host']}:{target['port']}/{target['db']}",
            type(exc).__name__,
        ))

    for department in ("it", "sales", "general"):
        try:
            engine = get_reader_engine(department)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            engine.dispose()
            rows.append(check(f"{department} reader", True, f"Grant the {department}_reader role"))
        except Exception as exc:
            rows.append(check(
                f"{department} reader",
                False,
                f"Set {department.upper()}_READER_PASSWORD and run the role SQL",
                type(exc).__name__,
            ))

    expected_tables = [
        "core.applications",
        "it.employees",
        "it.assignments",
        "sales.app_performance",
        "sales.app_feedback",
        "audit.notifications",
        "audit.runs",
        "audit.approvals",
        "audit.quarantine",
        "audit.query_log",
    ]
    try:
        engine = get_warehouse_engine()
        missing_tables: list[str] = []
        with engine.connect() as conn:
            for name in expected_tables:
                schema, table = name.split(".", 1)
                exists = conn.execute(
                    text("SELECT to_regclass(:name) IS NOT NULL"),
                    {"name": name},
                ).scalar_one()
                if not exists:
                    missing_tables.append(name)
            audit_cols = conn.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema='audit'"
                )
            ).fetchall()
            cols = {(str(r[0]), str(r[1])) for r in audit_cols}
            for required_col in (
                ("notifications", "details"),
                ("runs", "rows_loaded"),
                ("runs", "quarantined"),
            ):
                if required_col not in cols:
                    missing_tables.append(f"audit.{required_col[0]}.{required_col[1]}")
        engine.dispose()
        rows.append(check(
            "Warehouse tables/columns",
            not missing_tables,
            "Run the warehouse SQL migrations; missing: " + ", ".join(missing_tables),
        ))
    except Exception as exc:
        rows.append(check("Warehouse tables/columns", False, "Verify warehouse connection and migrations", str(exc)))

    if source_enabled:
        try:
            engine = get_source_engine()
            with engine.connect() as conn:
                counts = {
                    table: int(conn.execute(text(f'SELECT COUNT(*) FROM public."{table}"')).scalar_one())
                    for table in ("applications", "employees", "assignments")
                }
            engine.dispose()
            empty = [table for table, count in counts.items() if count == 0]
            rows.append(check(
                "HR source",
                not empty,
                "Load HR source tables applications/employees/assignments: " + ", ".join(empty),
                ", ".join(f"{table}={counts[table]}" for table in counts),
            ))
        except Exception as exc:
            rows.append(check(
                "HR source",
                False,
                "Configure SOURCE_DB_* and verify source tables",
                type(exc).__name__,
            ))
    else:
        print("Postgres source: disabled (files-only mode)")

    try:
        import docker
        client = docker.from_env(timeout=3)
        client.ping()
        try:
            client.images.get("etl-sandbox")
            image_ok = True
            image_fix = "Docker sandbox image is available"
        except Exception:
            image_ok = False
            image_fix = "Build: docker build -t etl-sandbox docker/sandbox"
        client.close()
        rows.append(check("Docker sandbox", image_ok, image_fix))
    except Exception as exc:
        rows.append(check("Docker sandbox", False, "Start Docker Desktop and build the sandbox image", str(exc)))

    mapping_ok = False
    try:
        mapping_ok = isinstance(yaml.safe_load((ROOT / "config" / "source_mapping.yaml").read_text(encoding="utf-8")), dict)
    except Exception:
        pass
    rows.append(check("Source mapping", mapping_ok, "Fix config/source_mapping.yaml YAML"))

    folders_ok = all((ROOT / name).is_dir() for name in ("data/incoming_csv", "data/snapshots", "data/sandbox_runs"))
    rows.append(check("Required folders", folders_ok, "Create data/incoming_csv, data/snapshots, data/sandbox_runs"))

    if args.no_llm:
        rows.append(("LLM", "WARN", "Skipped by --no-llm"))
    else:
        has_key = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GROQ_API_KEY"))
        if not has_key:
            rows.append(check("LLM", False, "Set GEMINI_API_KEY or GROQ_API_KEY"))
        else:
            try:
                call_llm("Reply with exactly: OK", system="You are a preflight test.", json_mode=False)
                rows.append(check("LLM", True, "Set a provider key and model"))
            except Exception as exc:
                rows.append(check("LLM", False, "Check provider keys/models and network access", str(exc)))

    for name in ("worker", "watcher"):
        heartbeat = age(name)
        if heartbeat is not None and heartbeat < 15:
            rows.append((name.title() + " heartbeat", "PASS", f"{int(heartbeat)} seconds ago"))
        else:
            rows.append((name.title() + " heartbeat", "WARN", f"Start python -m src.{name if name == 'worker' else 'watcher.run_watchers'}"))

    try:
        engine = get_warehouse_engine()
        with engine.connect() as conn:
            stuck = int(conn.execute(
                text("SELECT COUNT(*) FROM audit.runs WHERE status IN ('profiling','coding','healing')")
            ).scalar_one())
        engine.dispose()
        rows.append(( "Stuck runs", "WARN" if stuck else "PASS", f"{stuck} run(s) stuck"))
    except Exception as exc:
        rows.append(("Stuck runs", "WARN", f"Could not check runs: {type(exc).__name__}: {str(exc)[:100]}"))

    print(f"{'Check':28} {'State':8} {'Detail / fix'}")
    print("-" * 100)
    fail = False
    for name, state, detail in rows:
        print(f"{name:28} {state:8} {detail}")
        if state == "FAIL":
            fail = True
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
