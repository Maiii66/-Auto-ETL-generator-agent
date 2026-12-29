from __future__ import annotations

from src.ui import db


class _Result:
    def __init__(self, row=None):
        self._row = row

    def mappings(self):
        return self

    def first(self):
        return self._row


class _Connection:
    def __init__(self, row):
        self.row = row
        self.statements: list[str] = []

    def execute(self, statement, _params=None):
        sql = str(statement)
        self.statements.append(sql)
        if sql.lstrip().startswith("SELECT id, source_type"):
            return _Result(self.row)
        return _Result()


class _Transaction:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, *_args):
        return False


class _Engine:
    def __init__(self, connection):
        self.connection = connection
        self.disposed = False

    def begin(self):
        return _Transaction(self.connection)

    def dispose(self):
        self.disposed = True


def test_start_processing_refuses_unmapped_notification(monkeypatch):
    connection = _Connection(
        {
            "id": 42,
            "source_type": "csv",
            "source_name": "unmapped",
            "object_name": "unrecognized.csv",
            "details": {},
            "target_override": None,
            "status": "new",
        }
    )
    engine = _Engine(connection)
    monkeypatch.setattr(db, "get_warehouse_engine", lambda: engine)
    monkeypatch.setattr(
        db,
        "_audit_schema",
        lambda: {"notifications": ("details", "target_override")},
    )

    result = db.start_processing(42, "Demo Approver")

    assert result["ok"] is False
    assert "no mapping" in result["message"].lower()
    assert len(connection.statements) == 1
    assert engine.disposed
