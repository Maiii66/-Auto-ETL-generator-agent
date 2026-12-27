from __future__ import annotations

import json
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import text

from src.config import get_warehouse_engine
from src.loader.final_load import load_run, reject_run
from src.ui.styles import status_badge_html

_STATUS_COLORS = {
    "pass": ("#DCFCE7", "#14532D"),
    "warn": ("#FEF3C7", "#78350F"),
    "fail": ("#FEE2E2", "#7F1D1D"),
}


def _q_badge(status: str) -> str:
    key = (status or "").lower()
    bg, fg = _STATUS_COLORS.get(key, ("#F1F5F9", "#1E293B"))
    label = key.upper() if key else "UNKNOWN"
    return f'<span class="pill" style="background:{bg};color:{fg};">{label}</span>'


def _safe_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return value
    return value


def _list_report_runs() -> list[dict[str, Any]]:
    engine = get_warehouse_engine()
    sql = text(
        """
        WITH recent AS (
            SELECT r.id AS run_id
            FROM audit.runs r
            WHERE r.status IN ('loaded', 'rejected', 'load_failed')
            ORDER BY COALESCE(r.finished_at, r.started_at) DESC, r.id DESC
            LIMIT 10
        ), chosen AS (
            SELECT id AS run_id FROM audit.runs WHERE status = 'awaiting_approval'
            UNION ALL
            SELECT run_id FROM recent
        )
        SELECT
            r.id AS run_id,
            r.status,
            r.attempt_count,
            r.qa_report,
            r.error_log,
            r.generated_code,
            r.started_at,
            r.finished_at,
            n.source_type,
            n.source_name,
            n.object_name,
            n.row_count
        FROM audit.runs r
        JOIN audit.notifications n ON n.id = r.notification_id
        JOIN chosen c ON c.run_id = r.id
        ORDER BY
            CASE WHEN r.status = 'awaiting_approval' THEN 0 ELSE 1 END,
            COALESCE(r.finished_at, r.started_at) DESC,
            r.id DESC
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["qa_report"] = _safe_json(d.get("qa_report"))
        d["error_log"] = _safe_json(d.get("error_log"))
        out.append(d)
    return out


def _target_for_run(run: dict[str, Any]) -> str:
    # mapping lookup is best-effort for display only
    try:
        from src.agents.profiler import find_mapping_entry

        m = find_mapping_entry(
            {
                "source_type": run.get("source_type"),
                "source_name": run.get("source_name"),
                "object_name": run.get("object_name"),
            }
        )
        if m and m.get("target_table"):
            return str(m["target_table"])
    except Exception:
        pass
    return "unknown"


def _label(run: dict[str, Any], target: str) -> str:
    status = run.get("status") or ""
    obj = run.get("object_name") or ""
    finished = run.get("finished_at") or run.get("started_at") or ""
    return f"#{run.get('run_id')} [{status}] {obj} -> {target} ({finished})"


def render_reports_page(approver: str) -> None:
    st.title("Reports")
    st.markdown(
        '<div class="section-subtitle">Review QA results and approve or reject loading into the warehouse.</div>',
        unsafe_allow_html=True,
    )

    flash = st.session_state.pop("reports_flash", None)
    if flash:
        if flash.get("ok"):
            st.success(flash.get("message", ""))
        else:
            st.error(flash.get("message", ""))

    runs = _list_report_runs()
    if not runs:
        st.info("No runs to review yet. Runs appear here when they reach awaiting approval or finish loading.")
        return

    # build display labels (resolve targets once)
    options = []
    for run in runs:
        target = _target_for_run(run)
        options.append(( _label(run, target), run["run_id"], target))

    labels = [o[0] for o in options]
    default_idx = 0
    selected_label = st.selectbox("Select a run", labels, index=default_idx)
    sel_idx = labels.index(selected_label)
    _, selected_run_id, selected_target = options[sel_idx]
    run = next(r for r in runs if int(r["run_id"]) == int(selected_run_id))

    qa = run.get("qa_report") if isinstance(run.get("qa_report"), dict) else {}
    counts = qa.get("counts") if isinstance(qa.get("counts"), dict) else {}
    checks = qa.get("checks") if isinstance(qa.get("checks"), list) else []
    reject_reasons = qa.get("reject_reasons") if isinstance(qa.get("reject_reasons"), dict) else {}
    sample_clean = qa.get("sample_clean") if isinstance(qa.get("sample_clean"), list) else []
    sample_rejected = qa.get("sample_rejected") if isinstance(qa.get("sample_rejected"), list) else []
    error_log = run.get("error_log") if isinstance(run.get("error_log"), dict) else {}

    st.markdown(
        f"**Run #{run['run_id']}** &nbsp; {status_badge_html(str(run.get('status') or ''))} &nbsp; "
        f"<span class='card-subtle'>Source: {run.get('source_type')}/{run.get('object_name')} &nbsp;|&nbsp; Target: {selected_target}</span>",
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Input rows", counts.get("input", run.get("row_count", 0)))
    c2.metric("Clean rows", counts.get("clean", 0))
    c3.metric("Rejected rows", counts.get("rejected", 0))
    c4.metric("Duplicates removed", counts.get("duplicates_removed", 0))

    st.markdown("#### QA checks")
    if checks:
        for chk in checks:
            if not isinstance(chk, dict):
                continue
            name = str(chk.get("name", "check"))
            status = str(chk.get("status", ""))
            detail = str(chk.get("detail", ""))
            st.markdown(f"{_q_badge(status)} &nbsp; **{name}** — {detail}", unsafe_allow_html=True)
    else:
        st.caption("No QA report available for this run.")

    left, right = st.columns(2)
    with left:
        st.markdown("#### Row counts")
        count_rows = [
            {"metric": "input", "value": counts.get("input", 0)},
            {"metric": "clean", "value": counts.get("clean", 0)},
            {"metric": "rejected", "value": counts.get("rejected", 0)},
            {"metric": "duplicates_removed", "value": counts.get("duplicates_removed", 0)},
        ]
        st.dataframe(pd.DataFrame(count_rows), use_container_width=True, hide_index=True)
    with right:
        st.markdown("#### Reject reasons")
        if reject_reasons:
            rr_df = pd.DataFrame(
                [{"reason": str(k), "count": int(v)} for k, v in reject_reasons.items()]
            )
            st.dataframe(rr_df, use_container_width=True, hide_index=True)
        else:
            st.caption("No rejected rows.")

    st.markdown("#### Sample clean rows")
    if sample_clean:
        st.dataframe(pd.DataFrame(sample_clean), use_container_width=True)
    else:
        st.caption("No clean sample rows.")

    st.markdown("#### Sample rejected rows")
    if sample_rejected:
        st.dataframe(pd.DataFrame(sample_rejected), use_container_width=True)
    else:
        st.caption("No rejected sample rows.")

    with st.expander("Errors the AI fixed"):
        attempts = error_log.get("attempts") if isinstance(error_log, dict) else None
        if isinstance(attempts, list) and attempts:
            for a in attempts:
                if not isinstance(a, dict):
                    st.write(a)
                    continue
                n = a.get("attempt", "?")
                stage = a.get("stage", "?")
                summary = a.get("summary", "")
                st.markdown(f"{_q_badge('pass' if a.get('ok') else 'fail')} **Attempt {n}** (stage: {stage}) — {summary}", unsafe_allow_html=True)
        elif isinstance(error_log, dict) and error_log:
            st.json(error_log)
        else:
            st.caption("No attempt log recorded.")

    with st.expander("Code to be run"):
        code = run.get("generated_code") or ""
        if code:
            st.code(str(code), language="python")
        else:
            st.caption("No generated code stored for this run.")

    if str(run.get("status")) == "awaiting_approval":
        if not approver:
            st.warning("Enter your name in the sidebar to approve or reject this load.")
        b1, b2, _ = st.columns([1, 1, 4])
        with b1:
            if st.button("Approve load", type="primary", disabled=not bool(approver), key=f"approve_{run['run_id']}"):
                res = load_run(int(run["run_id"]), approver)
                st.session_state["reports_flash"] = {
                    "ok": bool(res.get("ok")),
                    "message": res.get("message", "Load failed."),
                }
                st.rerun()
        with b2:
            if st.button("Reject", disabled=not bool(approver), key=f"reject_{run['run_id']}"):
                res = reject_run(int(run["run_id"]), approver)
                st.session_state["reports_flash"] = {
                    "ok": bool(res.get("ok")),
                    "message": res.get("message", "Reject failed."),
                }
                st.rerun()
