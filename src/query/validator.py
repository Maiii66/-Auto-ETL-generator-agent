from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

import sqlglot
from sqlglot import exp

_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")


def _strip_comments(sql: str) -> str:
    output: list[str] = []
    index = 0
    while index < len(sql):
        char = sql[index]

        if char == "'":
            output.append(char)
            index += 1
            while index < len(sql):
                current = sql[index]
                output.append(current)
                index += 1
                if current == "\\" and index < len(sql):
                    output.append(sql[index])
                    index += 1
                elif current == "'":
                    if index < len(sql) and sql[index] == "'":
                        output.append(sql[index])
                        index += 1
                    else:
                        break
            continue

        if char == '"':
            output.append(char)
            index += 1
            while index < len(sql):
                current = sql[index]
                output.append(current)
                index += 1
                if current == '"':
                    if index < len(sql) and sql[index] == '"':
                        output.append(sql[index])
                        index += 1
                    else:
                        break
            continue

        if char == "$":
            match = _DOLLAR_TAG.match(sql, index)
            if match:
                tag = match.group(0)
                end = sql.find(tag, match.end())
                if end >= 0:
                    finish = end + len(tag)
                    output.append(sql[index:finish])
                    index = finish
                    continue

        if sql.startswith("--", index):
            newline = sql.find("\n", index + 2)
            if newline < 0:
                output.append(" " * (len(sql) - index))
                break
            output.append(" " * (newline - index))
            output.append("\n")
            index = newline + 1
            continue

        if sql.startswith("/*", index):
            start = index
            index += 2
            depth = 1
            while index < len(sql) and depth:
                if sql.startswith("/*", index):
                    depth += 1
                    index += 2
                elif sql.startswith("*/", index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
            if depth:
                raise ValueError("Unterminated SQL comment")
            comment = sql[start:index]
            output.append("".join("\n" if char == "\n" else " " for char in comment))
            continue

        output.append(char)
        index += 1
    return "".join(output)


def _function_name(function: exp.Func) -> str:
    names = [function.name, function.sql_name()]
    return next((name.lower() for name in names if name), "")


def _limit_value(limit: exp.Expression) -> Decimal | None:
    value = limit.args.get("expression")
    if not isinstance(value, exp.Literal) or value.is_string:
        return None
    try:
        return Decimal(str(value.this))
    except InvalidOperation:
        return None


def validate_sql(
    sql: str,
    allowed_tables: set[str],
    max_rows: int = 500,
    default_limit: int = 100,
) -> tuple[bool, str, str | None]:
    try:
        clean_input = _strip_comments(sql)
    except ValueError as exc:
        return False, "", str(exc)

    try:
        statements = [statement for statement in sqlglot.parse(clean_input, read="postgres") if statement]
    except sqlglot.errors.ParseError:
        return False, "", "Invalid SQL statement"
    if len(statements) != 1:
        return False, "", "Only one statement is allowed"

    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        return False, "", "Only SELECT queries are allowed"

    forbidden_names = (
        "Insert",
        "Update",
        "Delete",
        "Drop",
        "Create",
        "Alter",
        "Command",
        "Set",
        "Into",
        "Lock",
    )
    forbidden_types = tuple(
        node_type
        for name in forbidden_names
        if isinstance((node_type := getattr(exp, name, None)), type)
    )
    if forbidden_types and any(isinstance(node, forbidden_types) for node in tree.walk()):
        return False, "", "Only read-only SELECT queries are allowed"

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    allowed = {table.lower() for table in allowed_tables}
    for table in tree.find_all(exp.Table):
        schema = table.db.lower()
        name = table.name.lower()
        if not schema and name in cte_names:
            continue
        offending = f"{schema}.{name}" if schema else name
        if not schema:
            return False, "", f"Table '{offending}' must be schema-qualified"
        if table.catalog or f"{schema}.{name}" not in allowed:
            return False, "", f"Table '{offending}' is not available to this department"

    denied_names = {"dblink", "set_config", "current_setting", "copy", "version"}
    for function in tree.find_all(exp.Func):
        name = _function_name(function)
        if name.startswith(("pg_", "lo_", "txid_")) or name in denied_names:
            return False, "", f"Function '{name}' is not allowed"

    safe_default = min(max(default_limit, 0), max_rows)
    if tree.args.get("limit") is None:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(safe_default)))

    for limit in tree.find_all(exp.Limit):
        value = _limit_value(limit)
        if value is not None and value < 0:
            return False, "", "LIMIT cannot be negative"
        if value is None or value > max_rows:
            limit.set("expression", exp.Literal.number(max_rows))

    return True, tree.sql(dialect="postgres"), None
