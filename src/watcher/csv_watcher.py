"""File drop watcher: scans and watches data/incoming_csv for supported files."""
from __future__ import annotations

import fnmatch
import time
from pathlib import Path
from typing import Any

import yaml
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from src.config import INCOMING_DIR, MAPPING_FILE
from src.filetypes import (
    fingerprint_file,
    is_supported,
    is_temp_file,
    match_name,
    read_table,
    snapshot_file,
    source_type_for,
)
from src.watcher.notify import create_notification

STABLE_SECONDS = 2.0
POLL_INTERVAL = 0.5
LOCK_TIMEOUT_SECONDS = 30.0


def _load_csv_mappings() -> list[dict[str, Any]]:
    if not MAPPING_FILE.exists():
        print(f"WARNING: mapping file not found: {MAPPING_FILE}")
        return []
    with MAPPING_FILE.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    mappings = data.get("mappings", [])
    return [
        m
        for m in mappings
        if isinstance(m, dict) and m.get("source_type") in {"csv", "excel"}
    ]


def _match_source_name(filename: str, mappings: list[dict[str, Any]]) -> str:
    mapped_name = match_name(filename)
    for m in mappings:
        pattern = m.get("file_pattern")
        if pattern and fnmatch.fnmatch(mapped_name, str(pattern)):
            name = m.get("source_name") or m.get("target_table") or m.get("name")
            if name:
                return str(name)
            return Path(pattern).stem
    return "unmapped"


def _wait_for_stable_size(path: Path, stable_seconds: float = STABLE_SECONDS) -> bool:
    """Wait for an accessible, unchanged file. Returns False if it disappears or stays locked."""
    last_size = -1
    stable_since: float | None = None
    lock_started: float | None = None
    while True:
        try:
            size = path.stat().st_size
            with path.open("rb"):
                pass
        except FileNotFoundError:
            return False
        except PermissionError:
            now = time.monotonic()
            last_size = -1
            stable_since = None
            if lock_started is None:
                lock_started = now
            elif now - lock_started >= LOCK_TIMEOUT_SECONDS:
                print(
                    f"SKIPPED locked file: {path.name}. "
                    "Close it in Excel, save, and try again."
                )
                return False
            time.sleep(POLL_INTERVAL)
            continue
        lock_started = None
        now = time.monotonic()
        if size == last_size:
            if stable_since is None:
                stable_since = now
            if now - stable_since >= stable_seconds:
                return True
        else:
            last_size = size
            stable_since = None
        time.sleep(POLL_INTERVAL)


def process_csv_file(
    path: Path,
    mappings: list[dict[str, Any]] | None = None,
    seen: set[tuple[str, int, int]] | None = None,
) -> None:
    if not is_supported(path):
        return
    if not path.exists() or not path.is_file():
        return

    if mappings is None:
        mappings = _load_csv_mappings()

    source_type = source_type_for(path)
    label = "Excel" if source_type == "excel" else "CSV"
    print(f"Detected {label}: {path.name} (waiting for stable size)")
    if not _wait_for_stable_size(path):
        if path.exists():
            print(f"SKIPPED file not ready: {path.name}")
        else:
            print(f"SKIPPED missing file: {path.name}")
        return

    try:
        stat = path.stat()
        key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    except FileNotFoundError:
        print(f"SKIPPED missing file: {path.name}")
        return
    if seen is not None:
        if key in seen:
            return

    try:
        fingerprint = fingerprint_file(path)
        df = read_table(path)
        row_count = len(df)
        columns = list(df.columns)
    except UnicodeDecodeError as exc:
        print(f"ERROR reading CSV {path.name}: unsupported encoding (tried utf-8, latin-1): {exc}")
        return
    except Exception as exc:
        print(f"ERROR reading {label} {path.name}: {exc}")
        return

    source_name = _match_source_name(path.name, mappings)
    try:
        snapshot_path = snapshot_file(path, fingerprint)
    except Exception as exc:
        print(f"ERROR snapshotting {label} {path.name}: {type(exc).__name__}: {exc}")
        return
    create_notification(
        source_type=source_type,
        source_name=source_name,
        object_name=path.name,
        fingerprint=fingerprint,
        row_count=row_count,
        columns=columns,
        details={"snapshot_path": str(snapshot_path)},
    )
    if seen is not None:
        seen.add(key)


class _CsvHandler(FileSystemEventHandler):
    def __init__(self, mappings: list[dict[str, Any]], seen: set[tuple[str, int, int]]) -> None:
        super().__init__()
        self._mappings = mappings
        self._seen = seen

    def _handle(self, src_path: str) -> None:
        path = Path(src_path)
        if not is_supported(path) or is_temp_file(path.name):
            return
        process_csv_file(path, self._mappings, seen=self._seen)

    def on_created(self, event):  # type: ignore[override]
        if not event.is_directory:
            self._handle(event.src_path)

    def on_modified(self, event):  # type: ignore[override]
        if not event.is_directory:
            self._handle(event.src_path)

    def on_moved(self, event):  # type: ignore[override]
        if not event.is_directory:
            self._handle(event.dest_path)


def scan_existing(
    mappings: list[dict[str, Any]] | None = None,
    seen: set[tuple[str, int, int]] | None = None,
) -> None:
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    if mappings is None:
        mappings = _load_csv_mappings()
    paths = sorted(
        path
        for pattern in ("*.csv", "*.xlsx")
        for path in INCOMING_DIR.glob(pattern)
        if path.is_file() and is_supported(path)
    )
    for path in paths:
        process_csv_file(path, mappings, seen=seen)


def start_csv_watcher() -> Observer:
    """Start watchdog observer for incoming CSV and Excel files. Caller owns observer lifecycle."""
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    mappings = _load_csv_mappings()
    seen: set[tuple[str, int, int]] = set()
    scan_existing(mappings, seen=seen)
    handler = _CsvHandler(mappings, seen=seen)
    observer = Observer()
    observer.schedule(handler, str(INCOMING_DIR), recursive=False)
    observer.start()
    print(f"Watching for CSV and Excel files in: {INCOMING_DIR}")
    return observer
