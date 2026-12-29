"""Sources page: upload CSV files, check live connections, and poll the Postgres source."""
from __future__ import annotations

import fnmatch
import html
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st
import yaml
from sqlalchemy import text

from src.config import (
    INCOMING_DIR,
    MAPPING_FILE,
    get_source_engine,
    get_warehouse_engine,
    postgres_source_enabled,
)
from src.filetypes import fingerprint_bytes, fingerprint_file, match_name, read_table
from src.heartbeat import age
from src.ui.db import notification_schema_warnings, start_processing
from src.watcher.csv_watcher import _load_csv_mappings, process_csv_file
from src.watcher.pg_watcher import DEFAULT_TABLES, poll_once
from src.filetypes import list_sheets
from src.connectors.excel_connector import (
    check_source,
    list_sources,
    pick_key_column,
    register_source,
    remove,
    set_active,
)

_SOURCE_TABLES = ("applications", "employees", "assignments")
_WAREHOUSE_TABLES = (
    "core.applications",
    "it.employees",
    "it.assignments",
    "sales.app_performance",
    "sales.app_feedback",
)
_DOCKER_NOT_RUNNING = (
    "Docker Desktop is not running. Open it and wait until it says the engine is running."
)
_DOCKER_IMAGE_MISSING = (
    r"Image missing. Build it once: docker build -t etl-sandbox docker\sandbox"
)
_SANDBOX_DETAIL = "AI code runs with no network, 512 MB RAM, 1 CPU, read-only files"


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _result(
    ok: bool,
    detail: str = "",
    error: str = "",
    ms: int = 0,
    counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    return {"ok": ok, "detail": detail, "error": error, "ms": ms, "counts": counts or {}}


def _short_error(exc: Exception) -> str:
    message = str(exc)
    for key in ("SOURCE_DB_PASSWORD", "LOADER_PASSWORD", "SANDBOX_DB_PASSWORD"):
        secret = os.getenv(key)
        if secret:
            message = message.replace(secret, "***")
    low = message.lower()
    if "connection refused" in low:
        return (
            "Connection refused: the database container is not running. "
            "Start the configured HR Postgres service or verify SOURCE_DB_HOST/SOURCE_DB_PORT"
        )
    if "password authentication failed" in low:
        return "Wrong password. Check the password in .env"
    first_line = message.splitlines()[0] if message else ""
    return f"{type(exc).__name__}: {first_line[:150]}"


def _connection_detail(engine: Any) -> str:
    url = engine.url
    return f"{url.host}:{url.port} / {url.database} / user {url.username}"


def _check_db(get_engine: Any, tables: tuple[str, ...], qualified: bool) -> dict[str, Any]:
    start = time.perf_counter()
    engine = None
    try:
        engine = get_engine()
        detail = _connection_detail(engine)
        counts: dict[str, int] = {}
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            for table in tables:
                if qualified:
                    schema, name = table.split(".", 1)
                    count_sql = text(f'SELECT COUNT(*) FROM "{schema}"."{name}"')
                else:
                    count_sql = text(f"SELECT COUNT(*) FROM public.{table}")
                counts[table] = int(conn.execute(count_sql).scalar_one() or 0)
        ms = int((time.perf_counter() - start) * 1000)
        return _result(True, detail=detail, ms=ms, counts=counts)
    except Exception as exc:  # noqa: BLE001
        ms = int((time.perf_counter() - start) * 1000)
        return _result(False, error=_short_error(exc), ms=ms)
    finally:
        if engine is not None:
            engine.dispose()


@st.cache_data(ttl=4)
def check_source_db() -> dict[str, Any]:
    return _check_db(get_source_engine, _SOURCE_TABLES, qualified=False)


@st.cache_data(ttl=4)
def check_warehouse() -> dict[str, Any]:
    return _check_db(get_warehouse_engine, _WAREHOUSE_TABLES, qualified=True)


@st.cache_data(ttl=4)
def check_sandbox() -> dict[str, Any]:
    start = time.perf_counter()
    try:
        import docker
        from docker.errors import DockerException, ImageNotFound
    except Exception as exc:  # noqa: BLE001
        return _result(False, error=_short_error(exc), ms=int((time.perf_counter() - start) * 1000))
    try:
        client = docker.from_env(timeout=3)
        client.ping()
        client.images.get("etl-sandbox")
    except ImageNotFound:
        return _result(False, error=_DOCKER_IMAGE_MISSING, ms=int((time.perf_counter() - start) * 1000))
    except DockerException:
        return _result(False, error=_DOCKER_NOT_RUNNING, ms=int((time.perf_counter() - start) * 1000))
    except Exception as exc:  # noqa: BLE001
        error = _DOCKER_NOT_RUNNING if "connection" in str(exc).lower() else _short_error(exc)
        return _result(False, error=error, ms=int((time.perf_counter() - start) * 1000))
    return _result(True, detail=_SANDBOX_DETAIL, ms=int((time.perf_counter() - start) * 1000))


def check_process(name: str, command: str, what: str) -> dict[str, Any]:
    seconds = age(name)
    if seconds is not None and seconds < 15:
        return _result(True, detail=f"Last seen {max(0, int(seconds))}s ago")
    return _result(
        False,
        detail=what,
        error=f"Not running. Start it in a terminal: {command}",
    )


def _chip(result: dict[str, Any]) -> str:
    if result["ok"]:
        label = f"Connected - {result['ms']} ms"
        bg, fg = "#DCFCE7", "#14532D"
    else:
        label = "Not connected"
        bg, fg = "#FEE2E2", "#7F1D1D"
    return f'<span class="pill" style="background:{bg};color:{fg};">{_esc(label)}</span>'


def _connection_card(title: str, result: dict[str, Any]) -> None:
    with st.container(border=True):
        left, right = st.columns([4, 1])
        with left:
            st.markdown(f'<div class="card-title">{_esc(title)}</div>', unsafe_allow_html=True)
            if result["detail"]:
                st.caption(result["detail"])
        with right:
            st.markdown(
                f'<div style="text-align:right;padding-top:4px;">{_chip(result)}</div>',
                unsafe_allow_html=True,
            )
        if not result["ok"]:
            st.error(result["error"])


def _connection_services() -> list[tuple[str, dict[str, Any]]]:
    services = []
    if postgres_source_enabled():
        services.append(("Source Postgres (HR system)", check_source_db()))
    services.extend(
        [
        ("Warehouse Postgres", check_warehouse()),
        ("Sandbox for AI-written code (Docker)", check_sandbox()),
        (
            "Worker",
            check_process("worker", "python -m src.worker", "Background pipeline worker"),
        ),
        (
            "Watcher",
            check_process(
                "watcher",
                "python -m src.watcher.run_watchers",
                (
                    "CSV, Excel, and Postgres watchers"
                    if postgres_source_enabled()
                    else "CSV and Excel watchers"
                ),
            ),
        ),
        ]
    )
    return services


@st.fragment(run_every="6s")
def render_connections() -> None:
    services = _connection_services()
    for offset in range(0, len(services), 3):
        columns = st.columns(3)
        for column, (title, result) in zip(columns, services[offset : offset + 3]):
            with column:
                _connection_card(title, result)


def _target_table(filename: str, mappings: list[dict[str, Any]]) -> str | None:
    mapped_name = match_name(filename)
    for mapping in mappings:
        pattern = mapping.get("file_pattern")
        if pattern and fnmatch.fnmatch(mapped_name, str(pattern)) and mapping.get("target_table"):
            return str(mapping["target_table"])
    return None


def order_uploads_by_load_order(
    uploads: list[dict[str, Any]],
    load_order: list[str] | None = None,
) -> list[dict[str, Any]]:
    if load_order is None:
        if MAPPING_FILE.exists():
            data = yaml.safe_load(MAPPING_FILE.read_text(encoding="utf-8")) or {}
            load_order = data.get("load_order", [])
        else:
            load_order = []
    order = {str(target): index for index, target in enumerate(load_order)}
    return [
        item
        for _, item in sorted(
            enumerate(uploads),
            key=lambda pair: (
                order.get(str(pair[1].get("target_table") or ""), len(order)),
                pair[0],
            ),
        )
    ]


def _lookup_notification(fingerprint: str) -> dict[str, Any] | None:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT id, status FROM audit.notifications WHERE fingerprint = :fingerprint"),
                {"fingerprint": fingerprint},
            ).mappings().first()
        return dict(row) if row else None
    finally:
        engine.dispose()


_ACTIVE_STATUSES = {"new", "started", "processing", "awaiting_approval"}


def _requeue_notification(fingerprint: str) -> dict[str, Any] | None:
    """Latest Inbox entry for this content. If it is finished, add a fresh copy to check again."""
    engine = get_warehouse_engine()
    try:
        with engine.begin() as conn:
            latest = conn.execute(
                text(
                    "SELECT id, status FROM audit.notifications "
                    "WHERE fingerprint = :fp OR fingerprint LIKE :reruns "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"fp": fingerprint, "reruns": f"{fingerprint}:rerun:%"},
            ).mappings().first()
            if latest is None or latest["status"] in _ACTIVE_STATUSES:
                return dict(latest) if latest else None
            new_id = conn.execute(
                text(
                    """
                    INSERT INTO audit.notifications
                        (source_type, source_name, object_name, fingerprint,
                         row_count, columns, details, status)
                    SELECT source_type, source_name, object_name, :new_fp,
                           row_count, columns, details, 'new'
                    FROM audit.notifications
                    WHERE id = :id
                    RETURNING id
                    """
                ),
                {"id": latest["id"], "new_fp": f"{fingerprint}:rerun:{time.time_ns()}"},
            ).scalar_one()
        return {"id": new_id, "status": "new", "requeued": True}
    finally:
        engine.dispose()


def _sanitize_filename(name: str) -> str:
    base = os.path.basename(str(name).replace("\\", "/"))
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    candidate = Path(cleaned)
    extension = candidate.suffix.lower()
    if extension not in {".csv", ".xlsx"}:
        extension = ".csv"
    stem = candidate.stem.lstrip(".") or "upload"
    return f"{stem}{extension}"


def _different_content(path: Path, fingerprint: str) -> bool:
    try:
        return fingerprint_file(path) != fingerprint
    except OSError:
        return True


def save_and_register(name: str, data: bytes) -> dict[str, Any]:
    fingerprint = fingerprint_bytes(data)
    existing = _requeue_notification(fingerprint)
    if existing is not None:
        return {
            "state": "registered" if existing.get("requeued") else "duplicate",
            "id": existing["id"],
            "status": existing["status"],
            "name": name,
        }

    safe_name = _sanitize_filename(name)
    stem = Path(safe_name).stem
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    target = INCOMING_DIR / safe_name
    if target.exists() and _different_content(target, fingerprint):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        extension = Path(safe_name).suffix
        target = INCOMING_DIR / f"{stem}_{stamp}{extension}"
        counter = 1
        while target.exists() and _different_content(target, fingerprint):
            target = INCOMING_DIR / f"{stem}_{stamp}_{counter}{extension}"
            counter += 1
    target.write_bytes(data)
    process_csv_file(target)
    created = _lookup_notification(fingerprint)
    if created is not None:
        return {
            "state": "registered",
            "id": created["id"],
            "status": created["status"],
            "name": name,
        }
    return {"state": "failed", "id": None, "status": None, "name": name}


def _render_upload_tab() -> None:
    if "upload_nonce" not in st.session_state:
        st.session_state["upload_nonce"] = 0
    nonce = int(st.session_state["upload_nonce"])
    files = st.file_uploader(
        "Choose CSV or Excel files",
        type=["csv", "xlsx"],
        accept_multiple_files=True,
        key=f"sources_upload_{nonce}",
    )
    uploaded_files = files or []
    mappings = _load_csv_mappings()
    previews: list[dict[str, Any]] = []

    for uploaded in uploaded_files:
        name = uploaded.name
        data = uploaded.getvalue()
        target_table = _target_table(name, mappings)
        with st.expander(name):
            try:
                df = read_table(data, name=name)
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not read {name}: {_short_error(exc)}")
                continue
            m1, m2, m3 = st.columns(3)
            m1.metric("Rows", len(df))
            m2.metric("Columns", len(df.columns))
            m3.metric("Will load into", target_table or "no mapping")
            if target_table is None:
                st.warning(
                    "No mapping: use Upload only, then choose an existing target in the Inbox, "
                    "rename the file to match a configured pattern, or add a mapping."
                )
            st.dataframe(df.head(5), width="stretch")
        previews.append(
            {
                "file": uploaded,
                "name": name,
                "data": data,
                "target_table": target_table,
            }
        )

    mapped_previews = [item for item in previews if item["target_table"]]
    unmapped_previews = [item for item in previews if not item["target_table"]]
    approver = str(st.session_state.get("approver_name") or "").strip()
    if mapped_previews and not approver:
        st.warning(
            "Enter your name in the sidebar to enable Upload and start processing."
        )
    if unmapped_previews:
        st.info(
            "Unrecognized files can only be uploaded to the Inbox. Choose a target there "
            "before starting them."
        )

    if mapped_previews:
        start_col, upload_col = st.columns(2)
        with start_col:
            start_clicked = st.button(
                "Upload and start processing",
                type="primary",
                disabled=not approver,
            )
        with upload_col:
            upload_only_clicked = st.button(
                "Upload only",
                disabled=not previews,
            )
    else:
        start_clicked = False
        upload_only_clicked = st.button(
            "Upload only",
            disabled=not previews,
        )

    if start_clicked:
        messages: list[tuple[str, str]] = []
        for preview in order_uploads_by_load_order(mapped_previews):
            name = str(preview["name"])
            try:
                outcome = save_and_register(name, preview["data"])
            except Exception as exc:  # noqa: BLE001
                messages.append(("error", f"{name} failed: {_short_error(exc)}"))
                continue
            if outcome["state"] == "failed":
                messages.append(("error", f"{name} could not be registered in the Inbox."))
                continue
            if outcome["state"] == "duplicate" and outcome["status"] != "new":
                messages.append(
                    (
                        "info",
                        f"{name} already exists as notification #{outcome['id']} "
                        f"with status {outcome['status']}; it was not started.",
                    )
                )
                continue
            result = start_processing(int(outcome["id"]), approver)
            if result["ok"]:
                message = (
                    f"{name}: run #{result['run_id']} started. Follow it in Pipeline Runs."
                )
                messages.append(("success", message))
                st.toast(message)
            else:
                messages.append(("info", f"{name}: {result['message']}"))
        if unmapped_previews:
            messages.append(
                (
                    "info",
                    "Unrecognized files were not started. Use Upload only to send them to the Inbox.",
                )
            )
        st.session_state["sources_flash"] = messages
        st.session_state["upload_nonce"] = nonce + 1
        st.rerun()
    elif upload_only_clicked:
        messages = []
        for preview in previews:
            name = str(preview["name"])
            try:
                outcome = save_and_register(name, preview["data"])
            except Exception as exc:  # noqa: BLE001
                messages.append(("error", f"{name} failed: {_short_error(exc)}"))
                continue
            if outcome["state"] == "registered":
                message = f"{name} added to the Inbox (notification #{outcome['id']})."
                messages.append(("success", message))
                st.toast(message)
            elif outcome["state"] == "duplicate":
                messages.append(
                    (
                        "info",
                        f"{name} was already sent (notification #{outcome['id']}, "
                        f"status {outcome['status']}).",
                    )
                )
            else:
                messages.append(("error", f"{name} could not be registered in the Inbox."))
        st.session_state["sources_flash"] = messages
        st.session_state["upload_nonce"] = nonce + 1
        st.rerun()


def _count_notifications() -> int:
    engine = get_warehouse_engine()
    try:
        with engine.connect() as conn:
            return int(conn.execute(text("SELECT COUNT(*) FROM audit.notifications")).scalar_one() or 0)
    finally:
        engine.dispose()


def _postgres_statuses() -> dict[str, str]:
    engine = get_warehouse_engine()
    sql = text(
        """
        SELECT DISTINCT ON (object_name) object_name, status
        FROM audit.notifications
        WHERE source_type = 'postgres'
        ORDER BY object_name, received_at DESC, id DESC
        """
    )
    try:
        with engine.connect() as conn:
            rows = conn.execute(sql).mappings().all()
        return {str(row["object_name"]): str(row["status"] or "none yet") for row in rows}
    finally:
        engine.dispose()


def _render_postgres_tab() -> None:
    check = check_source_db()
    if not check["ok"]:
        st.error(check["error"])
        return
    st.caption(check["detail"])
    try:
        statuses = _postgres_statuses()
    except Exception as exc:  # noqa: BLE001
        st.error(_short_error(exc))
        return
    rows = [
        {
            "table": table,
            "rows now": check["counts"].get(table, 0),
            "last notification status": statuses.get(table, "none yet"),
        }
        for table in DEFAULT_TABLES
    ]
    st.dataframe(rows, width="stretch", hide_index=True)
    st.caption("The watcher checks every 15 seconds.")
    if st.button("Check source for new data now"):
        try:
            before = _count_notifications()
            poll_once(DEFAULT_TABLES, source_name="hr_postgres", last_seen={})
            created = _count_notifications() - before
        except Exception as exc:  # noqa: BLE001
            st.error(_short_error(exc))
            return
        if created > 0:
            st.success(f"{created} new notification(s) created. Open the Inbox to start processing.")
        else:
            st.info("No changes since the last check.")


def _render_excel_connections_tab() -> None:
    load_existing = st.checkbox(
        "Load existing rows now",
        value=True,
        help="Create an Inbox notification for the current workbook contents when connecting.",
    )
    st.caption(
        "How to connect your Excel file: in File Explorer hold Shift, right-click the workbook, "
        "choose Copy as path, then remove the quotes."
    )
    path_text = st.text_input("Workbook path")
    sheets: list[str] = []
    if path_text:
        try:
            sheets = list_sheets(Path(path_text).expanduser().resolve())
        except Exception as exc:
            st.warning(f"Could not read workbook sheets: {type(exc).__name__}: {exc}")
    sheet = st.selectbox("Sheet", sheets) if sheets else None
    target_table = st.selectbox(
        "Target table",
        [
            "core.applications",
            "it.employees",
            "it.assignments",
            "sales.app_performance",
            "sales.app_feedback",
        ],
    )
    key_column = None
    if path_text and sheet:
        try:
            frame = read_table(Path(path_text), sheet=sheet)
            guessed = pick_key_column(frame)
            key_column = st.selectbox(
                "Key column",
                [None] + list(frame.columns),
                index=(list(frame.columns).index(guessed) + 1 if guessed in frame.columns else 0),
                format_func=lambda value: "None (row position)" if value is None else str(value),
            )
            st.dataframe(frame.head(5), width="stretch")
        except Exception as exc:
            st.error(f"Could not preview the sheet: {type(exc).__name__}: {exc}")
    if st.button("Connect workbook", type="primary", disabled=not (path_text and sheet)):
        try:
            source_id = register_source(
                name=Path(path_text).stem,
                path=path_text,
                sheet_name=str(sheet),
                target_table=target_table,
                key_column=key_column,
            )
            st.success(f"Connected workbook #{source_id}.")
            source = {
                "id": source_id,
                "name": Path(path_text).stem,
                "path": str(Path(path_text).expanduser().resolve()),
                "sheet_name": str(sheet),
                "target_table": target_table,
                "key_column": key_column,
                "active": True,
            }
            result = check_source(source, force=True, notify=load_existing)
            if result["state"] == "changed":
                st.success("Existing workbook rows were added to the Inbox.")
            elif result["state"] == "initialized":
                st.info("Workbook connected without loading existing rows.")
            elif result["state"] == "error":
                st.error(f"Workbook connection saved, but its first check failed: {result['detail']}")
            else:
                st.info("No new workbook changes were detected.")
        except Exception as exc:
            st.error(f"Could not connect workbook: {type(exc).__name__}: {exc}")

    st.subheader("Connected workbooks")
    try:
        sources = list_sources()
    except Exception as exc:
        st.error(f"Could not load connected workbooks: {type(exc).__name__}: {exc}")
        return
    if not sources:
        st.info("No workbooks are connected.")
        return
    for source in sources:
        with st.container(border=True):
            st.markdown(f"**{_esc(source['name'])}**")
            st.caption(f"{source['path']} / {source['sheet_name']}")
            chip = "Watching" if source["active"] else "Paused"
            st.caption(f"{chip} · Last checked: {source['last_checked'] or 'never'}")
            if source["last_error"]:
                st.error(source["last_error"])
            c1, c2, c3 = st.columns(3)
            with c1:
                if st.button("Check now", key=f"excel_check_{source['id']}"):
                    result = check_source(source, force=True)
                    if result["state"] == "changed":
                        st.success("A changed Excel snapshot was registered.")
                    elif result["state"] == "unchanged":
                        st.info("No change detected.")
                    else:
                        st.error(str(result["detail"]))
            with c2:
                if st.button("Pause" if source["active"] else "Resume", key=f"excel_toggle_{source['id']}"):
                    set_active(int(source["id"]), not bool(source["active"]))
                    st.rerun()
            with c3:
                if st.button("Disconnect", key=f"excel_remove_{source['id']}"):
                    remove(int(source["id"]))
                    st.rerun()


def _source_tab_labels() -> list[str]:
    labels = ["Upload files"]
    if postgres_source_enabled():
        labels.append("Postgres source")
    labels.append("Connected Excel workbooks")
    return labels


def render_sources_page() -> None:
    st.title("Data Sources")
    if postgres_source_enabled():
        st.caption("Upload CSV or Excel files, check live connections, and poll the HR Postgres source.")
    else:
        st.caption("Sources: CSV and Excel files")
    try:
        for warning in notification_schema_warnings():
            st.warning(warning)
    except Exception as exc:
        st.error(f"Could not verify source registration schema: {type(exc).__name__}: {exc}")
    flash = st.session_state.pop("sources_flash", []) or []
    for kind, message in flash:
        if kind == "success":
            st.success(str(message))
        elif kind == "info":
            st.info(str(message))
        elif kind == "error":
            st.error(str(message))
    st.subheader("Connections")
    render_connections()
    st.subheader("Add data")
    tabs = st.tabs(_source_tab_labels())
    if postgres_source_enabled():
        upload_tab, postgres_tab, excel_tab = tabs
        with upload_tab:
            _render_upload_tab()
        with postgres_tab:
            _render_postgres_tab()
        with excel_tab:
            _render_excel_connections_tab()
    else:
        upload_tab, excel_tab = tabs
        with upload_tab:
            _render_upload_tab()
        with excel_tab:
            _render_excel_connections_tab()