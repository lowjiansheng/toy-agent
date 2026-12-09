"""Root Automated Blog Writer Agent and ADK App definition.

Exports both `root_agent` and `app` (matching directory name `blog_writer_agent`)
for compatibility with `adk web`, `adk run`, `adk eval`, `adk api_server`, and
custom FastAPI / Cloud Run deployments.
"""

from __future__ import annotations

from typing import Any

from blog_writer_agent.callbacks import (
    initialize_blog_session_state,
    input_safety_guardrail,
    output_brand_and_secret_guardrail,
    persist_session_to_memory,
)
from blog_writer_agent.config import AgentSettings, get_settings
from blog_writer_agent.observability import configure_logging, setup_telemetry
from blog_writer_agent.plugins import build_app_plugins
from blog_writer_agent.prompts import coordinator_instruction
from blog_writer_agent.sub_agents import build_blog_production_pipeline
from blog_writer_agent.tools import (
    build_publish_tool,
    get_brand_voice_profile,
    list_saved_blogs,
    load_blog_artifact,
    save_brand_voice_profile,
)


def create_root_agent(settings: AgentSettings | None = None) -> Any:
    """Build the root Automated Blog Writer Coordinator agent."""
    from google.adk.agents import Agent
    from google.adk.tools.preload_memory_tool import PreloadMemoryTool
    from google.genai import types as genai_types

    cfg = settings or get_settings()
    production_pipeline = build_blog_production_pipeline(cfg)
    publish_tool = build_publish_tool()

    return Agent(
        name="blog_writer_coordinator",
        model=cfg.default_model,
        description=(
            "Root coordinator for the Automated Blog Writer Agent. Manages brand voice "
            "memory, delegates end-to-end blog production to the multi-agent pipeline, "
            "retrieves versioned artifacts, and gates live publishing behind HITL approval."
        ),
        instruction=coordinator_instruction,
        tools=[
            PreloadMemoryTool(),
            save_brand_voice_profile,
            get_brand_voice_profile,
            list_saved_blogs,
            load_blog_artifact,
            publish_tool,
        ],
        sub_agents=[production_pipeline],
        generate_content_config=genai_types.GenerateContentConfig(temperature=0.3),
        before_agent_callback=initialize_blog_session_state,
        after_agent_callback=persist_session_to_memory,
        before_model_callback=input_safety_guardrail,
        after_model_callback=output_brand_and_secret_guardrail,
    )


def create_app(settings: AgentSettings | None = None) -> Any:
    """Build the top-level ADK `App` with caching, compaction, resumability, and plugins."""
    from google.adk.agents.context_cache_config import ContextCacheConfig
    from google.adk.apps.app import App, EventsCompactionConfig, ResumabilityConfig

    cfg = settings or get_settings()
    configure_logging(cfg)
    setup_telemetry(cfg)

    agent = create_root_agent(cfg)

    return App(
        name=cfg.app_name,
        root_agent=agent,
        plugins=build_app_plugins(cfg),
        context_cache_config=ContextCacheConfig(
            min_tokens=cfg.context_cache_min_tokens,
            ttl_seconds=cfg.context_cache_ttl_seconds,
            cache_intervals=10,
        ),
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=cfg.compaction_interval,
            overlap_size=cfg.compaction_overlap,
        ),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )


# Standard ADK discovery exports (`adk web`, `adk run`, `adk eval`, `adk api_server`)
app = create_app()
root_agent = app.root_agent
