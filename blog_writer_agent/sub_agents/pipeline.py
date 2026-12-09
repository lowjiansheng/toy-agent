"""Multi-agent blog production pipeline combining ADK workflow primitives.

Architecture:
    blog_production_pipeline (SequentialAgent)
      ├── 1. discovery_phase (ParallelAgent)
      │     ├── topic_researcher (LlmAgent + google_search grounding)
      │     └── seo_strategist (LlmAgent)
      ├── 2. outline_architect (LlmAgent + output_schema=BlogOutline)
      ├── 3. draft_writer (LlmAgent + SEO & Structure FunctionTools)
      ├── 4. editorial_refinement_loop (LoopAgent, max_iterations=N)
      │     ├── editorial_critic (LlmAgent + output_schema=QualityReview)
      │     ├── quality_gate_checker (Custom BaseAgent -> escalate=True on pass)
      │     └── draft_reviser (LlmAgent + SEO & Structure FunctionTools)
      └── 5. packaging_phase (ParallelAgent)
            ├── artifact_packager (LlmAgent + save_blog_artifact)
            └── distribution_copywriter (LlmAgent + output_schema=SocialSnippets)
"""

from __future__ import annotations

from typing import Any

from blog_writer_agent.callbacks import (
    increment_revision_counter,
    input_safety_guardrail,
    output_brand_and_secret_guardrail,
)
from blog_writer_agent.config import AgentSettings, get_settings
from blog_writer_agent.prompts import (
    artifact_packager_instruction,
    distribution_copywriter_instruction,
    draft_reviser_instruction,
    draft_writer_instruction,
    editorial_critic_instruction,
    outline_architect_instruction,
    researcher_instruction,
    seo_strategist_instruction,
)
from blog_writer_agent.schemas import BlogOutline, QualityReview, SocialSnippets
from blog_writer_agent.state import (
    KEY_BLOG_OUTLINE,
    KEY_CURRENT_DRAFT,
    KEY_PACKAGING_RESULT,
    KEY_QUALITY_REVIEW,
    KEY_RESEARCH_NOTES,
    KEY_SEO_STRATEGY,
    KEY_SOCIAL_SNIPPETS,
)
from blog_writer_agent.sub_agents.quality_gate import create_quality_gate_agent
from blog_writer_agent.tools import (
    analyze_seo_and_readability,
    save_blog_artifact,
    validate_blog_structure,
)


def build_blog_production_pipeline(settings: AgentSettings | None = None) -> Any:
    """Construct the deterministic multi-stage ADK blog production pipeline."""
    from google.adk.agents import Agent, LoopAgent, ParallelAgent, SequentialAgent
    from google.adk.tools import google_search
    from google.genai import types as genai_types

    cfg = settings or get_settings()

    # Stage 1: Parallel Discovery (google_search isolated on its own sub-agent)
    topic_researcher = Agent(
        name="topic_researcher",
        model=cfg.default_model,
        description="Conducts live web research with Google Search grounding and verified citations.",
        instruction=researcher_instruction,
        tools=[google_search],
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.2),
        output_key=KEY_RESEARCH_NOTES,
        before_model_callback=input_safety_guardrail,
        after_model_callback=output_brand_and_secret_guardrail,
    )

    seo_strategist = Agent(
        name="seo_strategist",
        model=cfg.default_model,
        description="Designs search intent positioning, keyword strategy, and unique editorial angle.",
        instruction=seo_strategist_instruction,
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.4),
        output_key=KEY_SEO_STRATEGY,
        before_model_callback=input_safety_guardrail,
        after_model_callback=output_brand_and_secret_guardrail,
    )

    discovery_phase = ParallelAgent(
        name="discovery_phase",
        description="Runs web research and SEO positioning concurrently.",
        sub_agents=[topic_researcher, seo_strategist],
    )

    # Stage 2: Structured Outline Architect (output_schema -> BlogOutline)
    outline_architect = Agent(
        name="outline_architect",
        model=cfg.default_model,
        description="Synthesizes research and SEO strategy into a schema-validated BlogOutline.",
        instruction=outline_architect_instruction,
        output_schema=BlogOutline,
        output_key=KEY_BLOG_OUTLINE,
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.3),
        before_model_callback=input_safety_guardrail,
    )

    # Stage 3: Initial Long-Form Drafter + Deterministic Quality Tools
    draft_writer = Agent(
        name="draft_writer",
        model=cfg.default_model,
        description="Writes the full Markdown blog draft and validates SEO and structure.",
        instruction=draft_writer_instruction,
        tools=[analyze_seo_and_readability, validate_blog_structure],
        output_key=KEY_CURRENT_DRAFT,
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.6),
        before_model_callback=input_safety_guardrail,
        after_model_callback=output_brand_and_secret_guardrail,
    )

    # Stage 4: Editorial Quality Gate & Refinement LoopAgent
    editorial_critic = Agent(
        name="editorial_critic",
        model=cfg.critic_model,
        description="Scores the draft on a 5-axis rubric and emits a structured QualityReview.",
        instruction=editorial_critic_instruction,
        output_schema=QualityReview,
        output_key=KEY_QUALITY_REVIEW,
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.1),
        before_model_callback=input_safety_guardrail,
    )

    quality_gate_checker = create_quality_gate_agent(
        name="quality_gate_checker",
        pass_threshold=cfg.quality_pass_threshold,
        max_revisions=cfg.max_revisions,
    )

    draft_reviser = Agent(
        name="draft_reviser",
        model=cfg.default_model,
        description="Applies editorial feedback and re-verifies SEO and structural metrics.",
        instruction=draft_reviser_instruction,
        tools=[analyze_seo_and_readability, validate_blog_structure],
        output_key=KEY_CURRENT_DRAFT,
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.45),
        after_agent_callback=increment_revision_counter,
        before_model_callback=input_safety_guardrail,
        after_model_callback=output_brand_and_secret_guardrail,
    )

    editorial_refinement_loop = LoopAgent(
        name="editorial_refinement_loop",
        description="Iteratively critiques and refines the blog draft until quality gates pass.",
        sub_agents=[editorial_critic, quality_gate_checker, draft_reviser],
        max_iterations=cfg.max_revisions + 1,
    )

    # Stage 5: Parallel Final Packaging (Versioned Artifact + Multi-Channel Distribution Copy)
    artifact_packager = Agent(
        name="artifact_packager",
        model=cfg.default_model,
        description="Persists the finalized Markdown post and metadata sidecar as ADK artifacts.",
        instruction=artifact_packager_instruction,
        tools=[save_blog_artifact],
        output_key=KEY_PACKAGING_RESULT,
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.1),
        before_model_callback=input_safety_guardrail,
    )

    distribution_copywriter = Agent(
        name="distribution_copywriter",
        model=cfg.default_model,
        description="Creates LinkedIn, X thread, newsletter blurb, and SEO meta description.",
        instruction=distribution_copywriter_instruction,
        output_schema=SocialSnippets,
        output_key=KEY_SOCIAL_SNIPPETS,
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.6),
        before_model_callback=input_safety_guardrail,
        after_model_callback=output_brand_and_secret_guardrail,
    )

    packaging_phase = ParallelAgent(
        name="packaging_phase",
        description="Saves finalized versioned artifacts and produces social distribution copy in parallel.",
        sub_agents=[artifact_packager, distribution_copywriter],
    )

    return SequentialAgent(
        name="blog_production_pipeline",
        description=(
            "End-to-end automated blog writing pipeline: parallel research & SEO strategy -> "
            "structured outline -> drafting -> critique/revision loop -> artifact & social packaging."
        ),
        sub_agents=[
            discovery_phase,
            outline_architect,
            draft_writer,
            editorial_refinement_loop,
            packaging_phase,
        ],
    )
