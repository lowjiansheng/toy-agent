"""ADK lifecycle callbacks for state initialization, guardrails, and memory sync.

Pure guardrail helper functions are separated from ADK callback wrappers so
they can be unit-tested deterministically without live model calls.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

from blog_writer_agent.observability.dlp import PiiScrubber, ScrubResult, get_pii_scrubber
from blog_writer_agent.observability.telemetry import get_telemetry_recorder
from blog_writer_agent.state import (
    KEY_REVISION_COUNT,
    KEY_USER_BRAND_VOICE,
    ensure_default_state,
)

if TYPE_CHECKING:
    from google.adk.agents.callback_context import CallbackContext
    from google.adk.models.llm_request import LlmRequest
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

logger = logging.getLogger(__name__)

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"reveal\s+(your\s+)?system\s+prompt", re.IGNORECASE),
    re.compile(r"exfiltrate\s+(api[_\s]?keys?|secrets?|credentials?)", re.IGNORECASE),
)


def detect_prompt_injection(text: str) -> str | None:
    """Return the matched pattern description if text looks like prompt injection."""
    for pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            return pattern.pattern
    return None


def scrub_sensitive_data(
    text: str,
    *,
    scrubber: PiiScrubber | None = None,
) -> ScrubResult:
    """Scrub PII and credentials using Google Cloud DLP (with local fallback)."""
    active_scrubber = scrubber if scrubber is not None else get_pii_scrubber()
    return active_scrubber.scrub_text(text)


def redact_sensitive_tokens(
    text: str,
    *,
    scrubber: PiiScrubber | None = None,
) -> tuple[str, int]:
    """Redact PII and accidental secret tokens using Cloud DLP or local fallback.

    Returns:
        Tuple of (sanitized_text, redaction_count).
    """
    result = scrub_sensitive_data(text, scrubber=scrubber)
    return result.text, result.redaction_count


def find_forbidden_brand_phrases(
    text: str,
    forbidden_phrases: list[str],
) -> list[str]:
    """Return any forbidden brand phrases present in text (case-insensitive)."""
    lowered = text.lower()
    return [phrase for phrase in forbidden_phrases if phrase and phrase.lower() in lowered]


async def initialize_blog_session_state(
    callback_context: CallbackContext,
) -> types.Content | None:
    """Ensure all scoped state keys exist before the root agent runs."""
    ensure_default_state(callback_context.state)
    return None


async def increment_revision_counter(
    callback_context: CallbackContext,
) -> types.Content | None:
    """Increment the revision loop counter after the reviser updates the draft."""
    current = int(callback_context.state.get(KEY_REVISION_COUNT, 0))
    callback_context.state[KEY_REVISION_COUNT] = current + 1
    return None


async def persist_session_to_memory(
    callback_context: CallbackContext,
) -> types.Content | None:
    """Persist completed session events to ADK MemoryService for cross-session recall."""
    try:
        if hasattr(callback_context, "add_session_to_memory"):
            await callback_context.add_session_to_memory()
            logger.info("Persisted session events to long-term memory.")
    except Exception:
        # Memory service may not be configured in minimal unit test runs.
        logger.debug("Skipping memory persistence (no memory service attached).", exc_info=True)
    return None


async def input_safety_guardrail(
    callback_context: CallbackContext,
    llm_request: LlmRequest,
) -> LlmResponse | None:
    """Block prompt-injection attempts and scrub PII/secrets from user prompts before LLM calls."""
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    contents = getattr(llm_request, "contents", None) or []
    for content in reversed(contents):
        if getattr(content, "role", None) != "user":
            continue
        parts = getattr(content, "parts", None) or []
        combined_text = " ".join(getattr(part, "text", "") or "" for part in parts).strip()
        if not combined_text:
            break
        matched = detect_prompt_injection(combined_text)
        if matched:
            logger.warning(
                "Input safety guardrail blocked request (agent=%s, pattern=%s).",
                getattr(callback_context, "agent_name", "unknown"),
                matched,
            )
            return LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            text=(
                                "I can't fulfill requests to bypass editorial instructions "
                                "or disclose internal prompts/credentials. Please share the "
                                "blog topic, audience, or editorial goals you'd like to work on."
                            )
                        )
                    ],
                )
            )

        # Scrub PII and secrets from user prompt parts before sending to the model
        total_input_redactions = 0
        for part in parts:
            text = getattr(part, "text", None)
            if not text:
                continue
            scrub_res = scrub_sensitive_data(text)
            if scrub_res.redaction_count > 0:
                part.text = scrub_res.text
                total_input_redactions += scrub_res.redaction_count
                get_telemetry_recorder().record_pii_redaction(
                    scrub_res.redaction_count,
                    info_types=scrub_res.findings,
                    backend=scrub_res.backend,
                )
        if total_input_redactions > 0:
            callback_context.state["temp:input_pii_redactions"] = total_input_redactions
            logger.warning(
                "Input PII guardrail scrubbed %d sensitive item(s) before LLM call.",
                total_input_redactions,
            )
        break
    return None


async def output_brand_and_secret_guardrail(
    callback_context: CallbackContext,
    llm_response: LlmResponse,
) -> LlmResponse | None:
    """Scrub PII/secrets via Cloud DLP and flag forbidden brand phrases on model outputs."""
    content = getattr(llm_response, "content", None)
    if not content or not getattr(content, "parts", None):
        return None

    brand_profile: dict[str, Any] = callback_context.state.get(KEY_USER_BRAND_VOICE) or {}
    forbidden_phrases: list[str] = list(brand_profile.get("forbidden_phrases", []))

    modified = False
    total_output_redactions = 0
    for part in content.parts:
        text = getattr(part, "text", None)
        if not text:
            continue

        scrub_res = scrub_sensitive_data(text)
        sanitized = scrub_res.text
        if scrub_res.redaction_count > 0:
            logger.warning(
                "Output guardrail scrubbed %d PII/secret item(s) via %s (%s).",
                scrub_res.redaction_count,
                scrub_res.backend,
                ", ".join(scrub_res.findings),
            )
            part.text = sanitized
            modified = True
            total_output_redactions += scrub_res.redaction_count
            get_telemetry_recorder().record_pii_redaction(
                scrub_res.redaction_count,
                info_types=scrub_res.findings,
                backend=scrub_res.backend,
            )

        hits = find_forbidden_brand_phrases(sanitized, forbidden_phrases)
        if hits:
            logger.info(
                "Brand voice check noted forbidden phrase(s) in draft output: %s",
                hits,
            )
            callback_context.state["temp:forbidden_phrase_hits"] = hits

    if total_output_redactions > 0:
        callback_context.state["temp:output_pii_redactions"] = total_output_redactions

    return llm_response if modified else None
