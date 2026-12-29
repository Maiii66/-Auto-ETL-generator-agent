"""Project configuration and DB engine factories."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

INCOMING_DIR = ROOT / "data" / "incoming_csv"
MAPPING_FILE = ROOT / "config" / "source_mapping.yaml"


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if value is None or value == "":
        raise RuntimeError(f"Missing required environment variable: {name}. Set it in .env (do not hardcode secrets).")
    return value


def warehouse_target() -> dict[str, str | int]:
    """Return non-secret warehouse connection settings for display and diagnostics."""
    return {
        "host": os.getenv("WAREHOUSE_HOST") or "localhost",
        "port": int(os.getenv("WAREHOUSE_PORT") or "5432"),
        "db": os.getenv("WAREHOUSE_DB") or "warehouse",
    }


def postgres_source_enabled() -> bool:
    """Whether the optional PostgreSQL source connector should run."""
    return (os.getenv("ENABLE_POSTGRES_SOURCE") or "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def get_source_engine() -> Engine:
    """Engine for the HR source Postgres (source_db, read-only use)."""
    password = _require_env("SOURCE_DB_PASSWORD")
    host = os.getenv("SOURCE_DB_HOST", "localhost")
    port = os.getenv("SOURCE_DB_PORT", "5433")
    database = os.getenv("SOURCE_DB_NAME", "source_db")
    username = os.getenv("SOURCE_DB_USER", "source_user")
    url = (
        f"postgresql+psycopg2://{quote_plus(username)}:{quote_plus(password)}"
        f"@{host}:{port}/{database}"
    )
    return create_engine(url, future=True)


def get_source_admin_engine() -> Engine:
    """Engine for provisioning the local HR source database."""
    host = os.getenv("SOURCE_DB_HOST", "localhost")
    port = os.getenv("SOURCE_DB_PORT", "5433")
    database = os.getenv("SOURCE_DB_NAME", "source_db")
    source_user = os.getenv("SOURCE_DB_USER", "source_user")
    username = os.getenv("SOURCE_ADMIN_USER") or "postgres"
    password = os.getenv("SOURCE_ADMIN_PASSWORD")
    if not password:
        password_name = (
            "SOURCE_DB_PASSWORD" if username == source_user else "WAREHOUSE_PASSWORD"
        )
        password = _require_env(password_name)
    url = (
        f"postgresql+psycopg2://{quote_plus(username)}:{quote_plus(password)}"
        f"@{host}:{port}/{database}"
    )
    return create_engine(url, future=True)


def get_warehouse_engine() -> Engine:
    """Engine for the warehouse Postgres (audit/warehouse writes as etl_loader)."""
    password = _require_env("LOADER_PASSWORD")
    target = warehouse_target()
    url = (
        f"postgresql+psycopg2://etl_loader:{quote_plus(password)}"
        f"@{target['host']}:{target['port']}/{target['db']}"
    )
    return create_engine(url, future=True)


def get_reader_engine(department: str) -> Engine:
    """Create a read-only warehouse engine for the requested department."""
    readers = {
        "it": ("it_reader", "IT_READER_PASSWORD"),
        "sales": ("sales_reader", "SALES_READER_PASSWORD"),
        "general": ("general_reader", "GENERAL_READER_PASSWORD"),
    }
    if department not in readers:
        raise ValueError("Department must be 'it', 'sales', or 'general'.")
    username, env_name = readers[department]
    password = quote_plus(_require_env(env_name))
    target = warehouse_target()
    url = (
        f"postgresql+psycopg2://{username}:{password}"
        f"@{target['host']}:{target['port']}/{target['db']}"
    )
    return create_engine(
        url,
        future=True,
        connect_args={
            "options": "-c default_transaction_read_only=on -c statement_timeout=5000"
        },
    )
