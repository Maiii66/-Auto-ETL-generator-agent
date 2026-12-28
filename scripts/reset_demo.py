from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import get_warehouse_engine


def delete_contents(directory: Path, keep: set[str] | None = None) -> int:
    keep = keep or set()
    count = 0
    if not directory.exists():
        return count
    for child in directory.iterdir():
        if child.name in keep:
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
        count += 1
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--clear-cache", action="store_true")
    args = parser.parse_args(argv)
    if not args.yes:
        answer = input('Type RESET to clear demo data: ').strip()
        if answer != "RESET":
            print("Reset cancelled.")
            return 2

    engine = get_warehouse_engine()
    audit_tables = (
        "audit.notifications",
        "audit.runs",
        "audit.approvals",
        "audit.quarantine",
        "audit.query_log",
    )
    warehouse_tables = (
        "it.assignments",
        "it.employees",
        "sales.app_feedback",
        "sales.app_performance",
        "core.applications",
    )
    with engine.begin() as conn:
        for name in audit_tables:
            conn.execute(text(f"TRUNCATE TABLE {name} RESTART IDENTITY CASCADE"))
        for name in warehouse_tables:
            conn.execute(text(f"TRUNCATE TABLE {name} RESTART IDENTITY CASCADE"))
    engine.dispose()

    incoming = delete_contents(ROOT / "data" / "incoming_csv", keep={".gitkeep"})
    snapshots = delete_contents(ROOT / "data" / "snapshots")
    sandbox = delete_contents(ROOT / "data" / "sandbox_runs")
    heartbeat = 0
    for path in (ROOT / "data").glob("heartbeat_*.txt"):
        path.unlink()
        heartbeat += 1
    excel_snapshots = delete_contents(ROOT / "data" / "excel_snapshots")
    excel_versions = delete_contents(ROOT / "data" / "excel_versions")
    cache = delete_contents(ROOT / "data" / "cache") if args.clear_cache else 0

    print(
        f"Cleared: incoming={incoming}, snapshots={snapshots}, sandbox_runs={sandbox}, "
        f"heartbeats={heartbeat}, excel_snapshots={excel_snapshots}, "
        f"excel_versions={excel_versions}, cache={cache}"
    )
    print("Next: copy files into data/incoming_csv or upload them in Sources.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
