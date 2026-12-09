"""Automated Blog Writer Agent built with Google ADK."""

from __future__ import annotations

import importlib
from typing import Any

__all__ = ["app", "root_agent"]


def __getattr__(name: str) -> Any:
    if name in {"app", "root_agent"}:
        module = importlib.import_module("blog_writer_agent.agent")
        return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
