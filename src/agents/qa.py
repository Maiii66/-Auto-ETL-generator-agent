"""QA and guardrail agent.

Deterministic checks on the sandbox output (no LLM, no database writes).
Reads only the warehouse catalog (information_schema) and the mapping file.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any

import pandas as pd
import yaml
from sqlalchemy import text

from src.config import MAPPING_FILE, get_warehouse_engine

PLACEHOLDERS = {"nan", "n/a", "na", "none", "null", "<na>", "nat"}
INT_TYPES = {"smallint", "integer", "bigint"}
NUM_TYPES = {"numeric", "decimal", "real", "double precision"}
BOOL_VALUES = {"true", "false", "t", "f", "1", "0", "yes", "no"}
SENTIMENTS = {"Positive", "Negative", "Neutral"}
_INT_RE = re.compile(r"^[+-]?\d+(\.0+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")

# column name -> (min, max); None means no bound on that side
RANGE_RULES: dict[str, tuple[float | None, float | None]] = {
    "rating": (0, 5),
    "sentiment_polarity": (-1, 1),
    "sentiment_subjectivity": (0, 1),
    "allocation_pct": (0, 100),
    "price": (0, None),
    "size_mb": (0, None),
    "installs": (0, None),
    "reviews_count": (0, None),
}


# ---------------------------------------------------------------- helpers
def _blank(value: Any) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip() == ""


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return _json_safe(value.item())
        except Exception:  # noqa: BLE001
            pass
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if value is pd.NaT:
        return None
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _is_float(v: str) -> bool:
    try:
        return math.isfinite(float(v.replace(",", "")))
    except ValueError:
        return False


def _is_date(v: str) -> bool:
    if not _DATE_RE.match(v):
        return False
    try:
        pd.Timestamp(v)
        return True
    except Exception:  # noqa: BLE001
        return False


def _non_blank(series: pd.Series) -> list[str]:
    return [str(v).strip() for v in series if not _blank(v)]


def _bad_for_type(values: list[str], data_type: str) -> list[str]:
    if data_type in INT_TYPES:
        return [v for v in values if not _INT_RE.match(v)]
    if data_type in NUM_TYPES:
        return [v for v in values if not _is_float(v)]
    if data_type == "date":
        return [v for v in values if not _is_date(v)]
    if data_type.startswith("timestamp"):
        return [v for v in values if not _is_date(v)]
    if data_type == "boolean":
        return [v for v in values if v.lower() not in BOOL_VALUES]
    return []


def _load_target_columns(target_table: str) -> list[dict[str, Any]]:
    schema, table = target_table.split(".", 1) if "." in target_table else ("public", target_table)
    sql = text(
        """
        SELECT column_name, data_type, is_nullable, column_default, is_identity, is_generated
        FROM information_schema.columns
        WHERE table_schema = :s AND table_name = :t
        ORDER BY ordinal_position
        """
    )
    with get_warehouse_engine().connect() as conn:
        rows = conn.execute(sql, {"s": schema, "t": table}).mappings().all()
    cols = []
    for r in rows:
        default = r["column_default"] or ""
        cols.append(
            {
                "name": r["column_name"],
                "type": r["data_type"],
                "nullable": r["is_nullable"] == "YES",
                "serial": default.startswith("nextval(")
                or r["is_identity"] == "YES"
                or r["is_generated"] == "ALWAYS",
                "has_default": bool(default),
            }
        )
    return cols


def _key_columns_for(target_table: str) -> list[str]:
    try:
        cfg = yaml.safe_load(MAPPING_FILE.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return []
    for m in cfg.get("mappings", []) or []:
        if isinstance(m, dict) and m.get("target_table") == target_table:
            return [str(c) for c in (m.get("key_columns") or [])]
    return []


# ---------------------------------------------------------------- main
def run_qa(
    clean_df: pd.DataFrame,
    rejected_df: pd.DataFrame,
    input_rows: int,
    target_table: str,
    lookups: dict[str, pd.DataFrame] | None,
    sandbox_result: dict[str, Any] | None = None,
    key_columns: list[str] | None = None,
) -> dict[str, Any]:
    clean_df = clean_df if clean_df is not None else pd.DataFrame()
    rejected_df = rejected_df if rejected_df is not None else pd.DataFrame()
    lookups = lookups or {}
    checks: list[dict[str, str]] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    n_in, n_clean, n_rej = int(input_rows), int(len(clean_df)), int(len(rejected_df))
    target_cols = _load_target_columns(target_table)
    by_name = {c["name"]: c for c in target_cols}
    keys = key_columns if key_columns is not None else _key_columns_for(target_table)

    # 1 columns
    present = [str(c) for c in clean_df.columns]
    required = [c["name"] for c in target_cols if not c["serial"] and not c["has_default"]]
    missing = [c for c in required if c not in present]
    unknown = [c for c in present if c not in by_name]
    serial_present = [c for c in present if c in by_name and by_name[c]["serial"]]
    if missing or unknown:
        parts = []
        if missing:
            parts.append(f"missing columns: {missing}")
        if unknown:
            parts.append(f"unexpected columns: {unknown}")
        add("columns", "fail", "; ".join(parts) + f". Expected exactly: {required}")
    elif serial_present:
        add("columns", "warn", f"serial/generated columns should be omitted: {serial_present}")
    else:
        add("columns", "pass", f"all {len(required)} required target columns present")

    # 2 types
    type_problems = []
    for col in present:
        info = by_name.get(col)
        if not info:
            continue
        bad = _bad_for_type(_non_blank(clean_df[col]), info["type"])
        if bad:
            type_problems.append(f"{col} ({info['type']}): {len(bad)} bad values, e.g. {bad[:3]}")
    if type_problems:
        add("types", "fail", " | ".join(type_problems))
    else:
        add("types", "pass", "all non-null values match the target column types")

    # 3 not null
    null_problems = []
    for c in target_cols:
        if c["nullable"] or c["serial"] or c["has_default"] or c["name"] not in present:
            continue
        n_null = int(sum(_blank(v) for v in clean_df[c["name"]]))
        if n_null:
            null_problems.append(f"{c['name']}: {n_null} nulls")
    if null_problems:
        add("not_null", "fail", " | ".join(null_problems))
    else:
        add("not_null", "pass", "no nulls in NOT NULL columns")

    # placeholders left in text columns
    ph_problems = []
    for col in present:
        info = by_name.get(col)
        if not info or info["type"] in INT_TYPES | NUM_TYPES | {"date", "boolean"} or info["type"].startswith("timestamp"):
            continue
        hits = [
            str(v).strip()
            for v in clean_df[col]
            if not _blank(v) and str(v).strip().lower() in PLACEHOLDERS
        ]
        if hits:
            ph_problems.append(f"{col}: {len(hits)} placeholder strings, e.g. {sorted(set(hits))[:3]} (should be null)")
    if ph_problems:
        add("placeholders", "fail", " | ".join(ph_problems))
    else:
        add("placeholders", "pass", "no placeholder strings such as nan or N/A left in text columns")

    # 4 key uniqueness
    usable_keys = [k for k in keys if k in present]
    if usable_keys and n_clean:
        sub = clean_df[usable_keys].astype(object)
        mask = ~sub.apply(lambda r: any(_blank(v) for v in r), axis=1)
        dups = int(sub[mask].duplicated().sum())
        if dups:
            add("key_unique", "fail", f"{dups} duplicate rows on key {usable_keys}")
        else:
            add("key_unique", "pass", f"no duplicates on key {usable_keys}")
    else:
        add("key_unique", "pass", "no key columns to check")

    # 5 foreign keys
    apps = lookups.get("core.applications")
    if "app_id" in present and target_table != "core.applications" and apps is not None and "app_id" in apps.columns:
        if len(apps) == 0:
            add("foreign_keys", "fail", "core.applications lookup is empty; load parent table core.applications before running child sources")
        else:
            valid = set()
            for v in apps["app_id"]:
                try:
                    valid.add(int(float(v)))
                except (TypeError, ValueError):
                    pass
            bad_ids = []
            for v in clean_df["app_id"]:
                if _blank(v):
                    continue
                try:
                    if int(float(str(v))) not in valid:
                        bad_ids.append(str(v))
                except ValueError:
                    bad_ids.append(str(v))
            if bad_ids:
                add("foreign_keys", "fail", f"{len(bad_ids)} app_id values not in core.applications, e.g. {bad_ids[:3]}")
            else:
                add("foreign_keys", "pass", "all app_id values exist in core.applications")
    else:
        add("foreign_keys", "pass", "no foreign keys to check")

    # 6 value rules
    rule_problems = []
    for col in present:
        if col in RANGE_RULES:
            lo, hi = RANGE_RULES[col]
            nums = [float(v.replace(",", "")) for v in _non_blank(clean_df[col]) if _is_float(v)]
            bad = [n for n in nums if (lo is not None and n < lo) or (hi is not None and n > hi)]
            if bad:
                rule_problems.append(f"{col}: {len(bad)} values outside [{lo}, {hi}], e.g. {bad[:3]}")
        if col == "sentiment":
            bad = [v for v in _non_blank(clean_df[col]) if v not in SENTIMENTS]
            if bad:
                rule_problems.append(f"sentiment: {len(bad)} values not in {sorted(SENTIMENTS)}, e.g. {sorted(set(bad))[:3]}")
    if rule_problems:
        add("value_rules", "fail", " | ".join(rule_problems))
    else:
        add("value_rules", "pass", "value ranges and allowed values are valid")

    # 7 reconciliation
    dup_removed = n_in - n_clean - n_rej
    if n_in > 0 and n_clean == 0:
        add("reconciliation", "fail", f"no clean rows were produced from {n_in} input rows")
    elif n_clean + n_rej > n_in:
        add("reconciliation", "warn", f"clean ({n_clean}) + rejected ({n_rej}) is more than input ({n_in})")
    else:
        add("reconciliation", "pass", f"{n_in} in = {n_clean} clean + {n_rej} rejected + {dup_removed} duplicates removed")

    # 8 reject ratio
    ratio = (n_rej / n_in) if n_in else 0.0
    if ratio > 0.6:
        add("reject_ratio", "fail", f"{ratio:.0%} of rows rejected")
    elif ratio > 0.3:
        add("reject_ratio", "warn", f"{ratio:.0%} of rows rejected")
    else:
        add("reject_ratio", "pass", f"{ratio:.0%} of rows rejected")

    reasons: dict[str, int] = {}
    if n_rej and "_reject_reason" in rejected_df.columns:
        vc = rejected_df["_reject_reason"].fillna("unknown").astype(str).value_counts()
        reasons = {str(k): int(v) for k, v in vc.items()}

    report = {
        "passed": all(c["status"] != "fail" for c in checks),
        "checks": checks,
        "counts": {"input": n_in, "clean": n_clean, "rejected": n_rej, "duplicates_removed": dup_removed},
        "sample_clean": clean_df.head(10).to_dict("records") if n_clean else [],
        "sample_rejected": rejected_df.head(10).to_dict("records") if n_rej else [],
        "reject_reasons": reasons,
    }
    return _json_safe(report)