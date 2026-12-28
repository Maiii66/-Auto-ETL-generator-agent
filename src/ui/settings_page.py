from __future__ import annotations

import os

import streamlit as st

from src.ui.dashboard import render_connection_card
from src.ui.sources_page import (
    check_process,
    check_sandbox,
    check_source_db,
    check_warehouse,
)


def render_settings_page(approver: str) -> None:
    st.title("Settings")
    st.markdown(
        '<div class="section-subtitle">Review access, integration health, and the processes that power AutoETL.</div>',
        unsafe_allow_html=True,
    )

    left, right = st.columns(2)
    with left:
        st.subheader("Access and approvals")
        st.markdown(
            f"- **UI password gate:** {'Enabled' if os.getenv('UI_PASSWORD', '').strip() else 'Disabled'}\n"
            f"- **Current approver:** {approver or 'Not set'}\n"
            "- **Approval history:** Recorded in the warehouse audit database."
        )
        st.caption(
            "Set the approver name in the sidebar. It is attached to each approval or rejection."
        )
    with right:
        st.subheader("Configured services")
        st.markdown(
            "- Source PostgreSQL and warehouse PostgreSQL use the existing project configuration.\n"
            "- Credentials remain in environment configuration and are never shown here.\n"
            "- CSV uploads and connected Excel workbooks continue to use the existing watcher."
        )

    st.subheader("Live service health")
    health = [
        ("Source PostgreSQL", check_source_db()),
        ("Warehouse PostgreSQL", check_warehouse()),
        ("Docker sandbox", check_sandbox()),
        ("Worker", check_process("worker", "python -m src.worker", "Background pipeline worker")),
        (
            "Watcher",
            check_process(
                "watcher",
                "python -m src.watcher.run_watchers",
                "CSV, Excel, and Postgres watchers",
            ),
        ),
    ]
    for offset in range(0, len(health), 3):
        columns = st.columns(3)
        for column, (title, result) in zip(columns, health[offset : offset + 3]):
            with column:
                render_connection_card(title, result)

    st.subheader("Start required background services")
    st.code(
        "python -m src.worker\n"
        "python -m src.watcher.run_watchers\n"
        "docker build -t etl-sandbox docker\\sandbox",
        language="powershell",
    )
    st.caption(
        "The worker processes approved inbox items; watchers detect new source data; "
        "Docker isolates generated transformation code."
    )
