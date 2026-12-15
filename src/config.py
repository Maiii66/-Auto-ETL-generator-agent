"""Project configuration and DB engine factories."""
from __future__ import annotations

import os
from pathlib import Path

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


def get_source_engine() -> Engine:
    """Engine for the HR source Postgres (source_db, read-only use)."""
    password = _require_env("SOURCE_DB_PASSWORD")
    url = f"postgresql+psycopg2://source_user:{password}@localhost:5433/source_db"
    return create_engine(url, future=True)


def get_warehouse_engine() -> Engine:
    """Engine for the warehouse Postgres (audit/warehouse writes as etl_loader)."""
    password = _require_env("LOADER_PASSWORD")
    url = f"postgresql+psycopg2://etl_loader:{password}@localhost:5432/warehouse"
    return create_engine(url, future=True)
