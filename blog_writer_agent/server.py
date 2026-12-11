"""Production FastAPI server wrapping the ADK Automated Blog Writer Agent.

Exposes:
- Standard ADK REST & optional Web UI endpoints (`get_fast_api_app`)
- `/healthz` (liveness probe for Cloud Run / Kubernetes)
- `/readyz` (readiness probe confirming configuration and observability state)
- `/metrics/summary` (real-time structured telemetry summary from the ADK plugin)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from blog_writer_agent.config import AgentSettings, get_settings
from blog_writer_agent.observability import (
    configure_logging,
    get_telemetry_recorder,
    setup_telemetry,
)


def create_server(settings: AgentSettings | None = None) -> Any:
    """Create the FastAPI application ready for Cloud Run or local uvicorn."""
    from fastapi.responses import JSONResponse
    from google.adk.cli.fast_api import get_fast_api_app

    cfg = settings or get_settings()
    configure_logging(cfg)
    setup_telemetry(cfg)

    agents_dir = str(Path(__file__).resolve().parent.parent)
    otel_to_cloud = cfg.otel_traces_exporter.strip().lower() == "google_cloud_trace"

    fast_api_app = get_fast_api_app(
        agents_dir=agents_dir,
        session_service_uri=cfg.session_service_uri,
        artifact_service_uri=cfg.artifact_service_uri,
        memory_service_uri=cfg.memory_service_uri,
        web=cfg.enable_adk_web,
        otel_to_cloud=otel_to_cloud,
        auto_create_session=True,
    )

    @fast_api_app.get("/healthz", tags=["ops"])
    async def healthz() -> JSONResponse:
        return JSONResponse({"status": "ok", "service": cfg.otel_service_name})

    @fast_api_app.get("/readyz", tags=["ops"])
    async def readyz() -> JSONResponse:
        return JSONResponse(
            {
                "status": "ready",
                "app_name": cfg.app_name,
                "model": cfg.default_model,
                "otel_exporter": cfg.otel_traces_exporter,
                "dlp_enabled": cfg.dlp_enabled,
            }
        )

    @fast_api_app.get("/metrics/summary", tags=["observability"])
    async def metrics_summary() -> JSONResponse:
        return JSONResponse(get_telemetry_recorder().snapshot())

    return fast_api_app


def _build_default_app() -> Any:
    return create_server()


# Uvicorn entrypoint: `uvicorn blog_writer_agent.server:app --host 0.0.0.0 --port 8080`
app = _build_default_app()
