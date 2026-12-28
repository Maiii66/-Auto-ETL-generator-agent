from __future__ import annotations

import html
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import text

from src.query.agent import ask
from src.config import get_warehouse_engine
from src.ui.db import query_log_columns, query_log_schema_warnings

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
    engine = None
    try:
        engine = get_warehouse_engine()
        with engine.connect() as connection:
            value = connection.execute(
                text(
                    "SELECT max(finished_at) FROM audit.runs WHERE status = 'loaded'"
                )
            ).scalar_one()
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
    except Exception as exc:
        detail = str(exc).splitlines()[0][:180]
        return f"unavailable ({type(exc).__name__}: {detail})"
    finally:
        if engine is not None:
            engine.dispose()


def _query_history() -> list[dict[str, Any]]:
    engine = get_warehouse_engine()
    try:
        available = set(query_log_columns())
        selected = ["department", "question", "sql_used", "row_count", "created_at"]
        selected.extend(
            column
            for column in ("ok", "error", "duration_ms", "attempts")
            if column in available
        )
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    f"SELECT {', '.join(selected)} FROM audit.query_log "
                    "ORDER BY created_at DESC, id DESC LIMIT 10"
                )
            ).mappings().all()
        return [dict(row) for row in rows]
    finally:
        engine.dispose()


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
    result_tab, chart_tab = st.tabs(["Results", "Chart"])
    with result_tab:
        st.dataframe(frame, width="stretch")
    numeric_columns = list(frame.select_dtypes(include="number").columns)
    with chart_tab:
        if len(frame) > 1 and numeric_columns:
            chart_data = frame.head(50)
            st.bar_chart(
                chart_data,
                x=None if frame.columns[0] in numeric_columns else frame.columns[0],
                y=numeric_columns,
            )
        else:
            st.info("A chart is available when the query returns multiple rows and numeric columns.")
    rows_metric, time_metric = st.columns(2)
    rows_metric.metric("Rows", result["row_count"])
    time_metric.metric("Time", f"{result['duration_ms'] / 1000:.2f} s")
    with st.expander("SQL used"):
        st.code(result["sql"], language="sql")


def render_ask_page() -> None:
    st.title("Ask Your Data")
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
    last_load = _last_data_load()
    st.caption(f"Last data load: {last_load}")
    if last_load.startswith("unavailable"):
        st.warning(f"Could not read the last warehouse load: {last_load}")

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
            st.session_state["ask_data_result"] = result
            history = st.session_state.get("ask_data_history", [])
            history.append({"department": department, "question": question.strip()})
            st.session_state["ask_data_history"] = history[-5:]
    saved_result = st.session_state.get("ask_data_result")
    if isinstance(saved_result, dict) and saved_result.get("department") == department:
        _show_result(saved_result)

    history = st.session_state.get("ask_data_history", [])
    if history:
        st.caption("Recent questions")
        for item in reversed(history):
            label = "IT" if item["department"] == "it" else "Sales"
            st.write(f"{label}: {item['question']}")

    st.subheader("Recent query history")
    try:
        for warning in query_log_schema_warnings():
            st.warning(warning)
        query_history = _query_history()
    except Exception as exc:
        st.error(f"Could not load query history: {type(exc).__name__}: {str(exc).splitlines()[0][:240]}")
    else:
        if query_history:
            st.dataframe(query_history, width="stretch", hide_index=True)
        else:
            st.info("No query history has been recorded yet.")
