"""AI ticket classification engine using Google Gemini (OpenAI-compatible API) + hybrid rules."""

import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from openai import OpenAI

from .prompts import SYSTEM_PROMPT, build_user_prompt
from .rules import apply_deterministic_rules, detect_prompt_injection, fallback_classify
from .schemas import ClassificationSource, LLMClassificationPayload, TicketInput, TriageResult

# Always resolve .env from the repository root regardless of current working directory.
_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=_ENV_PATH)

logger = logging.getLogger(__name__)

_PLACEHOLDER_KEYS = {"", "replace_me", "your_gemini_api_key_here", "your_api_key_here"}
DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
_COMPATIBLE_FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-latest")


def get_llm_config() -> dict:
    """Read Gemini configuration dynamically from environment variables."""
    # Allow live .env edits outside pytest without requiring a server restart.
    if "PYTEST_CURRENT_TEST" not in os.environ and _ENV_PATH.exists():
        load_dotenv(dotenv_path=_ENV_PATH, override=True)

    raw_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    model = (os.getenv("LLM_MODEL") or DEFAULT_MODEL).strip()
    base_url = (os.getenv("LLM_BASE_URL") or DEFAULT_BASE_URL).strip()
    try:
        timeout_seconds = max(3.0, min(60.0, float(os.getenv("LLM_TIMEOUT_SECONDS", "20"))))
    except ValueError:
        timeout_seconds = 20.0
    try:
        max_retries = max(0, min(4, int(os.getenv("LLM_MAX_RETRIES", "2"))))
    except ValueError:
        max_retries = 2

    is_placeholder = raw_key.lower() in _PLACEHOLDER_KEYS
    configured = bool(raw_key) and not is_placeholder
    if configured:
        reason = "GEMINI_API_KEY loaded from environment."
    elif not raw_key:
        reason = "GEMINI_API_KEY is empty or missing from environment/.env."
    else:
        reason = "GEMINI_API_KEY is still set to a placeholder value in .env."

    return {
        "configured": configured,
        "reason": reason,
        "api_key": raw_key if configured else "",
        "model": model,
        "base_url": base_url,
        "timeout_seconds": timeout_seconds,
        "max_retries": max_retries,
    }


def get_ai_status() -> dict:
    """Return safe public status metadata about the AI configuration (never exposes secrets)."""
    cfg = get_llm_config()
    parsed = urlparse(cfg["base_url"])
    endpoint_host = parsed.netloc or cfg["base_url"]
    return {
        "configured": cfg["configured"],
        "reason": cfg["reason"],
        "provider": "Google Gemini (OpenAI-compatible endpoint)",
        "model": cfg["model"],
        "endpoint_host": endpoint_host,
        "mode": ClassificationSource.LLM_RULES.value if cfg["configured"] else ClassificationSource.RULES_FALLBACK.value,
        "timeout_seconds": cfg["timeout_seconds"],
        "max_retries": cfg["max_retries"],
    }


def _create_client(cfg: dict) -> OpenAI | None:
    if not cfg["configured"]:
        return None
    return OpenAI(
        api_key=cfg["api_key"],
        base_url=cfg["base_url"],
        timeout=cfg["timeout_seconds"],
    )


def _extract_json_text(raw: str) -> str:
    """Strip optional markdown code fences if a model wraps its JSON object."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _sanitize_error(exc: Exception) -> str:
    """Return a concise, secret-free error string for retry feedback or safe logging."""
    msg = str(exc)
    msg = re.sub(r"AIza[0-9A-Za-z\-_]{20,}", "[REDACTED_KEY]", msg)
    msg = re.sub(r"AQ\.[0-9A-Za-z\-_]{20,}", "[REDACTED_KEY]", msg)
    msg = re.sub(r"Bearer\s+[0-9A-Za-z\-_\.]+", "Bearer [REDACTED]", msg, flags=re.IGNORECASE)
    return msg[:320]


def _finalize_result(
    payload: dict,
    ticket: TicketInput,
    source: ClassificationSource,
    *,
    is_fallback: bool,
    injection_detected: bool,
) -> TriageResult:
    enriched = apply_deterministic_rules(
        ticket,
        payload,
        is_fallback=is_fallback,
        injection_detected=injection_detected,
    )
    enriched["source"] = source.value
    return TriageResult.model_validate(enriched)


def _is_model_unavailable_error(err_msg: str) -> bool:
    lowered = err_msg.lower()
    return "404" in lowered and ("no longer available" in lowered or "not found" in lowered or "models/" in lowered)


def classify_one(ticket: TicketInput, retries: int | None = None) -> tuple[TriageResult, str]:
    """Classify a single ticket with Gemini + Pydantic validation + controlled retry + fallback."""
    cfg = get_llm_config()
    max_retries = cfg["max_retries"] if retries is None else max(0, retries)
    injection_detected = detect_prompt_injection(ticket)
    client = _create_client(cfg)

    if client is None:
        fallback_payload = fallback_classify(ticket)
        result = _finalize_result(
            fallback_payload,
            ticket,
            ClassificationSource.RULES_FALLBACK,
            is_fallback=True,
            injection_detected=injection_detected,
        )
        return result, result.source.value

    candidate_models = [cfg["model"]]
    for alt in _COMPATIBLE_FALLBACK_MODELS:
        if alt not in candidate_models:
            candidate_models.append(alt)

    active_model = candidate_models[0]
    model_idx = 0
    last_error = ""

    for attempt in range(max_retries + 1):
        try:
            user_prompt = build_user_prompt(ticket, validation_error=last_error)
            response = client.chat.completions.create(
                model=active_model,
                temperature=0,
                max_tokens=1000,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
            )
            raw_content = response.choices[0].message.content or ""
            cleaned_json = _extract_json_text(raw_content)
            parsed = json.loads(cleaned_json)
            if not isinstance(parsed, dict):
                raise ValueError("Model output JSON must be a JSON object")
            validated = LLMClassificationPayload.model_validate(parsed)
            result = _finalize_result(
                validated.model_dump(mode="json"),
                ticket,
                ClassificationSource.LLM_RULES,
                is_fallback=False,
                injection_detected=injection_detected,
            )
            return result, result.source.value
        except Exception as exc:
            last_error = _sanitize_error(exc)
            logger.warning(
                "LLM classification attempt %d/%d failed (%s) for ticket %s: %s",
                attempt + 1,
                max_retries + 1,
                active_model,
                ticket.ticket_id or "UNASSIGNED",
                last_error,
            )
            if _is_model_unavailable_error(last_error) and model_idx + 1 < len(candidate_models):
                model_idx += 1
                active_model = candidate_models[model_idx]
                last_error = ""
                continue
            if attempt < max_retries:
                backoff = 2.5 * (attempt + 1) if "429" in last_error else 0.35 * (attempt + 1)
                time.sleep(backoff)

    # Safe, transparent fallback if Gemini is unreachable or repeatedly returns invalid output.
    fallback_payload = fallback_classify(ticket)
    result = _finalize_result(
        fallback_payload,
        ticket,
        ClassificationSource.RULES_FALLBACK_AFTER_ERROR,
        is_fallback=True,
        injection_detected=injection_detected,
    )
    return result, result.source.value
