"""ADK Session, Artifact, and Memory service factory.

Selects local in-memory backends for rapid development/testing or managed
persistent backends (SQLite/PostgreSQL, GCS, Vertex AI Session/Memory Bank)
based on environment configuration.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from blog_writer_agent.config import AgentSettings, get_settings

logger = logging.getLogger(__name__)


@dataclass
class ServiceBundle:
    """Resolved ADK runtime services for a Runner."""

    session_service: Any
    artifact_service: Any
    memory_service: Any


def create_service_bundle(settings: AgentSettings | None = None) -> ServiceBundle:
    """Instantiate ADK Session, Artifact, and Memory services from settings."""
    cfg = settings or get_settings()

    session_service = _build_session_service(cfg)
    artifact_service = _build_artifact_service(cfg)
    memory_service = _build_memory_service(cfg)

    return ServiceBundle(
        session_service=session_service,
        artifact_service=artifact_service,
        memory_service=memory_service,
    )


def _build_session_service(cfg: AgentSettings) -> Any:
    from google.adk.sessions import InMemorySessionService

    uri = cfg.session_service_uri
    if not uri or uri.startswith("memory://"):
        logger.info("Using InMemorySessionService for session state.")
        return InMemorySessionService()

    if uri.startswith(("sqlite://", "postgresql://", "postgresql+asyncpg://", "mysql://")):
        from google.adk.sessions import DatabaseSessionService

        logger.info("Using DatabaseSessionService (%s).", uri.split("://", 1)[0])
        return DatabaseSessionService(db_url=uri)

    if uri.startswith("agentengine://"):
        from google.adk.sessions import VertexAiSessionService

        logger.info("Using VertexAiSessionService.")
        return VertexAiSessionService(
            project=cfg.google_cloud_project,
            location="us-central1",
        )

    raise ValueError(f"Unsupported SESSION_SERVICE_URI scheme: {uri}")


def _build_artifact_service(cfg: AgentSettings) -> Any:
    from google.adk.artifacts import InMemoryArtifactService

    uri = cfg.artifact_service_uri
    if not uri or uri.startswith("memory://"):
        logger.info("Using InMemoryArtifactService for blog artifacts.")
        return InMemoryArtifactService()

    if uri.startswith("gs://"):
        from google.adk.artifacts import GcsArtifactService

        bucket_name = uri.removeprefix("gs://").strip("/")
        logger.info("Using GcsArtifactService (bucket=%s).", bucket_name)
        return GcsArtifactService(bucket_name=bucket_name)

    raise ValueError(f"Unsupported ARTIFACT_SERVICE_URI scheme: {uri}")


def _build_memory_service(cfg: AgentSettings) -> Any:
    from google.adk.memory import InMemoryMemoryService

    uri = cfg.memory_service_uri
    if not uri or uri.startswith("memory://"):
        logger.info("Using InMemoryMemoryService for cross-session memory.")
        return InMemoryMemoryService()

    if uri.startswith("agentengine://"):
        from google.adk.memory import VertexAiMemoryBankService

        agent_engine_id = uri.rstrip("/").split("/")[-1]
        logger.info("Using VertexAiMemoryBankService (engine=%s).", agent_engine_id)
        return VertexAiMemoryBankService(
            project=cfg.google_cloud_project,
            location="us-central1",
            agent_engine_id=agent_engine_id,
        )

    raise ValueError(f"Unsupported MEMORY_SERVICE_URI scheme: {uri}")
