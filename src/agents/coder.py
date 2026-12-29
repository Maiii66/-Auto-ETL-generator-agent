from __future__ import annotations

import argparse
import json
import re
from typing import Any

import pandas as pd
from sqlalchemy import text

from src.agents.profiler import find_mapping_entry, get_target_info, load_source_dataframe
from src.config import get_warehouse_engine
from src.llm import call_llm
from src.sandbox.guard import ALLOWED_IMPORTS, ALLOWED_TO_ATTRS, FORBIDDEN_NAMES, check_code
from src.sandbox.runner import run_in_sandbox


GUARD_RULES = (
    "Code guard rules (violations reject the code):\n"
    f"- Allowed imports only: {', '.join(sorted(ALLOWED_IMPORTS))}.\n"
    f"- Forbidden names/calls: {', '.join(sorted(FORBIDDEN_NAMES))}.\n"
    "- Forbidden attributes: any dunder (__*), eval, query, read_* (e.g. pd.read_csv), "
    f"and to_* except {', '.join(sorted(ALLOWED_TO_ATTRS))}.\n"
    "- Subscript keys must not be f-strings or dynamically built strings. Allowed: constant keys, "
    "names, integer index arithmetic (+ or - with an int constant), and bitwise boolean masks (&, |, ^). "
    "Dunder string keys are forbidden.\n"
    "- Exactly one top-level def transform(df, lookups): returning (clean_df, rejected_df)."
)

SYSTEM_PROMPT = """You write one Python function transform(df, lookups)
using only pandas, numpy, re, datetime, math, json, decimal. df has ALL columns as raw
strings (placeholders like '', 'N/A', 'nan' are plain strings). lookups is a dict of
DataFrames, for example lookups['core.applications'] with app_id, app_name. Return
(clean_df, rejected_df). clean_df has exactly the target column names (skip serial/
generated columns), proper types, placeholders converted to None, whitespace trimmed,
duplicates on the target's natural key removed, and lookups resolved case-insensitively.
rejected_df has the original rows that cannot be loaded plus a _reject_reason column.
No file, network or database access. Never hand-write character-by-character CSV parsing;
use pandas or the csv module on strings instead. If df contains a _parse_error column,
reject rows where it is non-empty with _reject_reason set to that value and omit it from
clean_df. Never invent a default, synthetic, or hash-based app_id: resolve app_id
case-insensitively from lookups['core.applications'] and reject unmatched app names.
Validate domain rules and
reject invalid rows (e.g. sentiment must be Negative/Neutral/Positive,
sentiment_polarity in [-1, 1], sentiment_subjectivity in [0, 1]).
Return only a single ```python code block.

""" + GUARD_RULES


def _extract_python_code(text: str) -> str:
    match = re.search(r"```python\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    match = re.search(r"```\s*(.*?)```", text, flags=re.DOTALL)
    if match:
        return match.group(1).strip()
    return text.strip()


def _load_run_full(run_id: int) -> dict[str, Any] | None:
    sql = text(
        """
        SELECT r.id AS run_id, r.notification_id, r.status, r.attempt_count, r.profile, r.generated_code,
               n.source_type, n.source_name, n.object_name, n.row_count, n.columns, n.details,
               n.target_override,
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
    result["details"] = _parse_details(result.get("details"))
    return result


def _select_run_id(explicit_run_id: int | None) -> int:
    if explicit_run_id is not None:
        return explicit_run_id
    sql = text(
        """
        SELECT id FROM audit.runs
        WHERE status IN ('profiled', 'started', 'coded', 'sandbox_failed')
        ORDER BY id DESC
        LIMIT 1
        """
    )
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        row = conn.execute(sql).mappings().first()
    if not row:
        raise RuntimeError("No suitable run found. Pass --run-id explicitly.")
    return int(row["id"])


def _json_load_maybe(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return value
    return value


def _parse_details(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _sample_rows(df: pd.DataFrame, n: int = 5) -> list[dict[str, Any]]:
    sample = df.head(n).copy()
    return json.loads(sample.to_json(orient="records"))


def _fetch_lookups() -> dict[str, pd.DataFrame]:
    # Only fetch lookups needed for mapping resolution. Read-only SELECT.
    engine = get_warehouse_engine()
    lookups: dict[str, pd.DataFrame] = {}
    with engine.connect() as conn:
        lookups["core.applications"] = pd.read_sql_query(
            text("SELECT app_id, app_name FROM core.applications"), conn
        ).astype(str)
    return lookups


def _save_generated_code(run_id: int, code: str) -> int:
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                UPDATE audit.runs
                SET generated_code = :code,
                    attempt_count = COALESCE(attempt_count, 0) + 1
                WHERE id = :run_id
                RETURNING attempt_count
                """
            ),
            {"run_id": run_id, "code": code},
        ).mappings().one()
    return int(row["attempt_count"])


def _set_run_status(run_id: int, status: str, error_log: dict[str, Any] | None = None) -> None:
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE audit.runs
                SET status = :status,
                    error_log = CASE WHEN :error_log IS NULL THEN error_log ELSE CAST(:error_log AS jsonb) END
                WHERE id = :run_id
                """
            ),
            {
                "run_id": run_id,
                "status": status,
                "error_log": json.dumps(error_log, ensure_ascii=False) if error_log is not None else None,
            },
        )


def generate_code(run_id: int, previous_code: str | None = None, error_feedback: str | None = None) -> str:
    run = _load_run_full(run_id)
    if not run:
        raise RuntimeError(f"Run not found: {run_id}")

    notification = {
        "source_type": run["source_type"],
        "source_name": run["source_name"],
        "object_name": run["object_name"],
        "row_count": run.get("row_count"),
        "columns": run.get("columns"),
        "details": run.get("details") or {},
    }
    mapping_entry = find_mapping_entry(notification)
    if not mapping_entry:
        raise RuntimeError(f"No mapping entry found for {notification.get('object_name')}")

    target_table = mapping_entry.get("target_table")
    target_info = get_target_info(str(target_table)) if target_table else None
    profile = _json_load_maybe(run.get("profile"))
    if profile is None:
        raise RuntimeError(f"Run {run_id} has no saved profile. Run the profiler first.")

    df = load_source_dataframe(notification)
    sample_rows = _sample_rows(df, 5)

    prompt_payload = {
        "task": "Write transform(df, lookups) for this ETL mapping.",
        "notification": notification,
        "mapping_entry": mapping_entry,
        "target_table_info": target_info,
        "profile": profile,
        "sample_rows": sample_rows,
        "constraints": [
            GUARD_RULES,
            "Use only pandas, numpy, re, datetime, math, json, decimal.",
            "No file, network, database access.",
            "Return (clean_df, rejected_df).",
            "clean_df must contain exactly the target column names (skip serial/generated columns).",
            "rejected_df must include original row data plus _reject_reason.",
        ],
    }
    prompt = json.dumps(prompt_payload, ensure_ascii=False, default=str)
    if previous_code or error_feedback:
        prompt += "\n\nPREVIOUS_CODE:\n" + (previous_code or "")
        prompt += "\n\nERROR_FEEDBACK:\n" + (error_feedback or "")
        prompt += "\n\nRegenerate the full transform(df, lookups) function. Return only a single ```python code block."

    raw = call_llm(prompt, system=SYSTEM_PROMPT, json_mode=False)
    code = _extract_python_code(raw)
    if not code:
        raise RuntimeError("LLM returned empty code.")
    _save_generated_code(run_id, code)
    return code


def _print_sandbox_result(result: dict[str, Any]) -> None:
    print(f"Sandbox ok: {result.get('ok')}")
    if result.get("error"):
        print(f"Error: {result.get('error')}")
    print(
        f"Rows - input: {result.get('input_rows', 0)} clean: {result.get('clean_rows', 0)} rejected: {result.get('rejected_rows', 0)}"
    )
    clean_df = result.get("clean_df")
    if isinstance(clean_df, pd.DataFrame) and not clean_df.empty:
        print("First 5 clean rows:")
        print(clean_df.head(5).to_string(index=False))
    else:
        print("First 5 clean rows: <none>")

    rejected_df = result.get("rejected_df")
    if isinstance(rejected_df, pd.DataFrame) and not rejected_df.empty and "_reject_reason" in rejected_df.columns:
        counts = rejected_df["_reject_reason"].fillna("unknown").astype(str).value_counts().head(10)
        print("Reject reason counts:")
        for reason, count in counts.items():
            print(f"- {reason}: {int(count)}")
    else:
        print("Reject reason counts: <none>")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate and sandbox-test transform code for an ETL run.")
    parser.add_argument("--run-id", type=int, default=None, help="Run ID (default: newest profiled/started/coded run)")
    args = parser.parse_args(argv)

    run_id = _select_run_id(args.run_id)
    run = _load_run_full(run_id)
    if not run:
        raise RuntimeError(f"Run not found: {run_id}")

    notification = {
        "source_type": run["source_type"],
        "source_name": run["source_name"],
        "object_name": run["object_name"],
        "row_count": run.get("row_count"),
        "columns": run.get("columns"),
    }
    df_raw = load_source_dataframe(notification)
    lookups = _fetch_lookups()

    code = generate_code(run_id)
    violations = check_code(code)
    if violations:
        print("Guard result: FAIL")
        for v in violations:
            print(f"- {v}")
        print("Regenerating once with guard feedback...")
        code = generate_code(run_id, previous_code=code, error_feedback="Guard violations:\n- " + "\n- ".join(violations))
        violations = check_code(code)

    if violations:
        print("Guard result: FAIL")
        for v in violations:
            print(f"- {v}")
        _set_run_status(run_id, "sandbox_failed", {"stage": "guard", "violations": violations})
        print("Run status: sandbox_failed")
        return 1

    print("Guard result: PASS")

    attempt = int(run.get("attempt_count") or 0) + 1
    result = run_in_sandbox(code=code, df_raw=df_raw, lookups=lookups, run_id=run_id, attempt=attempt, timeout=90)

    run_dir = result.get("run_dir")
    if run_dir:
        from pathlib import Path

        Path(run_dir).mkdir(parents=True, exist_ok=True)
        (Path(run_dir) / "transform.py").write_text(code, encoding="utf-8")
        print(f"Saved transform: {Path(run_dir) / 'transform.py'}")

    if result.get("ok"):
        _set_run_status(run_id, "coded", None)
        print("Run status: coded")
    else:
        _set_run_status(
            run_id,
            "sandbox_failed",
            {
                "stage": "sandbox",
                "error": result.get("error"),
                "traceback": result.get("traceback"),
                "violations": result.get("violations"),
            },
        )
        print("Run status: sandbox_failed")

    _print_sandbox_result(result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())