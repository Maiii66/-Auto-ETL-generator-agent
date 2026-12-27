"""Heartbeat files used by the Sources page to show live process status."""
from __future__ import annotations

import time
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def beat(name: str) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / f"heartbeat_{name}.txt").write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass


def age(name: str) -> float | None:
    try:
        value = float((DATA_DIR / f"heartbeat_{name}.txt").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return time.time() - value
