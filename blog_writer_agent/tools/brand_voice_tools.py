"""Cross-session brand voice and editorial style preference tools."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from blog_writer_agent.state import DEFAULT_BRAND_VOICE, KEY_USER_BRAND_VOICE

if TYPE_CHECKING:
    from google.adk.tools import ToolContext

BRAND_VOICE_ARTIFACT = "user:brand_voice.json"


async def save_brand_voice_profile(
    brand_name: str,
    tone: str,
    target_audience: str,
    style_rules: list[str],
    forbidden_phrases: list[str],
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Save the user's persistent brand voice profile for current and future blog posts.

    Args:
        brand_name: Publication or personal blog brand name.
        tone: Desired editorial voice (e.g., 'pragmatic, concise, and technical').
        target_audience: Primary readership (e.g., 'staff engineers and AI architects').
        style_rules: Concrete writing guidelines every article should follow.
        forbidden_phrases: Clichés or terms the writer must never use.

    Returns:
        Confirmation dictionary with the persisted brand voice profile and artifact version.
    """
    from google.genai import types

    profile: dict[str, Any] = {
        "brand_name": brand_name.strip(),
        "tone": tone.strip(),
        "target_audience": target_audience.strip(),
        "style_rules": [r.strip() for r in style_rules if r.strip()],
        "forbidden_phrases": [p.strip().lower() for p in forbidden_phrases if p.strip()],
    }

    # Persist in user-scoped state so every future session inherits it
    tool_context.state[KEY_USER_BRAND_VOICE] = profile

    # Also store as a versioned user-scoped ADK artifact
    payload = json.dumps(profile, indent=2).encode("utf-8")
    part = types.Part(
        inline_data=types.Blob(mime_type="application/json", data=payload)
    )
    version = await tool_context.save_artifact(BRAND_VOICE_ARTIFACT, part)

    return {
        "status": "success",
        "artifact": BRAND_VOICE_ARTIFACT,
        "version": version,
        "profile": profile,
    }


async def get_brand_voice_profile(tool_context: ToolContext) -> dict[str, Any]:
    """Retrieve the active persistent brand voice profile for the user.

    Returns:
        Dictionary containing the user's active brand voice settings.
    """
    profile = tool_context.state.get(KEY_USER_BRAND_VOICE)
    if profile:
        return {"status": "success", "source": "user_state", "profile": profile}

    artifact = await tool_context.load_artifact(BRAND_VOICE_ARTIFACT)
    if artifact and artifact.inline_data and artifact.inline_data.data:
        loaded = json.loads(artifact.inline_data.data.decode("utf-8"))
        tool_context.state[KEY_USER_BRAND_VOICE] = loaded
        return {"status": "success", "source": "user_artifact", "profile": loaded}

    return {"status": "success", "source": "default", "profile": dict(DEFAULT_BRAND_VOICE)}
