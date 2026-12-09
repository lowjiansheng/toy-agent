"""Specialized sub-agents and deterministic orchestration workflows."""

from __future__ import annotations

import importlib
from typing import Any

from blog_writer_agent.sub_agents.quality_gate import (
    create_quality_gate_agent,
    evaluate_quality_gate,
)

__all__ = [
    "build_blog_production_pipeline",
    "create_quality_gate_agent",
    "evaluate_quality_gate",
]


def __getattr__(name: str) -> Any:
    if name == "build_blog_production_pipeline":
        module = importlib.import_module("blog_writer_agent.sub_agents.pipeline")
        return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
