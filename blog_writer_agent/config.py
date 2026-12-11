"""Configuration settings for the Automated Blog Writer Agent."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_DLP_INFO_TYPES: tuple[str, ...] = (
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "US_SOCIAL_SECURITY_NUMBER",
    "CREDIT_CARD_NUMBER",
    "IP_ADDRESS",
    "PERSON_NAME",
    "STREET_ADDRESS",
    "GCP_API_KEY",
    "AUTH_TOKEN",
    "JSON_WEB_TOKEN",
    "ENCRYPTION_KEY",
)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _env_csv(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    items = tuple(item.strip() for item in raw.split(",") if item.strip())
    return items or default


@dataclass(frozen=True)
class AgentSettings:
    """Centralized runtime settings loaded from environment variables."""

    # Must match the agent package directory name for ADK CLI / eval compatibility.
    app_name: str = "blog_writer_agent"

    # Models
    default_model: str = field(
        default_factory=lambda: os.getenv("BLOG_AGENT_MODEL", "gemini-2.5-flash")
    )
    critic_model: str = field(
        default_factory=lambda: os.getenv("BLOG_AGENT_CRITIC_MODEL", "gemini-2.5-flash")
    )

    # Orchestration tuning
    max_revisions: int = field(default_factory=lambda: _env_int("BLOG_AGENT_MAX_REVISIONS", 3))
    quality_pass_threshold: int = field(
        default_factory=lambda: _env_int("BLOG_AGENT_QUALITY_THRESHOLD", 85)
    )
    target_min_words: int = field(default_factory=lambda: _env_int("BLOG_AGENT_MIN_WORDS", 800))

    # Context & Memory optimization
    context_cache_min_tokens: int = field(
        default_factory=lambda: _env_int("CONTEXT_CACHE_MIN_TOKENS", 2048)
    )
    context_cache_ttl_seconds: int = field(
        default_factory=lambda: _env_int("CONTEXT_CACHE_TTL_SECONDS", 1800)
    )
    compaction_interval: int = field(
        default_factory=lambda: _env_int("EVENTS_COMPACTION_INTERVAL", 16)
    )
    compaction_overlap: int = field(
        default_factory=lambda: _env_int("EVENTS_COMPACTION_OVERLAP", 3)
    )

    # Persistence URIs (empty -> InMemory services for local dev)
    session_service_uri: str | None = field(
        default_factory=lambda: os.getenv("SESSION_SERVICE_URI") or None
    )
    artifact_service_uri: str | None = field(
        default_factory=lambda: os.getenv("ARTIFACT_SERVICE_URI") or None
    )
    memory_service_uri: str | None = field(
        default_factory=lambda: os.getenv("MEMORY_SERVICE_URI") or None
    )

    # Observability & Tracing
    otel_service_name: str = field(
        default_factory=lambda: os.getenv("OTEL_SERVICE_NAME", "automated-blog-writer-agent")
    )
    otel_traces_exporter: str = field(
        default_factory=lambda: os.getenv("OTEL_TRACES_EXPORTER", "console")
    )
    otel_otlp_endpoint: str | None = field(
        default_factory=lambda: os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or None
    )
    google_cloud_project: str | None = field(
        default_factory=lambda: os.getenv("GOOGLE_CLOUD_PROJECT") or None
    )
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    log_format: str = field(default_factory=lambda: os.getenv("LOG_FORMAT", "json"))
    bq_analytics_dataset_id: str | None = field(
        default_factory=lambda: os.getenv("BQ_ANALYTICS_DATASET_ID") or None
    )
    bq_analytics_table_id: str = field(
        default_factory=lambda: os.getenv("BQ_ANALYTICS_TABLE_ID", "blog_agent_events")
    )

    # PII & Sensitive Data Protection (Google Cloud DLP)
    dlp_enabled: bool = field(default_factory=lambda: _env_bool("DLP_ENABLED", False))
    dlp_location: str = field(default_factory=lambda: os.getenv("DLP_LOCATION", "global"))
    dlp_inspect_template: str | None = field(
        default_factory=lambda: os.getenv("DLP_INSPECT_TEMPLATE") or None
    )
    dlp_deidentify_template: str | None = field(
        default_factory=lambda: os.getenv("DLP_DEIDENTIFY_TEMPLATE") or None
    )
    dlp_min_likelihood: str = field(
        default_factory=lambda: os.getenv("DLP_MIN_LIKELIHOOD", "LIKELY")
    )
    dlp_fail_closed: bool = field(default_factory=lambda: _env_bool("DLP_FAIL_CLOSED", False))
    dlp_info_types: tuple[str, ...] = field(
        default_factory=lambda: _env_csv("DLP_INFO_TYPES", DEFAULT_DLP_INFO_TYPES)
    )

    # Server
    host: str = field(default_factory=lambda: os.getenv("HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: _env_int("PORT", 8080))
    enable_adk_web: bool = field(default_factory=lambda: _env_bool("ENABLE_ADK_WEB", True))


def get_settings() -> AgentSettings:
    """Return a freshly loaded AgentSettings snapshot."""
    return AgentSettings()
