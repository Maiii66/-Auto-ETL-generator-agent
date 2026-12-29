from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

WAREHOUSE_SQL = (
    "01_warehouse_setup.sql",
    "02_tables.sql",
    "03_audit.sql",
    "04_runs_profile.sql",
    "07_query_log.sql",
    "09_general_role.sql",
    "10_snapshots_and_results.sql",
    "12_connected_excel.sql",
    "13_unrecognized_targets.sql",
)
ROLE_PASSWORDS = (
    "LOADER_PASSWORD",
    "IT_READER_PASSWORD",
    "SALES_READER_PASSWORD",
    "GENERAL_READER_PASSWORD",
)


def _required(name: str, fallback: str | None = None) -> str:
    value = os.getenv(name) or (os.getenv(fallback) if fallback else None)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _run_psql(
    executable: str,
    host: str,
    port: str,
    user: str,
    database: str,
    password: str,
    *,
    extra_env: dict[str, str] | None = None,
    args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(extra_env or {})
    env["PGPASSWORD"] = password
    return subprocess.run(
        [
            executable,
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-h",
            host,
            "-p",
            port,
            "-U",
            user,
            "-d",
            database,
            *args,
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _psql_version(executable: str) -> int:
    result = subprocess.run(
        [executable, "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r"\b(\d+)(?:\.\d+)?\b", result.stdout or result.stderr)
    if result.returncode or not match:
        raise RuntimeError("Could not determine the psql client version.")
    return int(match.group(1))


def _file_env() -> dict[str, str]:
    names = (*ROLE_PASSWORDS, "SOURCE_DB_PASSWORD")
    return {name: os.getenv(name, "") for name in names}


def _check_result(name: str, result: subprocess.CompletedProcess[str]) -> bool:
    if result.returncode == 0:
        print(f"PASS {name}")
        return True
    print(f"FAIL {name} (psql exit code {result.returncode})")
    return False


def _create_database(
    host: str,
    port: str,
    user: str,
    database: str,
    admin_password: str,
) -> bool:
    createdb = shutil.which("createdb")
    if not createdb:
        print("FAIL createdb is not on PATH; install PostgreSQL client tools.")
        return False
    env = os.environ.copy()
    env["PGPASSWORD"] = admin_password
    result = subprocess.run(
        [
            createdb,
            "--if-not-exists",
            "-h",
            host,
            "-p",
            port,
            "-U",
            user,
            database,
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    return _check_result(f"create warehouse database {database}", result)


def _apply_files(
    psql: str,
    host: str,
    port: str,
    user: str,
    database: str,
    admin_password: str,
    files: tuple[str, ...],
    variables: dict[str, str],
) -> bool:
    for filename in files:
        result = _run_psql(
            psql,
            host,
            port,
            user,
            database,
            admin_password,
            extra_env=variables,
            args=("-f", str(ROOT / "sql" / filename)),
        )
        if not _check_result(filename, result):
            return False
    return True


def _smoke_checks(
    psql: str,
    host: str,
    port: str,
    user: str,
    database: str,
    variables: dict[str, str],
) -> bool:
    admin_password = _required(
        "WAREHOUSE_ADMIN_PASSWORD", fallback="WAREHOUSE_PASSWORD"
    )
    schemas = _run_psql(
        psql,
        host,
        port,
        user,
        database,
        admin_password,
        args=(
            "-tAc",
            "SELECT count(*) = 5 AND to_regclass('it.employees') IS NOT NULL "
            "AND to_regclass('it.employees_masked') IS NOT NULL "
            "AND to_regclass('audit.runs') IS NOT NULL "
            "FROM pg_namespace WHERE nspname IN ('core', 'it', 'sales', 'audit', 'staging')",
        ),
    )
    if schemas.returncode or schemas.stdout.strip().lower() != "t":
        print("FAIL warehouse schemas")
        return False
    print("PASS warehouse schemas")

    it_password = variables.get("IT_READER_PASSWORD", "")
    it_login = _run_psql(
        psql, host, port, "it_reader", database, it_password,
        args=("-c", "SELECT 1"),
    )
    if not _check_result("it_reader login", it_login):
        return False
    it_reader = _run_psql(
        psql, host, port, "it_reader", database, it_password,
        args=("-c", "SELECT * FROM it.employees LIMIT 0"),
    )
    if it_reader.returncode == 0:
        print("FAIL it_reader raw employee access")
        return False
    print("PASS it_reader cannot read it.employees")

    general_password = variables.get("GENERAL_READER_PASSWORD", "")
    general_login = _run_psql(
        psql, host, port, "general_reader", database, general_password,
        args=("-c", "SELECT 1"),
    )
    if not _check_result("general_reader login", general_login):
        return False
    masked = _run_psql(
        psql, host, port, "general_reader", database, general_password,
        args=("-c", "SELECT * FROM it.employees_masked LIMIT 0"),
    )
    if not _check_result("general_reader masked employee access", masked):
        return False
    audit = _run_psql(
        psql, host, port, "general_reader", database, general_password,
        args=("-c", "SELECT * FROM audit.runs LIMIT 0"),
    )
    if audit.returncode == 0:
        print("FAIL general_reader audit access")
        return False
    print("PASS general_reader cannot read audit.runs")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up the PostgreSQL warehouse.")
    parser.add_argument("--create-db", action="store_true")
    parser.add_argument("--with-hr-source", action="store_true")
    args = parser.parse_args(argv)

    psql = shutil.which("psql")
    if not psql:
        print("FAIL psql is not on PATH.")
        return 1
    try:
        version = _psql_version(psql)
        if version < 15:
            print(f"FAIL psql {version} found; PostgreSQL client 15 or newer is required.")
            return 1
        host = os.getenv("WAREHOUSE_HOST") or "localhost"
        port = os.getenv("WAREHOUSE_PORT") or "5432"
        database = os.getenv("WAREHOUSE_DB") or "warehouse"
        admin_user = os.getenv("WAREHOUSE_ADMIN_USER") or "postgres"
        admin_password = _required(
            "WAREHOUSE_ADMIN_PASSWORD", fallback="WAREHOUSE_PASSWORD"
        )
        os.environ["WAREHOUSE_DB"] = database
        variables = _file_env()
        for name in ROLE_PASSWORDS:
            if not variables[name]:
                raise RuntimeError(f"Missing required environment variable: {name}")
        if args.with_hr_source and not variables["SOURCE_DB_PASSWORD"]:
            raise RuntimeError("Missing required environment variable: SOURCE_DB_PASSWORD")
    except (RuntimeError, ValueError) as exc:
        print(f"FAIL setup configuration: {exc}")
        return 1

    if args.create_db and not _create_database(
        host, port, admin_user, database, admin_password
    ):
        return 1

    if not _apply_files(
        psql, host, port, admin_user, database, admin_password,
        WAREHOUSE_SQL, variables,
    ):
        return 1

    if args.with_hr_source:
        source_host = os.getenv("SOURCE_DB_HOST") or host
        source_port = os.getenv("SOURCE_DB_PORT") or port
        source_database = os.getenv("SOURCE_DB_NAME") or "hr_source"
        os.environ["SOURCE_DB_NAME"] = source_database
        if not _apply_files(
            psql, source_host, source_port, admin_user, source_database,
            admin_password, ("11_hr_source_role.sql",), variables,
        ):
            return 1

    if not _smoke_checks(psql, host, port, admin_user, database, variables):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
