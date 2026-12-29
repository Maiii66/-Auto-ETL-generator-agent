"""Run file and Postgres watchers together."""
from __future__ import annotations

import logging
import signal
import threading
import time

from src.config import INCOMING_DIR, postgres_source_enabled
from src.heartbeat import beat
from src.watcher.csv_watcher import start_csv_watcher
from src.watcher.pg_watcher import DEFAULT_INTERVAL_SECONDS, DEFAULT_TABLES, run_pg_watcher
from src.watcher.excel_watcher import run_excel_watcher


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    stop_event = threading.Event()

    def _handle_stop(signum, frame):  # type: ignore[no-untyped-def]
        print("Stop requested, shutting down watchers...")
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    # SIGTERM may not exist on all Windows setups, but guard anyway.
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_stop)

    print(f"Incoming file folder: {INCOMING_DIR}")
    print(f"Poll interval: {DEFAULT_INTERVAL_SECONDS} seconds")

    observer = start_csv_watcher()
    pg_thread: threading.Thread | None = None
    if postgres_source_enabled():
        print(f"Postgres tables polled: {DEFAULT_TABLES}")
        pg_thread = threading.Thread(
            target=run_pg_watcher,
            kwargs={"stop_event": stop_event, "interval_seconds": DEFAULT_INTERVAL_SECONDS, "tables": DEFAULT_TABLES},
            name="pg-watcher",
            daemon=True,
        )
        pg_thread.start()
    else:
        print("Postgres source: disabled (files-only mode)")
    excel_thread = threading.Thread(
        target=run_excel_watcher,
        kwargs={"stop_event": stop_event},
        name="excel-watcher",
        daemon=True,
    )
    excel_thread.start()

    print("Watchers running. Press Ctrl+C to stop.")
    last_beat = 0.0
    try:
        while not stop_event.is_set():
            now = time.monotonic()
            if now - last_beat > 3:
                beat("watcher")
                last_beat = now
            time.sleep(0.5)
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        observer.stop()
        observer.join(timeout=5)
        if pg_thread is not None:
            pg_thread.join(timeout=5)
        excel_thread.join(timeout=5)
        print("Watchers stopped.")


if __name__ == "__main__":
    main()
