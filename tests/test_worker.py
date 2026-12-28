from __future__ import annotations

from contextlib import contextmanager

import src.worker as worker


class _Conn:
    def __init__(self):
        self.sql = ""

    def execute(self, statement):
        self.sql = str(statement)
        return self

    def fetchall(self):
        return [(1,), (2,)]


class _Engine:
    def __init__(self):
        self.conn = _Conn()

    @contextmanager
    def begin(self):
        yield self.conn


def test_stale_recovery_targets_only_active_worker_statuses(monkeypatch):
    engine = _Engine()
    monkeypatch.setattr(worker, "get_warehouse_engine", lambda: engine)

    count = worker.requeue_stale_active_runs()

    assert count == 2
    assert "status IN ('profiling', 'coding', 'healing')" in engine.conn.sql
