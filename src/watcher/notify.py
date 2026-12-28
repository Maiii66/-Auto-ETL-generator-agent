"""Notification writer for audit.notifications."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

from src.config import get_warehouse_engine


def create_notification(
    source_type: str,
    source_name: str,
    object_name: str,
    fingerprint: str,
    row_count: int | None,
    columns: list[str] | dict[str, Any] | None,
    details: dict[str, Any] | None = None,
) -> bool:
    """Insert a notification row. Returns True if inserted, False if duplicate fingerprint."""
    engine = get_warehouse_engine()
    columns_json = json.dumps(columns) if columns is not None else None
    sql = text(
        """
        INSERT INTO audit.notifications
            (source_type, source_name, object_name, fingerprint, row_count, columns, details, status)
        VALUES
            (:source_type, :source_name, :object_name, :fingerprint, :row_count,
             CAST(:columns AS jsonb), CAST(:details AS jsonb), 'new')
        ON CONFLICT (fingerprint) DO NOTHING
        RETURNING id
        """
    )
    with engine.begin() as conn:
        result = conn.execute(
            sql,
            {
                "source_type": source_type,
                "source_name": source_name,
                "object_name": object_name,
                "fingerprint": fingerprint,
                "row_count": row_count,
                "columns": columns_json,
                "details": json.dumps(details or {}, ensure_ascii=False),
            },
        )
        inserted = result.first() is not None

    if inserted:
        print(f"NOTIFIED [{source_type}] {source_name}/{object_name} rows={row_count} fingerprint={fingerprint[:12]}")
    else:
        print(f"SKIPPED duplicate [{source_type}] {source_name}/{object_name} fingerprint={fingerprint[:12]}")
    return inserted
