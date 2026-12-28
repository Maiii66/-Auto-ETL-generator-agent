from __future__ import annotations

import argparse
import fnmatch
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import yaml
from sqlalchemy import text

from src.config import INCOMING_DIR, MAPPING_FILE, get_source_engine, get_warehouse_engine
from src.filetypes import match_name, read_table
from src.llm import call_llm_json


def load_source_dataframe(notification: dict[str, Any]) -> pd.DataFrame:
    source_type = str(notification.get("source_type") or "")
    object_name = str(notification.get("object_name") or "")
    if not object_name:
        raise ValueError("Notification is missing object_name.")

    if source_type in {"csv", "excel"}:
        details = notification.get("details") or {}
        snapshot_path = details.get("snapshot_path") if isinstance(details, dict) else None
        version_file = details.get("version_file") if isinstance(details, dict) else None
        sheet = details.get("sheet") if isinstance(details, dict) else None
        if version_file:
            path = Path(str(version_file))
            if not path.exists():
                raise FileNotFoundError(f"Connected Excel version not found: {path}")
            return read_table(path, name=object_name, sheet=sheet)
        if snapshot_path:
            path = Path(str(snapshot_path))
            if not path.exists():
                raise FileNotFoundError(f"Snapshot not found: {path}")
            return read_table(path, name=object_name)
        path = INCOMING_DIR / object_name
        if not path.exists():
            raise FileNotFoundError(f"Source file not found and no snapshot exists: {path}")
        return read_table(path)

    if source_type == "postgres":
        details = notification.get("details") or {}
        snapshot_path = details.get("snapshot_path") if isinstance(details, dict) else None
        if snapshot_path:
            path = Path(str(snapshot_path))
            if not path.exists():
                raise FileNotFoundError(f"Snapshot not found: {path}")
            return read_table(path, name=f"{object_name}.csv")
        engine = get_source_engine()
        query = text(f'SELECT * FROM public."{object_name}"')
        with engine.connect() as conn:
            df = pd.read_sql_query(query, conn)
        return df.astype(str)

    raise ValueError(f"Unsupported source_type: {source_type!r}")


def _is_nullish(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    s = str(value)
    if s == "":
        return True
    s_stripped = s.strip()
    if s_stripped == "":
        return True
    low = s_stripped.lower()
    return low in {"nan", "none", "null", "n/a", "na", "<na>"}


def _clean_str(value: Any) -> str:
    return str(value).strip()


def _guess_type(non_null: list[str]) -> str:
    if not non_null:
        return "text"
    int_re = re.compile(r"^[+-]?\d+$")
    dec_re = re.compile(r"^[+-]?(?:\d+\.\d*|\d*\.\d+)$")
    date_re = re.compile(
        r"^(\d{4}-\d{2}-\d{2}"
        r"|\d{2}/\d{2}/\d{4}"
        r"|\d{2}-\d{2}-\d{4}"
        r"|\d{4}/\d{2}/\d{2}"
        r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})$"
    )

    int_ok = True
    dec_ok = True
    date_ok = True
    for v in non_null:
        s = v.strip()
        s_num = s.replace(",", "").replace("$", "")
        s_num = re.sub(r"[kKmMbB]$", "", s_num).strip()
        if not int_re.match(s_num):
            int_ok = False
        if not (int_re.match(s_num) or dec_re.match(s_num)):
            dec_ok = False
        if not date_re.match(s):
            # also allow common pandas-parsable forms like 'Mon DD, YYYY'
            try:
                parsed = pd.to_datetime(s, errors="raise", utc=False)
                _ = parsed
            except Exception:
                date_ok = False
        if not (int_ok or dec_ok or date_ok):
            return "text"
    if int_ok:
        return "integer"
    if dec_ok:
        return "decimal"
    if date_ok:
        return "date"
    return "text"


def _detect_patterns(series: pd.Series, col_name: str) -> list[str]:
    patterns: list[str] = []
    raw = [str(v) for v in series.tolist()]
    non_null = [v for v in raw if not _is_nullish(v)]
    if not non_null:
        return patterns

    stripped = [v.strip() for v in non_null]
    if any(("," in v and re.search(r"\d,\d", v)) or v.endswith("+") for v in stripped):
        patterns.append("contains thousands separator or trailing '+'")
    if any(v.startswith("$") for v in stripped):
        patterns.append("contains leading '$' currency symbol")
    if any(re.search(r"\d\s*[kKmMbB]$", v) for v in stripped):
        patterns.append("contains trailing size suffix (k/M/B)")
    if any(v.strip().lower() in {"n/a", "na", "nan", "null", "none"} or v.strip() == "" for v in raw):
        patterns.append("contains missing-value strings like N/A/NaN/empty")

    date_formats: set[str] = set()
    for v in stripped:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            date_formats.add("YYYY-MM-DD")
        elif re.match(r"^\d{2}/\d{2}/\d{4}$", v):
            date_formats.add("DD/MM/YYYY")
        elif re.match(r"^\d{2}-\d{2}-\d{4}$", v):
            date_formats.add("DD-MM-YYYY")
        elif re.match(r"^\d{4}/\d{2}/\d{2}$", v):
            date_formats.add("YYYY/MM/DD")
        elif re.match(r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}$", v):
            date_formats.add("mixed-slash-dash")
    if len(date_formats) > 1:
        patterns.append("mixed date formats: " + ", ".join(sorted(date_formats)))

    has_leading_trailing_space = any(v != v.strip() for v in raw if not _is_nullish(v))
    if has_leading_trailing_space:
        patterns.append("inconsistent leading/trailing spaces")

    # casing inconsistency for text-like values
    alpha_vals = [v.strip() for v in stripped if re.search(r"[A-Za-z]", v)]
    if alpha_vals:
        lowered = [v.lower() for v in alpha_vals]
        if len(set(lowered)) < len(set(alpha_vals)):
            patterns.append("inconsistent casing")
        else:
            # also flag when same semantic token appears in multiple case styles
            case_styles = {(v.islower(), v.isupper(), v.istitle()) for v in alpha_vals}
            if len(alpha_vals) > 1 and len(case_styles) > 1 and len(set(lowered)) != len(alpha_vals):
                patterns.append("inconsistent casing")

    name = col_name.lower()
    rating_like = ("rating" in name) or ("score" in name)
    if rating_like:
        out_of_range = False
        for v in stripped:
            try:
                num = float(v.replace(",", ""))
                if num < 0 or num > 5:
                    out_of_range = True
                    break
            except Exception:
                # non-numeric rating value is also an issue worth surfacing
                if v != "":
                    out_of_range = True
                    break
        if out_of_range:
            patterns.append("rating-like values outside 0-5 or non-numeric")

    return patterns


def profile_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    row_count = int(len(df))
    duplicate_rows = int(df.duplicated().sum()) if row_count else 0
    columns: dict[str, Any] = {}

    for col in df.columns:
        series = df[col]
        raw_values = [str(v) for v in series.tolist()]
        null_mask = [_is_nullish(v) for v in raw_values]
        null_count = int(sum(1 for x in null_mask if x))
        non_null = [str(v).strip() for v, n in zip(raw_values, null_mask) if not n]
        distinct_count = int(len(set(non_null)))
        samples: list[str] = []
        seen: set[str] = set()
        for v in non_null:
            if v not in seen:
                samples.append(v)
                seen.add(v)
            if len(samples) >= 5:
                break
        columns[str(col)] = {
            "null_count": null_count,
            "null_pct": round((null_count / row_count * 100), 2) if row_count else 0.0,
            "distinct_count": distinct_count,
            "sample_values": samples,
            "guessed_type": _guess_type(non_null),
            "patterns": _detect_patterns(series, str(col)),
        }

    return {
        "row_count": row_count,
        "duplicate_rows": duplicate_rows,
        "columns": columns,
    }


def get_target_info(target_table: str) -> dict[str, Any]:
    if "." in target_table:
        schema, table = target_table.split(".", 1)
    else:
        schema, table = "public", target_table

    sql = text(
        """
        SELECT
            c.column_name,
            c.data_type,
            c.is_nullable,
            pgd.description AS column_comment
        FROM information_schema.columns c
        LEFT JOIN pg_catalog.pg_class cls
            ON cls.relname = c.table_name
        LEFT JOIN pg_catalog.pg_namespace nsp
            ON nsp.oid = cls.relnamespace AND nsp.nspname = c.table_schema
        LEFT JOIN pg_catalog.pg_description pgd
            ON pgd.objoid = cls.oid AND pgd.objsubid = c.ordinal_position
        WHERE c.table_schema = :schema AND c.table_name = :table
        ORDER BY c.ordinal_position
        """
    )
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        rows = conn.execute(sql, {"schema": schema, "table": table}).mappings().all()

    columns = []
    for r in rows:
        columns.append(
            {
                "name": r["column_name"],
                "type": r["data_type"],
                "nullable": r["is_nullable"] == "YES",
                "comment": r["column_comment"],
            }
        )
    return {"schema": schema, "table": table, "full_name": f"{schema}.{table}", "columns": columns}


def _load_mapping_config() -> dict[str, Any]:
    if not MAPPING_FILE.exists():
        return {}
    with MAPPING_FILE.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


def find_mapping_entry(notification: dict[str, Any]) -> dict[str, Any] | None:
    cfg = _load_mapping_config()
    mappings = cfg.get("mappings", [])
    if not isinstance(mappings, list):
        return None

    target_override = notification.get("target_override")
    if target_override:
        allowed = {str(m.get("target_table")) for m in mappings if isinstance(m, dict)}
        if str(target_override) in allowed:
            base = next(
                (
                    dict(m)
                    for m in mappings
                    if isinstance(m, dict) and m.get("target_table")
                ),
                None,
            )
            if base:
                base["target_table"] = str(target_override)
                base["source_type"] = str(notification.get("source_type") or "csv")
                return base

    details = notification.get("details") or {}
    target_override = details.get("target_table") if isinstance(details, dict) else None
    if target_override:
        allowed = {str(m.get("target_table")) for m in mappings if isinstance(m, dict)}
        if str(target_override) in allowed:
            base = next(
                (
                    dict(m)
                    for m in mappings
                    if isinstance(m, dict) and m.get("target_table")
                ),
                None,
            )
            if base:
                base["target_table"] = str(target_override)
                base["source_type"] = str(notification.get("source_type") or "excel")
                return base

    source_type = str(notification.get("source_type") or "")
    source_name = str(notification.get("source_name") or "")
    object_name = str(notification.get("object_name") or "")

    if source_type in {"csv", "excel"}:
        mapped_name = match_name(object_name)
        for m in mappings:
            if not isinstance(m, dict) or m.get("source_type") not in {"csv", "excel"}:
                continue
            pattern = m.get("file_pattern")
            if pattern and fnmatch.fnmatch(mapped_name, str(pattern)):
                return m
        return None

    if source_type == "postgres":
        for m in mappings:
            if not isinstance(m, dict) or m.get("source_type") != "postgres":
                # support hr_postgres and similar labels
                if not isinstance(m, dict):
                    continue
            m_source_type = str(m.get("source_type") or "")
            if m_source_type not in {"postgres", "hr_postgres"}:
                continue
            if str(m.get("source_name") or "") == source_name and str(m.get("object_name") or m.get("source_name") or "") == object_name:
                return m
            # mapping entries in this project use source_name as the table name for hr_postgres
            if str(m.get("source_name") or "") == object_name and m_source_type == "hr_postgres":
                return m
        return None

    return None


def _extract_profile_from_run_profile(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            return None
    if not isinstance(value, dict):
        return None
    # current format stores combined payload with "profile" key
    if isinstance(value.get("profile"), dict):
        return value["profile"]
    # tolerate older/direct format
    if "columns" in value and "row_count" in value:
        return value
    return None


def detect_drift(profile: dict[str, Any], previous_profile: dict[str, Any] | None) -> dict[str, Any]:
    current_cols = list((profile.get("columns") or {}).keys())
    if not previous_profile:
        return {
            "has_previous_profile": False,
            "added_columns": [],
            "removed_columns": [],
            "current_columns": current_cols,
            "previous_columns": [],
        }
    prev_cols = list((previous_profile.get("columns") or {}).keys())
    current_set = set(current_cols)
    prev_set = set(prev_cols)
    return {
        "has_previous_profile": True,
        "added_columns": sorted(current_set - prev_set),
        "removed_columns": sorted(prev_set - current_set),
        "current_columns": current_cols,
        "previous_columns": prev_cols,
    }


def _get_previous_profile(object_name: str, current_run_id: int) -> dict[str, Any] | None:
    sql = text(
        """
        SELECT r.profile
        FROM audit.runs r
        JOIN audit.notifications n ON n.id = r.notification_id
        WHERE n.object_name = :object_name
          AND r.id <> :run_id
          AND r.profile IS NOT NULL
        ORDER BY r.id DESC
        LIMIT 1
        """
    )
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        row = conn.execute(sql, {"object_name": object_name, "run_id": current_run_id}).mappings().first()
    if not row:
        return None
    return _extract_profile_from_run_profile(row["profile"])


def _slim_profile_for_llm(profile: dict[str, Any]) -> dict[str, Any]:
    cols = {}
    for name, info in (profile.get("columns") or {}).items():
        if not isinstance(info, dict):
            continue
        cols[name] = {
            "null_pct": info.get("null_pct"),
            "distinct_count": info.get("distinct_count"),
            "guessed_type": info.get("guessed_type"),
            "patterns": info.get("patterns", []),
            "sample_values": (info.get("sample_values") or [])[:5],
        }
    return {
        "row_count": profile.get("row_count"),
        "duplicate_rows": profile.get("duplicate_rows"),
        "columns": cols,
    }


def propose_mapping(
    profile: dict[str, Any],
    target_info: dict[str, Any] | None,
    mapping_entry: dict[str, Any] | None,
) -> dict[str, Any]:
    system = "You are a data profiler. You never write code. Return JSON only."
    payload = {
        "task": "Propose a mapping from source profile to target table.",
        "source_profile": _slim_profile_for_llm(profile),
        "target_table": target_info,
        "mapping_entry": mapping_entry,
        "instructions": {
            "privacy": "Only the provided stats and up to 5 sample values per column are available. Do not assume unseen data.",
            "output_schema": {
                "column_mapping": [
                    {
                        "source": "source_column_name",
                        "target": "target_column_name_or_null",
                        "transform": "plain-English description of cleaning/transform needed",
                        "confidence": 0.0,
                    }
                ],
                "issues": [
                    {
                        "column": "source_column_name",
                        "problem": "what is wrong/risky",
                        "suggested_fix": "plain-English fix",
                    }
                ],
                "unmapped_source_columns": ["..."],
                "missing_target_columns": ["..."],
                "needs_lookup": ["describe any lookup needed, e.g. app_id from app name via core.applications"],
            },
        },
    }
    prompt = json.dumps(payload, ensure_ascii=False)
    result = call_llm_json(prompt, system=system)
    # normalize shape defensively
    if "column_mapping" not in result or not isinstance(result.get("column_mapping"), list):
        result["column_mapping"] = []
    if "issues" not in result or not isinstance(result.get("issues"), list):
        result["issues"] = []
    if "unmapped_source_columns" not in result or not isinstance(result.get("unmapped_source_columns"), list):
        result["unmapped_source_columns"] = []
    if "missing_target_columns" not in result or not isinstance(result.get("missing_target_columns"), list):
        result["missing_target_columns"] = []
    if "needs_lookup" not in result or not isinstance(result.get("needs_lookup"), list):
        result["needs_lookup"] = []
    return result
def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


def _load_run(run_id: int) -> dict[str, Any] | None:
    sql = text(
        """
        SELECT r.id AS run_id, r.notification_id, r.status, r.attempt_count,
               n.source_type, n.source_name, n.object_name, n.row_count, n.columns, n.details,
               n.status AS notification_status
        FROM audit.runs r
        JOIN audit.notifications n ON n.id = r.notification_id
        WHERE r.id = :run_id
        """
    )
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        row = conn.execute(sql, {"run_id": run_id}).mappings().first()
    if not row:
        return None
    result = dict(row)
    details = result.get("details")
    if isinstance(details, str):
        try:
            parsed = json.loads(details)
            result["details"] = parsed if isinstance(parsed, dict) else {}
        except Exception:
            result["details"] = {}
    elif not isinstance(details, dict):
        result["details"] = {}
    return result


def _select_run_id(explicit_run_id: int | None) -> int:
    if explicit_run_id is not None:
        return explicit_run_id
    sql = text(
        """
        SELECT id FROM audit.runs
        WHERE status = 'started'
        ORDER BY id DESC
        LIMIT 1
        """
    )
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        row = conn.execute(sql).mappings().first()
    if not row:
        raise RuntimeError("No run found with status 'started'. Pass --run-id explicitly.")
    return int(row["id"])


def _save_profile(run_id: int, notification_id: int, payload: dict[str, Any]) -> None:
    engine = get_warehouse_engine()
    safe_payload = _json_safe(payload)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE audit.runs
                SET profile = CAST(:profile AS jsonb),
                    status = 'profiled',
                    error_log = NULL
                WHERE id = :run_id
                """
            ),
            {"run_id": run_id, "profile": json.dumps(safe_payload, ensure_ascii=False)},
        )
        conn.execute(
            text(
                """
                UPDATE audit.notifications
                SET status = 'processing'
                WHERE id = :notification_id
                """
            ),
            {"notification_id": notification_id},
        )


def _mark_failed(run_id: int, error: Exception) -> None:
    engine = get_warehouse_engine()
    error_payload = {
        "stage": "profiling",
        "error_type": error.__class__.__name__,
        "message": str(error),
    }
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE audit.runs
                SET status = 'failed',
                    error_log = CAST(:error_log AS jsonb)
                WHERE id = :run_id
                """
            ),
            {"run_id": run_id, "error_log": json.dumps(error_payload, ensure_ascii=False)},
        )


def _mark_needs_help_unmapped(run_id: int, notification_id: int, object_name: str) -> None:
    engine = get_warehouse_engine()
    error_payload = {"reason": f"No mapping in config/source_mapping.yaml for {object_name}"}
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE audit.runs
                SET status = 'needs_help',
                    error_log = CAST(:error_log AS jsonb)
                WHERE id = :run_id
                """
            ),
            {"run_id": run_id, "error_log": json.dumps(error_payload, ensure_ascii=False)},
        )
        conn.execute(
            text(
                """
                UPDATE audit.notifications
                SET status = 'needs_help'
                WHERE id = :notification_id
                """
            ),
            {"notification_id": notification_id},
        )


def _print_summary(result: dict[str, Any]) -> None:
    notification = result.get("notification", {})
    profile = result.get("profile", {})
    drift = result.get("drift", {})
    proposal = result.get("proposal", {})

    print(f"Run: {result.get('run_id')}  Source: {notification.get('source_type')}/{notification.get('object_name')}")
    target = (result.get('mapping_entry') or {}).get('target_table') or (result.get('target_info') or {}).get('full_name')
    if target:
        print(f"Target: {target}")
    print(f"Rows: {profile.get('row_count', 0)}  Duplicate rows: {profile.get('duplicate_rows', 0)}")

    added = drift.get("added_columns") or []
    removed = drift.get("removed_columns") or []
    if drift.get("has_previous_profile"):
        print(f"Drift: added={added or 'none'} removed={removed or 'none'}")
    else:
        print("Drift: no previous profile")

    issues = proposal.get("issues") or []
    print("Top issues:")
    if issues:
        for issue in issues[:5]:
            if isinstance(issue, dict):
                col = issue.get("column", "?")
                prob = issue.get("problem", "")
                fix = issue.get("suggested_fix", "")
                print(f"- {col}: {prob} | fix: {fix}")
            else:
                print(f"- {issue}")
    else:
        print("- none")

    mappings = proposal.get("column_mapping") or []
    print("Mapping (source -> target [confidence]):")
    if mappings:
        for m in mappings[:20]:
            if not isinstance(m, dict):
                continue
            src = m.get("source")
            tgt = m.get("target")
            conf = m.get("confidence")
            print(f"- {src} -> {tgt} [{conf}]")
        if len(mappings) > 20:
            print(f"- ... ({len(mappings) - 20} more)")
    else:
        print("- none")

    for key, label in [
        ("unmapped_source_columns", "Unmapped source columns"),
        ("missing_target_columns", "Missing target columns"),
        ("needs_lookup", "Needs lookup"),
    ]:
        vals = proposal.get(key) or []
        if vals:
            print(f"{label}: {vals}")


def run_profiler(run_id: int) -> dict[str, Any]:
    run = _load_run(run_id)
    if not run:
        raise RuntimeError(f"Run not found: {run_id}")

    notification = {
        "id": run["notification_id"],
        "source_type": run["source_type"],
        "source_name": run["source_name"],
        "object_name": run["object_name"],
        "row_count": run.get("row_count"),
        "columns": run.get("columns"),
        "details": run.get("details") or {},
        "status": run.get("notification_status"),
    }

    try:
        df = load_source_dataframe(notification)
        profile = profile_dataframe(df)
        previous_profile = _get_previous_profile(str(notification["object_name"]), run_id)
        drift = detect_drift(profile, previous_profile)
        mapping_entry = find_mapping_entry(notification)
        if mapping_entry is None:
            object_name = str(notification.get("object_name") or "")
            _mark_needs_help_unmapped(run_id, int(run["notification_id"]), object_name)
            print(f"Needs help: no mapping in config/source_mapping.yaml for {object_name}")
            return {
                "run_id": run_id,
                "notification": notification,
                "profile": profile,
                "drift": drift,
                "mapping_entry": None,
                "target_info": None,
                "proposal": None,
                "run_status": "needs_help",
                "notification_status": "needs_help",
                "error_log": {"reason": f"No mapping in config/source_mapping.yaml for {object_name}"},
            }

        target_info = get_target_info(mapping_entry["target_table"]) if mapping_entry.get("target_table") else None
        proposal = propose_mapping(profile, target_info, mapping_entry)

        result = {
            "run_id": run_id,
            "notification": notification,
            "profile": profile,
            "drift": drift,
            "mapping_entry": mapping_entry,
            "target_info": target_info,
            "proposal": proposal,
        }
        _save_profile(run_id, int(run["notification_id"]), result)
        result["saved_to"] = "audit.runs.profile"
        result["run_status"] = "profiled"
        result["notification_status"] = "processing"
        return result
    except Exception as exc:
        try:
            _mark_failed(run_id, exc)
        except Exception:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile a source dataset for an ETL run.")
    parser.add_argument("--run-id", type=int, default=None, help="Run ID to profile (default: newest run with status 'started')")
    args = parser.parse_args(argv)

    run_id = _select_run_id(args.run_id)
    result = run_profiler(run_id)
    if result.get("run_status") == "needs_help":
        object_name = (result.get("notification") or {}).get("object_name")
        print(f"Run {run_id} set to needs_help: no mapping in config/source_mapping.yaml for {object_name}")
        return 0
    _print_summary(result)
    print(f"Saved: audit.runs.profile (run_id={run_id}, status=profiled, notification=processing)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
