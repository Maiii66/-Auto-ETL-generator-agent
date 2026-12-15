"""Build the simulated HR source Postgres (source_db) from real Play Store + GitHub data.

Reads secrets only via os.getenv after load_dotenv(). Does not clean or inject fake errors.
"""
from __future__ import annotations

import os
import random
import sys
import time
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv
from faker import Faker
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]

# FIX: load .env immediately, before anything reads os.getenv (the GitHub token was
# previously loaded too late, inside get_engine(), after the GitHub calls had run).
load_dotenv(ROOT / ".env")

PLAYSTORE_DIR = ROOT / "data" / "raw" / "playstore"
APPS_CSV = PLAYSTORE_DIR / "googleplaystore.csv"
REVIEWS_CSV = PLAYSTORE_DIR / "googleplaystore_user_reviews.csv"

GITHUB_REPOS = [
    "pallets/flask",
    "django/django",
    "psf/requests",
    "encode/httpx",
    "tiangolo/fastapi",
    "pandas-dev/pandas",
]
TARGET_APPS = 60
TARGET_EMPLOYEES = 150
RANDOM_SEED = 42
MIN_RATE_LIMIT_REMAINING = 200


def select_company_apps() -> pd.DataFrame:
    """Pick 60 distinct apps: name appears in reviews (case-insensitive), numeric Reviews, top by Reviews."""
    apps = pd.read_csv(APPS_CSV, dtype=str)
    reviews = pd.read_csv(REVIEWS_CSV, dtype=str)
    apps["_name"] = apps["App"].str.strip().str.lower()
    reviews["_name"] = reviews["App"].str.strip().str.lower()
    review_names = set(reviews["_name"].dropna())
    selected = apps[apps["_name"].isin(review_names)].copy()
    selected["_reviews_num"] = pd.to_numeric(selected["Reviews"], errors="coerce")
    selected = selected[selected["_reviews_num"].notna()]
    selected = selected.sort_values("_reviews_num", ascending=False).drop_duplicates(
        subset=["_name"], keep="first"
    )
    top = selected.head(TARGET_APPS).copy()
    if len(top) < TARGET_APPS:
        print(f"Warning: only {len(top)} apps matched the selection criteria (wanted {TARGET_APPS}).")
    return top.reset_index(drop=True)


def github_token() -> str:
    """Return the cleaned GitHub token (no spaces or quotes), or an empty string."""
    token = os.getenv("GITHUB_TOKEN") or ""
    return token.strip().strip('"').strip("'").strip()


def github_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "auto-etl-agent-data-gen"}
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def check_github_access() -> None:
    """Print whether the token loaded (never the token itself) and the remaining API calls."""
    token_loaded = bool(github_token())
    print(f"GitHub token loaded: {'yes' if token_loaded else 'NO'}")
    if not token_loaded:
        print("No GITHUB_TOKEN found. Add GITHUB_TOKEN=... to .env (project root) and retry.")
        print("No tables were written.")
        sys.exit(1)

    try:
        resp = requests.get("https://api.github.com/rate_limit", headers=github_headers(), timeout=20)
    except requests.RequestException as exc:
        print(f"Could not reach GitHub: {exc}")
        print("No tables were written. Check your network and try again.")
        sys.exit(1)

    if resp.status_code == 401:
        print("GitHub rejected the token (HTTP 401). It may be wrong or expired. Create a new one.")
        print("No tables were written.")
        sys.exit(1)
    if resp.status_code != 200:
        print(f"GitHub rate-limit check failed: HTTP {resp.status_code}")
        print("No tables were written.")
        sys.exit(1)

    core = resp.json().get("rate", {})
    limit = core.get("limit", "?")
    remaining = core.get("remaining", 0)
    print(f"GitHub API limit: {limit}, remaining: {remaining}")
    if isinstance(remaining, int) and remaining < MIN_RATE_LIMIT_REMAINING:
        print(f"Fewer than {MIN_RATE_LIMIT_REMAINING} API calls left. Wait for the reset and retry.")
        print("No tables were written.")
        sys.exit(1)


def fetch_github_contributors() -> list[dict[str, str]]:
    """Fetch real contributors from public repos. Exits with a clear message on failure/rate limit."""
    headers = github_headers()
    per_page = 100
    seen: set[str] = set()
    contributors: list[dict[str, str]] = []

    for repo in GITHUB_REPOS:
        page = 1
        while len(contributors) < TARGET_EMPLOYEES:
            url = f"https://api.github.com/repos/{repo}/contributors"
            try:
                resp = requests.get(
                    url,
                    headers=headers,
                    params={"per_page": per_page, "page": page},
                    timeout=20,
                )
            except requests.RequestException as exc:
                print(f"GitHub API request failed for {repo} (page {page}): {exc}")
                print("No tables were written. Check your network and try again.")
                sys.exit(1)

            if resp.status_code != 200:
                remaining = resp.headers.get("X-RateLimit-Remaining", "?")
                reset = resp.headers.get("X-RateLimit-Reset", "?")
                print(f"GitHub API error for {repo} (page {page}): HTTP {resp.status_code}")
                print(f"Rate limit remaining={remaining}, reset={reset}. Response: {resp.text[:300]}")
                print("No tables were written. Check GITHUB_TOKEN or wait for rate limit reset, then retry.")
                sys.exit(1)

            page_items = resp.json()
            if not page_items:
                break

            for item in page_items:
                login = item.get("login")
                if not login or login.lower() in seen:
                    continue
                if "[bot]" in login.lower():
                    continue
                seen.add(login.lower())
                # Fetch profile for the real display name (public). Keep minimal fields.
                name = login
                profile_url = f"https://api.github.com/users/{login}"
                try:
                    profile = requests.get(profile_url, headers=headers, timeout=20)
                    if profile.status_code == 200:
                        payload = profile.json()
                        name = payload.get("name") or login
                    elif profile.status_code in (403, 429):
                        remaining = profile.headers.get("X-RateLimit-Remaining", "?")
                        reset = profile.headers.get("X-RateLimit-Reset", "?")
                        print(f"GitHub API rate limited while fetching profile for {login}.")
                        print(f"Rate limit remaining={remaining}, reset={reset}.")
                        print("No tables were written. Wait for rate limit reset, then retry.")
                        sys.exit(1)
                    # other non-200 profile responses: fall back to login as name
                except requests.RequestException as exc:
                    print(f"GitHub API request failed fetching profile for {login}: {exc}")
                    print("No tables were written. Check your network and try again.")
                    sys.exit(1)

                contributors.append({"login": login, "display_name": name})
                if len(contributors) >= TARGET_EMPLOYEES:
                    break
                time.sleep(0.1)

            page += 1
            time.sleep(0.1)

        if len(contributors) >= TARGET_EMPLOYEES:
            break

    if not contributors:
        print("GitHub API returned no contributors. No tables were written.")
        sys.exit(1)
    print(f"Fetched {len(contributors[:TARGET_EMPLOYEES])} real GitHub contributors.")
    return contributors[:TARGET_EMPLOYEES]


def build_employees(contributors: list[dict[str, str]]) -> pd.DataFrame:
    faker = Faker()
    Faker.seed(RANDOM_SEED)
    rng = random.Random(RANDOM_SEED)
    roles = ["Developer", "QA Engineer", "DevOps", "Analyst", "Project Manager"]

    rows = []
    for idx, person in enumerate(contributors, start=1):
        # hired_on stored as text with a MIX of formats (YYYY-MM-DD and DD/MM/YYYY).
        hire_date = faker.date_between(start_date="-10y", end_date="-6m")
        if rng.random() < 0.5:
            hired_on = hire_date.strftime("%Y-%m-%d")
        else:
            hired_on = hire_date.strftime("%d/%m/%Y")
        rows.append(
            {
                "emp_id": idx,
                "login": person["login"],
                "display_name": person["display_name"],
                "work_email": faker.company_email(),  # synthetic (public GitHub email usually null)
                "mobile": faker.phone_number(),        # synthetic
                "job_title": rng.choice(roles),
                "hired_on": hired_on,
            }
        )
    return pd.DataFrame(rows)


def build_assignments(employees: pd.DataFrame, app_ids: list[int]) -> pd.DataFrame:
    # Assignments are simulated: each employee is assigned to 1-3 of the 60 apps.
    rng = random.Random(RANDOM_SEED)
    rows = []
    for emp_id in employees["emp_id"]:
        n_apps = rng.randint(1, 3)
        chosen_apps = rng.sample(app_ids, k=n_apps)
        for app_id in chosen_apps:
            rows.append(
                {
                    "emp_id": int(emp_id),
                    "app_id": int(app_id),
                    "role_on_app": rng.choice(["Developer", "QA Engineer", "DevOps", "Analyst"]),
                    "pct_time": rng.choice([25, 50, 75, 100]),
                }
            )
    return pd.DataFrame(rows)


def get_engine():
    password = os.getenv("SOURCE_DB_PASSWORD")
    if not password:
        print("SOURCE_DB_PASSWORD is not set. Add it to .env (not printed) and retry.")
        sys.exit(1)
    url = f"postgresql+psycopg2://source_user:{password}@localhost:5433/source_db"
    return create_engine(url, future=True)


def main() -> None:
    if not APPS_CSV.exists() or not REVIEWS_CSV.exists():
        print(f"Missing Play Store files under {PLAYSTORE_DIR}")
        sys.exit(1)

    check_github_access()

    top_apps = select_company_apps()
    contributors = fetch_github_contributors()
    employees = build_employees(contributors)

    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS assignments"))
        conn.execute(text("DROP TABLE IF EXISTS employees"))
        conn.execute(text("DROP TABLE IF EXISTS applications"))
        conn.execute(
            text(
                """
                CREATE TABLE applications (
                    app_id serial PRIMARY KEY,
                    app_title text,
                    genre text
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE employees (
                    emp_id serial PRIMARY KEY,
                    login text,
                    display_name text,
                    work_email text,
                    mobile text,
                    job_title text,
                    hired_on text
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE assignments (
                    emp_id int,
                    app_id int,
                    role_on_app text,
                    pct_time int
                )
                """
            )
        )

        app_rows = [
            {"app_title": row["App"], "genre": row.get("Category")}
            for _, row in top_apps.iterrows()
        ]
        conn.execute(
            text("INSERT INTO applications (app_title, genre) VALUES (:app_title, :genre)"),
            app_rows,
        )

        emp_rows = employees.to_dict(orient="records")
        conn.execute(
            text(
                """
                INSERT INTO employees (emp_id, login, display_name, work_email, mobile, job_title, hired_on)
                VALUES (:emp_id, :login, :display_name, :work_email, :mobile, :job_title, :hired_on)
                """
            ),
            emp_rows,
        )

        app_id_rows = conn.execute(text("SELECT app_id FROM applications ORDER BY app_id")).fetchall()
        app_ids = [int(r[0]) for r in app_id_rows]
        assignments = build_assignments(employees, app_ids)
        conn.execute(
            text(
                """
                INSERT INTO assignments (emp_id, app_id, role_on_app, pct_time)
                VALUES (:emp_id, :app_id, :role_on_app, :pct_time)
                """
            ),
            assignments.to_dict(orient="records"),
        )

        counts = {}
        for table in ("applications", "employees", "assignments"):
            counts[table] = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()

    print("Source DB build complete (source_db).")
    for table, count in counts.items():
        print(f"  {table}: {count}")


if __name__ == "__main__":
    main()
