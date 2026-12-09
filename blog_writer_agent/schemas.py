"""Structured Pydantic models for the Automated Blog Writer Agent.

Used both for strict LLM `output_schema` enforcement (outline architect,
editorial critic, social distribution copywriter) and validated inter-agent
state payloads.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class OutlineSection(BaseModel):
    """A single structured section within a blog post outline."""

    heading: str = Field(description="H2 section title optimized for reader clarity and SEO.")
    key_points: list[str] = Field(
        min_length=1,
        description="Concrete takeaways, arguments, or examples to cover in this section.",
    )
    target_word_count: int = Field(
        ge=80,
        le=1200,
        description="Approximate target word count for this section.",
    )
    evidence_to_cite: list[str] = Field(
        default_factory=list,
        description="Specific facts, benchmarks, or citations from research notes to include.",
    )


class BlogOutline(BaseModel):
    """Structured blueprint generated before full blog drafting begins."""

    title: str = Field(description="Compelling H1 title containing the primary keyword.")
    slug: str = Field(
        description="URL-safe lowercase hyphenated slug (e.g., 'scaling-llm-agents-with-adk')."
    )
    meta_description: str = Field(
        description="SEO meta description between 120 and 160 characters."
    )
    target_audience: str = Field(description="Primary reader persona and expertise level.")
    primary_keyword: str = Field(description="Main SEO keyword to optimize around.")
    secondary_keywords: list[str] = Field(
        default_factory=list,
        description="Supporting semantic keywords to weave naturally into subheadings and body.",
    )
    hook: str = Field(description="Opening hook or thesis statement for the introduction.")
    sections: list[OutlineSection] = Field(
        min_length=3,
        description="Ordered H2 sections forming the body of the blog post.",
    )
    call_to_action: str = Field(
        description="Closing takeaway and concrete reader call-to-action."
    )


class CriterionScores(BaseModel):
    """Granular rubric scores (0-100) produced by the editorial critic."""

    factual_accuracy: int = Field(ge=0, le=100, description="Grounding and factual precision.")
    clarity_and_structure: int = Field(
        ge=0, le=100, description="Flow, readability, and heading hierarchy."
    )
    depth_and_originality: int = Field(
        ge=0, le=100, description="Actionable insights, examples, and non-generic substance."
    )
    seo_and_discoverability: int = Field(
        ge=0, le=100, description="Keyword integration, title, meta description, and scannability."
    )
    brand_voice_alignment: int = Field(
        ge=0, le=100, description="Adherence to saved brand tone, audience, and style rules."
    )


class QualityReview(BaseModel):
    """Structured editorial gate output controlling the refinement LoopAgent."""

    grade: Literal["pass", "revise"] = Field(
        description="'pass' if publication-ready and overall_score >= threshold; else 'revise'."
    )
    overall_score: int = Field(
        ge=0,
        le=100,
        description="Weighted composite quality score out of 100.",
    )
    scores: CriterionScores = Field(description="Per-dimension quality scores.")
    strengths: list[str] = Field(
        min_length=1,
        description="Specific strengths to preserve during any revision.",
    )
    revision_instructions: list[str] = Field(
        default_factory=list,
        description="Prioritized, actionable fixes required before publication.",
    )
    summary: str = Field(description="Concise 1-2 sentence editorial verdict.")


class SocialSnippets(BaseModel):
    """Multi-channel distribution copy derived from the finalized blog post."""

    meta_description: str = Field(
        description="Search-engine meta description (120-160 characters)."
    )
    linkedin_post: str = Field(
        description="Engaging LinkedIn summary with hook, key takeaways, and CTA."
    )
    x_thread: list[str] = Field(
        min_length=3,
        max_length=7,
        description="Concise X/Twitter thread posts (each <= 280 characters).",
    )
    newsletter_blurb: str = Field(
        description="Short 2-3 sentence teaser suitable for an email newsletter."
    )
    tags: list[str] = Field(
        min_length=3,
        max_length=8,
        description="Topic tags for CMS categorization and discovery.",
    )
