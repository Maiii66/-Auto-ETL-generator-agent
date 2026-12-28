"""CSS injection and small HTML helpers for the Streamlit UI."""
from __future__ import annotations

import html

import streamlit as st

_STATUS_STYLES: dict[str, tuple[str, str]] = {
    "new": ("#FEF3C7", "#78350F"),
    "started": ("#DBEAFE", "#1E3A8A"),
    "processing": ("#DBEAFE", "#1E3A8A"),
    "awaiting_approval": ("#E0E7FF", "#1E3A8A"),
    "loaded": ("#DCFCE7", "#14532D"),
    "failed": ("#FEE2E2", "#7F1D1D"),
    "needs_help": ("#FEE2E2", "#7F1D1D"),
    "rejected": ("#F1F5F9", "#1E293B"),
}

_SOURCE_STYLES: dict[str, tuple[str, str, str]] = {
    "csv": ("#DCFCE7", "#14532D", "CSV"),
    "excel": ("#FFEDD5", "#7C2D12", "Excel"),
    "postgres": ("#E0E7FF", "#1E3A8A", "Postgres"),
}

STATUS_LABELS: dict[str, str] = {
    "new": "New",
    "started": "Queued",
    "profiling": "Profiling",
    "profiled": "Profiled",
    "coding": "Writing code",
    "coded": "Code written",
    "healing": "Healing",
    "sandbox_failed": "Sandbox failed",
    "processing": "Processing",
    "awaiting_approval": "Awaiting approval",
    "loaded": "Loaded",
    "rejected": "Rejected",
    "failed": "Failed",
    "needs_help": "Needs help",
    "load_failed": "Load failed",
}


def status_label(status: str | None) -> str:
    key = (status or "").strip().lower()
    return STATUS_LABELS.get(key, key.replace("_", " ").title() or "Unknown")


def inject_css() -> None:
    st.markdown(
        """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Red+Hat+Mono:wght@400;500&family=Material+Symbols+Outlined:wght@400&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', sans-serif;
}

.stApp {
    background-color: #F7F9FA;
    color: #202B27;
}

h1, h2, h3, h4, h5, h6,
[data-testid="stHeader"] * {
    font-family: 'Inter', sans-serif;
    color: #202B27;
}

.block-container {
    max-width: 1600px;
    padding: 1.5rem 1.5rem 2rem;
}

[data-testid="stVerticalBlockBorderWrapper"] {
    background: #FFFFFF;
    border: 1px solid #D5D9DE;
    border-radius: 8px;
    box-shadow: none;
}

[data-testid="stVerticalBlockBorderWrapper"] > div {
    border-radius: 8px;
}

.brand-title {
    font-family: 'Inter', sans-serif;
    font-size: 17px;
    font-weight: 700;
    color: #18794E;
    letter-spacing: -0.3px;
}

.brand-lockup {
    display: flex;
    align-items: center;
    gap: 9px;
}

.brand-mark {
    display: inline-flex;
    width: 28px;
    height: 28px;
    align-items: center;
    justify-content: center;
    border-radius: 6px;
    background: #18794E;
    color: #FFFFFF;
}

.brand-mark .material-symbols-outlined {
    font-size: 19px;
}

.material-symbols-outlined {
    font-family: 'Material Symbols Outlined';
    font-weight: normal;
    font-style: normal;
    font-size: 20px;
    line-height: 1;
    display: inline-block;
    white-space: nowrap;
    direction: ltr;
    -webkit-font-feature-settings: 'liga';
    -webkit-font-smoothing: antialiased;
}

.topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    min-height: 40px;
    margin: -4px 0 18px;
    padding-bottom: 12px;
    border-bottom: 1px solid #D5D9DE;
    color: #57605D;
    font-size: 12px;
}

.topbar strong {
    color: #202B27;
    font-weight: 600;
}

.topbar-user {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    color: #57605D;
}

.user-avatar {
    display: inline-flex;
    width: 28px;
    height: 28px;
    align-items: center;
    justify-content: center;
    border-radius: 50%;
    background: #E8F5ED;
    color: #003921;
    font-size: 11px;
    font-weight: 600;
}

.metric-card {
    min-height: 102px;
    padding: 14px 16px;
    border: 1px solid #D5D9DE;
    border-radius: 8px;
    background: #FFFFFF;
}

.metric-label {
    color: #57605D;
    font-size: 12px;
    line-height: 18px;
}

.metric-value {
    margin-top: 7px;
    color: #202B27;
    font-size: 24px;
    font-weight: 600;
    line-height: 30px;
    font-variant-numeric: tabular-nums;
}

.metric-detail {
    margin-top: 3px;
    color: #737D79;
    font-size: 11px;
}

.section-heading {
    margin: 20px 0 10px;
    color: #202B27;
    font-size: 15px;
    font-weight: 600;
}

.workflow-card {
    min-height: 104px;
    padding: 11px 9px;
    border: 1px solid #E1E5E8;
    border-radius: 7px;
    background: #FFFFFF;
}

.workflow-card.gate {
    border-color: #B9DCC7;
    background: #F5FBF7;
}

.workflow-step-number {
    color: #737D79;
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
}

.workflow-card.gate .workflow-step-number {
    color: #18794E;
}

.workflow-title {
    margin-top: 8px;
    color: #202B27;
    font-size: 12px;
    font-weight: 600;
    line-height: 1.35;
}

.workflow-description {
    margin-top: 4px;
    color: #737D79;
    font-size: 10px;
    line-height: 1.4;
}

.activity-item {
    display: flex;
    align-items: flex-start;
    gap: 9px;
    padding: 9px 0;
    border-bottom: 1px solid #EEF0F2;
}

.activity-item:last-of-type {
    border-bottom: 0;
}

.activity-dot {
    flex: 0 0 7px;
    width: 7px;
    height: 7px;
    margin-top: 5px;
    border-radius: 50%;
    background: #87918D;
}

.activity-dot.detection {
    background: #3B82F6;
}

.activity-dot.approval {
    background: #18794E;
}

.activity-dot.pipeline {
    background: #8B6AC8;
}

.activity-title {
    color: #202B27;
    font-size: 11px;
    font-weight: 600;
    line-height: 1.4;
}

.activity-detail {
    margin-top: 3px;
    color: #737D79;
    font-size: 10px;
    line-height: 1.4;
}

.pill {
    display: inline-block;
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    line-height: 1.6;
    letter-spacing: 0.01em;
    white-space: nowrap;
}

.meta-mono {
    font-family: 'Red Hat Mono', monospace;
    font-size: 13px;
    color: #334155;
    font-variant-numeric: tabular-nums;
}

.meta-label {
    font-size: 12px;
    color: #737D79;
    margin-bottom: 2px;
}

.card-title {
    font-family: 'Inter', sans-serif;
    font-size: 15px;
    font-weight: 600;
    color: #202B27;
    margin: 2px 0 0 0;
    line-height: 1.3;
}

.card-subtle {
    font-size: 13px;
    color: #737D79;
    margin-top: 2px;
}

.section-subtitle {
    color: #57605D;
    font-size: 13px;
    margin-top: -0.4rem;
    margin-bottom: 1.25rem;
}

div.stButton > button[kind="primary"],
div.stButton > button[data-testid="stBaseButton-primary"] {
    background-color: #18794E;
    color: #FFFFFF;
    border: 1px solid #18794E;
    border-radius: 6px;
    font-weight: 600;
}

div.stButton > button[kind="primary"]:hover,
div.stButton > button[data-testid="stBaseButton-primary"]:hover {
    background-color: #12643F;
    border-color: #12643F;
    color: #FFFFFF;
}

div.stButton > button[kind="secondary"],
div.stButton > button[data-testid="stBaseButton-secondary"] {
    border-radius: 6px;
    font-weight: 600;
}

section[data-testid="stSidebar"] {
    width: 240px !important;
    min-width: 240px;
    max-width: 240px;
    border-right: 1px solid #D5D9DE;
    background-color: #FFFFFF;
}

section[data-testid="stSidebar"] .brand-title {
    margin-bottom: 0.25rem;
}

section[data-testid="stSidebar"] div.stButton {
    margin: 2px 0;
}

section[data-testid="stSidebar"] div.stButton > button {
    justify-content: flex-start;
    min-height: 36px;
    padding: 0 10px;
    border: 1px solid transparent;
    border-radius: 6px;
    text-align: left;
}

section[data-testid="stSidebar"] div.stButton > button[kind="primary"],
section[data-testid="stSidebar"] div.stButton > button[data-testid="stBaseButton-primary"] {
    background: #E8F5ED;
    border-color: #E8F5ED;
    color: #003921;
}

section[data-testid="stSidebar"] div.stButton > button[kind="primary"]:hover,
section[data-testid="stSidebar"] div.stButton > button[data-testid="stBaseButton-primary"]:hover {
    background: #DFF0E5;
    border-color: #DFF0E5;
    color: #003921;
}

section[data-testid="stSidebar"] div.stButton > button[kind="secondary"] {
    background: transparent;
    color: #57605D;
}

section[data-testid="stSidebar"] div.stButton > button[kind="secondary"]:hover {
    background: #F1F5F3;
    border-color: #F1F5F3;
    color: #202B27;
}

.sidebar-health {
    margin-top: 16px;
    padding-top: 12px;
    border-top: 1px solid #E6E9ED;
}

.sidebar-health-row {
    display: flex;
    justify-content: space-between;
    gap: 10px;
    padding: 4px 0;
    color: #57605D;
    font-size: 11px;
}

.sidebar-health-value {
    font-weight: 600;
}

.sidebar-health-value.good {
    color: #18794E;
}

.sidebar-health-value.bad {
    color: #B42318;
}

.sidebar-health-value.good::before,
.sidebar-health-value.bad::before {
    display: inline-block;
    width: 6px;
    height: 6px;
    margin-right: 5px;
    border-radius: 50%;
    background: currentColor;
    content: "";
}

[data-testid="stDataFrame"] {
    border: 1px solid #D5D9DE;
    border-radius: 8px;
    overflow: hidden;
}

[data-testid="stMetric"] {
    border: 1px solid #D5D9DE;
    border-radius: 8px;
    background: #FFFFFF;
    padding: 12px 14px;
}

div[data-baseweb="tab-list"] {
    gap: 12px;
}

button[data-baseweb="tab"] {
    color: #57605D;
}

.empty-state {
    background: #FFFFFF;
    border: 1px dashed #D5D9DE;
    border-radius: 8px;
    padding: 32px 24px;
    text-align: center;
    color: #737D79;
}

.empty-state-title {
    font-family: 'Inter', sans-serif;
    font-size: 16px;
    font-weight: 600;
    color: #202B27;
    margin-bottom: 4px;
}

@media (max-width: 900px) {
    .block-container {
        padding: 1rem 1rem 1.5rem;
    }
}
</style>
""",
        unsafe_allow_html=True,
    )


def render_page_header(page: str, approver: str) -> None:
    import html

    safe_page = html.escape(page)
    safe_approver = html.escape(approver or "Approver not set")
    words = [word for word in approver.split() if word]
    initials = "".join(word[0] for word in words[:2]).upper() or "?"
    st.markdown(
        f'<div class="topbar"><div>AutoETL&nbsp; / &nbsp;<strong>{safe_page}</strong></div>'
        f'<div class="topbar-user"><span class="user-avatar">{html.escape(initials)}</span>'
        f'<span>{safe_approver}</span></div></div>',
        unsafe_allow_html=True,
    )


def tag_html(source_type: str | None) -> str:
    key = (source_type or "").strip().lower()
    bg, fg, label = _SOURCE_STYLES.get(key, ("#F1F5F9", "#1E293B", (source_type or "unknown")))
    return (
        f'<span class="pill" style="background:{bg};color:{fg};">'
        f"{html.escape(label)}</span>"
    )


def status_badge_html(status: str | None) -> str:
    key = (status or "").strip().lower()
    bg, fg = _STATUS_STYLES.get(key, ("#F1F5F9", "#1E293B"))
    label = status_label(key)
    return (
        f'<span class="pill" style="background:{bg};color:{fg};">'
        f"{html.escape(label)}</span>"
    )
