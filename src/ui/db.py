"""Warehouse DB helpers for the UI (read + approval actions)."""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from src.config import get_warehouse_engine


def list_notifications() -> list[dict[str, Any]]:
    engine = get_warehouse_engine()
    sql = text(
        """
        SELECT
            id,
            source_type,
            source_name,
            object_name,
            fingerprint,
            row_count,
            columns,
            status,
            received_at,
            started_at
        FROM audit.notifications
        ORDER BY received_at DESC, id DESC
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql).mappings().all()
    return [dict(row) for row in rows]


def count_new() -> int:
    engine = get_warehouse_engine()
    sql = text("SELECT COUNT(*) FROM audit.notifications WHERE status = 'new'")
    with engine.connect() as conn:
        value = conn.execute(sql).scalar_one()
    return int(value)


def start_processing(notification_id: int, approver: str) -> bool:
    """Mark notification started and record start-approval in one transaction."""
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        notif = conn.execute(
            text(
                """
                UPDATE audit.notifications
                SET status = 'started', started_at = now()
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
