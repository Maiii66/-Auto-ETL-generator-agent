"""Healing pipeline: profile, then (code -> guard -> sandbox -> QA) up to max_attempts times.

Writes only to audit.* tables and to data/sandbox_runs/. Never touches the final warehouse tables.
"""
from __future__ import annotations

import argparse
import json
import traceback as tb
from pathlib import Path
from typing import Any

from sqlalchemy import text

from src.agents.coder import _fetch_lookups, _load_run_full, generate_code
from src.agents.profiler import find_mapping_entry, load_source_dataframe, run_profiler
from src.agents.qa import _load_target_columns, run_qa
from src.config import ROOT, get_warehouse_engine
from src.sandbox.guard import check_code
from src.sandbox.runner import run_in_sandbox

MAX_SELF_HEALING_ATTEMPTS = 3


# ---------------------------------------------------------------- db helpers (audit.* only)
def _db_update_run(
    run_id: int,
    *,
    status: str | None = None,
    attempts: list[dict[str, Any]] | None = None,
    error_log: dict[str, Any] | None = None,
    qa_report: dict[str, Any] | None = None,
    reset: bool = False,
    finish: bool = False,
) -> None:
    sets: list[str] = []
    params: dict[str, Any] = {"id": run_id}
    if reset:
        sets += ["attempt_count = 0", "qa_report = NULL", "finished_at = NULL"]
    if status:
        sets.append("status = :status")
        params["status"] = status
    if attempts is not None:
        error_log = {"attempts": attempts}
    if error_log is not None:
        sets.append("error_log = CAST(:error_log AS jsonb)")
        params["error_log"] = json.dumps(error_log, default=str, ensure_ascii=False)
    if qa_report is not None:
        sets.append("qa_report = CAST(:qa AS jsonb)")
        params["qa"] = json.dumps(qa_report, default=str, ensure_ascii=False)
    if finish:
        sets.append("finished_at = now()")
    if not sets:
        return
    with get_warehouse_engine().begin() as conn:
        conn.execute(text(f"UPDATE audit.runs SET {', '.join(sets)} WHERE id = :id"), params)


def _db_update_notification(notification_id: int, status: str) -> None:
    with get_warehouse_engine().begin() as conn:
        conn.execute(
            text("UPDATE audit.notifications SET status = :s WHERE id = :id"),
            {"s": status, "id": notification_id},
        )


def mark_failed(run_id: int, exc: BaseException) -> None:
    """Infrastructure/unexpected error (not healable by rewriting code)."""
    run = _load_run_full(run_id)
    _db_update_run(
        run_id,
        status="failed",
        error_log={
            "stage": "exception",
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": "".join(tb.format_exception(type(exc), exc, exc.__traceback__))[-2000:],
        },
        finish=True,
    )
    if run:
        _db_update_notification(int(run["notification_id"]), "failed")


# ---------------------------------------------------------------- feedback builders
def _short(msg: Any, limit: int = 160) -> str:
    line = str(msg or "").strip().splitlines()[0] if str(msg or "").strip() else ""
    return line[:limit]


def _feedback_guard(violations: list[str]) -> str:
    return "The code guard rejected your code:\n- " + "\n- ".join(violations)


def _feedback_sandbox(result: dict[str, Any]) -> str:
    out = f"The sandbox run failed with: {result.get('error')}\n"
    if result.get("traceback"):
        out += "Traceback (end):\n" + str(result["traceback"])[-1500:]
    return out[:3000]


def _feedback_qa(report: dict[str, Any]) -> str:
    lines = ["The code ran, but QA checks failed. Fix these problems:"]
    for c in report["checks"]:
        if c["status"] == "fail":
            lines.append(f"- {c['name']}: {c['detail']}")
    lines.append(f"Counts: {report['counts']}. Top reject reasons: {dict(list(report['reject_reasons'].items())[:5])}")
    return "\n".join(lines)[:3000]


# ---------------------------------------------------------------- main entry
def run_pipeline(
    run_id: int,
    max_attempts: int = MAX_SELF_HEALING_ATTEMPTS,
) -> dict[str, Any]:
    if not 1 <= max_attempts <= MAX_SELF_HEALING_ATTEMPTS:
        raise ValueError(
            f"max_attempts must be between 1 and {MAX_SELF_HEALING_ATTEMPTS}."
        )

    run = _load_run_full(run_id)
    if not run:
        raise RuntimeError(f"Run not found: {run_id}")
    nid = int(run["notification_id"])
    notification = {
        "source_type": run["source_type"],
        "source_name": run["source_name"],
        "object_name": run["object_name"],
        "row_count": run.get("row_count"),
        "columns": run.get("columns"),
        "details": run.get("details") or {},
        "target_override": run.get("target_override"),
    }

    mapping = find_mapping_entry(notification)
    if not mapping or not mapping.get("target_table"):
        reason = f"No mapping in config/source_mapping.yaml for {notification['object_name']}"
        _db_update_run(run_id, status="needs_help", error_log={"reason": reason}, finish=True)
        _db_update_notification(nid, "needs_help")
        print(f"Run {run_id}: needs_help. {reason}")
        return {"run_id": run_id, "status": "needs_help", "attempts": [], "qa_report": None}

    target_table = str(mapping["target_table"])
    key_columns = [str(k) for k in (mapping.get("key_columns") or [])]

    try:
        if run.get("profile") is None or run.get("status") in ("started", "profiling"):
            print(f"Run {run_id}: profiling {notification['object_name']} ...")
            try:
                run_profiler(run_id)
            except SystemExit:
                pass
            run = _load_run_full(run_id) or run
            if run.get("status") == "needs_help":
                print(f"Run {run_id}: needs_help (profiler stopped).")
                return {"run_id": run_id, "status": "needs_help", "attempts": [], "qa_report": None}

        attempts: list[dict[str, Any]] = []
        _db_update_run(run_id, status="coding", attempts=attempts, reset=True)
        _db_update_notification(nid, "processing")

        df_raw = load_source_dataframe(notification)
        lookups = _fetch_lookups()
        apps_lookup = lookups.get("core.applications")
        if (
            target_table != "core.applications"
            and apps_lookup is not None
            and len(apps_lookup) == 0
            and any(c["name"] == "app_id" for c in _load_target_columns(target_table))
        ):
            reason = (
                "Parent table core.applications is empty; load/approve the HR applications "
                "source before running child sources."
            )
            _db_update_run(run_id, status="needs_help", error_log={"reason": reason}, finish=True)
            _db_update_notification(nid, "needs_help")
            print(f"Run {run_id}: needs_help. {reason}")
            return {"run_id": run_id, "status": "needs_help", "attempts": [], "qa_report": None}
        input_rows = int(len(df_raw))

        previous_code: str | None = None
        feedback: str | None = None

        for attempt in range(1, max_attempts + 1):
            rec: dict[str, Any] = {"attempt": attempt, "stage": "llm", "ok": False, "summary": "", "failed_checks": []}
            qa_report: dict[str, Any] | None = None

            try:
                code = generate_code(run_id, previous_code=previous_code, error_feedback=feedback)
            except Exception as exc:  # noqa: BLE001
                rec["summary"] = f"code generation failed: {_short(exc)}"
                feedback = None
                print(f"Attempt {attempt}/{max_attempts}: {rec['summary']}")
                attempts.append(rec)
                _db_update_run(run_id, status="healing", attempts=attempts)
                continue
            previous_code = code

            violations = check_code(code)
            if violations:
                rec.update(stage="guard", summary="guard rejected code: " + "; ".join(violations))
                rec["failed_checks"] = [{"name": "guard", "detail": v} for v in violations]
                feedback = _feedback_guard(violations)
            else:
                result = run_in_sandbox(
                    code=code, df_raw=df_raw, lookups=lookups, run_id=run_id, attempt=attempt, timeout=90
                )
                if not result.get("ok"):
                    rec.update(stage="sandbox", summary=f"sandbox failed: {result.get('error')}")
                    rec["failed_checks"] = [{
                        "name": "sandbox",
                        "detail": "\n".join(
                            part for part in (
                                str(result.get("error") or ""),
                                str(result.get("traceback") or "")[-2000:],
                            ) if part
                        ),
                    }]
                    feedback = _feedback_sandbox(result)
                else:
                    qa_report = run_qa(
                        result["clean_df"], result["rejected_df"], input_rows, target_table,
                        lookups, result, key_columns,
                    )
                    failed = [c for c in qa_report["checks"] if c["status"] == "fail"]
                    rec["stage"] = "qa"
                    if failed:
                        rec["summary"] = "QA failed: " + ", ".join(c["name"] for c in failed)
                        rec["failed_checks"] = [{"name": c["name"], "detail": c["detail"]} for c in failed]
                        feedback = _feedback_qa(qa_report)
                    else:
                        rec.update(ok=True, summary="QA passed")

            attempts.append(rec)
            print(f"Attempt {attempt}/{max_attempts}: {rec['summary']}")

            if rec["ok"]:
                run_dir = Path(result.get("run_dir") or (ROOT / "data" / "sandbox_runs" / f"run_{run_id}" / f"attempt_{attempt}"))
                final_dir = run_dir.parent / "final"
                final_dir.mkdir(parents=True, exist_ok=True)
                result["clean_df"].to_csv(final_dir / "clean.csv", index=False)
                result["rejected_df"].to_csv(final_dir / "rejected.csv", index=False)
                (final_dir / "transform.py").write_text(code, encoding="utf-8")
                _db_update_run(run_id, status="awaiting_approval", attempts=attempts, qa_report=qa_report, finish=True)
                _db_update_notification(nid, "awaiting_approval")
                _print_summary(qa_report)
                return {"run_id": run_id, "status": "awaiting_approval", "attempts": attempts, "qa_report": qa_report}

            _db_update_run(run_id, status="healing", attempts=attempts)

        last = attempts[-1] if attempts else {}
        _db_update_run(
            run_id,
            status="needs_help",
            error_log={"attempts": attempts, "last_error": last.get("summary"), "last_feedback": feedback or ""},
            finish=True,
        )
        _db_update_notification(nid, "needs_help")
        print(f"Run {run_id}: needs_help after {max_attempts} attempts. A person must review it.")
        return {"run_id": run_id, "status": "needs_help", "attempts": attempts, "qa_report": None}

    except Exception as exc:  # noqa: BLE001
        mark_failed(run_id, exc)
        raise


def _print_summary(report: dict[str, Any]) -> None:
    c = report["counts"]
    print(f"\nQA summary: input {c['input']} | clean {c['clean']} | rejected {c['rejected']} | duplicates removed {c['duplicates_removed']}")
    for chk in report["checks"]:
        print(f"  [{chk['status'].upper():4}] {chk['name']}: {chk['detail'][:110]}")
    if report["reject_reasons"]:
        print("  Reject reasons:", dict(list(report["reject_reasons"].items())[:5]))
    print("Run is now awaiting approval.")


def _newest_started_run() -> int:
    with get_warehouse_engine().connect() as conn:
        row = conn.execute(text("SELECT id FROM audit.runs WHERE status = 'started' ORDER BY id DESC LIMIT 1")).first()
    if not row:
        raise RuntimeError("No run with status 'started'. Pass --run-id N.")
    return int(row[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the profile -> code -> sandbox -> QA healing loop.")
    parser.add_argument("--run-id", type=int, default=None)
    parser.add_argument(
        "--max-attempts",
        type=int,
        choices=range(1, MAX_SELF_HEALING_ATTEMPTS + 1),
        default=MAX_SELF_HEALING_ATTEMPTS,
    )
    args = parser.parse_args(argv)
    run_id = args.run_id if args.run_id is not None else _newest_started_run()
    result = run_pipeline(run_id, max_attempts=args.max_attempts)
    return 0 if result["status"] == "awaiting_approval" else 1


if __name__ == "__main__":
    raise SystemExit(main())