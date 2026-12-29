"""Warehouse DB helpers for the UI (read + approval actions)."""
from __future__ import annotations

from typing import Any

import streamlit as st
from sqlalchemy import text

from src.config import get_warehouse_engine


@st.cache_data(ttl=30)
def _audit_schema() -> dict[str, tuple[str, ...]]:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT table_name, column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'audit'
                      AND table_name IN ('notifications', 'connected_sources', 'query_log')
                    ORDER BY table_name, ordinal_position
                    """
                )
            ).all()
        columns: dict[str, list[str]] = {}
        for table_name, column_name in rows:
            columns.setdefault(str(table_name), []).append(str(column_name))
        return {name: tuple(values) for name, values in columns.items()}
    finally:
        engine.dispose()


def notification_schema_warnings() -> list[str]:
    schema = _audit_schema()
    notifications = set(schema.get("notifications", ()))
    warnings = []
    if "target_override" not in notifications or "suggested_target" not in notifications:
        warnings.append(
            "Unrecognized-data target selection requires applying sql/13_unrecognized_targets.sql."
        )
    if "connected_sources" not in schema:
        warnings.append(
            "Connected Excel workbook registration requires applying sql/12_connected_excel.sql."
        )
    return warnings


def query_log_columns() -> tuple[str, ...]:
    return _audit_schema().get("query_log", ())


def query_log_schema_warnings() -> list[str]:
    columns = set(query_log_columns())
    if not columns:
        return ["The audit.query_log table is missing; apply the warehouse audit migrations."]
    required = {"ok", "error", "duration_ms", "attempts"}
    if not required.issubset(columns):
        return [
            "Query outcome, error, duration, and retry details require applying "
            "sql/07_query_log.sql."
        ]
    return []


@st.cache_data(ttl=4)
def list_notifications() -> list[dict[str, Any]]:
    engine = get_warehouse_engine()
    try:
        available = set(_audit_schema().get("notifications", ()))
        selected = [
            "id",
            "source_type",
            "source_name",
            "object_name",
            "fingerprint",
            "row_count",
            "columns",
            "status",
            "received_at",
            "started_at",
        ]
        optional = ["details", "target_override", "suggested_target"]
        selected.extend(column for column in optional if column in available)
        sql = text(
            f"SELECT {', '.join(selected)} "
            "FROM audit.notifications ORDER BY received_at DESC, id DESC"
        )
        with engine.connect() as conn:
            rows = conn.execute(sql).mappings().all()
    finally:
        engine.dispose()
    out = []
    for row in rows:
        item = dict(row)
        for key in ("details", "suggested_target"):
            value = item.get(key)
            if isinstance(value, str):
                try:
                    import json
                    item[key] = json.loads(value)
                except Exception:
                    item[key] = {}
        out.append(item)
    return out


@st.cache_data(ttl=4)
def count_new() -> int:
    engine = get_warehouse_engine()
    sql = text("SELECT COUNT(*) FROM audit.notifications WHERE status = 'new'")
    with engine.connect() as conn:
        value = conn.execute(sql).scalar_one()
    return int(value)


def start_processing(notification_id: int, approver: str) -> dict[str, Any]:
    """Start a mapped notification and record its first approval atomically."""
    if not approver.strip():
        return {
            "ok": False,
            "run_id": None,
            "message": "Enter your name in the sidebar before approving processing.",
        }
    engine = get_warehouse_engine()
    try:
        notification_columns = set(_audit_schema().get("notifications", ()))
        details_column = (
            "details" if "details" in notification_columns else "NULL::jsonb AS details"
        )
        target_override_column = (
            "target_override"
            if "target_override" in notification_columns
            else "NULL::text AS target_override"
        )
        with engine.begin() as conn:
            notif = conn.execute(
                text(
                    f"""
                    SELECT id, source_type, source_name, object_name,
                           {details_column}, {target_override_column}, status
                    FROM audit.notifications
                    WHERE id = :id
                    FOR UPDATE
                    """
                ),
                {"id": notification_id},
            ).mappings().first()
            if notif is None:
                return {
                    "ok": False,
                    "run_id": None,
                    "message": f"Notification #{notification_id} was not found.",
                }
            if str(notif.get("status") or "") != "new":
                status = str(notif.get("status") or "unknown")
                return {
                    "ok": False,
                    "run_id": None,
                    "message": f"Notification #{notification_id} is already {status}.",
                }

            from src.agents.profiler import find_mapping_entry

            if not find_mapping_entry(dict(notif)):
                return {
                    "ok": False,
                    "run_id": None,
                    "message": (
                        "This file has no mapping. Open the Inbox and choose where "
                        "this file goes before starting."
                    ),
                }

            conn.execute(
                text(
                    """
                    UPDATE audit.notifications
                    SET status = 'started', started_at = now()
                    WHERE id = :id
                    """
                ),
                {"id": notification_id},
            )
            run_id = conn.execute(
                text(
                    """
                    INSERT INTO audit.runs (notification_id, status)
                    VALUES (:notification_id, 'started')
                    RETURNING id
                    """
                ),
                {"notification_id": notification_id},
            ).scalar_one()
            conn.execute(
                text(
                    """
                    INSERT INTO audit.approvals (run_id, stage, decision, approved_by)
                    VALUES (:run_id, 'start', 'approved', :approved_by)
                    """
                ),
                {"run_id": run_id, "approved_by": approver.strip()},
            )
        return {
            "ok": True,
            "run_id": int(run_id),
            "message": f"Run #{run_id} started. Follow it in Pipeline Runs.",
        }
    finally:
        engine.dispose()


def dismiss_run(run_id: int, approver: str) -> bool:
    """Reject a failed run and its notification, recording who dismissed it."""
    if not approver.strip():
        return False
    engine = get_warehouse_engine()
    try:
        with engine.begin() as conn:
            run = conn.execute(
                text(
                    """
                    SELECT id, notification_id, status
                    FROM audit.runs
                    WHERE id = :run_id
                    FOR UPDATE
                    """
                ),
                {"run_id": run_id},
            ).mappings().first()
            if not run or str(run["status"]) not in {
                "failed",
                "needs_help",
                "load_failed",
            }:
                return False
            conn.execute(
                text(
                    """
                    UPDATE audit.runs
                    SET status = 'rejected', finished_at = now()
                    WHERE id = :run_id
                    """
                ),
                {"run_id": run_id},
            )
            conn.execute(
                text(
                    "UPDATE audit.notifications SET status = 'rejected' "
                    "WHERE id = :notification_id"
                ),
                {"notification_id": run["notification_id"]},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO audit.approvals (run_id, stage, decision, approved_by)
                    VALUES (:run_id, 'load', 'rejected', :approved_by)
                    """
                ),
                {"run_id": run_id, "approved_by": approver.strip()},
            )
        return True
    finally:
        engine.dispose()


def use_target_and_start(
    notification_id: int,
    approver: str,
    target_table: str,
) -> bool:
    from src.agents.suggest import allowed_targets

    if target_table not in allowed_targets():
        return False
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        notif = conn.execute(
            text(
                """
                UPDATE audit.notifications
                SET status='started', started_at=now(),
                    target_override=:target
                WHERE id=:id AND status='new'
                RETURNING id
                """
            ),
            {"id": notification_id, "target": target_table},
        ).first()
        if notif is None:
            return False
        run_id = conn.execute(
            text(
                """
                INSERT INTO audit.runs (notification_id, status)
                VALUES (:notification_id, 'started')
                RETURNING id
                """
            ),
            {"notification_id": notification_id},
        ).scalar_one()
        conn.execute(
            text(
                """
                INSERT INTO audit.approvals (run_id, stage, decision, approved_by)
                VALUES (:run_id, 'start', 'approved', :approved_by)
                """
            ),
            {"run_id": run_id, "approved_by": approver},
        )
    return True


def dismiss(notification_id: int, approver: str) -> bool:
    """Mark notification rejected and record rejection in one transaction."""
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        notif = conn.execute(
            text(
                """
                UPDATE audit.notifications
                SET status = 'rejected'
                WHERE id = :id AND status = 'new'
                RETURNING id
                """
            ),
            {"id": notification_id},
        ).first()
        if notif is None:
            return False

        run_id = conn.execute(
            text(
                """
                INSERT INTO audit.runs (notification_id, status, finished_at)
                VALUES (:notification_id, 'rejected', now())
                RETURNING id
                """
            ),
            {"notification_id": notification_id},
        ).scalar_one()

        conn.execute(
            text(
                """
                INSERT INTO audit.approvals (run_id, stage, decision, approved_by)
                VALUES (:run_id, 'start', 'rejected', :approved_by)
                """
            ),
            {"run_id": run_id, "approved_by": approver},
        )
    return True
