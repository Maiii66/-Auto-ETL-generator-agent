from __future__ import annotations

import html
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import text

from src.query.agent import ask
from src.config import get_warehouse_engine

_EXAMPLES = {
    "it": [
        "Who is working on Facebook and what is their role?",
        "How many people are on each application?",
        "Which applications have more than 5 people assigned?",
    ],
    "sales": [
        "Which five apps have the most installs?",
        "What is the average rating by category?",
        "What do users say about WhatsApp Messenger?",
    ],
    "general": [
        "Who works on Facebook and how many installs does it have?",
        "Which applications have the most people assigned and what are their ratings?",
        "What data is available?",
    ],
}


def _last_data_load() -> str:
    try:
        engine = get_warehouse_engine()
        with engine.connect() as connection:
            value = connection.execute(
                text(
                    "SELECT max(finished_at) FROM audit.runs WHERE status = 'loaded'"
                )
            ).scalar_one()
        engine.dispose()
        if value is None:
            return "never"
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        finish = value if value.tzinfo else value.replace(tzinfo=datetime.timezone.utc)
        seconds = max(0, int((now - finish).total_seconds()))
        if seconds < 60:
            return "just now"
        if seconds < 3600:
            minutes = seconds // 60
            return f"{minutes} min ago"
        if seconds < 86400:
            hours = seconds // 3600
            return f"{hours} hours ago"
        days = seconds // 86400
        return f"{days} days ago"
    except Exception:
        return "unknown"


def _show_result(result: dict[str, Any]) -> None:
    if not result["ok"]:
        st.markdown(
            '<div style="border:1px solid #D97706;border-radius:8px;padding:12px 16px;'
            'background:#FFFBEB;color:#92400E;">'
            + html.escape(str(result["error"] or "The question could not be answered."))
            + "</div>",
            unsafe_allow_html=True,
        )
        if result.get("sql"):
            with st.expander("SQL used"):
                st.code(result["sql"], language="sql")
        return

    summary = html.escape(str(result["summary"]))
    st.markdown(
        f'<div style="border:1px solid #16A34A;border-radius:8px;padding:12px 16px;'
        f'background:#F0FDF4;color:#14532D;">{summary}</div>',
        unsafe_allow_html=True,
    )
    frame = pd.DataFrame(result["rows"], columns=result["columns"])
    st.dataframe(frame, width="stretch")
    rows_metric, time_metric = st.columns(2)
    rows_metric.metric("Rows", result["row_count"])
    time_metric.metric("Time", f"{result['duration_ms'] / 1000:.2f} s")
    with st.expander("SQL used"):
        st.code(result["sql"], language="sql")


def render_ask_page() -> None:
    st.title("Ask data")
    department = st.radio(
        "Department",
        options=["it", "sales", "general"],
        format_func=lambda value: (
            "IT team"
            if value == "it"
            else "Sales team"
            if value == "sales"
            else "General (all departments)"
        ),
        horizontal=True,
        key="ask_data_department",
    )
    if department == "it":
        st.caption(
            "The IT reader can see core.*, it.assignments, and "
            "it.employees_masked (contact details are masked)."
        )
    elif department == "sales":
        st.caption("The Sales reader can see core.* and sales.*.")
    else:
        st.caption(
            "The General reader can see core.*, sales.*, it.assignments, and "
            "it.employees_masked (raw personal data stays hidden)."
        )
    st.caption(f"Last data load: {_last_data_load()}")

    for index, (column, example) in enumerate(zip(st.columns(3), _EXAMPLES[department])):
        with column:
            if st.button(example, key=f"ask_example_{department}_{index}"):
                st.session_state["ask_data_question"] = example
                st.rerun()

    question = st.text_area(
        "Ask a question about your department's data",
        max_chars=500,
        key="ask_data_question",
    )
    if st.button("Ask", type="primary"):
        if not question.strip():
            st.error("Enter a question between 1 and 500 characters.")
        else:
            with st.spinner("Querying the warehouse..."):
                result = ask(department, question)
            history = st.session_state.get("ask_data_history", [])
            history.append({"department": department, "question": question.strip()})
            st.session_state["ask_data_history"] = history[-5:]
            _show_result(result)

    history = st.session_state.get("ask_data_history", [])
    if history:
        st.caption("Recent questions")
        for item in reversed(history):
            label = "IT" if item["department"] == "it" else "Sales"
            st.write(f"{label}: {item['question']}")
