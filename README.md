# Automated Blog Writer Agent (Google ADK)

> Writing blogs is too manual and time intensive. This **Automated Blog Writer Agent** uses **Google's Agent Development Kit (ADK)** to scale end-to-end blog production and editorial quality through parallel research, schema-validated outlining, iterative critique/revision loops, persistent brand-voice memory, full OpenTelemetry tracing, and production Cloud Run + Terraform CI/CD.

---

## Architecture Overview

```mermaid
flowchart TD
    U["Author / User"] --> C["blog_writer_coordinator (LlmAgent)<br/>PreloadMemoryTool · Brand Voice · Artifacts · HITL Publish"]
    C --> P["blog_production_pipeline (SequentialAgent)"]

    subgraph S1["1. Parallel Discovery (ParallelAgent)"]
        R["topic_researcher<br/>(google_search grounding)"]
        SEO["seo_strategist<br/>(keywords & positioning)"]
    end

    subgraph S2["2. Structured Blueprint"]
        O["outline_architect<br/>(output_schema=BlogOutline)"]
    end

    subgraph S3["3. Initial Drafting & Objective Checks"]
        D["draft_writer<br/>(analyze_seo_and_readability · validate_blog_structure)"]
    end

    subgraph S4["4. Editorial Refinement Loop (LoopAgent)"]
        CR["editorial_critic<br/>(output_schema=QualityReview)"]
        QG["quality_gate_checker (Custom BaseAgent)<br/>escalate=True when score >= 85 & structure valid"]
        RV["draft_reviser<br/>(applies fixes + re-verifies SEO & structure)"]
        CR --> QG
        QG -- "revise" --> RV
        RV --> CR
    end

    subgraph S5["5. Parallel Release Packaging (ParallelAgent)"]
        AP["artifact_packager<br/>(save_blog_artifact -> .md + .meta.json)"]
        DC["distribution_copywriter<br/>(output_schema=SocialSnippets)"]
    end

    P --> S1 --> S2 --> S3 --> S4
    QG -- "pass / escalate" --> S5
```

---

## Evaluation Criteria Coverage

| Criterion | Implementation Highlights | Key Files |
| :--- | :--- | :--- |
| **Tool & Interface Design (20 pts)** | Strictly typed ADK `FunctionTool`s with clear docstrings and structured JSON dicts (`analyze_seo_and_readability`, `validate_blog_structure`, `save_blog_artifact`, `load_blog_artifact`, `save_brand_voice_profile`, `publish_blog_post`); isolated `google_search` grounding on its own sub-agent; Pydantic `output_schema` contracts (`BlogOutline`, `QualityReview`, `SocialSnippets`); Human-in-the-Loop confirmation (`require_confirmation=needs_publish_approval`) for live publishing; FastAPI + CLI interfaces. | `blog_writer_agent/tools/`, `blog_writer_agent/schemas.py`, `blog_writer_agent/server.py`, `blog_writer_agent/cli.py` |
| **Context & Memory (20 pts)** | All 4 ADK state scopes (`session`, `user:`, `app:`, `temp:`); `PreloadMemoryTool` + `after_agent_callback` (`add_session_to_memory`) for cross-session brand voice and topic recall; versioned ADK Artifacts (`.md`, `.meta.json`, `user:brand_voice.json`); `ContextCacheConfig` + `EventsCompactionConfig` + `ResumabilityConfig`; pluggable `SessionService`, `ArtifactService`, and `MemoryService` (`InMemory`, SQLite/Postgres, GCS, Vertex AI Memory Bank). | `blog_writer_agent/state.py`, `blog_writer_agent/services.py`, `blog_writer_agent/agent.py`, `blog_writer_agent/prompts.py` |
| **Orchestration & Logic (20 pts)** | Full multi-agent hierarchy combining `LlmAgent`, `SequentialAgent`, `ParallelAgent` (discovery + packaging), `LoopAgent` (critique/revision), and a custom deterministic `BaseAgent` (`QualityGateChecker`) using `EventActions(escalate=True)`; safety and brand guardrails via `before_model_callback` (prompt-injection filter) and `after_model_callback` (secret redaction & forbidden phrase tracking); automatic tool retry via `ReflectAndRetryToolPlugin`. | `blog_writer_agent/sub_agents/pipeline.py`, `blog_writer_agent/sub_agents/quality_gate.py`, `blog_writer_agent/callbacks.py` |
| **Observability & Tracing (20 pts)** | Custom ADK `BasePlugin` (`BlogWriterObservabilityPlugin`) instrumenting run/agent/LLM/tool lifecycle with OpenTelemetry spans (`gen_ai.*`, `adk.*`), latency, token usage, and scrubbed error capture; **Google Cloud DLP (Sensitive Data Protection)** PII & credential scrubbing (`dlp.py`) across model I/O guardrails, structured JSON logs, and trace errors (supporting regional endpoints, managed inspect/deidentify templates, fail-closed prod mode, and Luhn-verified local fallback); Cloud Logging-compatible `StructuredJsonFormatter` with trace/span correlation; `LoggingPlugin` + opt-in `BigQueryAgentAnalyticsPlugin`; `otel_to_cloud=True` + privacy-preserving `NO_CONTENT` default; `/metrics/summary` endpoint; ADK eval suite (`eval_config.json` + evalset). | `blog_writer_agent/plugins/observability_plugin.py`, `blog_writer_agent/observability/`, `tests/eval/` |
| **Infrastructure & CI/CD (15 pts)** | Hardened multi-stage non-root `Dockerfile` with `HEALTHCHECK`; modular Terraform IaC (`main.tf`, `iam.tf`, `telemetry.tf`, `variables.tf`, `outputs.tf`) provisioning least-privilege IAM, Artifact Registry, GCS artifact bucket, BigQuery analytics dataset, and Cloud Run v2 with startup/liveness probes; GitHub Actions `ci.yml` (ruff, mypy, pytest coverage, Terraform validate, Docker build) and `cd.yml` (WIF keyless GCP auth, staging rollout + smoke tests, ADK eval gate, approval-gated prod rollout). | `Dockerfile`, `deployment/terraform/`, `.github/workflows/`, `Makefile`, `pyproject.toml` |

---

## Project Structure

```text
.
├── blog_writer_agent/
│   ├── __init__.py
│   ├── agent.py                        # Root coordinator & ADK App (caching, compaction, plugins)
│   ├── callbacks.py                    # State init, safety guardrails, memory sync
│   ├── cli.py                          # Local CLI Runner entrypoint
│   ├── config.py                       # Typed environment configuration
│   ├── prompts.py                      # Dynamic InstructionProviders
│   ├── schemas.py                      # Pydantic output_schema contracts
│   ├── server.py                       # FastAPI server (ADK + /healthz, /readyz, /metrics/summary)
│   ├── services.py                     # Session, Artifact, and Memory service factory
│   ├── state.py                        # Scoped state keys (session, user:, app:, temp:)
│   ├── observability/
│   │   ├── dlp.py                      # Google Cloud DLP PII & secret scrubber + local fallback
│   │   ├── logging_config.py           # Cloud Logging JSON formatter with OTel trace IDs & PII scrubbing
│   │   └── telemetry.py                # OpenTelemetry provider + TelemetryRecorder
│   ├── plugins/
│   │   └── observability_plugin.py     # Global ADK BasePlugin + ReflectAndRetry + BQ Analytics
│   ├── sub_agents/
│   │   ├── pipeline.py                 # Sequential + Parallel + Loop multi-agent workflow
│   │   └── quality_gate.py             # Custom BaseAgent deterministic escalation gate
│   └── tools/
│       ├── artifact_tools.py           # Versioned Markdown & metadata ADK artifacts
│       ├── brand_voice_tools.py        # Persistent user-scoped brand voice profile
│       ├── publishing_tools.py         # HITL confirmation-gated blog publisher
│       └── seo_tools.py                # Deterministic SEO, readability & structure validators
├── deployment/terraform/               # Cloud Run v2, IAM, GCS, BigQuery, Artifact Registry
├── .github/workflows/                  # CI (lint/test/tf/docker) & CD (WIF/staging/eval/prod)
├── tests/
│   ├── unit/                           # Fast deterministic unit tests
│   ├── integration/                    # ADK App & multi-agent topology tests
│   └── eval/                           # ADK eval_config.json & core evalsets
├── Dockerfile
├── Makefile
├── pyproject.toml
└── .env.example
```

---

## Quick Start

### 1. Install Dependencies

```bash
cp .env.example .env
# Add GOOGLE_API_KEY (AI Studio) or configure GOOGLE_GENAI_USE_VERTEXAI=TRUE + GCP project

uv sync --extra dev --extra analytics
```

### 2. Run Locally

```bash
# Interactive ADK Dev Web UI (with trace & event inspector)
make run-web

# Production-style FastAPI server (/healthz, /readyz, /metrics/summary, ADK API)
make run-server

# One-shot CLI execution with telemetry summary
uv run blog-writer-agent "Write a deep-dive blog on building reliable AI agents with Google ADK" --show-metrics
```

### 3. Test, Lint & Evaluate

```bash
make lint
make typecheck
make test
make eval
```

---

## Deploying to Google Cloud Run

1. Configure GitHub repository variables & secrets for Workload Identity Federation:
   - Secrets: `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`
   - Variables: `GCP_PROJECT_ID`, `RUN_ADK_EVAL` (`true` to enforce ADK eval gate before prod)
2. Push to `main` to build, scan, and deploy to **staging** with automated `/healthz` + `/readyz` smoke tests.
3. Trigger `workflow_dispatch` with `deploy_prod=true` to promote the verified SHA-tagged image to **production** after GitHub Environment approval.
