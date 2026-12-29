from __future__ import annotations

import pandas as pd
import pytest

from src.agents import qa
from src.agents.coder import GUARD_RULES, SYSTEM_PROMPT
from src.pipeline import _feedback_guard
from src.config import ROOT
from src.filetypes import read_table
from src.sandbox.guard import check_code

SNAPSHOT = ROOT / "data" / "snapshots" / "8494fb4387a0fbed" / "app_feedback.csv"

TARGET_COLUMNS = [
    {"name": "feedback_id", "type": "integer", "nullable": False, "serial": True, "has_default": True},
    {"name": "app_id", "type": "integer", "nullable": False, "serial": False, "has_default": False},
    {"name": "comment", "type": "text", "nullable": True, "serial": False, "has_default": False},
    {"name": "sentiment", "type": "text", "nullable": True, "serial": False, "has_default": False},
    {"name": "sentiment_polarity", "type": "numeric", "nullable": True, "serial": False, "has_default": False},
    {"name": "sentiment_subjectivity", "type": "numeric", "nullable": True, "serial": False, "has_default": False},
]

LOOKUPS = {
    "core.applications": pd.DataFrame(
        {
            "app_id": ["5", "40", "50"],
            "app_name": ["8 Ball Pool", "Agar.io", "Adobe Acrobat Reader"],
        }
    )
}

REFERENCE_TRANSFORM = '''import pandas as pd

TARGET_COLUMNS = ["app_id", "comment", "sentiment", "sentiment_polarity", "sentiment_subjectivity"]
SENTIMENTS = {"Positive", "Negative", "Neutral"}
PLACEHOLDERS = {"", "n/a", "na", "nan", "none", "null"}


def transform(df, lookups):
    apps = lookups.get("core.applications")
    lookup = {}
    if apps is not None:
        for _, row in apps.iterrows():
            lookup[str(row["app_name"]).strip().lower()] = int(row["app_id"])

    clean = []
    rejected = []
    for _, row in df.iterrows():
        reason = row["_parse_error"] if "_parse_error" in df.columns else ""
        app_name = str(row["App"]).strip()
        app_id = lookup.get(app_name.lower())
        if not reason and app_id is None:
            reason = "Unmatched app name"
        sentiment = str(row["Sentiment"]).strip()
        if sentiment.lower() in PLACEHOLDERS:
            sentiment = ""
        if not reason and sentiment and sentiment not in SENTIMENTS:
            reason = "Invalid sentiment"
        polarity = None
        subjectivity = None
        if not reason:
            for col, lo, hi in (("Sentiment_Polarity", -1, 1), ("Sentiment_Subjectivity", 0, 1)):
                raw = str(row[col]).strip().lower()
                if raw in PLACEHOLDERS:
                    continue
                try:
                    val = float(raw)
                except ValueError:
                    reason = "Invalid numeric " + col
                    break
                if not (lo <= val <= hi):
                    reason = "Out of range " + col
                    break
                if col == "Sentiment_Polarity":
                    polarity = val
                else:
                    subjectivity = val
        if reason:
            rej = row.to_dict()
            rej["_reject_reason"] = reason
            rejected.append(rej)
        else:
            comment = str(row["Translated_Review"]).strip()
            if comment.lower() in PLACEHOLDERS:
                comment = ""
            clean.append({
                "app_id": app_id,
                "comment": comment or None,
                "sentiment": sentiment or None,
                "sentiment_polarity": polarity,
                "sentiment_subjectivity": subjectivity,
            })

    clean_df = pd.DataFrame(clean, columns=TARGET_COLUMNS)
    if len(clean_df):
        clean_df = clean_df.drop_duplicates(subset=["app_id", "comment"], keep="first")
    rejected_df = pd.DataFrame(rejected) if rejected else pd.DataFrame(
        columns=list(df.columns) + ["_reject_reason"]
    )
    return clean_df, rejected_df
'''


def test_app_feedback_snapshot_produces_qa_passing_rows(monkeypatch):
    monkeypatch.setattr(qa, "_load_target_columns", lambda _table: TARGET_COLUMNS)
    assert SNAPSHOT.exists()

    df_raw = read_table(SNAPSHOT)
    assert list(df_raw.columns) == [
        "App",
        "Translated_Review",
        "Sentiment",
        "Sentiment_Polarity",
        "Sentiment_Subjectivity",
        "_parse_error",
    ]
    assert check_code(REFERENCE_TRANSFORM) == []

    namespace = {}
    exec(compile(REFERENCE_TRANSFORM, "<reference_transform>", "exec"), namespace)
    clean_df, rejected_df = namespace["transform"](df_raw.copy(), LOOKUPS)

    report = qa.run_qa(
        clean_df, rejected_df, len(df_raw), "sales.app_feedback", LOOKUPS, None, ["app_id", "comment"]
    )
    assert report["passed"], [c for c in report["checks"] if c["status"] == "fail"]
    assert report["counts"] == {"input": 750, "clean": 291, "rejected": 70, "duplicates_removed": 389}


def test_run_qa_reports_empty_parent_lookup_clearly(monkeypatch):
    monkeypatch.setattr(qa, "_load_target_columns", lambda _table: TARGET_COLUMNS)
    clean = pd.DataFrame(
        [
            {
                "app_id": 5,
                "comment": "x",
                "sentiment": "Positive",
                "sentiment_polarity": 0.5,
                "sentiment_subjectivity": 0.5,
            }
        ]
    )

    report = qa.run_qa(
        clean,
        pd.DataFrame(),
        1,
        "sales.app_feedback",
        {"core.applications": pd.DataFrame(columns=["app_id", "app_name"])},
        None,
        ["app_id", "comment"],
    )

    fk = next(c for c in report["checks"] if c["name"] == "foreign_keys")
    assert fk["status"] == "fail"
    assert "core.applications lookup is empty" in fk["detail"]


def test_coder_prompt_includes_guard_rules():
    assert "Allowed imports only" in GUARD_RULES
    assert "Forbidden attributes" in GUARD_RULES
    assert GUARD_RULES in SYSTEM_PROMPT
    assert "Never invent a default, synthetic, or hash-based app_id" in SYSTEM_PROMPT


def test_guard_feedback_includes_every_violation():
    violations = ["Forbidden import: csv (line 4)", "Forbidden call: eval (line 9)"]

    feedback = _feedback_guard(violations)

    assert all(v in feedback for v in violations)


def test_pipeline_fails_fast_when_parent_lookup_is_empty(monkeypatch):
    import src.pipeline as pipeline

    monkeypatch.setattr(
        pipeline,
        "_load_run_full",
        lambda _id: {
            "notification_id": 1,
            "source_type": "csv",
            "source_name": "sales.app_feedback",
            "object_name": "app_feedback.csv",
            "row_count": 1,
            "columns": ["A"],
            "details": {},
            "target_override": None,
            "profile": {"columns": {}},
        },
    )
    monkeypatch.setattr(
        pipeline,
        "find_mapping_entry",
        lambda _n: {"target_table": "sales.app_feedback", "key_columns": ["app_id", "comment"]},
    )
    monkeypatch.setattr(pipeline, "_load_target_columns", lambda _t: TARGET_COLUMNS)
    monkeypatch.setattr(pipeline, "_fetch_lookups", lambda: {"core.applications": pd.DataFrame(columns=["app_id", "app_name"])})
    monkeypatch.setattr(pipeline, "load_source_dataframe", lambda _n: pd.DataFrame({"A": ["1"]}))
    saved: list[dict] = []
    monkeypatch.setattr(pipeline, "_db_update_run", lambda _rid, **kw: saved.append(kw))
    monkeypatch.setattr(pipeline, "_db_update_notification", lambda *_a, **_kw: None)
    monkeypatch.setattr(pipeline, "generate_code", lambda *_a, **_kw: pytest.fail("generate_code should not be called"))

    result = pipeline.run_pipeline(1, max_attempts=3)

    assert result["status"] == "needs_help"
    assert "core.applications is empty" in [item for item in saved if "error_log" in item][-1]["error_log"]["reason"]


def test_pipeline_healing_receives_all_guard_violations(monkeypatch):
    import src.pipeline as pipeline

    monkeypatch.setattr(
        pipeline,
        "_load_run_full",
        lambda _id: {
            "notification_id": 1,
            "source_type": "csv",
            "source_name": "sales.app_feedback",
            "object_name": "app_feedback.csv",
            "row_count": 1,
            "columns": ["A"],
            "details": {},
            "target_override": None,
            "profile": {"columns": {}},
        },
    )
    monkeypatch.setattr(
        pipeline,
        "find_mapping_entry",
        lambda _n: {"target_table": "sales.app_feedback", "key_columns": ["app_id", "comment"]},
    )
    saved: list[dict] = []
    monkeypatch.setattr(pipeline, "_db_update_run", lambda _rid, **kw: saved.append(kw))
    monkeypatch.setattr(pipeline, "_db_update_notification", lambda *_a, **_kw: None)
    monkeypatch.setattr(pipeline, "load_source_dataframe", lambda _n: pd.DataFrame({"A": ["1"]}))
    monkeypatch.setattr(pipeline, "_fetch_lookups", lambda: {})
    monkeypatch.setattr(
        pipeline,
        "generate_code",
        lambda *_a, **_kw: "import csv\ndef transform(df, lookups):\n    eval('x')\n    return df, df\n",
    )

    result = pipeline.run_pipeline(1, max_attempts=1)

    assert result["status"] == "needs_help"
    saved_error = [item for item in saved if "error_log" in item][-1]["error_log"]
    details = "\n".join(c["detail"] for c in saved_error["attempts"][0]["failed_checks"])
    assert "Forbidden import: csv (line 1)" in details
    assert "Forbidden call: eval (line 3)" in details
    assert "Forbidden import: csv (line 1)" in saved_error["last_feedback"]
    assert "Forbidden call: eval (line 3)" in saved_error["last_feedback"]
