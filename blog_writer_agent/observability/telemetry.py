"""OpenTelemetry tracing setup and in-process agent telemetry metrics recorder."""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from blog_writer_agent.config import AgentSettings, get_settings

logger = logging.getLogger(__name__)


def _int_counter() -> dict[str, int]:
    return defaultdict(int)


def _float_lists() -> dict[str, list[float]]:
    return defaultdict(list)


@dataclass
class TelemetryRecorder:
    """Thread-safe runtime metrics accumulator for agents, LLM calls, tools, and PII scrubbing."""

    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    total_runs: int = 0
    total_llm_calls: int = 0
    total_llm_errors: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_pii_redactions: int = 0
    agent_invocations: dict[str, int] = field(default_factory=_int_counter)
    agent_latency_ms: dict[str, list[float]] = field(default_factory=_float_lists)
    tool_invocations: dict[str, int] = field(default_factory=_int_counter)
    tool_errors: dict[str, int] = field(default_factory=_int_counter)
    tool_latency_ms: dict[str, list[float]] = field(default_factory=_float_lists)
    pii_redactions_by_type: dict[str, int] = field(default_factory=_int_counter)
    pii_redactions_by_backend: dict[str, int] = field(default_factory=_int_counter)

    def record_run(self) -> None:
        with self._lock:
            self.total_runs += 1

    def record_agent(self, agent_name: str, latency_ms: float) -> None:
        with self._lock:
            self.agent_invocations[agent_name] += 1
            self.agent_latency_ms[agent_name].append(round(latency_ms, 2))

    def record_llm_call(
        self,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        error: bool = False,
    ) -> None:
        with self._lock:
            self.total_llm_calls += 1
            self.total_input_tokens += max(0, input_tokens)
            self.total_output_tokens += max(0, output_tokens)
            if error:
                self.total_llm_errors += 1

    def record_tool(
        self,
        tool_name: str,
        latency_ms: float,
        *,
        error: bool = False,
    ) -> None:
        with self._lock:
            self.tool_invocations[tool_name] += 1
            self.tool_latency_ms[tool_name].append(round(latency_ms, 2))
            if error:
                self.tool_errors[tool_name] += 1

    def record_pii_redaction(
        self,
        count: int,
        *,
        info_types: tuple[str, ...] = (),
        backend: str = "local_fallback",
    ) -> None:
        if count <= 0:
            return
        with self._lock:
            self.total_pii_redactions += count
            self.pii_redactions_by_backend[backend] += count
            for info_type in info_types:
                self.pii_redactions_by_type[info_type] += 1

    def snapshot(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of collected operational metrics."""
        with self._lock:
            avg_agent_ms = {
                name: round(sum(vals) / len(vals), 2)
                for name, vals in self.agent_latency_ms.items()
                if vals
            }
            avg_tool_ms = {
                name: round(sum(vals) / len(vals), 2)
                for name, vals in self.tool_latency_ms.items()
                if vals
            }
            return {
                "total_runs": self.total_runs,
                "llm": {
                    "calls": self.total_llm_calls,
                    "errors": self.total_llm_errors,
                    "input_tokens": self.total_input_tokens,
                    "output_tokens": self.total_output_tokens,
                    "total_tokens": self.total_input_tokens + self.total_output_tokens,
                },
                "agents": {
                    "invocations": dict(self.agent_invocations),
                    "avg_latency_ms": avg_agent_ms,
                },
                "tools": {
                    "invocations": dict(self.tool_invocations),
                    "errors": dict(self.tool_errors),
                    "avg_latency_ms": avg_tool_ms,
                },
                "security": {
                    "pii_redactions": self.total_pii_redactions,
                    "redactions_by_type": dict(self.pii_redactions_by_type),
                    "redactions_by_backend": dict(self.pii_redactions_by_backend),
                },
            }

    def reset(self) -> None:
        """Reset all counters (useful in automated test suites)."""
        with self._lock:
            self.total_runs = 0
            self.total_llm_calls = 0
            self.total_llm_errors = 0
            self.total_input_tokens = 0
            self.total_output_tokens = 0
            self.total_pii_redactions = 0
            self.agent_invocations.clear()
            self.agent_latency_ms.clear()
            self.tool_invocations.clear()
            self.tool_errors.clear()
            self.tool_latency_ms.clear()
            self.pii_redactions_by_type.clear()
            self.pii_redactions_by_backend.clear()


_GLOBAL_RECORDER = TelemetryRecorder()


def get_telemetry_recorder() -> TelemetryRecorder:
    """Return the process-wide TelemetryRecorder instance."""
    return _GLOBAL_RECORDER


def setup_telemetry(settings: AgentSettings | None = None) -> Any:
    """Initialize OpenTelemetry TracerProvider for Cloud Trace, OTLP, or Console."""
    cfg = settings or get_settings()
    exporter_mode = cfg.otel_traces_exporter.strip().lower()
    if exporter_mode == "none":
        logger.info("OpenTelemetry trace exporter disabled (OTEL_TRACES_EXPORTER=none).")
        return None

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
    except ImportError:
        logger.warning("OpenTelemetry SDK not installed; skipping tracer initialization.")
        return None

    resource = Resource.create({"service.name": cfg.otel_service_name})
    provider = TracerProvider(resource=resource)

    exporter: Any = None
    if exporter_mode == "google_cloud_trace":
        try:
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            exporter = CloudTraceSpanExporter(project_id=cfg.google_cloud_project)
            logger.info("Configured Google Cloud Trace exporter.")
        except ImportError:
            logger.warning(
                "opentelemetry-exporter-gcp-trace missing; falling back to ConsoleSpanExporter."
            )
            exporter = ConsoleSpanExporter()
    elif exporter_mode == "otlp":
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=cfg.otel_otlp_endpoint)
            logger.info("Configured OTLP HTTP trace exporter (%s).", cfg.otel_otlp_endpoint)
        except ImportError:
            logger.warning(
                "opentelemetry-exporter-otlp-proto-http missing; falling back to ConsoleSpanExporter."
            )
            exporter = ConsoleSpanExporter()
    else:
        exporter = ConsoleSpanExporter()
        logger.info("Configured ConsoleSpanExporter for local tracing.")

    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return provider
