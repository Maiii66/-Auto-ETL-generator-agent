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
@import url('https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&family=Source+Code+Pro:wght@400;500&display=swap');

html, body, [class*="css"] {
    font-family: 'Instrument Sans', sans-serif;
}

.stApp {
    background-color: #F9FAFB;
}

h1, h2, h3, h4, h5, h6,
[data-testid="stHeader"] *,
.brand-title {
    font-family: 'Plus Jakarta Sans', sans-serif;
}

.block-container {
    max-width: 1024px;
    padding-top: 2rem;
    padding-bottom: 2rem;
}

[data-testid="stVerticalBlockBorderWrapper"] {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    box-shadow: none;
}

[data-testid="stVerticalBlockBorderWrapper"] > div {
    border-radius: 8px;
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
    font-family: 'Source Code Pro', monospace;
    font-size: 13px;
    color: #334155;
}

.meta-label {
    font-size: 12px;
    color: #64748B;
    margin-bottom: 2px;
}

.card-title {
    font-family: 'Plus Jakarta Sans', sans-serif;
    font-size: 17px;
    font-weight: 700;
    color: #0F172A;
    margin: 2px 0 0 0;
    line-height: 1.3;
}

.card-subtle {
    font-size: 13px;
    color: #64748B;
    margin-top: 2px;
}

.section-subtitle {
    color: #475569;
    font-size: 15px;
    margin-top: -0.5rem;
    margin-bottom: 1.25rem;
}

div.stButton > button[kind="primary"],
div.stButton > button[data-testid="stBaseButton-primary"] {
    background-color: #15803D;
    color: #FFFFFF;
    border: 1px solid #15803D;
    border-radius: 6px;
    font-weight: 600;
}

div.stButton > button[kind="primary"]:hover,
div.stButton > button[data-testid="stBaseButton-primary"]:hover {
    background-color: #166534;
    border-color: #166534;
    color: #FFFFFF;
}

div.stButton > button[kind="secondary"],
div.stButton > button[data-testid="stBaseButton-secondary"] {
    border-radius: 6px;
    font-weight: 600;
}

section[data-testid="stSidebar"] {
    border-right: 1px solid #E2E8F0;
    background-color: #FFFFFF;
}

section[data-testid="stSidebar"] .brand-title {
    font-size: 20px;
    font-weight: 800;
    color: #14532D;
    margin-bottom: 0.25rem;
}

.empty-state {
    background: #FFFFFF;
    border: 1px dashed #CBD5E1;
    border-radius: 8px;
    padding: 32px 24px;
    text-align: center;
    color: #64748B;
}

.empty-state-title {
    font-family: 'Plus Jakarta Sans', sans-serif;
    font-size: 16px;
    font-weight: 600;
    color: #334155;
    margin-bottom: 4px;
}
</style>
""",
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
