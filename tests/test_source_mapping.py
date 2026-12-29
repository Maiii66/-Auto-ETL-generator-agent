from __future__ import annotations

import pytest

from src.agents.profiler import find_mapping_entry
from src.config import postgres_source_enabled
from src.ui import sources_page


@pytest.mark.parametrize(
    ("filename", "source_type", "target_table"),
    [
        ("applications.csv", "csv", "core.applications"),
        ("employees.csv", "csv", "it.employees"),
        ("assignments.csv", "csv", "it.assignments"),
        ("employees_2.xlsx", "excel", "it.employees"),
    ],
)
def test_file_source_mappings(filename, source_type, target_table):
    mapping = find_mapping_entry(
        {"source_type": source_type, "object_name": filename}
    )

    assert mapping is not None
    assert mapping["target_table"] == target_table


def test_connected_excel_uses_target_specific_mapping_metadata():
    mapping = find_mapping_entry(
        {
            "source_type": "excel",
            "object_name": "hr.xlsx / employees",
            "details": {"target_table": "it.employees"},
        }
    )

    assert mapping is not None
    assert mapping["target_table"] == "it.employees"
    assert mapping["key_columns"] == ["employee_id"]


@pytest.mark.parametrize("value", ["1", "true", "yes", " True "])
def test_postgres_source_flag_accepts_only_enabled_spellings(monkeypatch, value):
    monkeypatch.setenv("ENABLE_POSTGRES_SOURCE", value)

    assert postgres_source_enabled()


@pytest.mark.parametrize("value", ["", "false", "no", "on", "0"])
def test_postgres_source_flag_is_off_by_default_and_for_other_values(monkeypatch, value):
    monkeypatch.setenv("ENABLE_POSTGRES_SOURCE", value)

    assert not postgres_source_enabled()


def test_upload_order_follows_mapping_load_order():
    uploads = [
        {"name": "assignments.csv", "target_table": "it.assignments"},
        {"name": "feedback.csv", "target_table": "sales.app_feedback"},
        {"name": "employees.csv", "target_table": "it.employees"},
        {"name": "applications.csv", "target_table": "core.applications"},
        {"name": "performance.csv", "target_table": "sales.app_performance"},
    ]

    ordered = sources_page.order_uploads_by_load_order(
        uploads,
        [
            "core.applications",
            "it.employees",
            "it.assignments",
            "sales.app_performance",
            "sales.app_feedback",
        ],
    )

    assert [item["name"] for item in ordered] == [
        "applications.csv",
        "employees.csv",
        "assignments.csv",
        "performance.csv",
        "feedback.csv",
    ]


def test_postgres_sources_tab_and_connection_card_are_hidden_when_disabled(
    monkeypatch,
):
    monkeypatch.setenv("ENABLE_POSTGRES_SOURCE", "false")
    monkeypatch.setattr(
        sources_page,
        "check_source_db",
        lambda: (_ for _ in ()).throw(AssertionError("source DB was checked")),
    )
    monkeypatch.setattr(sources_page, "check_warehouse", lambda: {"ok": True})
    monkeypatch.setattr(sources_page, "check_sandbox", lambda: {"ok": True})
    monkeypatch.setattr(
        sources_page,
        "check_process",
        lambda *args: {"ok": True},
    )

    assert "Postgres source" not in sources_page._source_tab_labels()
    assert all(
    "Source Postgres" not in label
    for label, _ in sources_page._connection_services()
)