"""Pipeline/Processing/Reports UI pages and helpers."""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from typing import Any

import streamlit as st
from sqlalchemy import text

from src.config import get_warehouse_engine
from src.heartbeat import age
from src.ui.db import dismiss_run


# -------------------------
# Formatting / small helpers
# -------------------------

_STATUS_BADGE: dict[str, tuple[str, str]] = {
    "started": ("info", "Queued"),
    "profiling": ("info", "Profiling"),
    "coding": ("info", "Writing code"),
    "healing": ("warn", "Healing"),
    "awaiting_approval": ("awaiting", "Awaiting approval"),
    "loaded": ("good", "Loaded"),
    "rejected": ("muted", "Rejected"),
    "failed": ("bad", "Failed"),
    "needs_help": ("bad", "Needs help"),
    "load_failed": ("bad", "Load failed"),
}

_BADGE_STYLES: dict[str, tuple[str, str]] = {
    "good": ("#DCFCE7", "#14532D"),
    "info": ("#DBEAFE", "#1E3A8A"),
    "warn": ("#FEF3C7", "#78350F"),
    "bad": ("#FEE2E2", "#7F1D1D"),
    "muted": ("#F1F5F9", "#334155"),
    "awaiting": ("#E0E7FF", "#312E81"),
}


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _json_obj(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except Exception:
            return {"raw": value}
    return {"value": value}


def _json_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def badge(label: str, kind: str) -> str:
    bg, fg = _BADGE_STYLES.get(kind, _BADGE_STYLES["muted"])
    return (
        f'<span class="pill" style="background:{bg};color:{fg};">'
        f"{_esc(label)}</span>"
    )


def status_badge(status: str | None) -> str:
    key = (status or "").strip().lower()
    kind, label = _STATUS_BADGE.get(key, ("muted", key.replace("_", " ") or "unknown"))
    return badge(label, kind)


def _relative_time(value: Any) -> str:
    if value is None:
        return "unknown time"
    dt = value
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return dt
    if not isinstance(dt, datetime):
        return str(dt)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    seconds = max(0, int((now - dt.astimezone(timezone.utc)).total_seconds()))
    if seconds < 60:
        return "just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min ago" if minutes == 1 else f"{minutes} mins ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour ago" if hours == 1 else f"{hours} hours ago"
    days = hours // 24
    return f"{days} day ago" if days == 1 else f"{days} days ago"


def _display_name(run: dict[str, Any]) -> str:
    source_type = (run.get("source_type") or "").lower()
    source_name = str(run.get("source_name") or "")
    object_name = str(run.get("object_name") or "")
    if source_type == "postgres" and source_name:
        return f"{source_name} / {object_name}"
    return object_name or source_name or f"Notification #{run.get('notification_id')}"


def inject_extra_css() -> None:
    st.markdown(
        """
<style>
.step-track {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    margin: 8px 0 6px 0;
}
.step {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    border: 1px solid #E2E8F0;
    background: #F1F5F9;
    color: #475569;
}
.step.done {
    background: #DCFCE7;
    color: #14532D;
    border-color: #BBF7D0;
}
.step.current {
    background: #DBEAFE;
    color: #1E3A8A;
    border-color: #BFDBFE;
}
.step.failed {
    background: #FEE2E2;
    color: #7F1D1D;
    border-color: #FECACA;
}
.step.pending {
    background: #F1F5F9;
    color: #64748B;
    border-color: #E2E8F0;
}
.err-box {
    background: #FEF2F2;
    border: 1px solid #FECACA;
    border-left: 4px solid #DC2626;
    border-radius: 6px;
    padding: 10px 12px;
    color: #7F1D1D;
    margin: 8px 0;
}
.err-title {
    font-weight: 700;
    margin-bottom: 2px;
    color: #7F1D1D;
}
.small-muted {
    color: #64748B;
    font-size: 13px;
}
</style>
""",
        unsafe_allow_html=True,
    )


# -------------------------
# Data access
# -------------------------


def list_runs(limit: int = 15) -> list[dict[str, Any]]:
    engine = get_warehouse_engine()
    sql = text(
        """
        SELECT
            r.id,
            r.notification_id,
            r.status,
            r.attempt_count,
            r.started_at,
            r.finished_at,
            r.error_log,
            r.qa_report,
            r.generated_code,
            r.rows_loaded,
            r.quarantined,
            n.source_type,
            n.source_name,
            n.object_name,
            n.details,
            n.target_override,
            n.row_count AS notification_row_count,
            n.status AS notification_status
        FROM audit.runs r
        JOIN audit.notifications n ON n.id = r.notification_id
        ORDER BY r.started_at DESC NULLS LAST, r.id DESC
        LIMIT :limit
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"limit": limit}).mappings().all()
    return [dict(r) for r in rows]


def awaiting_count() -> int:
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        value = conn.execute(
            text("SELECT COUNT(*) FROM audit.runs WHERE status = 'awaiting_approval'")
        ).scalar_one()
    return int(value)


@st.cache_data(ttl=4)
def overview() -> dict[str, Any]:
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        notif_rows = conn.execute(
            text("SELECT status, COUNT(*) AS c FROM audit.notifications GROUP BY status")
        ).mappings().all()
        run_rows = conn.execute(
            text("SELECT status, COUNT(*) AS c FROM audit.runs GROUP BY status")
        ).mappings().all()
        waiting = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM audit.runs
                WHERE status IN ('started', 'profiling', 'coding', 'healing')
                """
            )
        ).scalar_one()
    return {
        "notifications": {str(r["status"]): int(r["c"]) for r in notif_rows},
        "runs": {str(r["status"]): int(r["c"]) for r in run_rows},
        "waiting": int(waiting or 0),
    }


def retry_run(run_id: int) -> bool:
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                SELECT r.id, r.status, r.notification_id
                FROM audit.runs r
                WHERE r.id = :run_id
                FOR UPDATE
                """
            ),
            {"run_id": run_id},
        ).mappings().first()
        if not row:
            return False
        status = str(row["status"])
        nid = int(row["notification_id"])
        if status in {"failed", "needs_help"}:
            conn.execute(
                text(
                    """
                    UPDATE audit.runs
                    SET status = 'started', finished_at = NULL, started_at = now()
                    WHERE id = :run_id
                    """
                ),
                {"run_id": run_id},
            )
            conn.execute(
                text("UPDATE audit.notifications SET status = 'started' WHERE id = :id"),
                {"id": nid},
            )
            return True
        if status == "load_failed":
            conn.execute(
                text(
                    """
                    UPDATE audit.runs
                    SET status = 'awaiting_approval', finished_at = NULL
                    WHERE id = :run_id
                    """
                ),
                {"run_id": run_id},
            )
            conn.execute(
                text("UPDATE audit.notifications SET status = 'awaiting_approval' WHERE id = :id"),
                {"id": nid},
            )
            return True
        return False

# -------------------------
# Explain / step tracker
# -------------------------


def explain(run: dict[str, Any]) -> tuple[str, str, list[str]]:
    status = str(run.get("status") or "")
    err = _json_obj(run.get("error_log"))
    title = "Problem"
    detail = ""

    if status == "load_failed":
        title = "The final load into the warehouse failed"
        detail = str(err.get("load_error") or err.get("message") or err.get("error") or json.dumps(err, ensure_ascii=False))
    elif status == "needs_help" and err.get("reason"):
        title = "This source has no mapping"
        detail = str(err.get("reason"))
    elif status == "needs_help":
        title = "The AI could not fix the code in 3 attempts"
        detail = str(err.get("last_error") or err.get("message") or err.get("error") or json.dumps(err, ensure_ascii=False))
    elif status == "failed":
        stage = str(err.get("stage") or "unknown")
        title = f"Pipeline error during {stage}"
        detail = str(err.get("message") or err.get("error") or err.get("last_error") or json.dumps(err, ensure_ascii=False))
    else:
        title = "Run issue"
        detail = str(err.get("message") or err.get("error") or json.dumps(err, ensure_ascii=False)) if err else ""

    hints: list[str] = []
    low = detail.lower()
    if any(k in low for k in ["all llm providers failed", "model_not_found", "api key", "quota", "429", "llm"]):
        hints.append("Check GEMINI_API_KEY, GEMINI_MODEL, GROQ_API_KEY and GROQ_MODEL in .env, then press Retry.")
    if "connection refused" in low or "could not connect" in low:
        hints.append(
            "Start the configured HR Postgres or warehouse database and verify "
            "SOURCE_DB_HOST/SOURCE_DB_PORT and WAREHOUSE connection settings."
        )
    if "docker" in low or "etl-sandbox" in low:
        hints.append(r"Build the sandbox image: docker build -t etl-sandbox docker\sandbox")
    if "foreign key" in low:
        hints.append("Load parent tables first: applications, employees, assignments, then the file sources.")
    if "source file not found and no snapshot exists" in low:
        hints.append(
            "This run started before snapshots existed. Dismiss it and upload the file again."
        )
    elif "no mapping" in low or (status == "needs_help" and err.get("reason")):
        hints.append("Open the Inbox and choose where this file goes.")
    if "on conflict" in low or "duplicate key" in low:
        hints.append("Key conflict: send the error to the developer.")
    # dedupe while preserving order
    seen: set[str] = set()
    uniq: list[str] = []
    for h in hints:
        if h not in seen:
            seen.add(h)
            uniq.append(h)
    return title, detail, uniq


STEPS = ["Profiling", "Writing code", "Sandbox test", "Healing", "Report"]


def step_states(run: dict[str, Any]) -> list[str]:
    status = str(run.get("status") or "")
    err = _json_obj(run.get("error_log"))
    stage = str(err.get("stage") or "").lower()
    # states: done, current, failed, pending
    if status == "started":
        return ["pending", "pending", "pending", "pending", "pending"]
    if status == "profiling":
        return ["current", "pending", "pending", "pending", "pending"]
    if status == "coding":
        return ["done", "current", "pending", "pending", "pending"]
    if status == "healing":
        return ["done", "done", "done", "current", "pending"]
    if status == "awaiting_approval":
        return ["done", "done", "done", "done", "current"]
    if status in {"loaded", "rejected"}:
        return ["done", "done", "done", "done", "done"]
    if status == "load_failed":
        return ["done", "done", "done", "done", "failed"]
    if status == "needs_help":
        if err.get("reason"):
            return ["failed", "pending", "pending", "pending", "pending"]
        return ["done", "done", "done", "failed", "pending"]
    if status == "failed":
        if stage == "profiling":
            return ["failed", "pending", "pending", "pending", "pending"]
        return ["done", "done", "failed", "pending", "pending"]
    return ["pending", "pending", "pending", "pending", "pending"]


def tracker_html(run: dict[str, Any]) -> str:
    states = step_states(run)
    parts: list[str] = ['<div class="step-track">']
    for name, state in zip(STEPS, states):
        icon = "&#10003;" if state == "done" else ("&#10007;" if state == "failed" else ("&#9679;" if state == "current" else "&#9675;"))
        parts.append(
            f'<span class="step {state}"><span>{icon}</span><span>{_esc(name)}</span></span>'
        )
    parts.append("</div>")
    return "".join(parts)

# -------------------------
# Render: health / processing
# -------------------------


@st.fragment(run_every="5s")
def _health_fragment() -> None:
    try:
        ov = overview()
    except Exception as exc:
        st.error(
            f"Warehouse database is unreachable. Start Docker Desktop and PostgreSQL, then refresh. ({type(exc).__name__})"
        )
        return

    notif = ov.get("notifications", {})
    runs = ov.get("runs", {})

    new_inbox = int(notif.get("new", 0))
    in_progress = sum(int(runs.get(s, 0)) for s in ["started", "profiling", "coding", "healing"])
    awaiting = int(runs.get("awaiting_approval", 0))
    loaded = int(runs.get("loaded", 0))
    problems = sum(int(runs.get(s, 0)) for s in ["failed", "needs_help", "load_failed"])
    waiting = int(ov.get("waiting", 0))

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("New in inbox", new_inbox)
    c2.metric("In progress", in_progress)
    c3.metric("Awaiting approval", awaiting)
    c4.metric("Loaded", loaded)
    c5.metric("Problems", problems)

    worker_age = age("worker")
    if waiting > 0 and (worker_age is None or worker_age > 15):
        st.warning(
            f"{waiting} run(s) are waiting but the worker is not running. "
            "Start it: python -m src.worker"
        )


def render_health() -> None:
    _health_fragment()


def _render_attempt_log(run: dict[str, Any]) -> None:
    err = _json_obj(run.get("error_log"))
    attempts = err.get("attempts")
    if not isinstance(attempts, list) or not attempts:
        return
    with st.expander("Attempt log"):
        for item in attempts:
            if not isinstance(item, dict):
                st.write(str(item))
                continue
            ok = bool(item.get("ok"))
            icon = "✅" if ok else "❌"
            attempt = item.get("attempt", "?")
            stage = item.get("stage", "?")
            summary = item.get("summary", "")
            st.markdown(f"**{icon} Attempt { _esc(attempt) }** · stage: `{_esc(stage)}` — {_esc(summary)}")
            failed_checks = item.get("failed_checks")
            if isinstance(failed_checks, list) and failed_checks:
                for fc in failed_checks:
                    if isinstance(fc, dict):
                        st.markdown(f"- `{_esc(fc.get('name'))}`: {_esc(fc.get('detail'))}")
                    else:
                        st.markdown(f"- {_esc(fc)}")


def _render_problem_block(
    run: dict[str, Any],
    *,
    show_retry: bool = True,
    show_dismiss: bool = True,
    key_prefix: str = "run",
) -> None:
    status = str(run.get("status") or "")
    err = _json_obj(run.get("error_log"))
    title, detail, hints = explain(run)
    st.markdown(
        f'<div class="err-box"><div class="err-title">{_esc(title)}</div>'
        f'<div>{_esc(detail)[:500]}</div></div>',
        unsafe_allow_html=True,
    )
    for h in hints:
        st.info(h)
    with st.expander("Technical details"):
        st.code(detail or "(no detail)")
    retry_allowed = show_retry and status in {"failed", "needs_help", "load_failed"}
    if status == "needs_help" and err.get("reason"):
        retry_allowed = False
    if retry_allowed:
        if st.button("Retry", key=f"retry_{key_prefix}_{run.get('id')}"):
            ok = False
            try:
                ok = retry_run(int(run["id"]))
            except Exception as exc:
                st.error(f"Retry failed: {type(exc).__name__}: {exc}")
                return
            if ok:
                st.success("Run queued for retry.")
            else:
                st.warning("Run could not be retried (status changed or not retryable).")
            st.rerun()
    if show_dismiss and status in {"failed", "needs_help", "load_failed"}:
        approver = str(st.session_state.get("approver_name") or "").strip()
        if not approver:
            st.warning("Enter your name in the sidebar to dismiss this run.")
        if st.button(
            "Dismiss",
            key=f"dismiss_{key_prefix}_{run.get('id')}",
            disabled=not bool(approver),
        ):
            try:
                dismissed = dismiss_run(int(run["id"]), approver)
            except Exception as exc:
                st.error(f"Dismiss failed: {type(exc).__name__}: {exc}")
                return
            if dismissed:
                st.success("Run dismissed and recorded in the audit log.")
            else:
                st.warning("Run could not be dismissed (status changed or not dismissible).")
            st.rerun()


@st.fragment(run_every="5s")
def _processing_list() -> None:
    try:
        runs = list_runs(15)
    except Exception as exc:
        st.error(f"Could not load runs. ({type(exc).__name__})")
        return

    if not runs:
        st.info("No runs yet. Click Start processing on a card in the Inbox.")
        return

    for run in runs:
        status = str(run.get("status") or "")
        display = _display_name(run)
        rid = run.get("id")
        row_count = run.get("notification_row_count")
        attempts = run.get("attempt_count")
        started = _relative_time(run.get("started_at"))
        with st.container(border=True):
            left, right = st.columns([5, 1])
            with left:
                st.markdown(
                    f'<div class="card-title">{_esc(display)}</div>',
                    unsafe_allow_html=True,
                )
                st.markdown(
                    f'<div class="card-subtle">Run #{_esc(rid)}</div>',
                    unsafe_allow_html=True,
                )
            with right:
                st.markdown(
                    f'<div style="text-align:right;padding-top:4px;">{status_badge(status)}</div>',
                    unsafe_allow_html=True,
                )
            st.markdown(tracker_html(run), unsafe_allow_html=True)
            st.caption(f"{_esc(row_count)} rows, attempts used { _esc(attempts) } of 3, started {started}")
            if status == "loaded":
                st.caption(
                    f"Rows loaded: {int(run.get('rows_loaded') or 0)} · "
                    f"Quarantined: {int(run.get('quarantined') or 0)}"
                )
            if status in {"failed", "needs_help", "load_failed"}:
                _render_problem_block(run, show_retry=True, key_prefix="processing")
            _render_attempt_log(run)


def render_processing_page() -> None:
    st.title("Pipeline Runs")
    st.caption("Auto-refreshes every 5 seconds.")
    _processing_list()

# -------------------------
# Render: reports / approvals
# -------------------------

def _qa_counts(qa: dict[str, Any]) -> dict[str, int]:
    counts = qa.get("counts")
    if not isinstance(counts, dict):
        counts = {}
    def _n(k: str) -> int:
        v = counts.get(k, 0)
        try:
            return int(v)
        except Exception:
            return 0
    return {
        "input": _n("input"),
        "clean": _n("clean"),
        "rejected": _n("rejected"),
        "duplicates_removed": _n("duplicates_removed"),
    }


def _target_for_run(run: dict[str, Any]) -> str:
    notification = {
        "source_type": run.get("source_type"),
        "source_name": run.get("source_name"),
        "object_name": run.get("object_name"),
        "details": run.get("details") or {},
        "target_override": run.get("target_override"),
    }
    try:
        from src.agents.profiler import find_mapping_entry

        mapping = find_mapping_entry(notification)
        if mapping and mapping.get("target_table"):
            return str(mapping["target_table"])
    except Exception:
        pass
    return "unknown"


def _prereq_warning(target_table: str) -> str | None:
    t = (target_table or "").lower()
    if t == "it.assignments":
        return 'Load order: this table depends on `it.employees` and `core.applications`. Make sure those are loaded first.'
    if t in {"sales.app_performance", "sales.app_feedback"}:
        return 'Load order: this table depends on `core.applications`. Make sure `core.applications` is loaded first.'
    return None


def _prereq_missing(target_table: str) -> list[str]:
    t = (target_table or "").lower()
    needed: list[str] = []
    if t == "it.assignments":
        needed = ["it.employees", "core.applications"]
    elif t in {"sales.app_performance", "sales.app_feedback"}:
        needed = ["core.applications"]
    if not needed:
        return []
    missing: list[str] = []
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        for table in needed:
            schema, name = table.split(".", 1)
            # regclass check: safe because table names are fixed constants above
            exists = conn.execute(
                text("SELECT to_regclass(:t) IS NOT NULL"),
                {"t": table},
            ).scalar_one()
            if not bool(exists):
                missing.append(f"{table} (table missing)")
                continue
            # safe: table is a fixed constant from our allowlist, not user input
            count = conn.execute(text(f'SELECT COUNT(*) FROM "{schema}"."{name}"')).scalar_one()  # noqa: S608
            if int(count or 0) == 0:
                missing.append(f"{table} (0 rows)")
    return missing


def _target_row_count(target_table: str) -> int | None:
    allowed = {
        "core.applications",
        "it.employees",
        "it.assignments",
        "sales.app_performance",
        "sales.app_feedback",
    }
    if target_table not in allowed:
        return None
    schema, name = target_table.split(".", 1)
    engine = get_warehouse_engine()
    try:
        with engine.connect() as conn:
            return int(
                conn.execute(
                    text(f'SELECT COUNT(*) FROM "{schema}"."{name}"')
                ).scalar_one()
            )
    finally:
        engine.dispose()


def _render_report_card(run: dict[str, Any], approver: str) -> None:
    rid = int(run["id"])
    status = str(run.get("status") or "")
    display = _display_name(run)
    qa = _json_obj(run.get("qa_report"))
    counts = _qa_counts(qa)
    target_table = _target_for_run(run)

    with st.container(border=True):
        left, right = st.columns([5, 1])
        with left:
            st.markdown(f'<div class="card-title">{_esc(display)}</div>', unsafe_allow_html=True)
            st.markdown(f'<div class="card-subtle">Run #{_esc(rid)} · target: <span class="meta-mono">{_esc(target_table)}</span></div>', unsafe_allow_html=True)
        with right:
            st.markdown(f'<div style="text-align:right;padding-top:4px;">{status_badge(status)}</div>', unsafe_allow_html=True)

        try:
            existing_count = _target_row_count(target_table)
        except Exception:
            existing_count = None
        if existing_count is not None:
            st.caption(f"Rows already in {target_table}: {existing_count:,}")

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Rows received", counts["input"])
        m2.metric("Ready to load", counts["clean"])
        m3.metric("Rejected", counts["rejected"])
        m4.metric("Duplicates removed", counts["duplicates_removed"])

        checks = qa.get("checks")
        if isinstance(checks, list) and checks:
            st.markdown("**Quality checks**")
            for chk in checks:
                if not isinstance(chk, dict):
                    continue
                cstatus = str(chk.get("status") or "").lower()
                kind = "good" if cstatus == "pass" else ("warn" if cstatus == "warn" else "bad")
                label = cstatus.upper() or "CHECK"
                name = chk.get("name", "check")
                detail = chk.get("detail", "")
                st.markdown(
                    f'{badge(label, kind)} &nbsp; <span class="meta-mono">{_esc(name)}</span> — {_esc(detail)}',
                    unsafe_allow_html=True,
                )

        sample_clean = qa.get("sample_clean") if isinstance(qa.get("sample_clean"), list) else []
        sample_rejected = qa.get("sample_rejected") if isinstance(qa.get("sample_rejected"), list) else []
        reject_reasons = qa.get("reject_reasons") if isinstance(qa.get("reject_reasons"), dict) else {}
        tab1, tab2, tab3 = st.tabs(["Sample rows to load", "Sample rejected rows", "Reject reasons"])
        with tab1:
            if sample_clean:
                st.dataframe(sample_clean, width="stretch", hide_index=True)
            else:
                st.caption("No clean sample rows.")
        with tab2:
            if sample_rejected:
                st.dataframe(sample_rejected, width="stretch", hide_index=True)
            else:
                st.caption("No rejected sample rows.")
        with tab3:
            if reject_reasons:
                rows = [{"reason": k, "count": v} for k, v in reject_reasons.items()]
                st.dataframe(rows, width="stretch", hide_index=True)
            else:
                st.caption("No reject reasons.")

        _render_attempt_log(run)

        with st.expander("Code that will be run"):
            code = run.get("generated_code") or ""
            if code:
                st.code(str(code), language="python")
            else:
                st.caption("No generated code recorded for this run.")

        prereq = _prereq_warning(target_table)
        if prereq:
            st.warning(prereq)
            try:
                missing = _prereq_missing(target_table)
            except Exception:
                missing = []
            if missing:
                st.error("Missing prerequisites: " + ", ".join(missing))

        if not approver:
            st.warning("Enter your name in the sidebar to approve or reject.")

        b1, b2, _ = st.columns([1, 1, 4])
        with b1:
            if st.button("Approve load", key=f"approve_{rid}", type="primary", disabled=not bool(approver)):
                try:
                    from src.loader.final_load import load_run
                except Exception as exc:
                    st.session_state["flash"] = ("bad", f"Could not import loader: {type(exc).__name__}: {exc}")
                    st.rerun()
                err = None
                result = None
                try:
                    with st.spinner("Loading into warehouse..."):
                        result = load_run(rid, approver)
                except Exception as exc:
                    err = exc
                if err is not None:
                    st.session_state["flash"] = ("bad", f"Load crashed: {type(err).__name__}: {err}")
                elif isinstance(result, dict) and result.get("ok"):
                    msg = f"Loaded {result.get('rows_loaded', 0)} rows ({result.get('quarantined', 0)} quarantined). {result.get('message','')}"
                    st.session_state["flash"] = ("good", msg)
                    st.toast(msg)
                else:
                    msg = result.get("message") if isinstance(result, dict) else str(result)
                    st.session_state["flash"] = ("bad", f"Load failed: {msg}")
                st.rerun()
        with b2:
            if st.button("Reject", key=f"reject_{rid}", disabled=not bool(approver)):
                try:
                    from src.loader.final_load import reject_run
                except Exception as exc:
                    st.session_state["flash"] = ("bad", f"Could not import loader: {type(exc).__name__}: {exc}")
                    st.rerun()
                err = None
                result = None
                try:
                    with st.spinner("Rejecting run..."):
                        result = reject_run(rid, approver)
                except Exception as exc:
                    err = exc
                if err is not None:
                    st.session_state["flash"] = ("bad", f"Reject crashed: {type(err).__name__}: {err}")
                elif isinstance(result, dict) and result.get("ok"):
                    st.session_state["flash"] = ("warn", str(result.get("message", "Run rejected.")))
                else:
                    msg = result.get("message") if isinstance(result, dict) else str(result)
                    st.session_state["flash"] = ("bad", f"Reject failed: {msg}")
                st.rerun()


def render_reports_page(approver: str) -> None:
    st.title("Final Approval")

    flash = st.session_state.pop("flash", None)
    if isinstance(flash, (tuple, list)) and len(flash) == 2:
        kind, text_msg = flash
        if kind == "good":
            st.success(str(text_msg))
        elif kind in {"bad"}:
            st.error(str(text_msg))
        elif kind in {"warn"}:
            st.warning(str(text_msg))
        else:
            st.info(str(text_msg))

    try:
        runs = list_runs(50)
    except Exception as exc:
        st.error(f"Could not load runs. ({type(exc).__name__})")
        return

    awaiting = [r for r in runs if str(r.get("status")) == "awaiting_approval"]
    problems = [r for r in runs if str(r.get("status")) in {"failed", "needs_help", "load_failed"}]
    history = [r for r in runs if str(r.get("status")) in {"loaded", "rejected"}]

    st.subheader(f"Waiting for your approval ({len(awaiting)})")
    if awaiting:
        for run in awaiting:
            _render_report_card(run, approver)
    else:
        in_progress = len([r for r in runs if str(r.get("status")) in {"started", "profiling", "coding", "healing"}])
        st.info(
            "No runs are waiting for approval. Runs appear here after the AI finishes and every quality check passes. "
            f"{in_progress} run(s) are still processing. See the Processing page for live status."
        )

    st.subheader(f"Needs attention ({len(problems)})")
    if problems:
        for run in problems:
            status = str(run.get("status") or "")
            with st.container(border=True):
                st.markdown(
                    f'<div class="card-title">{_esc(_display_name(run))}</div>'
                    f'<div class="card-subtle">Run #{_esc(run.get("id"))}</div>',
                    unsafe_allow_html=True,
                )
                st.markdown(status_badge(status), unsafe_allow_html=True)
                _render_problem_block(run, show_retry=True, key_prefix="approval")
                _render_attempt_log(run)
    else:
        st.caption("No runs need attention.")

    st.subheader("History")
    if history:
        rows = []
        for r in history:
            rows.append(
                {
                    "run": f"#{r.get('id')}",
                    "source": _display_name(r),
                    "result": str(r.get("status")),
                    "rows loaded": int(r.get("rows_loaded") or 0),
                    "quarantined": int(r.get("quarantined") or 0),
                    "finished": _relative_time(r.get("finished_at")),
                }
            )
        st.dataframe(rows, width="stretch", hide_index=True)
    else:
        st.caption("No loaded or rejected runs yet.")
