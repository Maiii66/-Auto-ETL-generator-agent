from __future__ import annotations

import json
from typing import Any

import pandas as pd
from sqlalchemy import text

from src.agents.profiler import find_mapping_entry
from src.config import ROOT, get_warehouse_engine


def _q(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _qualified(table: str) -> str:
    parts = table.split(".", 1)
    if len(parts) == 2:
        return f"{_q(parts[0])}.{_q(parts[1])}"
    return _q(table)


def _load_run(conn, run_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        text(
            """
            SELECT r.id AS run_id, r.notification_id, r.status, r.qa_report, r.error_log,
                   n.source_type, n.source_name, n.object_name, n.details, n.target_override,
                   n.status AS notification_status
            FROM audit.runs r
            JOIN audit.notifications n ON n.id = r.notification_id
            WHERE r.id = :run_id
            FOR UPDATE OF r
            """
        ),
        {"run_id": run_id},
    ).mappings().first()
    return dict(row) if row else None


def _target_columns(conn, target_table: str) -> list[dict[str, Any]]:
    if "." in target_table:
        schema, table = target_table.split(".", 1)
    else:
        schema, table = "public", target_table
    rows = conn.execute(
        text(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = :schema AND table_name = :table
            ORDER BY ordinal_position
            """
        ),
        {"schema": schema, "table": table},
    ).mappings().all()
    return [dict(r) for r in rows]


def _cast_expr(col: str, data_type: str) -> str:
    c = f"NULLIF(TRIM({_q(col)}), '')"
    dt = (data_type or "").lower()
    if dt in {"smallint", "integer", "bigint"}:
        return f"CAST(CAST({c} AS numeric) AS {dt})"
    if dt in {"numeric", "decimal", "real", "double precision"}:
        return f"CAST({c} AS {dt})"
    if dt == "boolean":
        return f"CAST({c} AS boolean)"
    if dt == "date":
        return f"CAST({c} AS date)"
    if dt.startswith("timestamp"):
        return f"CAST({c} AS {dt})"
    # text/varchar/other
    return f"CAST({c} AS {dt})" if dt and dt not in {"text", "character varying"} else c


def _friendly_load_error(exc: Exception) -> str:
    msg = str(exc)
    lower = msg.lower()
    if "foreign key" in lower or "violates foreign key constraint" in lower:
        # try to extract referenced table
        ref = None
        for marker in ('is not present in table "', "referenced from table "):
            if marker in msg:
                try:
                    ref = msg.split(marker, 1)[1].split('"', 1)[0]
                except Exception:
                    pass
        if ref:
            return f"Load failed because a referenced parent record is missing (foreign key). Load the parent table first (referenced: {ref}). Details: {msg}"
        return f"Load failed because a referenced parent record is missing (foreign key). Load the parent table first. Details: {msg}"
    if "unique" in lower or "duplicate" in lower:
        return f"Load failed due to a duplicate/key conflict. Details: {msg}"
    if "not null" in lower:
        return f"Load failed because a required value is missing. Details: {msg}"
    return f"Load failed: {msg}"


def _merge_error_log(existing: Any, load_error: str) -> dict[str, Any]:
    base: dict[str, Any]
    if isinstance(existing, dict):
        base = dict(existing)
    elif isinstance(existing, str):
        try:
            parsed = json.loads(existing)
            base = dict(parsed) if isinstance(parsed, dict) else {"previous_error_log": existing}
        except Exception:
            base = {"previous_error_log": existing}
    elif existing is None:
        base = {}
    else:
        base = {"previous_error_log": str(existing)}
    base["load_error"] = load_error
    return base


def load_run(run_id: int, approver: str) -> dict[str, Any]:
    engine = get_warehouse_engine()
    final_dir = ROOT / "data" / "sandbox_runs" / f"run_{run_id}" / "final"
    clean_path = final_dir / "clean.csv"
    rejected_path = final_dir / "rejected.csv"

    notification_id: int | None = None
    try:
        with engine.begin() as conn:
            run = _load_run(conn, run_id)
            if not run:
                return {"ok": False, "rows_loaded": 0, "quarantined": 0, "message": f"Run {run_id} not found."}
            if run["status"] != "awaiting_approval":
                return {"ok": False, "rows_loaded": 0, "quarantined": 0, "message": "Already processed."}

            notification_id = int(run["notification_id"])
            notification = {
                "source_type": run["source_type"],
                "source_name": run["source_name"],
                "object_name": run["object_name"],
                "details": run.get("details") or {},
                "target_override": run.get("target_override"),
            }
            mapping = find_mapping_entry(notification)
            if not mapping or not mapping.get("target_table"):
                raise ValueError(f"No mapping found for {notification.get('source_type')}/{notification.get('object_name')}.")

            target_table = str(mapping["target_table"])
            key_columns = [str(c) for c in (mapping.get("key_columns") or [])]
            load_mode = str(mapping.get("load_mode") or "upsert").lower()

            if not clean_path.exists():
                raise FileNotFoundError(f"Missing clean output: {clean_path}")

            clean_df = pd.read_csv(clean_path, dtype=str, keep_default_na=False)
            rejected_df = pd.DataFrame()
            if rejected_path.exists():
                rejected_df = pd.read_csv(rejected_path, dtype=str, keep_default_na=False)

            staging_table = f"staging.run_{int(run_id)}"
            staging_qualified = _qualified(staging_table)

            # staging table: all clean columns as text
            clean_cols = [str(c) for c in clean_df.columns]
            if not clean_cols:
                # still allow empty load; create no-op staging
                clean_cols = []
            conn.execute(text(f"DROP TABLE IF EXISTS {staging_qualified}"))
            if clean_cols:
                col_defs = ", ".join(f"{_q(c)} text" for c in clean_cols)
                conn.execute(text(f"CREATE TABLE {staging_qualified} ({col_defs})"))

                rows = clean_df.where(pd.notnull(clean_df), "").astype(str).to_dict(orient="records")
                if rows:
                    param_names = [f"p{i}" for i in range(len(clean_cols))]
                    insert_sql = text(
                        f"INSERT INTO {staging_qualified} ({', '.join(_q(c) for c in clean_cols)}) "
                        f"VALUES ({', '.join(':' + p for p in param_names)})"
                    )
                    payload = []
                    for r in rows:
                        payload.append({p: r.get(c, "") for p, c in zip(param_names, clean_cols)})
                    conn.execute(insert_sql, payload)

            rows_loaded = 0
            if clean_cols:
                target_cols = _target_columns(conn, target_table)
                target_by_name = {c["column_name"]: c for c in target_cols}
                insert_cols = [c for c in clean_cols if c in target_by_name]
                if not insert_cols:
                    raise ValueError(f"No clean columns match target table {target_table}.")

                select_exprs = [_cast_expr(c, str(target_by_name[c]["data_type"])) for c in insert_cols]
                col_list = ", ".join(_q(c) for c in insert_cols)
                select_list = ", ".join(select_exprs)
                target_qualified = _qualified(target_table)

                insert_sql = f"INSERT INTO {target_qualified} ({col_list}) SELECT {select_list} FROM {staging_qualified}"
                if load_mode == "insert_ignore":
                    insert_sql += " ON CONFLICT DO NOTHING"
                elif key_columns:
                    conflict_cols = ", ".join(_q(c) for c in key_columns)
                    update_cols = [c for c in insert_cols if c not in key_columns]
                    if update_cols:
                        updates = ", ".join(f"{_q(c)} = EXCLUDED.{_q(c)}" for c in update_cols)
                        insert_sql += f" ON CONFLICT ({conflict_cols}) DO UPDATE SET {updates}"
                    else:
                        insert_sql += f" ON CONFLICT ({conflict_cols}) DO NOTHING"

                result = conn.execute(text(insert_sql))
                rows_loaded = int(result.rowcount or 0)

            quarantined = 0
            if not rejected_df.empty:
                q_rows = []
                for _, row in rejected_df.iterrows():
                    row_dict = {str(k): ("" if pd.isna(v) else str(v)) for k, v in row.to_dict().items()}
                    reason = row_dict.get("_reject_reason") or row_dict.get("reject_reason") or "rejected"
                    q_rows.append(
                        {
                            "run_id": run_id,
                            "target_table": target_table,
                            "row_data": json.dumps(row_dict, ensure_ascii=False),
                            "reason": str(reason),
                        }
                    )
                if q_rows:
                    conn.execute(
                        text(
                            """
                            INSERT INTO audit.quarantine (run_id, target_table, row_data, reason)
                            VALUES (:run_id, :target_table, CAST(:row_data AS jsonb), :reason)
                            """
                        ),
                        q_rows,
                    )
                    quarantined = len(q_rows)

            conn.execute(text(f"DROP TABLE IF EXISTS {staging_qualified}"))

            conn.execute(
                text(
                    """
                    UPDATE audit.runs
                    SET status = 'loaded',
                        rows_loaded = :rows_loaded,
                        quarantined = :quarantined,
                        finished_at = now()
                    WHERE id = :run_id
                    """
                ),
                {
                    "run_id": run_id,
                    "rows_loaded": rows_loaded,
                    "quarantined": quarantined,
                },
            )
            conn.execute(
                text("UPDATE audit.notifications SET status = 'loaded' WHERE id = :id"),
                {"id": notification_id},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO audit.approvals (run_id, stage, decision, approved_by)
                    VALUES (:run_id, 'load', 'approved', :approved_by)
                    """
                ),
                {"run_id": run_id, "approved_by": approver},
            )

        return {
            "ok": True,
            "rows_loaded": rows_loaded,
            "quarantined": quarantined,
            "message": f"Loaded {rows_loaded} row(s) into {target_table}. Quarantined {quarantined} row(s).",
        }
    except Exception as exc:
        # rollback happened automatically; record failure in a new transaction
        err_msg = _friendly_load_error(exc)
        try:
            with engine.begin() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT r.error_log, r.notification_id
                        FROM audit.runs r
                        WHERE r.id = :run_id
                        """
                    ),
                    {"run_id": run_id},
                ).mappings().first()
                existing = row["error_log"] if row else None
                nid = int(row["notification_id"]) if row and row["notification_id"] is not None else notification_id
                merged = _merge_error_log(existing, err_msg)
                conn.execute(
                    text(
                        """
                        UPDATE audit.runs
                        SET status = 'load_failed',
                            error_log = CAST(:error_log AS jsonb),
                            finished_at = now()
                        WHERE id = :run_id
                        """
                    ),
                    {"run_id": run_id, "error_log": json.dumps(merged, ensure_ascii=False)},
                )
                if nid is not None:
                    conn.execute(
                        text("UPDATE audit.notifications SET status = 'failed' WHERE id = :id"),
                        {"id": nid},
                    )
        except Exception:
            pass
        return {"ok": False, "rows_loaded": 0, "quarantined": 0, "message": err_msg}


def reject_run(run_id: int, approver: str) -> dict[str, Any]:
    engine = get_warehouse_engine()
    try:
        with engine.begin() as conn:
            run = conn.execute(
                text(
                    """
                    SELECT r.id, r.status, r.notification_id
                    FROM audit.runs r
                    WHERE r.id = :run_id
                    FOR UPDATE
                    """
                ),
                {"run_id": run_id},
            ).mappings().first()
            if not run:
                return {"ok": False, "rows_loaded": 0, "quarantined": 0, "message": f"Run {run_id} not found."}
            if run["status"] != "awaiting_approval":
                return {"ok": False, "rows_loaded": 0, "quarantined": 0, "message": "Already processed."}

            conn.execute(
                text(
                    """
                    UPDATE audit.runs
                    SET status = 'rejected', finished_at = now()
                    WHERE id = :run_id
                    """
                ),
                {"run_id": run_id},
            )
            conn.execute(
                text("UPDATE audit.notifications SET status = 'rejected' WHERE id = :id"),
                {"id": int(run["notification_id"])},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO audit.approvals (run_id, stage, decision, approved_by)
                    VALUES (:run_id, 'load', 'rejected', :approved_by)
                    """
                ),
                {"run_id": run_id, "approved_by": approver},
            )
        return {"ok": True, "rows_loaded": 0, "quarantined": 0, "message": f"Run {run_id} rejected."}
    except Exception as exc:
        return {"ok": False, "rows_loaded": 0, "quarantined": 0, "message": f"Reject failed: {exc}"}
