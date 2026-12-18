from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import ROOT
from src.sandbox.guard import check_code


SANDBOX_IMAGE = "etl-sandbox"
SANDBOX_RUNS_DIR = ROOT / "data" / "sandbox_runs"


def _safe_stem(key: str) -> str:
    return key.replace(".", "__")


def _write_inputs(
    input_dir: Path,
    code: str,
    df_raw: pd.DataFrame,
    lookups: dict[str, pd.DataFrame] | None,
) -> None:
    input_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / "transform.py").write_text(code, encoding="utf-8")
    df_raw.to_csv(input_dir / "data.csv", index=False)

    lookups_dir = input_dir / "lookups"
    lookups_dir.mkdir(parents=True, exist_ok=True)
    for name, ldf in (lookups or {}).items():
        if not isinstance(ldf, pd.DataFrame):
            raise TypeError(f"Lookup '{name}' must be a pandas DataFrame")
        ldf.to_csv(lookups_dir / f"{_safe_stem(str(name))}.csv", index=False)


def _read_result(output_dir: Path) -> dict[str, Any]:
    result_path = output_dir / "result.json"
    if not result_path.exists():
        return {
            "ok": False,
            "input_rows": 0,
            "clean_rows": 0,
            "rejected_rows": 0,
            "seconds": 0.0,
            "error": "Sandbox did not produce result.json",
            "traceback": None,
        }
    try:
        return json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "input_rows": 0,
            "clean_rows": 0,
            "rejected_rows": 0,
            "seconds": 0.0,
            "error": f"Invalid result.json: {exc.__class__.__name__}: {exc}",
            "traceback": None,
        }


def _read_output_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        if path.stat().st_size == 0:
            return pd.DataFrame()
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def run_in_sandbox(
    code: str,
    df_raw: pd.DataFrame,
    lookups: dict[str, pd.DataFrame] | None,
    run_id: int,
    attempt: int,
    timeout: int = 90,
) -> dict[str, Any]:
    violations = check_code(code)
    if violations:
        return {
            "ok": False,
            "input_rows": int(len(df_raw)),
            "clean_rows": 0,
            "rejected_rows": 0,
            "seconds": 0.0,
            "error": "Code guard violations",
            "traceback": None,
            "violations": violations,
            "clean_df": pd.DataFrame(),
            "rejected_df": pd.DataFrame(),
            "run_dir": None,
        }

    run_dir = SANDBOX_RUNS_DIR / f"run_{run_id}" / f"attempt_{attempt}"
    input_dir = run_dir / "input"
    output_dir = run_dir / "output"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    _write_inputs(input_dir, code, df_raw, lookups)

    try:
        import docker
        from docker.errors import DockerException, ImageNotFound
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            "Docker SDK for Python is not available. Install 'docker' package and ensure Docker is running."
        ) from exc

    try:
        client = docker.from_env()
    except DockerException as exc:
        raise RuntimeError(f"Could not connect to Docker daemon: {exc}") from exc

    container = None
    try:
        try:
            client.images.get(SANDBOX_IMAGE)
        except ImageNotFound as exc:
            raise RuntimeError(
                f"Docker image '{SANDBOX_IMAGE}' not found. Build it with: docker build -t {SANDBOX_IMAGE} docker/sandbox"
            ) from exc

        volumes = {
            str(input_dir.resolve()): {"bind": "/input", "mode": "ro"},
            str(output_dir.resolve()): {"bind": "/output", "mode": "rw"},
        }
        container = client.containers.run(
            SANDBOX_IMAGE,
            detach=True,
            network_mode="none",
            mem_limit="512m",
            memswap_limit="512m",
            nano_cpus=1_000_000_000,
            pids_limit=64,
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            tmpfs={"/tmp": ""},
            volumes=volumes,
            environment={},
            stdout=True,
            stderr=True,
        )

        timed_out = False
        try:
            wait_result = container.wait(timeout=timeout)
        except Exception:
            timed_out = True
            try:
                container.kill()
            except Exception:
                pass
            try:
                container.wait(timeout=5)
            except Exception:
                pass
            wait_result = {"StatusCode": -1}

        logs = ""
        try:
            logs = container.logs(stdout=True, stderr=True, tail=200).decode("utf-8", errors="replace")
        except Exception:
            logs = ""

        result = _read_result(output_dir)
        if timed_out:
            result["ok"] = False
            result["error"] = f"Sandbox timed out after {timeout} seconds"
            result["traceback"] = (result.get("traceback") or logs)[-2000:]
        elif not result.get("ok") and (result.get("error") is None):
            result["error"] = f"Sandbox exited with status {wait_result.get('StatusCode')}"
            if logs:
                result["traceback"] = (result.get("traceback") or logs)[-2000:]

        clean_df = _read_output_csv(output_dir / "clean.csv")
        rejected_df = _read_output_csv(output_dir / "rejected.csv")
        result["clean_df"] = clean_df
        result["rejected_df"] = rejected_df
        result["run_dir"] = str(run_dir)
        result["stdout_tail"] = logs[-2000:] if logs else ""
        result["exit_status"] = wait_result.get("StatusCode") if isinstance(wait_result, dict) else None
        return result
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except Exception:
                pass
        try:
            client.close()
        except Exception:
            pass
