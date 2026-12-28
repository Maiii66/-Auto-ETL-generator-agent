"""Streamlit UI for Auto ETL Agent - Inbox (Phase 5, first slice)."""
from __future__ import annotations

import sys
import hmac
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Allow `streamlit run src/ui/app.py` to resolve `src.*` imports.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from src.ui.ask_page import render_ask_page
from src.ui.db import (
    count_new,
    dismiss,
    list_notifications,
    start_processing,
    use_target_and_start,
)
from src.ui.ask_page import render_ask_page
from src.ui.sources_page import render_sources_page
from src.ui.pipeline_pages import (
    awaiting_count,
    inject_extra_css,
    render_health,
    render_processing_page,
    render_reports_page,
)
from src.ui.styles import inject_css, status_badge_html, tag_html
from src.agents.suggest import allowed_targets, suggest_target

st.set_page_config(layout="wide", page_title="Auto ETL Agent")
inject_css()
inject_extra_css()

ui_password = os.getenv("UI_PASSWORD", "").strip()
if "authed" not in st.session_state:
    st.session_state["authed"] = not bool(ui_password)
if ui_password and not st.session_state["authed"]:
    st.title("Sign in")
    with st.form("access_gate"):
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Enter")
    if submitted:
        if hmac.compare_digest(password, ui_password):
            st.session_state["authed"] = True
            st.rerun()
        st.error("Incorrect password. Ask the demo owner for the access password.")
    st.stop()

if "approver_name" not in st.session_state:
    st.session_state["approver_name"] = ""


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
        label = "min" if minutes == 1 else "mins"
        return f"{minutes} {label} ago"
    hours = minutes // 60
    if hours < 24:
        label = "hour" if hours == 1 else "hours"
        return f"{hours} {label} ago"
    days = hours // 24
    label = "day" if days == 1 else "days"
    return f"{days} {label} ago"


def _full_utc(value: Any) -> str:
    if value is None:
        return ""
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
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _display_object_name(notification: dict[str, Any]) -> tuple[str, str]:
    source_type = (notification.get("source_type") or "").lower()
    object_name = str(notification.get("object_name") or "")
    source_name = str(notification.get("source_name") or "")
    if source_type == "postgres" and source_name:
        return f"{source_name} / {object_name}", source_name
    return object_name, source_name


def _column_names(columns: Any) -> list[str]:
    if columns is None:
        return []
    if isinstance(columns, list):
        return [str(c) for c in columns]
    if isinstance(columns, dict):
        return [str(k) for k in columns.keys()]
    return [str(columns)]


def _format_row_count(value: Any) -> str:
    if value is None:
        return "unknown"
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)


def _render_notification_card(notification: dict[str, Any], approver_name: str) -> None:
    nid = notification["id"]
    status = str(notification.get("status") or "")
    display_name, source_name = _display_object_name(notification)
    columns = _column_names(notification.get("columns"))
    row_count = _format_row_count(notification.get("row_count"))
    received_at = notification.get("received_at")
    relative = _relative_time(received_at)
    full_ts = _full_utc(received_at)

    with st.container(border=True):
        top_left, top_right = st.columns([5, 1])
        with top_left:
            st.markdown(tag_html(notification.get("source_type")), unsafe_allow_html=True)
            details = notification.get("details")
            if isinstance(details, dict) and details.get("kind") == "connected_excel":
                st.markdown(
                    '<span class="pill" style="background:#FFEDD5;color:#7C2D12;">Changed in Excel</span>',
                    unsafe_allow_html=True,
                )
            st.markdown(f'<div class="card-title">{_escape(display_name)}</div>', unsafe_allow_html=True)
            if (notification.get("source_type") or "").lower() != "postgres" and source_name:
                st.markdown(
                    f'<div class="card-subtle">Source: {_escape(source_name)}</div>',
                    unsafe_allow_html=True,
                )
        with top_right:
            st.markdown(
                f'<div style="text-align:right;padding-top:4px;">{status_badge_html(status)}</div>',
                unsafe_allow_html=True,
            )

        meta1, meta2, meta3 = st.columns(3)
        with meta1:
            st.markdown('<div class="meta-label">Row count</div>', unsafe_allow_html=True)
            st.markdown(f'<div class="meta-mono">{_escape(row_count)}</div>', unsafe_allow_html=True)
        with meta2:
            st.markdown('<div class="meta-label">Columns</div>', unsafe_allow_html=True)
            st.markdown(f'<div class="meta-mono">{len(columns)}</div>', unsafe_allow_html=True)
        with meta3:
            st.markdown('<div class="meta-label">Received</div>', unsafe_allow_html=True)
            st.markdown(
                f'<div class="meta-mono" title="{_escape(full_ts)}">{_escape(relative)}</div>',
                unsafe_allow_html=True,
            )

        with st.expander("Columns"):
            if columns:
                st.markdown(", ".join(f"`{c}`" for c in columns))
            else:
                st.caption("No column information.")

        details = notification.get("details")
        if isinstance(details, dict) and details.get("kind") == "connected_excel":
            summary = details.get("summary") or {}
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Added", summary.get("added", 0))
            c2.metric("Changed", summary.get("changed", 0))
            c3.metric("Removed", summary.get("removed", 0))
            c4.metric("Unchanged", summary.get("unchanged", 0))
            changes = details.get("changes") or []
            if changes:
                with st.expander("What changed in your Excel"):
                    st.dataframe(changes, width="stretch", hide_index=True)
            st.caption("Deletions are shown but are not removed from the warehouse.")
        if isinstance(details, dict) and details.get("snapshot_path"):
            st.caption("Snapshot saved")

        if status == "new":
            if source_name == "unmapped" or not source_name:
                st.markdown("**Unrecognized file**")
                with st.expander("Choose where this data goes"):
                    if st.button("Ask AI to suggest a table", key=f"suggest_{nid}"):
                        try:
                            st.session_state[f"suggested_{nid}"] = suggest_target(nid)
                        except Exception as exc:
                            st.error(f"Could not ask for a suggestion: {type(exc).__name__}: {exc}")
                    suggestion = st.session_state.get(f"suggested_{nid}")
                    if isinstance(suggestion, dict):
                        st.write(suggestion.get("summary", ""))
                        ranking = suggestion.get("ranking") or []
                        if ranking:
                            st.dataframe(ranking, width="stretch", hide_index=True)
                        if suggestion.get("best") is None:
                            st.warning(
                                "No existing table is a good match; this version does not create new tables."
                            )
                    targets = allowed_targets()
                    chosen = st.selectbox(
                        "Existing target table",
                        targets,
                        key=f"target_{nid}",
                    )
                    if st.button(
                        "Use this table and start processing",
                        key=f"target_start_{nid}",
                        type="primary",
                        disabled=not bool(approver_name),
                    ):
                        if use_target_and_start(nid, approver_name, chosen):
                            st.toast(f"Notification #{nid} started.")
                            st.success(
                                f"Notification #{nid} marked as started. "
                                "Follow it on the Processing page."
                            )
                        else:
                            st.warning("The target was invalid or the notification was already handled.")
                        st.rerun()
            if not approver_name:
                st.warning("Enter your name in the sidebar to approve or dismiss.", icon="⚠️")
            b1, b2, _spacer = st.columns([1, 1, 4])
            with b1:
                if st.button(
                    "Start processing",
                    key=f"start_{nid}",
                    type="primary",
                    disabled=not bool(approver_name),
                ):
                    ok = start_processing(int(nid), approver_name)
                    if ok:
                        st.toast(f"Notification #{nid} started.")
                        st.success(
                            f"Notification #{nid} marked as started. "
                            "Follow it on the Processing page."
                        )
                    else:
                        st.warning(f"Notification #{nid} was already handled.")
                    st.rerun()
            with b2:
                if st.button(
                    "Dismiss",
                    key=f"dismiss_{nid}",
                    disabled=not bool(approver_name),
                ):
                    ok = dismiss(int(nid), approver_name)
                    if ok:
                        st.warning(f"Notification #{nid} dismissed.")
                    else:
                        st.warning(f"Notification #{nid} was already handled.")
                    st.rerun()


def _escape(value: Any) -> str:
    import html

    return html.escape(str(value))


@st.fragment(run_every="10s")
def _inbox_list(approver_name: str) -> None:
    notifications = list_notifications()
    if not notifications:
        st.markdown(
            """
<div class="empty-state">
  <div class="empty-state-title">No notifications yet</div>
  <div>When the watchers detect new data, it will appear here for review.</div>
</div>
""",
            unsafe_allow_html=True,
        )
        return
    needs_action = [n for n in notifications if str(n.get("status") or "") == "new"]
    earlier = [n for n in notifications if str(n.get("status") or "") != "new"]
    st.subheader(f"Needs your action ({len(needs_action)})")
    if needs_action:
        for notification in needs_action:
            _render_notification_card(notification, approver_name)
    else:
        st.caption("No new notifications need your action.")
    if earlier:
        st.subheader("Earlier")
        for notification in earlier:
            _render_notification_card(notification, approver_name)


def render_inbox_page(approver_name: str) -> None:
    st.title("Inbox")
    st.markdown(
        '<div class="section-subtitle">New data detected by the watchers. Nothing is processed until you start it.</div>',
        unsafe_allow_html=True,
    )
    _inbox_list(approver_name)


def render_placeholder_page(name: str, phase: str, description: str) -> None:
    st.title(name)
    with st.container(border=True):
        st.markdown(f"**{name}**")
        st.caption(f"Planned for {phase}.")
        st.write(description)


# Sidebar
try:
    new_count = count_new()
except Exception:
    new_count = 0
try:
    awaiting = awaiting_count()
except Exception:
    awaiting = 0

PAGES = {
    "Inbox": f"Inbox ({new_count})" if new_count else "Inbox",
    "Sources": "Sources",
    "Processing": "Processing",
    "Reports": f"Reports ({awaiting})" if awaiting else "Reports",
    "Ask data": "Ask data",
}

with st.sidebar:
    st.markdown('<div class="brand-title">Auto ETL Agent</div>', unsafe_allow_html=True)
    st.caption("Human-in-the-loop data loading")
    page = st.radio(
        "Navigation",
        options=list(PAGES),
        format_func=lambda p: PAGES[p],
        key="nav_page",
        label_visibility="collapsed",
    )
    st.divider()
    st.text_input(
        "Your name (approver)",
        key="approver_name",
        placeholder="Enter your name",
    )
    st.caption("Your approver name is stored in the audit log.")
    if ui_password:
        if st.button("Log out"):
            st.session_state["authed"] = False
            st.rerun()
    else:
        st.caption("Access gate is off")
    st.caption("Keep these running: watcher, worker (python -m src.worker), Docker.")

approver = (st.session_state.get("approver_name") or "").strip()

render_health()

if page == "Inbox":
    render_inbox_page(approver)
elif page == "Sources":
    render_sources_page()
elif page == "Processing":
    render_processing_page()
elif page == "Reports":
    render_reports_page(approver)
elif page == "Ask data":
    render_ask_page()