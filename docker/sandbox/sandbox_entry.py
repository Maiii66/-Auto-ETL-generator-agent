from __future__ import annotations

import importlib.util
import json
import time
import traceback
from pathlib import Path

import pandas as pd


INPUT_DIR = Path("/input")
OUTPUT_DIR = Path("/output")
LOOKUPS_DIR = INPUT_DIR / "lookups"


def _load_lookups() -> dict[str, pd.DataFrame]:
    lookups: dict[str, pd.DataFrame] = {}
    if not LOOKUPS_DIR.exists():
        return lookups
    for path in sorted(LOOKUPS_DIR.glob("*.csv")):
        key = path.stem.replace("__", ".")
        lookups[key] = pd.read_csv(path, dtype=str, keep_default_na=False)
    return lookups


def _write_result(payload: dict) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "result.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    start = time.monotonic()
    result = {
        "ok": False,
        "input_rows": 0,
        "clean_rows": 0,
        "rejected_rows": 0,
        "seconds": 0.0,
        "error": None,
        "traceback": None,
    }
    clean_df = pd.DataFrame()
    rejected_df = pd.DataFrame()
    try:
        df = pd.read_csv(INPUT_DIR / "data.csv", dtype=str, keep_default_na=False)
        result["input_rows"] = int(len(df))
        lookups = _load_lookups()

        spec = importlib.util.spec_from_file_location("transform_module", INPUT_DIR / "transform.py")
        if spec is None or spec.loader is None:
            raise RuntimeError("Could not load /input/transform.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        if not hasattr(module, "transform"):
            raise AttributeError("transform.py must define a top-level transform(df, lookups) function")
        transform = module.transform
        out = transform(df, lookups)
        if not isinstance(out, tuple) or len(out) != 2:
            raise ValueError("transform(df, lookups) must return a tuple: (clean_df, rejected_df)")

        clean_df, rejected_df = out
        if not isinstance(clean_df, pd.DataFrame) or not isinstance(rejected_df, pd.DataFrame):
            raise TypeError("transform(df, lookups) must return two pandas DataFrames")

        result["clean_rows"] = int(len(clean_df))
        result["rejected_rows"] = int(len(rejected_df))
        result["ok"] = True
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{exc.__class__.__name__}: {exc}"
        tb = traceback.format_exc()
        result["traceback"] = tb[-2000:]
    finally:
        result["seconds"] = round(time.monotonic() - start, 3)
        try:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            clean_df.to_csv(OUTPUT_DIR / "clean.csv", index=False)
            rejected_df.to_csv(OUTPUT_DIR / "rejected.csv", index=False)
        except Exception as write_exc:  # noqa: BLE001
            # Ensure a result is always written even if output serialization fails.
            result["ok"] = False
            result["error"] = result.get("error") or f"{write_exc.__class__.__name__}: {write_exc}"
            tb = traceback.format_exc()
            result["traceback"] = (result.get("traceback") or tb)[-2000:]
        _write_result(result)


if __name__ == "__main__":
    main()
