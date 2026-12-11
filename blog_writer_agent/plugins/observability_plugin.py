"""Global ADK Observability & Resilience Plugins.

Implements a custom `BasePlugin` capturing end-to-end spans, latencies, token
usage, and tool/model errors across every agent in the blog production pipeline.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from blog_writer_agent.config import AgentSettings, get_settings
from blog_writer_agent.observability.dlp import get_pii_scrubber
from blog_writer_agent.observability.telemetry import (
    TelemetryRecorder,
    get_telemetry_recorder,
)

if TYPE_CHECKING:
    from google.adk.agents.base_agent import BaseAgent
    from google.adk.agents.callback_context import CallbackContext
    from google.adk.agents.invocation_context import InvocationContext
    from google.adk.models.llm_request import LlmRequest
    from google.adk.models.llm_response import LlmResponse
    from google.adk.tools.base_tool import BaseTool
    from google.adk.tools.tool_context import ToolContext
    from google.genai import types

logger = logging.getLogger(__name__)


def _get_tracer() -> Any:
    try:
        from opentelemetry import trace

        return trace.get_tracer("blog_writer_agent.observability")
    except ImportError:
        return None


def _extract_usage_tokens(llm_response: Any) -> tuple[int, int]:
    """Safely extract (prompt_token_count, candidates_token_count) from LlmResponse."""
    usage = getattr(llm_response, "usage_metadata", None)
    if not usage:
        return 0, 0
    prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
    output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
    return prompt_tokens, output_tokens


def create_observability_plugin(
    recorder: TelemetryRecorder | None = None,
) -> Any:
    """Instantiate the ADK `BasePlugin` for tracing, metrics, and structured logging."""
    from google.adk.plugins.base_plugin import BasePlugin

    active_recorder = recorder or get_telemetry_recorder()

    class BlogWriterObservabilityPlugin(BasePlugin):
        """ADK plugin emitting OTel spans, token usage metrics, and JSON logs."""

        def __init__(self) -> None:
            super().__init__(name="blog_writer_observability")
            self._recorder = active_recorder
            self._agent_timers: dict[str, tuple[float, Any]] = {}
            self._model_timers: dict[str, tuple[float, Any]] = {}
            self._tool_timers: dict[str, tuple[float, Any]] = {}

        async def before_run_callback(
            self,
            *,
            invocation_context: InvocationContext,
        ) -> types.Content | None:
            self._recorder.record_run()
            logger.info(
                "Blog agent run started",
                extra={
                    "event": "run_start",
                    "invocation_id": getattr(invocation_context, "invocation_id", None),
                    "session_id": getattr(getattr(invocation_context, "session", None), "id", None),
                },
            )
            return None

        async def after_run_callback(
            self,
            *,
            invocation_context: InvocationContext,
        ) -> None:
            logger.info(
                "Blog agent run finished",
                extra={
                    "event": "run_end",
                    "invocation_id": getattr(invocation_context, "invocation_id", None),
                    "metrics_snapshot": self._recorder.snapshot(),
                },
            )

        async def before_agent_callback(
            self,
            *,
            agent: BaseAgent,
            callback_context: CallbackContext,
        ) -> types.Content | None:
            key = f"{getattr(callback_context, 'invocation_id', 'inv')}:{agent.name}"
            tracer = _get_tracer()
            span = (
                tracer.start_span(
                    f"adk.agent.{agent.name}",
                    attributes={"adk.agent.name": agent.name},
                )
                if tracer
                else None
            )
            self._agent_timers[key] = (time.perf_counter(), span)
            logger.info(
                "Agent step started",
                extra={"event": "agent_start", "agent_name": agent.name},
            )
            return None

        async def after_agent_callback(
            self,
            *,
            agent: BaseAgent,
            callback_context: CallbackContext,
        ) -> types.Content | None:
            key = f"{getattr(callback_context, 'invocation_id', 'inv')}:{agent.name}"
            started, span = self._agent_timers.pop(key, (time.perf_counter(), None))
            latency_ms = (time.perf_counter() - started) * 1000.0
            self._recorder.record_agent(agent.name, latency_ms)
            if span is not None:
                span.set_attribute("adk.agent.latency_ms", round(latency_ms, 2))
                span.end()
            logger.info(
                "Agent step completed",
                extra={
                    "event": "agent_end",
                    "agent_name": agent.name,
                    "latency_ms": round(latency_ms, 2),
                },
            )
            return None

        async def before_model_callback(
            self,
            *,
            callback_context: CallbackContext,
            llm_request: LlmRequest,
        ) -> LlmResponse | None:
            agent_name = getattr(callback_context, "agent_name", "unknown")
            model_name = getattr(llm_request, "model", "unknown")
            key = f"{getattr(callback_context, 'invocation_id', 'inv')}:{agent_name}:model"
            tracer = _get_tracer()
            span = (
                tracer.start_span(
                    "gen_ai.call_llm",
                    attributes={
                        "gen_ai.system": "google_genai",
                        "gen_ai.request.model": str(model_name),
                        "adk.agent.name": agent_name,
                    },
                )
                if tracer
                else None
            )
            self._model_timers[key] = (time.perf_counter(), span)
            return None

        async def after_model_callback(
            self,
            *,
            callback_context: CallbackContext,
            llm_response: LlmResponse,
        ) -> LlmResponse | None:
            agent_name = getattr(callback_context, "agent_name", "unknown")
            key = f"{getattr(callback_context, 'invocation_id', 'inv')}:{agent_name}:model"
            started, span = self._model_timers.pop(key, (time.perf_counter(), None))
            latency_ms = (time.perf_counter() - started) * 1000.0
            in_tokens, out_tokens = _extract_usage_tokens(llm_response)
            self._recorder.record_llm_call(
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                error=False,
            )
            if span is not None:
                span.set_attribute("gen_ai.usage.input_tokens", in_tokens)
                span.set_attribute("gen_ai.usage.output_tokens", out_tokens)
                span.set_attribute("gen_ai.latency_ms", round(latency_ms, 2))
                span.end()
            logger.info(
                "LLM call completed",
                extra={
                    "event": "llm_end",
                    "agent_name": agent_name,
                    "latency_ms": round(latency_ms, 2),
                    "input_tokens": in_tokens,
                    "output_tokens": out_tokens,
                },
            )
            return None

        async def on_model_error_callback(
            self,
            *,
            callback_context: CallbackContext,
            llm_request: LlmRequest,
            error: Exception,
        ) -> LlmResponse | None:
            del llm_request
            agent_name = getattr(callback_context, "agent_name", "unknown")
            key = f"{getattr(callback_context, 'invocation_id', 'inv')}:{agent_name}:model"
            _, span = self._model_timers.pop(key, (time.perf_counter(), None))
            self._recorder.record_llm_call(error=True)
            scrubbed = get_pii_scrubber().scrub_text(str(error))
            if scrubbed.redaction_count > 0:
                self._recorder.record_pii_redaction(
                    scrubbed.redaction_count,
                    info_types=scrubbed.findings,
                    backend=scrubbed.backend,
                )
            if span is not None:
                span.set_attribute("error.type", type(error).__name__)
                span.set_attribute("error.message", scrubbed.text)
                span.end()
            logger.error(
                "LLM call failed",
                extra={
                    "event": "llm_error",
                    "agent_name": agent_name,
                    "error_type": type(error).__name__,
                    "error": scrubbed.text,
                },
            )
            return None

        async def before_tool_callback(
            self,
            *,
            tool: BaseTool,
            tool_args: dict[str, Any],
            tool_context: ToolContext,
        ) -> dict[str, Any] | None:
            key = f"{getattr(tool_context, 'invocation_id', 'inv')}:{tool.name}"
            tracer = _get_tracer()
            span = (
                tracer.start_span(
                    f"adk.tool.{tool.name}",
                    attributes={
                        "adk.tool.name": tool.name,
                        "adk.tool.arg_keys": ",".join(sorted(tool_args.keys())),
                    },
                )
                if tracer
                else None
            )
            self._tool_timers[key] = (time.perf_counter(), span)
            logger.info(
                "Tool call started",
                extra={
                    "event": "tool_start",
                    "tool_name": tool.name,
                    "arg_keys": sorted(tool_args.keys()),
                },
            )
            return None

        async def after_tool_callback(
            self,
            *,
            tool: BaseTool,
            tool_args: dict[str, Any],
            tool_context: ToolContext,
            result: dict[str, Any],
        ) -> dict[str, Any] | None:
            del tool_args
            key = f"{getattr(tool_context, 'invocation_id', 'inv')}:{tool.name}"
            started, span = self._tool_timers.pop(key, (time.perf_counter(), None))
            latency_ms = (time.perf_counter() - started) * 1000.0
            is_err = isinstance(result, dict) and result.get("status") == "error"
            self._recorder.record_tool(tool.name, latency_ms, error=is_err)
            if span is not None:
                span.set_attribute("adk.tool.latency_ms", round(latency_ms, 2))
                span.set_attribute(
                    "adk.tool.status",
                    str(result.get("status", "ok")) if isinstance(result, dict) else "ok",
                )
                span.end()
            logger.info(
                "Tool call completed",
                extra={
                    "event": "tool_end",
                    "tool_name": tool.name,
                    "latency_ms": round(latency_ms, 2),
                    "tool_status": result.get("status", "ok") if isinstance(result, dict) else "ok",
                },
            )
            return None

        async def on_tool_error_callback(
            self,
            *,
            tool: BaseTool,
            tool_args: dict[str, Any],
            tool_context: ToolContext,
            error: Exception,
        ) -> dict[str, Any] | None:
            del tool_args
            key = f"{getattr(tool_context, 'invocation_id', 'inv')}:{tool.name}"
            started, span = self._tool_timers.pop(key, (time.perf_counter(), None))
            latency_ms = (time.perf_counter() - started) * 1000.0
            self._recorder.record_tool(tool.name, latency_ms, error=True)
            scrubbed = get_pii_scrubber().scrub_text(str(error))
            if scrubbed.redaction_count > 0:
                self._recorder.record_pii_redaction(
                    scrubbed.redaction_count,
                    info_types=scrubbed.findings,
                    backend=scrubbed.backend,
                )
            if span is not None:
                span.set_attribute("error.type", type(error).__name__)
                span.set_attribute("error.message", scrubbed.text)
                span.end()
            logger.error(
                "Tool call raised exception",
                extra={
                    "event": "tool_error",
                    "tool_name": tool.name,
                    "latency_ms": round(latency_ms, 2),
                    "error_type": type(error).__name__,
                    "error": scrubbed.text,
                },
            )
            return None

    return BlogWriterObservabilityPlugin()


def build_app_plugins(settings: AgentSettings | None = None) -> list[Any]:
    """Assemble global ADK plugins for observability, resilience, and analytics."""
    from google.adk.plugins import LoggingPlugin, ReflectAndRetryToolPlugin

    cfg = settings or get_settings()
    plugins: list[Any] = [
        create_observability_plugin(),
        ReflectAndRetryToolPlugin(max_retries=2),
        LoggingPlugin(),
    ]

    # Opt-in BigQuery Agent Analytics when configured in production
    if cfg.bq_analytics_dataset_id and cfg.google_cloud_project:
        try:
            from google.adk.plugins import BigQueryAgentAnalyticsPlugin

            plugins.append(
                BigQueryAgentAnalyticsPlugin(
                    project_id=cfg.google_cloud_project,
                    dataset_id=cfg.bq_analytics_dataset_id,
                    table_id=cfg.bq_analytics_table_id,
                )
            )
            logger.info(
                "Enabled BigQueryAgentAnalyticsPlugin (%s.%s.%s).",
                cfg.google_cloud_project,
                cfg.bq_analytics_dataset_id,
                cfg.bq_analytics_table_id,
            )
        except Exception:
            logger.warning(
                "BigQueryAgentAnalyticsPlugin could not be initialized; continuing without BQ export.",
                exc_info=True,
            )

    return plugins
