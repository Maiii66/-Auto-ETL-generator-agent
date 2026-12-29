from __future__ import annotations

import hashlib
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text

from src.config import ROOT, get_warehouse_engine
from src.filetypes import read_table
from src.watcher.notify import create_notification


EXCEL_SNAPSHOTS = ROOT / "data" / "excel_snapshots"
EXCEL_VERSIONS = ROOT / "data" / "excel_versions"


def pick_key_column(df: pd.DataFrame) -> str | None:
    for column in df.columns:
        name = str(column).strip().lower()
        if name == "id" or name.endswith("_id"):
            values = df[column].dropna().astype(str).str.strip()
            if len(values) > 0 and values.nunique() == len(values):
                return str(column)
    return None


def content_hash(df: pd.DataFrame) -> str:
    return hashlib.md5(df.to_csv(index=False).encode("utf-8")).hexdigest()


def diff_frames(
    old: pd.DataFrame,
    new: pd.DataFrame,
    key_column: str | None,
) -> dict[str, Any]:
    old = old.fillna("")
    new = new.fillna("")
    old_columns = list(old.columns)
    new_columns = list(new.columns)
    changes: list[dict[str, Any]] = []
    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []

    key_mode = (
        "key"
        if key_column
        and key_column in old_columns
        and key_column in new_columns
        and old[key_column].notna().all()
        and new[key_column].notna().all()
        and old[key_column].astype(str).nunique() == len(old)
        and new[key_column].astype(str).nunique() == len(new)
        else "row_position"
    )
    if key_mode == "key":
        old_index = old.set_index(key_column, drop=False)
        new_index = new.set_index(key_column, drop=False)
        shared_keys = old_index.index.intersection(new_index.index)
        added_keys = new_index.index.difference(old_index.index)
        removed_keys = old_index.index.difference(new_index.index)
        for key in added_keys[:50]:
            added.append(new_index.loc[[key]].iloc[0].to_dict())
        for key in removed_keys[:50]:
            removed.append(old_index.loc[[key]].iloc[0].to_dict())
        common = 0
        for key in shared_keys:
            old_row = old_index.loc[key]
            new_row = new_index.loc[key]
            for column in sorted(set(old_columns).intersection(new_columns)):
                old_value = "" if pd.isna(old_row[column]) else str(old_row[column])
                new_value = "" if pd.isna(new_row[column]) else str(new_row[column])
                if old_value != new_value:
                    row_number = int(new_index.index.get_loc(key)) + 2 if isinstance(new_index.index, pd.RangeIndex) else int(new[new[key_column].astype(str) == str(key)].index[0]) + 2
                    column_letter = ""
                    index = list(new_columns).index(column) + 1
                    while index:
                        index, remainder = divmod(index - 1, 26)
                        column_letter = chr(65 + remainder) + column_letter
                    changes.append({
                        "type": "changed",
                        "key": str(key),
                        "row": row_number,
                        "column": str(column),
                        "cell": f"{column_letter}{row_number}",
                        "old": old_value,
                        "new": new_value,
                    })
                    if len(changes) >= 200:
                        break
            common += 1
            if len(changes) >= 200:
                break
        unchanged = max(0, len(shared_keys) - common)
    else:
        max_rows = max(len(old), len(new))
        added = []
        removed = []
        shared = min(len(old), len(new))
        unchanged = 0
        for row_index in range(shared):
            changed = False
            for column in sorted(set(old_columns).intersection(new_columns)):
                old_value = "" if pd.isna(old.iloc[row_index][column]) else str(old.iloc[row_index][column])
                new_value = "" if pd.isna(new.iloc[row_index][column]) else str(new.iloc[row_index][column])
                if old_value != new_value:
                    changed = True
                    column_letter = ""
                    index = list(new_columns).index(column) + 1
                    while index:
                        index, remainder = divmod(index - 1, 26)
                        column_letter = chr(65 + remainder) + column_letter
                    row_number = row_index + 2
                    changes.append({
                        "type": "changed",
                        "key": None,
                        "row": row_number,
                        "column": str(column),
                        "cell": f"{column_letter}{row_number}",
                        "old": old_value,
                        "new": new_value,
                    })
            if not changed:
                unchanged += 1
        for row_index in range(shared, len(new)):
            added.append(new.iloc[row_index].to_dict())
            if len(added) >= 50:
                break
        for row_index in range(shared, len(old)):
            removed.append(old.iloc[row_index].to_dict())
            if len(removed) >= 50:
                break

    return {
        "key_mode": key_mode,
        "summary": {
            "added": len(added),
            "changed": len([c for c in changes if c["type"] == "changed"]),
            "removed": len(removed),
            "unchanged": unchanged,
        },
        "changes": changes[:200],
        "added": added[:50],
        "removed": removed[:50],
        "columns_added": sorted(set(new_columns) - set(old_columns)),
        "columns_removed": sorted(set(old_columns) - set(new_columns)),
    }


def register_source(
    name: str,
    path: str,
    sheet_name: str,
    target_table: str,
    key_column: str | None = None,
) -> int:
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO audit.connected_sources
                    (name, path, sheet_name, target_table, key_column)
                VALUES (:name, :path, :sheet_name, :target_table, :key_column)
                ON CONFLICT (path, sheet_name) DO UPDATE
                SET name=EXCLUDED.name, target_table=EXCLUDED.target_table,
                    key_column=EXCLUDED.key_column, active=true
                RETURNING id
                """
            ),
            {
                "name": name,
                "path": str(Path(path).resolve()),
                "sheet_name": sheet_name,
                "target_table": target_table,
                "key_column": key_column,
            },
        ).mappings().first()
    engine.dispose()
    return int(row["id"])


def list_sources() -> list[dict[str, Any]]:
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT * FROM audit.connected_sources ORDER BY id")
        ).mappings().all()
    engine.dispose()
    return [dict(row) for row in rows]


def set_active(source_id: int, active: bool) -> None:
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE audit.connected_sources SET active=:active WHERE id=:id"),
            {"active": active, "id": source_id},
        )
    engine.dispose()


def remove(source_id: int) -> None:
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM audit.connected_sources WHERE id=:id"),
            {"id": source_id},
        )
    engine.dispose()


def _snapshot_dataframe(source_id: int, df: pd.DataFrame) -> Path:
    EXCEL_SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    path = EXCEL_SNAPSHOTS / f"source_{source_id}.csv"
    df.to_csv(path, index=False)
    return path.resolve()


def check_source(
    source: dict[str, Any],
    force: bool = False,
    notify: bool = True,
) -> dict[str, Any]:
    source_id = int(source["id"])
    path = Path(str(source["path"]))
    sheet = str(source["sheet_name"] or "")
    try:
        if not path.exists():
            raise FileNotFoundError("Workbook is missing. Connect the original file path again.")
        stat = path.stat()
        mtime = float(stat.st_mtime)
        if not force and source.get("last_mtime") is not None and float(source["last_mtime"]) == mtime:
            return {"state": "unchanged", "detail": "mtime unchanged"}

        last_size = -1
        stable_since = None
        started = time.monotonic()
        while time.monotonic() - started < 30:
            try:
                size = path.stat().st_size
                with path.open("rb"):
                    pass
            except PermissionError:
                time.sleep(1)
                continue
            if size == last_size:
                if stable_since is None:
                    stable_since = time.monotonic()
                if time.monotonic() - stable_since >= 2:
                    break
            else:
                last_size = size
                stable_since = None
            time.sleep(1)
        else:
            raise PermissionError("The workbook is locked. Close it in Excel and try again.")

        df = read_table(path, sheet=sheet)
        digest = content_hash(df)
        if not force and source.get("last_content_hash") == digest:
            engine = get_warehouse_engine()
            with engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        UPDATE audit.connected_sources
                        SET last_mtime=:mtime, last_checked=now(), last_error=NULL
                        WHERE id=:id
                        """
                    ),
                    {"mtime": mtime, "id": source_id},
                )
            engine.dispose()
            return {"state": "unchanged", "detail": "content unchanged"}

        old = pd.DataFrame()
        snapshot_path = EXCEL_SNAPSHOTS / f"source_{source_id}.csv"
        if snapshot_path.exists():
            old = pd.read_csv(snapshot_path, dtype=str, keep_default_na=False)
        diff = diff_frames(old, df, source.get("key_column"))
        snapshot_path = _snapshot_dataframe(source_id, df)

        if notify:
            EXCEL_VERSIONS.mkdir(parents=True, exist_ok=True)
            version_dir = EXCEL_VERSIONS / str(source_id)
            version_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            version_file = version_dir / f"{stamp}.xlsx"
            shutil.copy2(path, version_file)

            fingerprint = f"excel:{source_id}:{digest}"
            details = {
                "kind": "connected_excel",
                "snapshot_path": str(snapshot_path),
                "version_file": str(version_file.resolve()),
                "sheet": sheet,
                "target_table": str(source["target_table"]),
                "key_column": source.get("key_column"),
                **diff,
            }
            create_notification(
                source_type="excel",
                source_name=str(source["name"]),
                object_name=f"{path.name} / {sheet}",
                fingerprint=fingerprint,
                row_count=len(df),
                columns=list(df.columns),
                details=details,
            )

        engine = get_warehouse_engine()
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE audit.connected_sources
                    SET last_content_hash=:digest, last_mtime=:mtime,
                        last_checked=now(),
                        last_change_at=CASE WHEN :notify THEN now() ELSE last_change_at END,
                        last_error=NULL
                    WHERE id=:id
                    """
                ),
                {
                    "digest": digest,
                    "mtime": mtime,
                    "notify": notify,
                    "id": source_id,
                },
            )
        engine.dispose()
        return {
            "state": "changed" if notify else "initialized",
            "detail": diff,
        }
    except Exception as exc:
        friendly = str(exc).splitlines()[0][:300]
        try:
            engine = get_warehouse_engine()
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE audit.connected_sources "
                        "SET last_checked=now(), last_error=:error WHERE id=:id"
                    ),
                    {"error": friendly, "id": source_id},
                )
            engine.dispose()
        except Exception:
            pass
        return {"state": "error", "detail": friendly}


def check_all() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for source in list_sources():
        if bool(source.get("active")):
            results.append({"id": source["id"], **check_source(source)})
    return results
