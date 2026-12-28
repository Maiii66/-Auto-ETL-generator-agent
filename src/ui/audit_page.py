from __future__ import annotations

from collections.abc import Callable

import streamlit as st
from sqlalchemy import text

from src.config import get_warehouse_engine
from src.ui.db import query_log_columns, query_log_schema_warnings

_RUN_STATUSES = [
    "All",
    "started",
    "profiling",
    "coding",
    "healing",
    "awaiting_approval",
    "loaded",
    "rejected",
    "failed",
    "needs_help",
    "load_failed",
]


def _run_audit(status: str, search: str) -> list[dict[str, object]]:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT r.id AS run_id, r.status, r.attempt_count,
                           n.source_type, n.source_name, n.object_name,
                           n.row_count AS input_rows, r.rows_loaded, r.quarantined,
                           r.started_at, r.finished_at,
                           LEFT(COALESCE(r.error_log::text, ''), 600) AS error_details
                    FROM audit.runs r
                    JOIN audit.notifications n ON n.id = r.notification_id
                    WHERE (:status = 'All' OR r.status = :status)
                      AND (
                        :search = ''
                        OR concat_ws(' ', r.id::text, n.source_type, n.source_name,
                                     n.object_name, r.status) ILIKE :pattern
                      )
                    ORDER BY COALESCE(r.finished_at, r.started_at) DESC, r.id DESC
                    LIMIT 300
                    """
                ),
                {"status": status, "search": search, "pattern": f"%{search}%"},
            ).mappings().all()
        return [dict(row) for row in rows]
    finally:
        engine.dispose()


def _approval_audit(decision: str, search: str) -> list[dict[str, object]]:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT a.id AS approval_id, a.run_id, a.stage, a.decision,
                           a.approved_by, a.decided_at, n.source_name, n.object_name
                    FROM audit.approvals a
                    JOIN audit.runs r ON r.id = a.run_id
                    JOIN audit.notifications n ON n.id = r.notification_id
                    WHERE (:decision = 'All' OR a.decision = :decision)
                      AND (
                        :search = ''
                        OR concat_ws(' ', a.run_id::text, a.approved_by, a.stage,
                                     n.source_name, n.object_name) ILIKE :pattern
                      )
                    ORDER BY a.decided_at DESC, a.id DESC
                    LIMIT 300
                    """
                ),
                {
                    "decision": decision,
                    "search": search,
                    "pattern": f"%{search}%",
                },
            ).mappings().all()
        return [dict(row) for row in rows]
    finally:
        engine.dispose()


def _query_audit(outcome: str, search: str) -> list[dict[str, object]]:
    engine = get_warehouse_engine()
    try:
        available = set(query_log_columns())
        selected = [
            "id",
            "department",
            "question",
            "sql_used",
            "row_count",
            "created_at",
        ]
        selected.extend(
            column
            for column in ("ok", "error", "duration_ms", "attempts")
            if column in available
        )
        search_fields = [
            "department",
            "question",
            "COALESCE(sql_used, '')",
        ]
        if "error" in available:
            search_fields.append("COALESCE(error, '')")
        outcome_filter = ""
        parameters: dict[str, object] = {
            "search": search,
            "pattern": f"%{search}%",
        }
        if "ok" in available:
            outcome_filter = """
                AND (
                    :outcome = 'All'
                    OR (:outcome = 'Success' AND ok IS TRUE)
                    OR (:outcome = 'Failed' AND ok IS FALSE)
                )
            """
            parameters["outcome"] = outcome
        search_expression = f"concat_ws(' ', {', '.join(search_fields)})"
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    f"SELECT {', '.join(selected)} FROM audit.query_log "
                    "WHERE 1 = 1 "
                    f"{outcome_filter} "
                    f"AND {search_expression} ILIKE :pattern "
                    "ORDER BY created_at DESC, id DESC LIMIT 300"
                ),
                parameters,
            ).mappings().all()
        return [dict(row) for row in rows]
    finally:
        engine.dispose()


def _render_filtered_table(
    *,
    key: str,
    filter_label: str,
    filter_options: list[str],
    load_rows: Callable[[str, str], list[dict[str, object]]],
) -> None:
    filter_column, search_column = st.columns([1, 2])
    with filter_column:
        selected_filter = st.selectbox(filter_label, filter_options, key=f"{key}_filter")
    with search_column:
        search = st.text_input("Search audit records", key=f"{key}_search").strip()
    try:
        rows = load_rows(selected_filter, search)
    except Exception as exc:
        st.error(f"Could not load audit records: {type(exc).__name__}: {str(exc).splitlines()[0][:240]}")
        return
    if rows:
        st.dataframe(rows, width="stretch", hide_index=True)
        st.caption(f"Showing {len(rows)} most recent matching records (maximum 300).")
    else:
        st.info("No audit records match these filters.")


def render_audit_page() -> None:
    st.title("Audit Logs")
    st.markdown(
        '<div class="section-subtitle">Search durable pipeline, approval, and natural-language query history.</div>',
        unsafe_allow_html=True,
    )
    run_tab, approval_tab, query_tab = st.tabs(
        ["Pipeline runs", "Approval decisions", "Ask Your Data"]
    )
    with run_tab:
        _render_filtered_table(
            key="audit_runs",
            filter_label="Run status",
            filter_options=_RUN_STATUSES,
            load_rows=_run_audit,
        )
    with approval_tab:
        _render_filtered_table(
            key="audit_approvals",
            filter_label="Decision",
            filter_options=["All", "approved", "rejected"],
            load_rows=_approval_audit,
        )
    with query_tab:
        try:
            for warning in query_log_schema_warnings():
                st.warning(warning)
            has_outcomes = "ok" in query_log_columns()
        except Exception as exc:
            st.error(f"Could not inspect query-log schema: {type(exc).__name__}: {exc}")
        else:
            _render_filtered_table(
                key="audit_queries",
                filter_label="Outcome",
                filter_options=["All", "Success", "Failed"] if has_outcomes else ["All"],
                load_rows=_query_audit,
            )
