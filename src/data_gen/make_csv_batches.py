"""Create raw CSV batches from Google Play data for the 60 company applications.

Reads app titles from source_db (applications). Keeps source data raw/untouched.
Does not copy anything into data/incoming_csv/.
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]
PLAYSTORE_DIR = ROOT / "data" / "raw" / "playstore"
APPS_CSV = PLAYSTORE_DIR / "googleplaystore.csv"
REVIEWS_CSV = PLAYSTORE_DIR / "googleplaystore_user_reviews.csv"
BATCH_DIR = ROOT / "data" / "raw" / "batches"
INCOMING_DIR = ROOT / "data" / "incoming_csv"

PERF_BATCHES = 4
FEEDBACK_BATCHES = 4
FEEDBACK_LIMIT = 3000


def get_engine():
    load_dotenv(ROOT / ".env")
    password = os.getenv("SOURCE_DB_PASSWORD")
    if not password:
        print("SOURCE_DB_PASSWORD is not set. Add it to .env (not printed) and retry.")
        sys.exit(1)
    url = f"postgresql+psycopg2://source_user:{password}@localhost:5433/source_db"
    return create_engine(url, future=True)


def load_company_app_names() -> set[str]:
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("SELECT app_title FROM applications")).fetchall()
    names = {str(r[0]).strip().lower() for r in rows if r[0] is not None}
    if not names:
        print("No applications found in source_db. Run build_sources.py first.")
        sys.exit(1)
    return names


def split_into_batches(df: pd.DataFrame, n: int) -> list[pd.DataFrame]:
    if df.empty:
        return [df.copy() for _ in range(n)]
    size = math.ceil(len(df) / n)
    return [df.iloc[i * size : (i + 1) * size].copy() for i in range(n)]


def main() -> None:
    if not APPS_CSV.exists() or not REVIEWS_CSV.exists():
        print(f"Missing Play Store files under {PLAYSTORE_DIR}")
        sys.exit(1)

    app_names = load_company_app_names()

    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)  # create only; do not copy anything into it

    apps = pd.read_csv(APPS_CSV, dtype=str)
    apps["_name"] = apps["App"].str.strip().str.lower()
    perf = apps[apps["_name"].isin(app_names)].drop(columns=["_name"]).copy()

    perf_batches = split_into_batches(perf, PERF_BATCHES)
    for i, batch in enumerate(perf_batches, start=1):
        out = BATCH_DIR / f"app_performance_{i}.csv"
        batch.to_csv(out, index=False)
        print(f"wrote {out.name}: {len(batch)} rows")

    reviews = pd.read_csv(REVIEWS_CSV, dtype=str)
    reviews["_name"] = reviews["App"].str.strip().str.lower()
    feedback = reviews[reviews["_name"].isin(app_names)].drop(columns=["_name"]).copy()
    feedback = feedback.head(FEEDBACK_LIMIT)

    feedback_batches = split_into_batches(feedback, FEEDBACK_BATCHES)
    for i, batch in enumerate(feedback_batches, start=1):
        out = BATCH_DIR / f"app_feedback_{i}.csv"
        batch.to_csv(out, index=False)
        print(f"wrote {out.name}: {len(batch)} rows")

    print(f"Done. Batches in {BATCH_DIR}. incoming_csv exists but nothing was copied into it.")


if __name__ == "__main__":
    main()
