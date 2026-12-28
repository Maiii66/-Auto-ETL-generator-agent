from __future__ import annotations

from pathlib import Path

from src.filetypes import fingerprint_file, read_table, snapshot_file
from src.agents.profiler import find_mapping_entry


def test_snapshot_survives_original_deletion(tmp_path, monkeypatch):
    original = tmp_path / "app.csv"
    original.write_text("name,count\nA,1\n", encoding="utf-8")
    fingerprint = fingerprint_file(original)

    monkeypatch.setattr("src.filetypes.SNAPSHOT_ROOT", tmp_path / "snapshots")
    snapshot = snapshot_file(original, fingerprint)

    original.unlink()
    assert snapshot.exists()
    frame = read_table(snapshot)
    assert frame.to_dict(orient="records") == [{"name": "A", "count": "1"}]


def test_mapping_target_override_is_honored_when_allowed():
    mapping = find_mapping_entry(
        {
            "source_type": "csv",
            "object_name": "unknown.csv",
            "target_override": "sales.app_feedback",
        }
    )
    assert mapping is not None
    assert mapping["target_table"] == "sales.app_feedback"
