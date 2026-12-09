"""ADK lifecycle callbacks for state initialization, guardrails, and memory sync.

Pure guardrail helper functions are separated from ADK callback wrappers so
they can be unit-tested deterministically without live model calls.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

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

_SECRET_LEAK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    re.compile(r"(?:sk|ghp|glpat)-[A-Za-z0-9_-]{20,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)


def detect_prompt_injection(text: str) -> str | None:
    """Return the matched pattern description if text looks like prompt injection."""
    for pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            return pattern.pattern
    return None


def redact_sensitive_tokens(text: str) -> tuple[str, int]:
    """Redact accidental secret patterns from model outputs.

    Returns:
        Tuple of (sanitized_text, redaction_count).
    """
    redactions = 0
    sanitized = text
    for pattern in _SECRET_LEAK_PATTERNS:
        sanitized, count = pattern.subn("[REDACTED_SECRET]", sanitized)
        redactions += count
    return sanitized, redactions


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
    """Block obvious prompt-injection or credential-exfiltration attempts before LLM calls."""
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    contents = getattr(llm_request, "contents", None) or []
    for content in reversed(contents):
        if getattr(content, "role", None) != "user":
            continue
        parts = getattr(content, "parts", None) or []
        combined_text = " ".join(
            getattr(part, "text", "") or "" for part in parts
        ).strip()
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
        break
    return None


async def output_brand_and_secret_guardrail(
    callback_context: CallbackContext,
    llm_response: LlmResponse,
) -> LlmResponse | None:
    """Redact accidental secret tokens and flag forbidden brand phrases on model outputs."""
    content = getattr(llm_response, "content", None)
    if not content or not getattr(content, "parts", None):
        return None

    brand_profile: dict[str, Any] = callback_context.state.get(KEY_USER_BRAND_VOICE) or {}
    forbidden_phrases: list[str] = list(brand_profile.get("forbidden_phrases", []))

    modified = False
    for part in content.parts:
        text = getattr(part, "text", None)
        if not text:
            continue

        sanitized, redactions = redact_sensitive_tokens(text)
        if redactions > 0:
            logger.warning(
                "Output guardrail redacted %d potential secret(s) in response.",
                redactions,
            )
            part.text = sanitized
            modified = True

        hits = find_forbidden_brand_phrases(part.text, forbidden_phrases)
        if hits:
            logger.info(
                "Brand voice check noted forbidden phrase(s) in draft output: %s",
                hits,
            )
            callback_context.state["temp:forbidden_phrase_hits"] = hits

    return llm_response if modified else None
