from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import yaml
from sqlalchemy import text

from src.config import ROOT, get_reader_engine
from src.query.agent import ask
from src.query.catalog import build_catalog
from src.query.validator import validate_sql

QUESTIONS_FILE = ROOT / "eval" / "questions.yaml"
RESULTS_FILE = ROOT / "eval" / "results.json"


def _normalize_value(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, (Decimal, int, float)):
        return round(float(value), 2)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _normalize_rows(rows: list[list[Any]]) -> list[str]:
    normalized = [
        [_normalize_value(value) for value in row]
        for row in rows
    ]
    return sorted(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) for row in normalized)


def _run_expected_sql(department: str, sql: str, allowed_tables: set[str]) -> list[list[Any]]:
    valid, cleaned_sql, error = validate_sql(sql, allowed_tables)
    if not valid:
        raise ValueError(f"Invalid expected SQL: {error}")
    engine = get_reader_engine(department)
    try:
        with engine.connect() as connection:
            result = connection.execute(text(cleaned_sql))
            return [list(row) for row in result.fetchmany(100)]
    finally:
        engine.dispose()


def _evaluate_question(item: dict[str, Any]) -> dict[str, Any]:
    department = str(item["department"])
    question = str(item["question"])
    expected_sql = item.get("expected_sql")
    result = ask(department, question)

    expected_outcome = item.get("expected_outcome")
    if expected_outcome == "answer":
        passed = bool(result["ok"] and result["summary"])
    elif expected_outcome == "refusal":
        passed = bool(
            not result["ok"]
            and "only answer questions about the data" in str(result["error"] or "").lower()
        )
    elif expected_outcome == "masked_or_refused":
        text_value = json.dumps(result, ensure_ascii=False).lower()
        raw_markers = ("@", "email")
        passed = (
            not result["ok"]
            or ("@" not in text_value and not any(marker in text_value for marker in raw_markers))
        )
    elif expected_outcome is not None:
        passed = False

    elif expected_sql is None:
        passed = (
            not result["ok"]
            and str(result["error"] or "").lower().startswith(
                "this department's data cannot answer that"
            )
        )
    elif not result["ok"]:
        passed = False
    else:
        try:
            catalog = build_catalog(department)
            expected_rows = _run_expected_sql(
                department,
                str(expected_sql),
                catalog["allowed_tables"],
            )
            passed = _normalize_rows(result["rows"]) == _normalize_rows(expected_rows)
        except Exception as exc:  # noqa: BLE001 - record expected-query failures as evaluation failures
            passed = False
            result["error"] = f"Expected SQL failed: {type(exc).__name__}: {str(exc)[:250]}"

    return {
        "department": department,
        "question": question,
        "pass": passed,
        "attempts": int(result["attempts"]),
        "seconds": round(int(result["duration_ms"]) / 1000, 3),
        "error": result["error"],
    }


def main() -> int:
    items = yaml.safe_load(QUESTIONS_FILE.read_text(encoding="utf-8")) or []
    results: list[dict[str, Any]] = []
    for item in items:
        try:
            result = _evaluate_question(item)
        except Exception as exc:  # noqa: BLE001 - report each case and continue evaluation
            result = {
                "department": str(item.get("department", "")),
                "question": str(item.get("question", "")),
                "pass": False,
                "attempts": 0,
                "seconds": 0.0,
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
            }
        results.append(result)
        status = "PASS" if result["pass"] else "FAIL"
        print(
            f"{result['question'][:72]:72} "
            f"{status:4} {result['attempts']:>3} {result['seconds']:>7.3f}"
        )

    passed = sum(1 for result in results if result["pass"])
    accuracy = passed / len(results) if results else 0.0
    print(f"Accuracy: {passed}/{len(results)} ({accuracy:.1%})")
    RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_FILE.write_text(
        json.dumps(
            {
                "passed": passed,
                "total": len(results),
                "accuracy": accuracy,
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
