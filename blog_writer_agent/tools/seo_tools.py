"""Deterministic SEO, readability, and Markdown structure analysis tools.

Pure-Python scoring functions are separated from the ADK `ToolContext` wrappers
so they remain fast, deterministic, and independently unit-testable.
"""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any

from blog_writer_agent.state import KEY_SEO_REPORT, KEY_STRUCTURE_REPORT

if TYPE_CHECKING:
    from google.adk.tools import ToolContext

_WORD_RE = re.compile(r"\b[a-zA-Z][a-zA-Z0-9'-]*\b")
_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+(?:\s+|$)")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_CODE_FENCE_RE = re.compile(r"^```", re.MULTILINE)
_BROKEN_LINK_RE = re.compile(r"\[[^\]]+\]\(\s*\)")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.IGNORECASE)


def _count_syllables(word: str) -> int:
    """Approximate English syllable count for Flesch Reading Ease."""
    cleaned = re.sub(r"[^a-z]", "", word.lower())
    if not cleaned:
        return 1
    if len(cleaned) <= 3:
        return 1
    if cleaned.endswith("e") and not cleaned.endswith(("le", "ee")):
        cleaned = cleaned[:-1]
    groups = _VOWEL_GROUP_RE.findall(cleaned)
    return max(1, len(groups))


def _strip_frontmatter_and_code(markdown: str) -> str:
    """Remove YAML frontmatter and fenced code blocks before prose scoring."""
    body = _FRONTMATTER_RE.sub("", markdown, count=1)
    body = re.sub(r"```.*?```", " ", body, flags=re.DOTALL)
    body = re.sub(r"`[^`]+`", " ", body)
    return body


def compute_seo_and_readability(
    draft_markdown: str,
    target_keywords: list[str],
) -> dict[str, Any]:
    """Compute objective SEO and readability metrics for a Markdown blog draft."""
    if not draft_markdown or not draft_markdown.strip():
        return {
            "status": "error",
            "error": "Draft markdown is empty; provide a complete Markdown blog post.",
        }

    prose = _strip_frontmatter_and_code(draft_markdown)
    words = _WORD_RE.findall(prose)
    word_count = len(words)

    raw_sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(prose) if s.strip()]
    sentence_count = max(1, len(raw_sentences))
    syllable_count = sum(_count_syllables(w) for w in words) if words else 1

    avg_sentence_length = word_count / sentence_count if word_count else 0.0
    syllables_per_word = syllable_count / word_count if word_count else 0.0

    # Standard Flesch Reading Ease formula clamped to [0, 100]
    flesch_raw = 206.835 - (1.015 * avg_sentence_length) - (84.6 * syllables_per_word)
    flesch_score = round(max(0.0, min(100.0, flesch_raw)), 1)
    reading_time_minutes = max(1, math.ceil(word_count / 220))

    headings = _HEADING_RE.findall(draft_markdown)
    h1_titles = [text for hashes, text in headings if len(hashes) == 1]
    h2_titles = [text for hashes, text in headings if len(hashes) == 2]
    intro_text = prose[:800].lower()
    lower_full = draft_markdown.lower()

    keyword_metrics: dict[str, dict[str, Any]] = {}
    missing_keywords: list[str] = []
    for kw in target_keywords:
        normalized = kw.strip().lower()
        if not normalized:
            continue
        occurrences = len(re.findall(rf"\b{re.escape(normalized)}\b", lower_full))
        density_pct = round((occurrences / max(1, word_count)) * 100, 2)
        in_h1 = any(normalized in h.lower() for h in h1_titles)
        in_h2 = any(normalized in h.lower() for h in h2_titles)
        in_intro = normalized in intro_text
        if occurrences == 0:
            missing_keywords.append(kw)
        keyword_metrics[kw] = {
            "occurrences": occurrences,
            "density_pct": density_pct,
            "in_h1": in_h1,
            "in_h2": in_h2,
            "in_intro": in_intro,
        }

    recommendations: list[str] = []
    if word_count < 800:
        recommendations.append(
            f"Expand depth: current word count is {word_count} (recommended >= 800 words)."
        )
    if flesch_score < 45.0:
        recommendations.append(
            f"Improve readability: Flesch score is {flesch_score} (shorten long sentences; aim for >= 50)."
        )
    if avg_sentence_length > 24.0:
        recommendations.append(
            f"Average sentence length is {avg_sentence_length:.1f} words; break up dense sentences."
        )
    if not h1_titles:
        recommendations.append("Add a single compelling H1 (`# Title`) at the top of the article.")
    if len(h2_titles) < 3:
        recommendations.append("Add at least 3 descriptive H2 (`##`) sections for scannability.")
    for kw in missing_keywords:
        recommendations.append(f"Integrate missing target keyword naturally: '{kw}'.")
    if target_keywords:
        primary = target_keywords[0]
        primary_info = keyword_metrics.get(primary)
        if primary_info and not primary_info["in_h1"]:
            recommendations.append(f"Include primary keyword '{primary}' in the H1 title.")
        if primary_info and not primary_info["in_intro"]:
            recommendations.append(f"Mention primary keyword '{primary}' in the opening paragraph.")

    seo_score = 100
    if word_count < 800:
        seo_score -= 15
    if flesch_score < 45.0:
        seo_score -= 10
    if not h1_titles:
        seo_score -= 15
    if len(h2_titles) < 3:
        seo_score -= 10
    seo_score -= min(30, len(missing_keywords) * 10)
    seo_score = max(0, seo_score)

    return {
        "status": "success",
        "metrics": {
            "word_count": word_count,
            "sentence_count": sentence_count,
            "avg_sentence_length": round(avg_sentence_length, 1),
            "flesch_reading_ease": flesch_score,
            "estimated_reading_time_minutes": reading_time_minutes,
            "h1_count": len(h1_titles),
            "h2_count": len(h2_titles),
            "seo_score": seo_score,
            "keywords": keyword_metrics,
        },
        "recommendations": recommendations,
    }


def validate_markdown_structure(
    draft_markdown: str,
    required_sections: list[str],
) -> dict[str, Any]:
    """Validate frontmatter, heading hierarchy, code fences, links, and section coverage."""
    if not draft_markdown or not draft_markdown.strip():
        return {
            "status": "error",
            "valid": False,
            "issues": ["Draft markdown is empty."],
        }

    issues: list[str] = []

    # 1. Check YAML frontmatter presence and required keys
    frontmatter_match = _FRONTMATTER_RE.match(draft_markdown)
    has_frontmatter = frontmatter_match is not None
    if frontmatter_match is None:
        issues.append("Missing YAML frontmatter block (`--- ... ---`) at top of document.")
    else:
        fm_body = frontmatter_match.group(1)
        for required_key in ("title:", "description:", "slug:"):
            if required_key not in fm_body:
                issues.append(f"YAML frontmatter missing required field `{required_key}`.")

    # 2. Check heading hierarchy (exactly one H1, no skipped levels e.g. H1 -> H3)
    headings = _HEADING_RE.findall(draft_markdown)
    levels = [len(hashes) for hashes, _ in headings]
    h1_count = sum(1 for lvl in levels if lvl == 1)
    if h1_count != 1:
        issues.append(f"Expected exactly 1 H1 heading, found {h1_count}.")

    for prev_level, curr_level in zip(levels, levels[1:], strict=False):
        if curr_level > prev_level + 1:
            issues.append(
                f"Skipped heading level from H{prev_level} to H{curr_level}; maintain sequential hierarchy."
            )

    # 3. Check balanced fenced code blocks
    code_fence_count = len(_CODE_FENCE_RE.findall(draft_markdown))
    if code_fence_count % 2 != 0:
        issues.append("Unclosed fenced code block (` ``` `) detected.")

    # 4. Check empty Markdown links
    if _BROKEN_LINK_RE.search(draft_markdown):
        issues.append("Found one or more Markdown links with empty URLs `[]()`.")

    # 5. Check required outline sections coverage (case-insensitive substring match)
    heading_texts_lower = [text.lower() for _, text in headings]
    missing_sections: list[str] = []
    for section in required_sections:
        needle = section.strip().lower()
        if needle and not any(needle in h for h in heading_texts_lower):
            missing_sections.append(section)
    if missing_sections:
        issues.append(f"Missing required sections: {', '.join(missing_sections)}.")

    return {
        "status": "success",
        "valid": len(issues) == 0,
        "has_frontmatter": has_frontmatter,
        "heading_count": len(headings),
        "code_blocks": code_fence_count // 2,
        "missing_sections": missing_sections,
        "issues": issues,
    }


def analyze_seo_and_readability(
    draft_markdown: str,
    target_keywords: list[str],
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Analyze a Markdown blog draft for SEO, keyword placement, and readability.

    Args:
        draft_markdown: Full Markdown text of the blog post draft.
        target_keywords: Target SEO keywords (put the primary keyword first).

    Returns:
        Structured dictionary with readability metrics, keyword density,
        composite SEO score (0-100), and actionable improvement recommendations.
    """
    report = compute_seo_and_readability(draft_markdown, target_keywords)
    tool_context.state[KEY_SEO_REPORT] = report
    return report


def validate_blog_structure(
    draft_markdown: str,
    required_sections: list[str],
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Validate Markdown frontmatter, heading hierarchy, code fences, and outline coverage.

    Args:
        draft_markdown: Full Markdown text of the blog post draft.
        required_sections: List of expected section titles from the approved outline.

    Returns:
        Structured dictionary indicating whether structure is valid along with any issues.
    """
    report = validate_markdown_structure(draft_markdown, required_sections)
    tool_context.state[KEY_STRUCTURE_REPORT] = report
    return report
