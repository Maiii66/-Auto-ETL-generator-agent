from __future__ import annotations

import threading
import time

from src.connectors.excel_connector import check_all


def run_excel_watcher(stop_event: threading.Event, interval_seconds: int = 5) -> None:
    while not stop_event.is_set():
        try:
            check_all()
        except Exception as exc:
            print(f"ERROR checking connected Excel workbooks: {type(exc).__name__}: {exc}")
        for _ in range(max(1, interval_seconds * 10)):
            if stop_event.is_set():
                break
            time.sleep(0.1)
