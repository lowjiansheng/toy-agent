"""Versioned ADK Artifact tools for storing and retrieving blog posts."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re
from typing import TYPE_CHECKING, Any

from blog_writer_agent.state import (
    KEY_APP_TOTAL_BLOGS,
    KEY_PACKAGING_RESULT,
    KEY_QUALITY_REVIEW,
    KEY_SEO_REPORT,
    KEY_USER_DRAFT_HISTORY,
)

if TYPE_CHECKING:
    from google.adk.tools import ToolContext

_SLUG_SANITIZE_RE = re.compile(r"[^a-z0-9-]+")


def sanitize_slug(raw_slug: str) -> str:
    """Normalize a raw title or slug into a safe lowercase filename stem."""
    slug = raw_slug.strip().lower().replace("_", "-").replace(" ", "-")
    slug = _SLUG_SANITIZE_RE.sub("-", slug)
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    return slug or "untitled-blog-post"


async def save_blog_artifact(
    slug: str,
    markdown_content: str,
    status_label: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Save a versioned Markdown blog post and JSON metadata sidecar as ADK artifacts.

    Args:
        slug: URL-safe lowercase hyphenated slug for the blog post.
        markdown_content: Complete Markdown text (including YAML frontmatter).
        status_label: Lifecycle label such as 'draft', 'reviewed', or 'final'.

    Returns:
        Dictionary with saved artifact filenames, version numbers, and word count.
    """
    from google.genai import types

    if not markdown_content or not markdown_content.strip():
        return {"status": "error", "error": "Cannot save empty markdown_content."}

    clean_slug = sanitize_slug(slug)
    md_filename = f"{clean_slug}.md"
    meta_filename = f"{clean_slug}.meta.json"

    md_part = types.Part(
        inline_data=types.Blob(
            mime_type="text/markdown",
            data=markdown_content.encode("utf-8"),
        )
    )
    md_version = await tool_context.save_artifact(md_filename, md_part)

    metadata = {
        "slug": clean_slug,
        "status_label": status_label.strip().lower(),
        "artifact_version": md_version,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "word_count": len(markdown_content.split()),
        "seo_summary": tool_context.state.get(KEY_SEO_REPORT, {}),
        "quality_review": tool_context.state.get(KEY_QUALITY_REVIEW, {}),
    }
    meta_part = types.Part(
        inline_data=types.Blob(
            mime_type="application/json",
            data=json.dumps(metadata, indent=2).encode("utf-8"),
        )
    )
    meta_version = await tool_context.save_artifact(meta_filename, meta_part)

    # Update user-scoped draft history and app-wide generation counter
    history: list[dict[str, Any]] = list(
        tool_context.state.get(KEY_USER_DRAFT_HISTORY, [])
    )
    history.append(
        {
            "slug": clean_slug,
            "filename": md_filename,
            "version": md_version,
            "status_label": status_label,
            "saved_at": metadata["saved_at"],
        }
    )
    tool_context.state[KEY_USER_DRAFT_HISTORY] = history[-25:]
    tool_context.state[KEY_APP_TOTAL_BLOGS] = (
        int(tool_context.state.get(KEY_APP_TOTAL_BLOGS, 0)) + 1
    )

    result = {
        "status": "success",
        "slug": clean_slug,
        "markdown_artifact": md_filename,
        "markdown_version": md_version,
        "metadata_artifact": meta_filename,
        "metadata_version": meta_version,
        "word_count": metadata["word_count"],
    }
    tool_context.state[KEY_PACKAGING_RESULT] = result
    return result


async def load_blog_artifact(
    slug: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Load the latest version of a saved Markdown blog post artifact.

    Args:
        slug: URL-safe slug of the blog post to retrieve.

    Returns:
        Dictionary containing the Markdown content and metadata if found.
    """
    clean_slug = sanitize_slug(slug)
    md_filename = f"{clean_slug}.md"
    part = await tool_context.load_artifact(md_filename)
    if part is None or not part.inline_data or not part.inline_data.data:
        available = await tool_context.list_artifacts()
        return {
            "status": "not_found",
            "slug": clean_slug,
            "available_artifacts": available,
        }

    content = part.inline_data.data.decode("utf-8")
    return {
        "status": "success",
        "slug": clean_slug,
        "markdown_artifact": md_filename,
        "word_count": len(content.split()),
        "markdown_content": content,
    }


async def list_saved_blogs(tool_context: ToolContext) -> dict[str, Any]:
    """List all saved blog post artifacts in the current session and user history.

    Returns:
        Dictionary listing artifact filenames and recent user draft history.
    """
    artifacts = await tool_context.list_artifacts()
    history = tool_context.state.get(KEY_USER_DRAFT_HISTORY, [])
    return {
        "status": "success",
        "session_artifacts": artifacts,
        "recent_user_history": history,
    }
