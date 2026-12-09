"""Publishing tool with Human-in-the-Loop (HITL) approval gating.

Dry-run previews execute immediately; live publishing (`dry_run=False`) requires
explicit human confirmation via ADK's `FunctionTool(..., require_confirmation=...)`.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from typing import TYPE_CHECKING, Any

from blog_writer_agent.state import (
    KEY_PUBLISH_RECEIPT,
    KEY_QUALITY_REVIEW,
    KEY_USER_PUBLISHED_SLUGS,
)
from blog_writer_agent.tools.artifact_tools import sanitize_slug

if TYPE_CHECKING:
    from google.adk.tools import ToolContext

SUPPORTED_PLATFORMS = ("markdown_artifact", "github_pages", "devto", "medium", "ghost")


def needs_publish_approval(
    slug: str,
    target_platform: str,
    dry_run: bool,
    **_kwargs: Any,
) -> bool:
    """Require explicit human approval whenever publishing live (`dry_run=False`)."""
    del slug, target_platform
    return not dry_run


async def publish_blog_post(
    slug: str,
    target_platform: str,
    dry_run: bool,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Publish (or preview publishing) a finalized blog artifact to a target platform.

    Args:
        slug: URL-safe slug of the saved Markdown blog artifact.
        target_platform: Destination platform ('markdown_artifact', 'github_pages', 'devto', 'medium', or 'ghost').
        dry_run: If True, validates readiness and returns a preview without external side effects; if False, publishes live (requires user confirmation).

    Returns:
        Structured publication receipt including checksum, platform, and quality gate status.
    """
    platform = target_platform.strip().lower()
    if platform not in SUPPORTED_PLATFORMS:
        return {
            "status": "error",
            "error": f"Unsupported target_platform '{target_platform}'. Choose one of: {', '.join(SUPPORTED_PLATFORMS)}.",
        }

    clean_slug = sanitize_slug(slug)
    md_filename = f"{clean_slug}.md"
    artifact = await tool_context.load_artifact(md_filename)
    if artifact is None or not artifact.inline_data or not artifact.inline_data.data:
        return {
            "status": "error",
            "error": f"Blog artifact '{md_filename}' not found. Save the finalized draft first.",
        }

    raw_bytes = artifact.inline_data.data
    content_sha256 = hashlib.sha256(raw_bytes).hexdigest()[:16]
    quality_review = tool_context.state.get(KEY_QUALITY_REVIEW, {})
    quality_score = quality_review.get("overall_score") if isinstance(quality_review, dict) else None

    receipt: dict[str, Any] = {
        "status": "dry_run_ready" if dry_run else "published",
        "slug": clean_slug,
        "target_platform": platform,
        "dry_run": dry_run,
        "artifact": md_filename,
        "content_sha256": content_sha256,
        "quality_score": quality_score,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    if not dry_run:
        published: list[str] = list(
            tool_context.state.get(KEY_USER_PUBLISHED_SLUGS, [])
        )
        if clean_slug not in published:
            published.append(clean_slug)
        tool_context.state[KEY_USER_PUBLISHED_SLUGS] = published

    tool_context.state[KEY_PUBLISH_RECEIPT] = receipt
    return receipt


def build_publish_tool() -> Any:
    """Create the ADK FunctionTool with conditional HITL confirmation."""
    from google.adk.tools import FunctionTool

    return FunctionTool(
        func=publish_blog_post,
        require_confirmation=needs_publish_approval,
    )
