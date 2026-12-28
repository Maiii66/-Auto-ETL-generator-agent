"""Postgres source watcher: polls source_db tables and emits notifications on change."""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text

from src.config import get_source_engine
from src.filetypes import SNAPSHOT_ROOT
from src.watcher.notify import create_notification

DEFAULT_TABLES = ["applications", "employees", "assignments"]
_ALLOWED_TABLES = frozenset(DEFAULT_TABLES)
DEFAULT_INTERVAL_SECONDS = 15


def _qualified_source_table(table_name: str) -> str:
    if table_name not in _ALLOWED_TABLES:
        raise ValueError(f"Unsupported source table: {table_name}")
    return f'public."{table_name}"'


def _get_columns(conn, table_name: str) -> list[str]:
    rows = conn.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = :table_name
            ORDER BY ordinal_position
            """
        ),
        {"table_name": table_name},
    ).fetchall()
    return [r[0] for r in rows]


def _compute_fingerprint(conn, table_name: str) -> tuple[int, str | None]:
    qualified_table = _qualified_source_table(table_name)
    # row_count and content fingerprint; NULL fingerprint when table is empty
    # t::text gives a stable per-row representation; ORDER BY t::text makes it deterministic.
    sql = text(
        f"SELECT COUNT(*) AS row_count, md5(string_agg(t::text, ',' ORDER BY t::text)) AS fingerprint "
        f"FROM (SELECT * FROM {qualified_table}) AS t"
    )
    row = conn.execute(sql).one()
    row_count = int(row.row_count)
    fingerprint = row.fingerprint
    return row_count, fingerprint


def check_table(
    table_name: str,
    source_name: str = "hr_postgres",
    last_seen: dict[str, str] | None = None,
) -> None:
    qualified_table = _qualified_source_table(table_name)
    engine = get_source_engine()
    try:
        with engine.connect() as conn:
            columns = _get_columns(conn, table_name)
            row_count, content_fp = _compute_fingerprint(conn, table_name)
    except Exception as exc:
        print(f"ERROR polling postgres table {table_name}: {exc}")
        return

    # Include table name so fingerprints are unique per object even if content matches.
    fingerprint = f"pg:{source_name}:{table_name}:{content_fp or 'empty'}"
    if last_seen is not None and last_seen.get(table_name) == fingerprint:
        return
    if last_seen is not None:
        last_seen[table_name] = fingerprint
    snapshot_dir = SNAPSHOT_ROOT / fingerprint[:16]
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = snapshot_dir / f"{table_name}.csv"
    try:
        engine = get_source_engine()
        with engine.connect() as conn:
            chunks = pd.read_sql_query(
                text(f"SELECT * FROM {qualified_table}"),
                conn,
                chunksize=5000,
            )
            first = True
            for chunk in chunks:
                chunk.astype(str).to_csv(
                    snapshot_path,
                    index=False,
                    mode="w" if first else "a",
                    header=first,
                )
                first = False
            if first:
                pd.DataFrame(columns=columns).to_csv(snapshot_path, index=False)
    except Exception as exc:
        print(f"ERROR snapshotting postgres table {table_name}: {type(exc).__name__}: {exc}")
        return

    create_notification(
        source_type="postgres",
        source_name=source_name,
        object_name=table_name,
        fingerprint=fingerprint,
        row_count=row_count,
        columns=columns,
        details={"snapshot_path": str(snapshot_path.resolve())},
    )


def poll_once(
    tables: list[str] | None = None,
    source_name: str = "hr_postgres",
    last_seen: dict[str, str] | None = None,
) -> None:
    for table in tables or DEFAULT_TABLES:
        check_table(table, source_name=source_name, last_seen=last_seen)


def run_pg_watcher(
    stop_event: threading.Event,
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
    tables: list[str] | None = None,
    source_name: str = "hr_postgres",
) -> None:
    watched = tables or DEFAULT_TABLES
    last_seen: dict[str, str] = {}
    print(f"Watching Postgres tables {watched} every {interval_seconds}s (source={source_name})")
    while not stop_event.is_set():
        poll_once(watched, source_name=source_name, last_seen=last_seen)
        # Sleep in small increments so Ctrl+C/shutdown is responsive.
        for _ in range(max(1, interval_seconds * 10)):
            if stop_event.is_set():
                break
            time.sleep(0.1)
