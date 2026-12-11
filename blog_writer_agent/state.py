"""Centralized ADK state key constants and initialization helpers.

Demonstrates all four ADK state scopes:
- session scope (unprefixed): transient workflow data for the active blog run
- user scope (`user:`): persists across sessions for the same author/user
- app scope (`app:`): global counters and editorial policy version
- temp scope (`temp:`): invocation-scoped correlation & timing metadata
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Protocol


class ReadableState(Protocol):
    """Read-only state protocol satisfied by dict, MappingProxyType, and ADK State."""

    def get(self, key: str, default: Any = None) -> Any: ...


class MutableState(ReadableState, Protocol):
    """Mutable state protocol satisfied by dict, MutableMapping, and ADK State."""

    def __contains__(self, key: object) -> bool: ...

    def __setitem__(self, key: str, value: Any) -> None: ...

    def setdefault(self, key: str, default: Any = None) -> Any: ...


# Session-scoped state keys (active blog workflow)
KEY_RESEARCH_NOTES = "research_notes"
KEY_SEO_STRATEGY = "seo_strategy"
KEY_BLOG_OUTLINE = "blog_outline"
KEY_CURRENT_DRAFT = "current_draft"
KEY_SEO_REPORT = "seo_report"
KEY_STRUCTURE_REPORT = "structure_report"
KEY_QUALITY_REVIEW = "quality_review"
KEY_REVISION_COUNT = "revision_count"
KEY_PACKAGING_RESULT = "packaging_result"
KEY_SOCIAL_SNIPPETS = "social_snippets"
KEY_PUBLISH_RECEIPT = "publish_receipt"

# User-scoped persistent state keys (carried across sessions)
KEY_USER_BRAND_VOICE = "user:brand_voice"
KEY_USER_PUBLISHED_SLUGS = "user:published_slugs"
KEY_USER_DRAFT_HISTORY = "user:draft_history"

# App-scoped shared state keys
KEY_APP_EDITORIAL_VERSION = "app:editorial_standards_version"
KEY_APP_TOTAL_BLOGS = "app:total_blogs_generated"

# Invocation-scoped temporary state keys
KEY_TEMP_TRACE_ID = "temp:trace_id"
KEY_TEMP_RUN_STARTED_AT = "temp:run_started_at"

DEFAULT_BRAND_VOICE: dict[str, Any] = {
    "brand_name": "Engineering Insights",
    "tone": "authoritative, practical, and approachable",
    "target_audience": "software engineers and technical leaders",
    "style_rules": [
        "Lead with concrete engineering trade-offs and real-world examples.",
        "Keep paragraphs concise (2-4 sentences) and use scannable subheadings.",
        "Avoid hype, filler intros, and unsupported superlatives.",
        "Include code snippets, diagrams, or step-by-step checklists when helpful.",
    ],
    "forbidden_phrases": [
        "in today's fast-paced world",
        "game-changer",
        "delve into",
        "revolutionize the industry",
    ],
}

EDITORIAL_STANDARDS_VERSION = "1.0.0"


def ensure_default_state(state: MutableState) -> None:
    """Populate baseline session, user, app, and temp state keys if absent."""
    # App-scoped defaults
    state.setdefault(KEY_APP_EDITORIAL_VERSION, EDITORIAL_STANDARDS_VERSION)
    state.setdefault(KEY_APP_TOTAL_BLOGS, 0)

    # User-scoped defaults
    if KEY_USER_BRAND_VOICE not in state:
        state[KEY_USER_BRAND_VOICE] = dict(DEFAULT_BRAND_VOICE)
    state.setdefault(KEY_USER_PUBLISHED_SLUGS, [])
    state.setdefault(KEY_USER_DRAFT_HISTORY, [])

    # Session-scoped defaults (so `{state_key}` placeholders never fail)
    state.setdefault(KEY_RESEARCH_NOTES, "No research notes gathered yet.")
    state.setdefault(KEY_SEO_STRATEGY, "No SEO strategy generated yet.")
    state.setdefault(KEY_BLOG_OUTLINE, {})
    state.setdefault(KEY_CURRENT_DRAFT, "")
    state.setdefault(KEY_SEO_REPORT, {})
    state.setdefault(KEY_STRUCTURE_REPORT, {})
    state.setdefault(KEY_QUALITY_REVIEW, {})
    state.setdefault(KEY_REVISION_COUNT, 0)
    state.setdefault(KEY_PACKAGING_RESULT, {})
    state.setdefault(KEY_SOCIAL_SNIPPETS, {})

    # Invocation-scoped temp metadata
    state[KEY_TEMP_TRACE_ID] = str(uuid.uuid4())
    state[KEY_TEMP_RUN_STARTED_AT] = datetime.now(UTC).isoformat()


def format_brand_voice_context(state: ReadableState) -> str:
    """Render the active user brand voice profile into a clean prompt block."""
    profile = state.get(KEY_USER_BRAND_VOICE) or DEFAULT_BRAND_VOICE
    rules = "\n".join(f"- {rule}" for rule in profile.get("style_rules", []))
    forbidden = ", ".join(profile.get("forbidden_phrases", [])) or "None"
    return (
        f"Brand: {profile.get('brand_name', 'Engineering Insights')}\n"
        f"Tone: {profile.get('tone', 'practical and authoritative')}\n"
        f"Target Audience: {profile.get('target_audience', 'technical readers')}\n"
        f"Style Rules:\n{rules}\n"
        f"Forbidden Phrases (NEVER use): {forbidden}"
    )
