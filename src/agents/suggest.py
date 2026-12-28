from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import text

from src.config import MAPPING_FILE, ROOT, get_warehouse_engine
from src.filetypes import read_table
from src.llm import call_llm_json


SYSTEM = (
    "You route uploaded data to an existing warehouse table. You never invent tables. "
    "Return JSON only."
)


def allowed_targets() -> list[str]:
    try:
        data = yaml.safe_load(MAPPING_FILE.read_text(encoding="utf-8")) or {}
        values = {
            str(item["target_table"])
            for item in data.get("mappings", [])
            if isinstance(item, dict) and item.get("target_table")
        }
        return sorted(values)
    except Exception:
        return []


def _get_notification(notification_id: int) -> dict[str, Any] | None:
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT id, source_type, source_name, object_name,
                       row_count, columns, details, suggested_target
                FROM audit.notifications
                WHERE id=:id
                """
            ),
            {"id": notification_id},
        ).mappings().first()
    engine.dispose()
    return dict(row) if row else None


def _cache_suggestion(notification_id: int, result: dict[str, Any]) -> None:
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE audit.notifications
                SET suggested_target=CAST(:suggestion AS jsonb)
                WHERE id=:id
                """
            ),
            {"suggestion": json.dumps(result, ensure_ascii=False), "id": notification_id},
        )
    engine.dispose()


def suggest_target(notification_id: int, force: bool = False) -> dict[str, Any]:
    notification = _get_notification(notification_id)
    if not notification:
        return {"summary": "Notification not found.", "ranking": [], "best": None}

    cached = notification.get("suggested_target")
    if isinstance(cached, str):
        try:
            cached = json.loads(cached)
        except Exception:
            cached = None
    if cached and not force:
        return cached

    allowed = allowed_targets()
    columns = notification.get("columns") or []
    if isinstance(columns, str):
        try:
            columns = json.loads(columns)
        except Exception:
            columns = []
    samples: dict[str, list[str]] = {}
    try:
        details = notification.get("details") or {}
        if isinstance(details, str):
            details = json.loads(details)
        snapshot = details.get("snapshot_path") if isinstance(details, dict) else None
        source_name = str(notification["object_name"])
        if snapshot and Path(snapshot).exists():
            frame = read_table(Path(snapshot), name=source_name)
        else:
            fallback = ROOT / "data" / "incoming_csv" / source_name
            frame = read_table(fallback) if fallback.exists() else None
        if frame is not None:
            for column in list(frame.columns)[:20]:
                values = [str(v) for v in frame[column].dropna().head(3).tolist()]
                samples[str(column)] = values
    except Exception:
        frame = None

    request = {
        "allowed_targets": allowed,
        "notification": {
            "name": notification["object_name"],
            "row_count": notification["row_count"],
            "columns": columns,
            "sample_values": samples,
        },
    }
    result = call_llm_json(json.dumps(request, ensure_ascii=False), system=SYSTEM)
    ranking = result.get("ranking") if isinstance(result.get("ranking"), list) else []
    clean_ranking = []
    for item in ranking:
        if not isinstance(item, dict):
            continue
        table = str(item.get("table") or "")
        confidence = item.get("confidence")
        try:
            confidence = float(confidence)
        except Exception:
            confidence = 0.0
        if table in allowed:
            clean_ranking.append({"table": table, "confidence": confidence})
    clean_ranking.sort(key=lambda item: item["confidence"], reverse=True)
    best = clean_ranking[0]["table"] if clean_ranking and clean_ranking[0]["confidence"] >= 0.5 else None
    output = {
        "summary": str(result.get("summary") or "Existing-table suggestions."),
        "ranking": clean_ranking,
        "best": best,
    }
    _cache_suggestion(notification_id, output)
    return output
