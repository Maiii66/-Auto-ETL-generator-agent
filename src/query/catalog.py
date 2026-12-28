from __future__ import annotations

from typing import Any

from sqlalchemy import text

from src.config import get_reader_engine

_CATALOG_SQL = text(
    """
    SELECT
        c.table_schema,
        c.table_name,
        c.column_name,
        c.data_type,
        c.ordinal_position,
        pg_catalog.obj_description(cls.oid, 'pg_class') AS table_comment,
        pg_catalog.col_description(cls.oid, c.ordinal_position) AS column_comment
    FROM information_schema.columns AS c
    JOIN information_schema.tables AS t
      ON t.table_schema = c.table_schema
     AND t.table_name = c.table_name
    JOIN pg_catalog.pg_namespace AS ns
      ON ns.nspname = c.table_schema
    JOIN pg_catalog.pg_class AS cls
      ON cls.relnamespace = ns.oid
     AND cls.relname = c.table_name
    WHERE t.table_type IN ('BASE TABLE', 'VIEW')
      AND c.table_schema NOT IN ('information_schema', 'pg_catalog')
      AND pg_catalog.has_table_privilege(cls.oid, 'SELECT')
    ORDER BY c.table_schema, c.table_name, c.ordinal_position
    """
)


def build_catalog(department: str) -> dict[str, Any]:
    engine = get_reader_engine(department)
    try:
        with engine.connect() as connection:
            rows = connection.execute(_CATALOG_SQL).mappings().all()
    finally:
        engine.dispose()

    tables: dict[str, dict[str, Any]] = {}
    for row in rows:
        table_name = f"{row['table_schema']}.{row['table_name']}".lower()
        table = tables.setdefault(
            table_name,
            {
                "comment": row["table_comment"],
                "columns": [],
            },
        )
        table["columns"].append(
            {
                "name": row["column_name"],
                "type": row["data_type"],
                "comment": row["column_comment"],
            }
        )

    description: list[str] = []
    for table_name, table in tables.items():
        description.append(f"Table {table_name}: {table['comment'] or 'No table comment.'}")
        for column in table["columns"]:
            comment = f"; column comment: {column['comment']}" if column["comment"] else ""
            description.append(f"  {column['name']} ({column['type']}){comment}")

    return {
        "allowed_tables": set(tables),
        "text": "\n".join(description),
    }
