from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import get_warehouse_engine


def main() -> int:
    engine = get_warehouse_engine()
    with engine.connect() as conn:
        runs = conn.execute(
            text(
                """
                SELECT r.status, r.attempt_count, r.qa_report,
                       r.rows_loaded, r.quarantined,
                       n.source_type, n.row_count
                FROM audit.runs r
                JOIN audit.notifications n ON n.id = r.notification_id
                """
            )
        ).mappings().all()
    engine.dispose()

    terminal = {"loaded", "needs_help", "failed", "load_failed"}
    total = len(runs)
    loaded = [r for r in runs if r["status"] == "loaded"]
    success_denominator = sum(1 for r in runs if r["status"] in terminal)
    success_rate = len(loaded) / success_denominator if success_denominator else 0.0
    attempt_values = [int(r["attempt_count"] or 0) for r in loaded]
    average_attempts = sum(attempt_values) / len(attempt_values) if attempt_values else 0.0
    healed = sum(1 for r in loaded if int(r["attempt_count"] or 0) > 1)
    source_counts = Counter(str(r["source_type"] or "unknown") for r in runs)

    qa_failures: Counter[str] = Counter()
    for run in runs:
        report = run["qa_report"]
        if isinstance(report, str):
            try:
                report = json.loads(report)
            except json.JSONDecodeError:
                report = None
        if isinstance(report, dict):
            for check in report.get("checks", []):
                if isinstance(check, dict) and check.get("status") == "fail":
                    qa_failures[str(check.get("name", "unknown"))] += 1

    row_values = [int(r["row_count"] or 0) for r in runs if r["row_count"] is not None]
    report = {
        "measured_scope": "Measured on this system's current audit.runs rows",
        "total_runs": total,
        "success_rate": round(success_rate, 4),
        "average_attempts_for_loaded_runs": round(average_attempts, 3),
        "loaded_runs_healed": healed,
        "per_source_type_counts": dict(source_counts),
        "qa_failure_reasons_ranked": [
            {"reason": reason, "count": count}
            for reason, count in qa_failures.most_common()
        ],
        "average_rows": round(sum(row_values) / len(row_values), 3) if row_values else 0.0,
    }

    output = ROOT / "eval" / "ingestion_results.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Saved: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
