"""CSV drop watcher: scans and watches data/incoming_csv for new CSV files."""
from __future__ import annotations

import fnmatch
import hashlib
import time
from pathlib import Path
from typing import Any

import pandas as pd
import yaml
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from src.config import INCOMING_DIR, MAPPING_FILE
from src.watcher.notify import create_notification

STABLE_SECONDS = 2.0
POLL_INTERVAL = 0.5


def _load_csv_mappings() -> list[dict[str, Any]]:
    if not MAPPING_FILE.exists():
        print(f"WARNING: mapping file not found: {MAPPING_FILE}")
        return []
    with MAPPING_FILE.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    mappings = data.get("mappings", [])
    return [m for m in mappings if isinstance(m, dict) and m.get("source_type") == "csv"]


def _match_source_name(filename: str, mappings: list[dict[str, Any]]) -> str:
    for m in mappings:
        pattern = m.get("file_pattern")
        if pattern and fnmatch.fnmatch(filename, pattern):
            name = m.get("source_name") or m.get("target_table") or m.get("name")
            if name:
                return str(name)
            return Path(pattern).stem
    return "unmapped"


def _wait_for_stable_size(path: Path, stable_seconds: float = STABLE_SECONDS) -> bool:
    """Wait until file size is unchanged for stable_seconds. Returns False if file disappears."""
    last_size = -1
    stable_since: float | None = None
    while True:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return False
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


def _fingerprint_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_csv_with_fallback(path: Path) -> pd.DataFrame:
    last_exc: Exception | None = None
    for encoding in ("utf-8", "latin-1"):
        try:
            return pd.read_csv(path, dtype=str, encoding=encoding)
        except UnicodeDecodeError as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc


def process_csv_file(
    path: Path,
    mappings: list[dict[str, Any]] | None = None,
    seen: set[tuple[str, int, int]] | None = None,
) -> None:
    if path.name == ".gitkeep" or path.suffix.lower() != ".csv":
        return
    if not path.exists() or not path.is_file():
        return

    if mappings is None:
        mappings = _load_csv_mappings()

    print(f"Detected CSV: {path.name} (waiting for stable size)")
    if not _wait_for_stable_size(path):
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
        seen.add(key)

    try:
        fingerprint = _fingerprint_file(path)
        df = _read_csv_with_fallback(path)
        row_count = len(df)
        columns = list(df.columns)
    except UnicodeDecodeError as exc:
        print(f"ERROR reading CSV {path.name}: unsupported encoding (tried utf-8, latin-1): {exc}")
        return
    except Exception as exc:
        print(f"ERROR reading CSV {path.name}: {exc}")
        return

    source_name = _match_source_name(path.name, mappings)
    create_notification(
        source_type="csv",
        source_name=source_name,
        object_name=path.name,
        fingerprint=fingerprint,
        row_count=row_count,
        columns=columns,
    )


class _CsvHandler(FileSystemEventHandler):
    def __init__(self, mappings: list[dict[str, Any]], seen: set[tuple[str, int, int]]) -> None:
        super().__init__()
        self._mappings = mappings
        self._seen = seen

    def _handle(self, src_path: str) -> None:
        path = Path(src_path)
        if path.name == ".gitkeep" or path.suffix.lower() != ".csv":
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
    for path in sorted(INCOMING_DIR.glob("*.csv")):
        if path.is_file():
            process_csv_file(path, mappings, seen=seen)


def start_csv_watcher() -> Observer:
    """Start watchdog observer for incoming CSVs. Caller owns observer lifecycle."""
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    mappings = _load_csv_mappings()
    seen: set[tuple[str, int, int]] = set()
    scan_existing(mappings, seen=seen)
    handler = _CsvHandler(mappings, seen=seen)
    observer = Observer()
    observer.schedule(handler, str(INCOMING_DIR), recursive=False)
    observer.start()
    print(f"Watching for CSV files in: {INCOMING_DIR}")
    return observer
