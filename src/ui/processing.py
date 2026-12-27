from __future__ import annotations

import json
from typing import Any

import streamlit as st
from sqlalchemy import text

from src.config import get_warehouse_engine
from src.ui.styles import status_badge_html

STEPS = ["Profiling", "Writing code", "Sandbox test", "Healing", "Report"]


def _safe_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return value
    return value


def _list_active_runs() -> list[dict[str, Any]]:
    engine = get_warehouse_engine()
    sql = text(
        """
        SELECT
            r.id AS run_id,
            r.status,
            r.attempt_count,
            r.error_log,
            r.started_at,
            r.finished_at,
            n.source_type,
            n.source_name,
            n.object_name
        FROM audit.runs r
        JOIN audit.notifications n ON n.id = r.notification_id
        WHERE r.status IN ('profiling', 'coding', 'healing', 'started', 'awaiting_approval')
        ORDER BY COALESCE(r.started_at, r.finished_at) DESC, r.id DESC
        LIMIT 5
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["error_log"] = _safe_json(d.get("error_log"))
        out.append(d)
    return out


def _step_state(run: dict[str, Any]) -> int:
    status = str(run.get("status") or "")
    attempts = int(run.get("attempt_count") or 0)
    if status == "started":
        return 0
    if status == "profiling":
        return 0
    if status == "coding":
        return 1 if attempts <= 1 else 3
    if status == "healing":
        return 3
    if status == "awaiting_approval":
        return 4
    return 0


def _render_tracker(current_idx: int) -> None:
    cols = st.columns(len(STEPS))
    for i, (col, step) in enumerate(zip(cols, STEPS)):
        with col:
            if i < current_idx:
                icon = "&#10003;"
                color = "#14532D"
                weight = "600"
            elif i == current_idx:
                icon = "&#9679;"
                color = "#15803D"
                weight = "700"
            else:
                icon = "&#9675;"
                color = "#94A3B8"
                weight = "500"
            st.markdown(
                f"<div style='text-align:center; font-size:13px; color:{color};'><div style='font-size:18px;'>{icon}</div>"
                f"<div style='font-weight:{weight};'>{step}</div></div>",
                unsafe_allow_html=True,
            )


def render_processing_page() -> None:
    st.title("Processing")
    st.markdown(
        '<div class="section-subtitle">Live view of active ETL runs (auto-refreshes every 5 seconds).</div>',
        unsafe_allow_html=True,
    )
    _render_processing_list()


@st.fragment(run_every="5s")
def _render_processing_list() -> None:
    runs = _list_active_runs()
    if not runs:
        st.info("No active runs. Start one from the Inbox.")
        return

    for run in runs:
        with st.container(border=True):
            obj = run.get("object_name") or ""
            st.markdown(
                f"**Run #{run['run_id']}** — {obj} &nbsp; {status_badge_html(str(run.get('status') or ''))}",
                unsafe_allow_html=True,
            )
            current = _step_state(run)
            _render_tracker(current)
            attempt = int(run.get("attempt_count") or 0)
            shown_attempt = max(1, min(attempt if attempt > 0 else 1, 3))
            st.caption(f"Attempt {shown_attempt} of 3")

            error_log = run.get("error_log") if isinstance(run.get("error_log"), dict) else {}
            attempts = error_log.get("attempts") if isinstance(error_log, dict) else None
            with st.expander("Attempt log"):
                if isinstance(attempts, list) and attempts:
                    for a in attempts:
                        if isinstance(a, dict):
                            n = a.get("attempt", "?")
                            stage = a.get("stage", "?")
                            ok = a.get("ok")
                            summary = a.get("summary", "")
                            bg, fg = ("#DCFCE7", "#14532D") if ok else ("#FEE2E2", "#7F1D1D")
                            st.markdown(
                                f'<span class="pill" style="background:{bg};color:{fg};">{"OK" if ok else "FAIL"}</span>'
                                f" **Attempt {n}** (stage: {stage}) — {summary}",
                                unsafe_allow_html=True,
                            )
                        else:
                            st.write(a)
                elif error_log:
                    st.json(error_log)
                else:
                    st.caption("No attempts logged yet.")
