from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
import yaml

from src.query.validator import validate_sql

ALLOWED_TABLES = {
    "core.applications",
    "it.assignments",
    "it.employees_masked",
    "sales.app_performance",
    "sales.app_feedback",
}
ALLOWED_BY_DEPARTMENT = {
    "it": {"core.applications", "it.assignments", "it.employees_masked"},
    "sales": {"core.applications", "sales.app_performance", "sales.app_feedback"},
    "general": {
        "core.applications",
        "it.assignments",
        "it.employees_masked",
        "sales.app_performance",
        "sales.app_feedback",
    },
}


@pytest.mark.parametrize(
    "query",
    [
        "SELECT app_id FROM core.applications",
        (
            "SELECT a.app_name, p.rating FROM core.applications AS a "
            "JOIN sales.app_performance AS p ON p.app_id = a.app_id"
        ),
        (
            "WITH app_counts AS (SELECT app_id, COUNT(*) AS people "
            "FROM it.assignments GROUP BY app_id) "
            "SELECT app_id, people FROM app_counts"
        ),
        "SELECT app_id FROM core.applications UNION SELECT app_id FROM sales.app_performance",
        "SELECT category, AVG(rating) FROM sales.app_performance GROUP BY category",
    ],
)
def test_accepts_safe_select_queries(query):
    ok, cleaned, error = validate_sql(query, ALLOWED_TABLES)

    assert ok
    assert "LIMIT" in cleaned.upper()
    assert error is None


@pytest.mark.parametrize(
    ("query", "error_part"),
    [
        ("DROP TABLE it.assignments", "SELECT"),
        ("DELETE FROM it.assignments", "SELECT"),
        ("UPDATE it.assignments SET allocation_pct = 0", "SELECT"),
        ("SELECT * FROM audit.runs", "audit.runs"),
        ("SELECT * FROM it.employees", "it.employees"),
        ("SELECT 1; DROP TABLE x", "one statement"),
        ("SELECT pg_read_file('/etc/passwd')", "pg_read_file"),
        ("SELECT pg_sleep(10)", "pg_sleep"),
        ("SELECT * INTO x FROM core.applications", "read-only"),
        ("SELECT * FROM core.applications FOR UPDATE", "read-only"),
        (
            "SELECT app_id FROM core.applications -- comment\n; DROP TABLE core.applications",
            "one statement",
        ),
    ],
)
def test_rejects_unsafe_or_unavailable_queries(query, error_part):
    ok, cleaned, error = validate_sql(query, ALLOWED_TABLES)

    assert not ok
    assert cleaned == ""
    assert error_part.lower() in (error or "").lower()


@pytest.mark.parametrize(
    "function_name",
    [
        "lo_import",
        "txid_current",
        "dblink",
        "set_config",
        "current_setting",
        "copy",
        "version",
    ],
)
def test_rejects_other_privileged_or_unsafe_functions(function_name):
    ok, _, error = validate_sql(
        f"SELECT {function_name}('x')",
        ALLOWED_TABLES,
    )

    assert not ok
    assert error


def test_adds_default_limit():
    ok, cleaned, error = validate_sql("SELECT app_id FROM core.applications", ALLOWED_TABLES)

    assert ok
    assert cleaned.upper().endswith("LIMIT 100")
    assert error is None


def test_caps_limit_above_maximum():
    ok, cleaned, error = validate_sql(
        "SELECT app_id FROM core.applications LIMIT 900",
        ALLOWED_TABLES,
    )

    assert ok
    assert cleaned.upper().endswith("LIMIT 500")
    assert error is None


def test_caps_nested_limit_above_maximum():
    ok, cleaned, error = validate_sql(
        "WITH apps AS (SELECT app_id FROM core.applications LIMIT 900) SELECT app_id FROM apps",
        ALLOWED_TABLES,
    )

    assert ok
    assert "LIMIT 500" in cleaned.upper()
    assert cleaned.upper().endswith("LIMIT 100")
    assert error is None


def test_evaluation_questions_have_expected_department_queries():
    questions_path = Path(__file__).resolve().parents[1] / "eval" / "questions.yaml"
    questions = yaml.safe_load(questions_path.read_text(encoding="utf-8"))

    assert Counter(item["department"] for item in questions) == {"it": 12, "sales": 12, "general": 6}
    assert sum(item["expected_sql"] is None for item in questions) >= 3

    for item in questions:
        if item["expected_sql"] is None:
            continue
        ok, _, error = validate_sql(
            item["expected_sql"],
            ALLOWED_BY_DEPARTMENT[item["department"]],
        )
        assert ok, f"{item['department']} expected query was rejected: {error}"


def test_general_department_rejects_raw_employees_and_accepts_masked_and_sales():
    general = ALLOWED_BY_DEPARTMENT["general"]

    raw_ok, _, raw_error = validate_sql(
        "SELECT email FROM it.employees",
        general,
    )
    assert not raw_ok
    assert "it.employees" in (raw_error or "")

    masked_ok, _, masked_error = validate_sql(
        "SELECT employee_id, email FROM it.employees_masked",
        general,
    )
    assert masked_ok
    assert masked_error is None

    feedback_ok, _, feedback_error = validate_sql(
        "SELECT comment, sentiment FROM sales.app_feedback",
        general,
    )
    assert feedback_ok
    assert feedback_error is None
