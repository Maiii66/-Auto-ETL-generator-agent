from __future__ import annotations

import html
from typing import Any

import streamlit as st
from sqlalchemy import text

from src.config import get_warehouse_engine, postgres_source_enabled
from src.ui.sources_page import (
    check_process,
    check_sandbox,
    check_source_db,
    check_warehouse,
)


def _dashboard_data() -> dict[str, Any]:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as connection:
            counts = connection.execute(
                text(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM audit.notifications WHERE status = 'new') AS new_items,
                        (SELECT COUNT(*) FROM audit.runs
                         WHERE status IN ('started', 'profiling', 'coding', 'healing')) AS processing,
                        (SELECT COUNT(*) FROM audit.runs WHERE status = 'awaiting_approval') AS awaiting,
                        (SELECT COALESCE(SUM(rows_loaded), 0) FROM audit.runs
                         WHERE status = 'loaded') AS loaded_records,
                        (SELECT COUNT(*) FROM audit.runs
                         WHERE status IN ('failed', 'needs_help', 'load_failed')) AS failed
                    """
                )
            ).mappings().one()
            recent = connection.execute(
                text(
                    """
                    SELECT r.id AS run_id, r.status, r.started_at, r.finished_at,
                           n.source_type, n.source_name, n.object_name,
                           n.row_count, r.rows_loaded
                    FROM audit.runs r
                    JOIN audit.notifications n ON n.id = r.notification_id
                    ORDER BY COALESCE(r.finished_at, r.started_at) DESC, r.id DESC
                    LIMIT 6
                    """
                )
            ).mappings().all()
            activity = connection.execute(
                text(
                    """
                    SELECT event_at, event_type, source_name, object_name, detail, approved_by
                    FROM (
                        SELECT n.received_at AS event_at,
                               'Detection'::text AS event_type,
                               n.source_name, n.object_name,
                               COALESCE(n.source_type, 'source') || ' data detected (' ||
                                   COALESCE(n.row_count, 0)::text || ' rows)' AS detail,
                               NULL::text AS approved_by
                        FROM audit.notifications n
                        UNION ALL
                        SELECT a.decided_at AS event_at,
                               'Approval'::text AS event_type,
                               n.source_name, n.object_name,
                               CASE WHEN a.decision = 'approved'
                                    THEN 'Approved ' || a.stage || ' checkpoint'
                                    ELSE 'Rejected ' || a.stage || ' checkpoint'
                               END AS detail,
                               a.approved_by
                        FROM audit.approvals a
                        JOIN audit.runs r ON r.id = a.run_id
                        JOIN audit.notifications n ON n.id = r.notification_id
                        UNION ALL
                        SELECT COALESCE(r.finished_at, r.started_at) AS event_at,
                               'Pipeline'::text AS event_type,
                               n.source_name, n.object_name,
                               'Pipeline ' || initcap(
                                   replace(COALESCE(r.status, 'unknown'), '_', ' ')
                               ) AS detail,
                               NULL::text AS approved_by
                        FROM audit.runs r
                        JOIN audit.notifications n ON n.id = r.notification_id
                    ) AS recent_activity
                    ORDER BY event_at DESC NULLS LAST
                    LIMIT 6
                    """
                )
            ).mappings().all()
        return {
            "counts": {key: int(value or 0) for key, value in counts.items()},
            "recent": [dict(row) for row in recent],
            "activity": [dict(row) for row in activity],
        }
    finally:
        engine.dispose()


def _active_workbook_count() -> int:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as connection:
            count = connection.execute(
                text("SELECT COUNT(*) FROM audit.connected_sources WHERE active = true")
            ).scalar_one()
        return int(count or 0)
    finally:
        engine.dispose()


def render_connection_card(title: str, result: dict[str, Any]) -> None:
    healthy = bool(result.get("ok"))
    label = "Connected" if healthy else "Unavailable"
    color = "#18794E" if healthy else "#B42318"
    detail = result.get("detail") or result.get("error") or "No status detail available."
    with st.container(border=True):
        st.markdown(
            f'<div class="card-title">{html.escape(title)}</div>'
            f'<div style="color:{color};font-size:12px;font-weight:600;margin-top:5px;">'
            f'{label}</div>'
            f'<div class="card-subtle">{html.escape(str(detail))}</div>',
            unsafe_allow_html=True,
        )


def render_overview() -> None:
    st.title("Overview")
    if not postgres_source_enabled():
        st.caption("Sources: CSV and Excel files")
    st.markdown(
        '<div class="section-subtitle">Live ETL activity, approval checkpoints, and infrastructure health.</div>',
        unsafe_allow_html=True,
    )

    try:
        snapshot = _dashboard_data()
    except Exception as exc:
        st.error(
            f"Could not load live dashboard data: {type(exc).__name__}: {str(exc).splitlines()[0][:240]}"
        )
        snapshot = None

    source_db = check_source_db() if postgres_source_enabled() else None
    warehouse = check_warehouse()
    if snapshot is not None:
        counts = snapshot["counts"]
        inbox_approvals = counts["new_items"]
        final_approvals = counts["awaiting"]
        workbook_count = None
        workbook_error = None
        try:
            workbook_count = _active_workbook_count()
        except Exception as exc:
            workbook_error = (
                f"Connected workbook count is unavailable: {type(exc).__name__}: "
                f"{str(exc).splitlines()[0][:200]}"
            )
        source_connected = bool(source_db and source_db.get("ok"))
        connected = (
            ("1+" if source_connected else "Unavailable")
            if workbook_count is None and postgres_source_enabled()
            else ("Unavailable" if workbook_count is None else workbook_count + int(source_connected))
        )
        if workbook_count is None:
            source_detail = (
                "Excel count unavailable; PostgreSQL source status included"
                if postgres_source_enabled()
                else "Excel connection count unavailable"
            )
        elif postgres_source_enabled():
            source_detail = f"{workbook_count} active Excel · PostgreSQL source status included"
        else:
            source_detail = f"{workbook_count} active Excel workbooks"

        st.markdown('<div class="section-heading">Pipeline at a glance</div>', unsafe_allow_html=True)
        metrics = st.columns(6)
        metric_values = [
            ("Connected sources", connected, source_detail),
            ("New inbox items", inbox_approvals, "Awaiting first approval"),
            ("Processing", counts["processing"], "Active ETL runs"),
            ("Awaiting approval", final_approvals, "Final load approval"),
            ("Loaded records", f'{counts["loaded_records"]:,}', "All successful runs"),
            ("Failed runs", counts["failed"], "Failed, needs help, or load failed"),
        ]
        for column, (label, value, detail) in zip(metrics, metric_values):
            with column:
                st.markdown(
                    '<div class="metric-card">'
                    f'<div class="metric-label">{html.escape(str(label))}</div>'
                    f'<div class="metric-value">{html.escape(str(value))}</div>'
                    f'<div class="metric-detail">{html.escape(str(detail))}</div>'
                    "</div>",
                    unsafe_allow_html=True,
                )

        if workbook_error:
            st.warning(workbook_error)

        st.markdown('<div class="section-heading">Pipeline overview</div>', unsafe_allow_html=True)
        stages = [
            (
                "1",
                "Source watcher",
                "CSV · Excel · PostgreSQL"
                if postgres_source_enabled()
                else "CSV · Excel files",
            ),
            ("2", "Inbox approval", "Review before processing"),
            ("3", "AI generation", "Profile & transform"),
            ("4", "Docker sandbox", "QA · up to 3 healing tries"),
            ("5", "Final approval", "Review before load"),
            ("6", "Warehouse", "PostgreSQL destination"),
        ]
        with st.container(border=True):
            stage_columns = st.columns(6)
            for index, (column, stage) in enumerate(zip(stage_columns, stages)):
                number, title, detail = stage
                gate = index in {1, 4}
                with column:
                    st.markdown(
                        f'<div class="workflow-card{" gate" if gate else ""}">'
                        f'<div class="workflow-step-number">{number}. '
                        f'{"Approval gate" if gate else "Pipeline stage"}</div>'
                        f'<div class="workflow-title">{html.escape(title)}</div>'
                        f'<div class="workflow-description">{html.escape(detail)}</div>'
                        "</div>",
                        unsafe_allow_html=True,
                    )

        activity_col, approvals_col = st.columns([2, 1])
        with activity_col:
            st.markdown('<div class="section-heading">Pipeline activity</div>', unsafe_allow_html=True)
            if snapshot["recent"]:
                rows = []
                for run in snapshot["recent"]:
                    source = run.get("source_name") or run.get("object_name") or "Unknown source"
                    rows.append(
                        {
                            "Run": f'#{run["run_id"]}',
                            "Source": str(source),
                            "Dataset": str(run.get("object_name") or ""),
                            "Status": str(run.get("status") or "unknown").replace("_", " ").title(),
                            "Input rows": run.get("row_count") or 0,
                            "Loaded": run.get("rows_loaded") or 0,
                            "Started": run.get("started_at"),
                        }
                    )
                st.dataframe(rows, width="stretch", hide_index=True)
            else:
                st.info("No pipeline runs have been recorded yet.")
        with approvals_col:
            with st.container(border=True):
                st.markdown('<div class="section-heading">Recent activity</div>', unsafe_allow_html=True)
                if snapshot["activity"]:
                    for event in snapshot["activity"]:
                        source = event.get("object_name") or event.get("source_name") or "Source"
                        timestamp = event.get("event_at")
                        timestamp_text = timestamp.strftime("%H:%M · %b %d") if hasattr(timestamp, "strftime") else str(timestamp or "")
                        approver_text = (
                            f" · {event['approved_by']}"
                            if event.get("approved_by")
                            else ""
                        )
                        st.markdown(
                            '<div class="activity-item">'
                            f'<span class="activity-dot {str(event.get("event_type") or "").lower()}"></span>'
                            '<div><div class="activity-title">'
                            f'{html.escape(str(event.get("detail") or ""))}</div>'
                            f'<div class="activity-detail">{html.escape(str(source))} · '
                            f'{html.escape(timestamp_text)}{html.escape(approver_text)}</div></div></div>',
                            unsafe_allow_html=True,
                        )
                else:
                    st.caption("No recent activity has been recorded.")
                st.divider()
                st.markdown("**Approval checkpoints**")
                st.metric("Inbox approval", inbox_approvals, help="New notifications awaiting explicit start approval.")
                st.metric("Final load approval", final_approvals, help="Processed runs awaiting explicit warehouse-load approval.")
                st.caption("Warehouse loading remains blocked until an approver confirms the final review.")

    st.markdown('<div class="section-heading">Source and infrastructure health</div>', unsafe_allow_html=True)
    health = [
        ("Warehouse PostgreSQL", warehouse),
        ("Docker sandbox", check_sandbox()),
        ("Worker", check_process("worker", "python -m src.worker", "Background pipeline worker")),
        (
            "Watcher",
            check_process(
                "watcher",
                "python -m src.watcher.run_watchers",
                (
                    "CSV, Excel, and Postgres watchers"
                    if postgres_source_enabled()
                    else "CSV and Excel watchers"
                ),
            ),
        ),
    ]
    if source_db is not None:
        health.insert(0, ("Source PostgreSQL", source_db))
    for offset in range(0, len(health), 3):
        columns = st.columns(3)
        for column, (title, result) in zip(columns, health[offset : offset + 3]):
            with column:
                render_connection_card(title, result)
