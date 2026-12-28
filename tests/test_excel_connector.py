import pandas as pd

from src.connectors.excel_connector import content_hash, diff_frames, pick_key_column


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
