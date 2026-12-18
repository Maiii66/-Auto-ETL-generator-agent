"""LLM wrapper with Gemini-first/Groq-fallback, disk cache, and JSON parsing."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from src.config import ROOT

load_dotenv(ROOT / ".env")

CACHE_DIR = ROOT / "data" / "cache" / "llm"


def _cache_enabled() -> bool:
    return os.getenv("LLM_CACHE", "on").strip().lower() not in {"off", "0", "false", "no"}


def _cache_key(prompt: str, system: str, json_mode: bool) -> str:
    payload = json.dumps(
        {"prompt": prompt, "system": system, "json_mode": json_mode},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def _cache_get(key: str) -> str | None:
    if not _cache_enabled():
        return None
    path = _cache_path(key)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        text = data.get("text")
        if isinstance(text, str):
            print("LLM cache hit")
            return text
    except Exception:
        return None
    return None


def _cache_set(key: str, text: str, provider: str, model: str) -> None:
    if not _cache_enabled():
        return
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        payload = {"provider": provider, "model": model, "text": text}
        _cache_path(key).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        # Cache failures must not break the main flow.
        pass


def _is_retryable_provider_error(exc: Exception) -> bool:
    name = exc.__class__.__name__.lower()
    msg = str(exc).lower()
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    if status in {429, 500, 502, 503, 504}:
        return True
    markers = [
        "rate limit",
        "rate_limit",
        "quota",
        "resource_exhausted",
        "resource exhausted",
        "too many requests",
        "429",
        "500",
        "502",
        "503",
        "504",
        "temporarily unavailable",
        "overloaded",
    ]
    if any(m in msg for m in markers):
        return True
    if any(m in name for m in ["ratelimit", "resourceexhausted", "internalserver", "serviceunavailable"]):
        return True
    # google-genai/groq often expose response/status on nested attrs
    resp = getattr(exc, "response", None)
    resp_status = getattr(resp, "status_code", None)
    if resp_status in {429, 500, 502, 503, 504}:
        return True
    return False


def _approx_tokens(text: str) -> int:
    # Rough approximation when provider usage is unavailable.
    if not text:
        return 0
    return max(1, round(len(text) / 4))


def _format_usage(provider: str, model: str, prompt: str, system: str, text: str, usage: Any) -> str:
    in_tok = None
    out_tok = None
    total_tok = None
    if provider == "gemini" and usage is not None:
        in_tok = getattr(usage, "prompt_token_count", None)
        out_tok = getattr(usage, "candidates_token_count", None)
        total_tok = getattr(usage, "total_token_count", None)
    elif provider == "groq" and usage is not None:
        in_tok = getattr(usage, "prompt_tokens", None)
        out_tok = getattr(usage, "completion_tokens", None)
        total_tok = getattr(usage, "total_tokens", None)
    if in_tok is None:
        in_tok = _approx_tokens(prompt + "\n" + system)
    if out_tok is None:
        out_tok = _approx_tokens(text)
    if total_tok is None:
        total_tok = (in_tok or 0) + (out_tok or 0)
    return (
        f"LLM provider={provider} model={model} "
        f"input_tokens~{in_tok} output_tokens~{out_tok} total_tokens~{total_tok} "
        f"chars_in={len(prompt) + len(system)} chars_out={len(text)}"
    )


def _call_gemini(prompt: str, system: str, json_mode: bool) -> str:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")
    model = os.getenv("GEMINI_MODEL")
    if not model:
        raise RuntimeError("GEMINI_MODEL is not set.")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=system or None,
        response_mime_type="application/json" if json_mode else None,
    )

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = client.models.generate_content(model=model, contents=prompt, config=config)
            text = resp.text or ""
            print(_format_usage("gemini", model, prompt, system, text, getattr(resp, "usage_metadata", None)))
            return text
        except Exception as exc:  # noqa: BLE001 - provider SDK raises varied errors
            last_exc = exc
            if attempt == 0:
                time.sleep(1.5)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def _call_groq(prompt: str, system: str, json_mode: bool) -> str:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not set.")
    model = os.getenv("GROQ_MODEL")
    if not model:
        raise RuntimeError("GROQ_MODEL is not set.")

    from groq import Groq

    client = Groq(api_key=api_key)
    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    kwargs: dict[str, Any] = {"model": model, "messages": messages}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = client.chat.completions.create(**kwargs)
            text = ""
            if resp.choices:
                text = resp.choices[0].message.content or ""
            print(_format_usage("groq", model, prompt, system, text, getattr(resp, "usage", None)))
            return text
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt == 0:
                time.sleep(1.5)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def call_llm(prompt: str, system: str = "", json_mode: bool = False) -> str:
    """Call an LLM (Gemini first, Groq fallback) and return the text response."""
    key = _cache_key(prompt, system, json_mode)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    gemini_key = os.getenv("GEMINI_API_KEY")
    groq_key = os.getenv("GROQ_API_KEY")
    if not gemini_key and not groq_key:
        raise RuntimeError(
            "No LLM provider key is set. Set GEMINI_API_KEY or GROQ_API_KEY in .env (do not hardcode secrets)."
        )

    errors: list[str] = []

    if gemini_key:
        try:
            text = _call_gemini(prompt, system, json_mode)
            _cache_set(key, text, "gemini", os.getenv("GEMINI_MODEL", ""))
            return text
        except Exception as exc:  # noqa: BLE001
            errors.append(f"gemini: {exc.__class__.__name__}: {exc}")
            if not groq_key or not _is_retryable_provider_error(exc):
                # If there is no fallback, or error is not a fallback-eligible provider issue, raise.
                if not groq_key:
                    raise
                # Non-retryable Gemini error but Groq exists: still fall back to be helpful.
                # (Common case: model misconfig) but keep behavior safe and explicit.
                pass
            # fall through to Groq

    if groq_key:
        try:
            text = _call_groq(prompt, system, json_mode)
            _cache_set(key, text, "groq", os.getenv("GROQ_MODEL", ""))
            return text
        except Exception as exc:  # noqa: BLE001
            errors.append(f"groq: {exc.__class__.__name__}: {exc}")
            raise RuntimeError("All LLM providers failed. " + " | ".join(errors)) from exc

    raise RuntimeError("All LLM providers failed. " + " | ".join(errors))


def _strip_json_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        # remove opening fence like ```json or ```
        first_newline = stripped.find("\n")
        if first_newline != -1:
            stripped = stripped[first_newline + 1 :]
        else:
            stripped = stripped[3:]
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


def call_llm_json(prompt: str, system: str = "") -> dict[str, Any]:
    """Call LLM in JSON mode and parse the response into a dict."""
    raw = call_llm(prompt, system=system, json_mode=True)
    text = _strip_json_fences(raw)
    try:
        parsed = json.loads(text)
    except Exception:
        retry_prompt = (
            prompt
            + "\n\nIMPORTANT: Your previous response was not valid JSON. "
            + "Return valid JSON only. No markdown, no explanation."
        )
        raw = call_llm(retry_prompt, system=system, json_mode=True)
        text = _strip_json_fences(raw)
        parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError(f"LLM JSON response must be an object, got {type(parsed).__name__}")
    return parsed
