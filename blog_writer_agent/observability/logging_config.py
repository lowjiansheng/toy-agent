"""Structured JSON logging compatible with Google Cloud Logging and OpenTelemetry."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from blog_writer_agent.config import AgentSettings, get_settings
from blog_writer_agent.observability.dlp import PiiScrubber, get_pii_scrubber

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


def _current_otel_ids() -> tuple[str | None, str | None]:
    """Return `(trace_id_hex, span_id_hex)` from the active OTel span if available."""
    try:
        from opentelemetry import trace

        span = trace.get_current_span()
        ctx = span.get_span_context() if span else None
        if ctx and ctx.is_valid:
            return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"
    except Exception:
        pass
    return None, None


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with Cloud Logging trace correlation and PII scrubbing."""

    def __init__(
        self,
        project_id: str | None = None,
        scrubber: PiiScrubber | None = None,
    ) -> None:
        super().__init__()
        self._project_id = project_id
        self._scrubber = scrubber

    def _active_scrubber(self) -> PiiScrubber:
        return self._scrubber if self._scrubber is not None else get_pii_scrubber()

    def format(self, record: logging.LogRecord) -> str:
        scrubber = self._active_scrubber()
        scrubbed_message = scrubber.scrub_for_logging(record.getMessage())
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": scrubbed_message.text,
        }

        trace_id, span_id = _current_otel_ids()
        if trace_id:
            payload["trace_id"] = trace_id
            if self._project_id:
                payload["logging.googleapis.com/trace"] = (
                    f"projects/{self._project_id}/traces/{trace_id}"
                )
        if span_id:
            payload["span_id"] = span_id
            payload["logging.googleapis.com/spanId"] = span_id

        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_ATTRS and not key.startswith("_"):
                scrubbed_val, _, _ = scrubber.scrub_value(value, allow_remote=False)
                payload[key] = scrubbed_val

        if record.exc_info:
            formatted_exc = self.formatException(record.exc_info)
            payload["exception"] = scrubber.scrub_for_logging(formatted_exc).text

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(settings: AgentSettings | None = None) -> None:
    """Configure root logging in either structured JSON or human-readable mode."""
    cfg = settings or get_settings()
    level = getattr(logging, cfg.log_level.upper(), logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    if cfg.log_format.lower() == "json":
        handler.setFormatter(
            StructuredJsonFormatter(
                project_id=cfg.google_cloud_project,
                scrubber=PiiScrubber.from_settings(cfg),
            )
        )
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
