"""Background worker: picks up runs started from the UI and processes them one at a time.

Run with: python -m src.worker
"""
from __future__ import annotations

import threading
import time

from sqlalchemy import text

from src.config import get_warehouse_engine
from src.heartbeat import beat
from src.pipeline import mark_failed, run_pipeline

POLL_SECONDS = 5


def _beat_loop() -> None:
    while True:
        beat("worker")
        time.sleep(3)


def claim_next_run() -> int | None:
    """Atomically claim the oldest run with status 'started' (marks it 'profiling')."""
    sql = text(
        """
        UPDATE audit.runs SET status = 'profiling'
        WHERE id = (
            SELECT id FROM audit.runs WHERE status = 'started'
            ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        RETURNING id
        """
    )
    with get_warehouse_engine().begin() as conn:
        row = conn.execute(sql).first()
    return int(row[0]) if row else None


def requeue_stale_active_runs() -> int:
    engine = get_warehouse_engine()
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                """
                WITH requeued AS (
                    UPDATE audit.runs
                    SET status = 'started',
                        finished_at = NULL,
                        started_at = now()
                    WHERE status IN ('profiling', 'coding', 'healing')
                    RETURNING notification_id
                )
                UPDATE audit.notifications n
                SET status = 'started'
                FROM requeued r
                WHERE n.id = r.notification_id
                RETURNING n.id
                """
            )
        ).fetchall()
    return len(rows)


def main() -> None:
    try:
        requeued = requeue_stale_active_runs()
        if requeued:
            print(f"Worker re-queued {requeued} stale run(s).")
    except Exception as exc:
        print(f"Worker: could not re-queue stale runs: {type(exc).__name__}")
    threading.Thread(target=_beat_loop, daemon=True).start()
    print(f"Worker started. Polling every {POLL_SECONDS}s for runs with status 'started'. Ctrl+C to stop.")
    try:
        while True:
            run_id = None
            try:
                run_id = claim_next_run()
            except Exception as exc:  # noqa: BLE001
                print(f"Worker: could not reach the database: {type(exc).__name__}: {str(exc)[:120]}")
            if run_id is None:
                time.sleep(POLL_SECONDS)
                continue
            print(f"\nWorker: processing run {run_id}")
            try:
                result = run_pipeline(run_id)
                print(f"Worker: run {run_id} finished with status {result['status']}")
            except Exception as exc:  # noqa: BLE001
                print(f"Worker: run {run_id} failed: {type(exc).__name__}: {str(exc)[:200]}")
                try:
                    mark_failed(run_id, exc)
                except Exception:  # noqa: BLE001
                    pass
    except KeyboardInterrupt:
        print("\nWorker stopped.")


if __name__ == "__main__":
    main()