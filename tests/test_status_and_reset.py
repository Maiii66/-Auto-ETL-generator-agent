from __future__ import annotations

from scripts import reset_demo
from src.ui.styles import STATUS_LABELS, status_label


def test_status_label_mapping_covers_common_written_statuses():
    statuses = {
        "new",
        "started",
        "profiling",
        "profiled",
        "coding",
        "coded",
        "healing",
        "sandbox_failed",
        "processing",
        "awaiting_approval",
        "loaded",
        "rejected",
        "failed",
        "needs_help",
        "load_failed",
    }
    assert statuses <= set(STATUS_LABELS)
    assert status_label("needs_help") == "Needs help"
    assert status_label("load_failed") == "Load failed"


def test_reset_refuses_without_confirmation(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "NO")
    assert reset_demo.main([]) == 2
