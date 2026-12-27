from __future__ import annotations

import fnmatch

import pandas as pd

from src.filetypes import is_supported, match_name, read_table


def test_reads_utf8_csv_as_strings_and_preserves_empty_cells(tmp_path):
    path = tmp_path / "utf8.csv"
    path.write_text("name,city\nZoë,\n", encoding="utf-8")

    frame = read_table(path)

    assert frame.to_dict(orient="records") == [{"name": "Zoë", "city": ""}]
    assert all(isinstance(value, str) for value in frame.iloc[0])


def test_reads_latin1_csv(tmp_path):
    path = tmp_path / "latin1.csv"
    path.write_bytes("name\nAndré\n".encode("latin-1"))

    frame = read_table(path)

    assert frame.loc[0, "name"] == "André"


def test_reads_xlsx_as_strings_and_preserves_empty_cells(tmp_path):
    path = tmp_path / "workbook.xlsx"
    pd.DataFrame({"name": ["Ari", None], "count": [7, 8]}).to_excel(path, index=False)

    frame = read_table(path)

    assert frame.to_dict(orient="records") == [
        {"name": "Ari", "count": "7"},
        {"name": "", "count": "8"},
    ]
    assert all(isinstance(value, str) for value in frame.iloc[0])


def test_ignores_excel_temporary_file():
    assert not is_supported("~$x.xlsx")


def test_excel_filename_matches_csv_mapping_pattern():
    mapped_name = match_name("app_feedback_3.xlsx")

    assert mapped_name == "app_feedback_3.csv"
    assert fnmatch.fnmatch(mapped_name, "app_feedback_*.csv")


def test_rejects_unsupported_extension():
    assert not is_supported("source.txt")
