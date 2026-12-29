from __future__ import annotations

from pathlib import Path

import pytest

from src.config import get_source_admin_engine, get_warehouse_engine
from src.filetypes import fingerprint_file, read_table, snapshot_file
from src.agents.profiler import find_mapping_entry
from src.pipeline import run_pipeline


def test_warehouse_engine_encodes_special_characters_in_password(monkeypatch):
    password = "p@ss:/word"
    monkeypatch.setenv("LOADER_PASSWORD", password)
    monkeypatch.setenv("WAREHOUSE_HOST", "warehouse.example")
    monkeypatch.setenv("WAREHOUSE_PORT", "5544")
    monkeypatch.setenv("WAREHOUSE_DB", "demo")

    engine = get_warehouse_engine()
    try:
        assert engine.url.password == password
        assert (engine.url.host, engine.url.port, engine.url.database) == (
            "warehouse.example",
            5544,
            "demo",
        )
    finally:
        engine.dispose()


def test_source_admin_engine_reuses_source_password_for_same_role(monkeypatch):
    monkeypatch.setenv("SOURCE_DB_USER", "source_user")
    monkeypatch.setenv("SOURCE_ADMIN_USER", "source_user")
    monkeypatch.setenv("SOURCE_DB_PASSWORD", "source-pass")
    monkeypatch.delenv("SOURCE_ADMIN_PASSWORD", raising=False)

    engine = get_source_admin_engine()
    try:
        assert engine.url.username == "source_user"
        assert engine.url.password == "source-pass"
    finally:
        engine.dispose()


@pytest.mark.parametrize("max_attempts", [0, 4])
def test_pipeline_rejects_self_healing_attempts_outside_limit(max_attempts):
    with pytest.raises(ValueError, match="between 1 and 3"):
        run_pipeline(run_id=-1, max_attempts=max_attempts)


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
