from __future__ import annotations

import csv
import hashlib
import shutil
import time
from io import BytesIO
from pathlib import Path

import pandas as pd

SUPPORTED_EXTENSIONS = {".csv", ".xlsx"}
_LOCKED_FILE_MESSAGE = "The file is locked. Close it in Excel, save, and try again."
SNAPSHOT_ROOT = Path(__file__).resolve().parents[1] / "data" / "snapshots"


def snapshot_file(path: str | Path, fingerprint: str) -> Path:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"Source file not found: {source}")
    directory = SNAPSHOT_ROOT / fingerprint[:16]
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / source.name
    shutil.copy2(source, target)
    return target.resolve()


def is_temp_file(name: str | Path) -> bool:
    filename = Path(name).name
    lowered = filename.lower()
    return (
        filename.startswith(("~$", ".~lock"))
        or lowered.endswith((".tmp", ".crdownload"))
        or filename == ".gitkeep"
    )


def is_supported(path: str | Path) -> bool:
    candidate = Path(path)
    return candidate.suffix.lower() in SUPPORTED_EXTENSIONS and not is_temp_file(candidate.name)


def source_type_for(path: str | Path) -> str:
    suffix = Path(path).suffix.lower()
    if suffix == ".xlsx":
        return "excel"
    if suffix == ".csv":
        return "csv"
    raise ValueError(f"Unsupported file type: {suffix or '(no extension)'}")


def match_name(filename: str | Path) -> str:
    return f"{Path(filename).stem}.csv"


def fingerprint_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_sheets(path: str | Path) -> list[str]:
    candidate = Path(path)
    if candidate.suffix.lower() != ".xlsx":
        raise ValueError("Only .xlsx workbooks support sheet listing")
    with pd.ExcelFile(candidate, engine="openpyxl") as workbook:
        return list(workbook.sheet_names)


def _parse_csv_record(cell: str) -> list[str]:
    try:
        return next(csv.reader([cell]))
    except (csv.Error, StopIteration):
        return []


def _unwrap_double_encoded_csv(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.shape[1] != 1 or frame.empty:
        return frame
    header = str(frame.columns[0])
    header_fields = _parse_csv_record(header)
    if len(header_fields) < 2 or any(not field.strip() for field in header_fields):
        return frame

    cells = [str(value) for value in frame.iloc[:, 0].tolist()]
    sample = cells[:100]
    expected = len(header_fields)
    good = sum(1 for cell in sample if len(_parse_csv_record(cell)) == expected)
    if good < (len(sample) * 9 + 9) // 10:
        return frame

    rows: list[list[str]] = []
    errors: list[str] = []
    for cell in cells:
        fields = _parse_csv_record(cell)
        if len(fields) == expected:
            rows.append(fields)
            errors.append("")
        else:
            rows.append([fields[0] if fields else ""] + [""] * (expected - 1))
            errors.append(f"Malformed CSV row: expected {expected} fields, got {len(fields)}")
    result = pd.DataFrame(rows, columns=header_fields, dtype=str)
    if any(errors):
        result["_parse_error"] = errors
    return result


def _read_csv(source: str | Path | BytesIO, nrows: int | None) -> pd.DataFrame:
    last_error: UnicodeDecodeError | None = None
    for encoding in ("utf-8", "latin-1"):
        try:
            frame = pd.read_csv(
                source,
                dtype=str,
                encoding=encoding,
                keep_default_na=False,
                nrows=nrows,
            ).astype(str)
            return _unwrap_double_encoded_csv(frame)
        except UnicodeDecodeError as exc:
            last_error = exc
            if isinstance(source, BytesIO):
                source.seek(0)
    assert last_error is not None
    raise last_error


def _read_excel(
    source: str | Path | BytesIO,
    nrows: int | None,
    sheet: str | int | None = None,
) -> pd.DataFrame:
    with pd.ExcelFile(source, engine="openpyxl") as workbook:
        sheet_names = workbook.sheet_names
        if sheet is not None:
            if isinstance(sheet, int):
                if sheet < 0 or sheet >= len(sheet_names):
                    raise ValueError(f"Sheet index out of range: {sheet}")
                candidates = [sheet_names[sheet]]
            else:
                if sheet not in sheet_names:
                    raise ValueError(f"Worksheet not found: {sheet}")
                candidates = [sheet]
        else:
            candidates = sheet_names
        for sheet_name in candidates:
            frame = pd.read_excel(
                workbook,
                sheet_name=sheet_name,
                dtype=str,
                keep_default_na=False,
                nrows=nrows,
            ).astype(str)
            if len(frame.columns) > 0:
                return frame
    return pd.DataFrame()


def read_table(
    path_or_bytes: str | Path | bytes,
    name: str | None = None,
    nrows: int | None = None,
    sheet: str | int | None = None,
) -> pd.DataFrame:
    if isinstance(path_or_bytes, bytes):
        path = None
        data = path_or_bytes
    else:
        path = Path(path_or_bytes)
        data = None
    filename = name or (path.name if path else "")
    if not filename or not is_supported(filename):
        raise ValueError(f"Unsupported source file: {filename or '(unknown name)'}")

    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        if data is not None:
            source: str | Path | BytesIO = BytesIO(data)
        else:
            assert path is not None
            source = path
        return _read_csv(source, nrows)

    if data is not None:
        return _read_excel(BytesIO(data), nrows, sheet=sheet)

    assert path is not None
    for attempt in range(11):
        try:
            return _read_excel(path, nrows, sheet=sheet)
        except PermissionError as exc:
            if attempt == 10:
                raise PermissionError(_LOCKED_FILE_MESSAGE) from exc
            time.sleep(1)
    raise AssertionError("Unreachable")
