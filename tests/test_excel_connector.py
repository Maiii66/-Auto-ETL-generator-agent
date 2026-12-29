import os

import pandas as pd

from src.agents.profiler import load_source_dataframe
from src.connectors import excel_connector
from src.connectors.excel_connector import (
    check_all,
    content_hash,
    diff_frames,
    pick_key_column,
)


def test_pick_key_column_prefers_unique_id():
    frame = pd.DataFrame({"app_name": ["A", "B"], "app_id": [1, 2]})
    assert pick_key_column(frame) == "app_id"


def test_content_hash_is_stable_for_same_dataframe():
    frame = pd.DataFrame({"app_id": [1, 2], "name": ["A", "B"]})
    assert content_hash(frame) == content_hash(frame.copy())


def test_diff_frames_added_changed_removed_and_cell_address():
    old = pd.DataFrame({"app_id": [1, 2], "name": ["A", "B"], "rating": [4, 3]})
    new = pd.DataFrame({"app_id": [1, 3], "name": ["A", "C"], "rating": [5, 4]})

    diff = diff_frames(old, new, "app_id")

    assert diff["key_mode"] == "key"
    assert diff["summary"]["added"] == 1
    assert diff["summary"]["removed"] == 1
    assert any(change["cell"] == "C2" for change in diff["changes"])


def test_diff_frames_duplicate_key_falls_back_to_row_position():
    old = pd.DataFrame({"app_id": [1, 1], "name": ["A", "B"]})
    new = pd.DataFrame({"app_id": [1, 1], "name": ["A", "C"]})

    diff = diff_frames(old, new, "app_id")

    assert diff["key_mode"] == "row_position"
    assert diff["summary"]["changed"] == 1


def test_diff_frames_reports_changed_header():
    old = pd.DataFrame({"app_id": [1], "old_name": ["A"]})
    new = pd.DataFrame({"app_id": [1], "new_name": ["A"]})

    diff = diff_frames(old, new, "app_id")

    assert diff["columns_added"] == ["new_name"]
    assert diff["columns_removed"] == ["old_name"]


def test_connected_workbook_change_notifies_once_with_cell_diff(
    tmp_path,
    monkeypatch,
):
    workbook = tmp_path / "hr.xlsx"
    original = pd.DataFrame({"emp_id": ["1"], "display_name": ["Before"]})
    original.to_excel(workbook, sheet_name="employees", index=False)
    initial_mtime = workbook.stat().st_mtime
    state = {
        "id": 7,
        "name": "hr",
        "path": str(workbook),
        "sheet_name": "employees",
        "target_table": "it.employees",
        "key_column": "emp_id",
        "active": True,
        "last_content_hash": content_hash(original),
        "last_mtime": initial_mtime,
    }
    snapshot_dir = tmp_path / "snapshots"
    snapshot_dir.mkdir()
    original.to_csv(
        snapshot_dir / "source_7.csv",
        index=False,
        encoding="utf-8",
    )
    notifications = []

    class MemoryConnection:
        def execute(self, _statement, params=None):
            if params and "digest" in params:
                state["last_content_hash"] = params["digest"]
                state["last_mtime"] = params["mtime"]

    class Transaction:
        def __enter__(self):
            return MemoryConnection()

        def __exit__(self, *_args):
            return False

    class MemoryEngine:
        def begin(self):
            return Transaction()

        def dispose(self):
            return None

    monkeypatch.setattr(excel_connector, "list_sources", lambda: [dict(state)])
    monkeypatch.setattr(
        excel_connector, "get_warehouse_engine", lambda: MemoryEngine()
    )
    monkeypatch.setattr(
        excel_connector,
        "create_notification",
        lambda **notification: notifications.append(notification) or True,
    )
    monkeypatch.setattr(excel_connector, "EXCEL_SNAPSHOTS", snapshot_dir)
    monkeypatch.setattr(excel_connector, "EXCEL_VERSIONS", tmp_path / "versions")

    changed = pd.DataFrame({"emp_id": ["1"], "display_name": ["After"]})
    changed.to_excel(workbook, sheet_name="employees", index=False)
    edited_mtime = initial_mtime + 5
    os.utime(workbook, (edited_mtime, edited_mtime))

    first_check = check_all()

    assert first_check[0]["state"] == "changed"
    assert len(notifications) == 1
    details = notifications[0]["details"]
    assert details["kind"] == "connected_excel"
    assert details["changes"] == [
        {
            "type": "changed",
            "key": "1",
            "row": 2,
            "column": "display_name",
            "cell": "B2",
            "old": "Before",
            "new": "After",
        }
    ]

    changed.to_excel(workbook, sheet_name="employees", index=False)
    saved_mtime = edited_mtime + 5
    os.utime(workbook, (saved_mtime, saved_mtime))

    second_check = check_all()

    assert second_check[0]["state"] == "unchanged"
    assert len(notifications) == 1


def test_connected_excel_snapshot_load_uses_workbook_sheet(tmp_path):
    workbook = tmp_path / "hr.xlsx"
    pd.DataFrame({"emp_id": ["1"]}).to_excel(
        workbook, sheet_name="employees", index=False
    )

    frame = load_source_dataframe(
        {
            "source_type": "excel",
            "object_name": "hr.xlsx / employees",
            "details": {
                "version_file": str(workbook),
                "sheet": "employees",
            },
        }
    )

    assert frame.to_dict(orient="records") == [{"emp_id": "1"}]
