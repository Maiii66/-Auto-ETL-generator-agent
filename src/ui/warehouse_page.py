from __future__ import annotations

import pandas as pd
import streamlit as st
from sqlalchemy import text

from src.config import get_warehouse_engine


def _warehouse_tables() -> list[tuple[str, str]]:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT table_schema, table_name
                    FROM information_schema.tables
                    WHERE table_type = 'BASE TABLE'
                      AND table_schema NOT IN ('pg_catalog', 'information_schema')
                    ORDER BY table_schema, table_name
                    """
                )
            ).all()
        return [(str(row[0]), str(row[1])) for row in rows]
    finally:
        engine.dispose()


def _table_details(schema: str, table: str) -> tuple[int, list[dict[str, object]], pd.DataFrame]:
    engine = get_warehouse_engine()
    try:
        quote = engine.dialect.identifier_preparer.quote
        qualified_name = f"{quote(schema)}.{quote(table)}"
        with engine.connect() as connection:
            row_count = int(
                connection.execute(text(f"SELECT COUNT(*) FROM {qualified_name}")).scalar_one()
            )
            columns = connection.execute(
                text(
                    """
                    SELECT column_name, data_type, is_nullable, ordinal_position
                    FROM information_schema.columns
                    WHERE table_schema = :schema AND table_name = :table
                    ORDER BY ordinal_position
                    """
                ),
                {"schema": schema, "table": table},
            ).mappings().all()
            preview = pd.read_sql_query(
                text(f"SELECT * FROM {qualified_name} LIMIT 100"),
                connection,
            )
        return row_count, [dict(column) for column in columns], preview
    finally:
        engine.dispose()


def _load_history() -> list[dict[str, object]]:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT r.id AS run_id, n.source_type, n.source_name, n.object_name,
                           r.rows_loaded, r.quarantined, r.finished_at
                    FROM audit.runs r
                    JOIN audit.notifications n ON n.id = r.notification_id
                    WHERE r.status = 'loaded'
                    ORDER BY r.finished_at DESC NULLS LAST, r.id DESC
                    LIMIT 100
                    """
                )
            ).mappings().all()
        return [dict(row) for row in rows]
    finally:
        engine.dispose()


def render_warehouse_page() -> None:
    st.title("Data Warehouse")
    st.markdown(
        '<div class="section-subtitle">Browse live PostgreSQL schemas, tables, columns, and successful load history.</div>',
        unsafe_allow_html=True,
    )

    try:
        tables = _warehouse_tables()
    except Exception as exc:
        st.error(f"Could not inspect the warehouse: {type(exc).__name__}: {str(exc).splitlines()[0][:240]}")
        return

    if not tables:
        st.info("The connected warehouse has no visible tables.")
    else:
        selected = st.selectbox(
            "Warehouse table",
            tables,
            format_func=lambda item: f"{item[0]}.{item[1]}",
            key="warehouse_table",
        )
        try:
            row_count, columns, preview = _table_details(*selected)
        except Exception as exc:
            st.error(
                f"Could not read {selected[0]}.{selected[1]}: "
                f"{type(exc).__name__}: {str(exc).splitlines()[0][:240]}"
            )
        else:
            st.metric(f"Rows in {selected[0]}.{selected[1]}", f"{row_count:,}")
            st.subheader("Columns")
            st.dataframe(columns, width="stretch", hide_index=True)
            st.subheader("Data preview")
            if preview.empty:
                st.info("This table currently contains no rows.")
            else:
                st.dataframe(preview, width="stretch", hide_index=True)
            st.caption(f"Showing up to 100 live rows from {selected[0]}.{selected[1]}.")

    st.subheader("Successful load history")
    try:
        history = _load_history()
    except Exception as exc:
        st.error(f"Could not load warehouse history: {type(exc).__name__}: {str(exc).splitlines()[0][:240]}")
        return
    if history:
        st.dataframe(history, width="stretch", hide_index=True)
    else:
        st.info("No successful warehouse loads have been recorded.")
