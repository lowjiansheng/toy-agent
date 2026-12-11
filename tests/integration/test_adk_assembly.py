"""Integration tests validating ADK Agent, Workflow, App, and Plugin wiring.

Skipped automatically when `google-adk` is not installed in a minimal stdlib
environment; executes in full in local dev (`uv sync --extra dev`) and GitHub CI.
"""

from __future__ import annotations

import asyncio
import importlib.util
import types as stdlib_types
import unittest
from unittest.mock import patch


def _has_adk() -> bool:
    try:
        return importlib.util.find_spec("google.adk") is not None
    except ModuleNotFoundError:
        return False


HAS_ADK = _has_adk()


@unittest.skipUnless(HAS_ADK, "google-adk is not installed in this environment")
class TestAdkAppAssembly(unittest.TestCase):
    def test_app_and_pipeline_topology(self) -> None:
        from blog_writer_agent.agent import create_app
        from blog_writer_agent.config import AgentSettings

        settings = AgentSettings(otel_traces_exporter="none", log_format="text")
        adk_app = create_app(settings)

        self.assertEqual(adk_app.name, "blog_writer_agent")
        self.assertIsNotNone(adk_app.context_cache_config)
        self.assertIsNotNone(adk_app.events_compaction_config)
        self.assertTrue(adk_app.resumability_config.is_resumable)
        self.assertGreaterEqual(len(adk_app.plugins), 3)

        root = adk_app.root_agent
        self.assertEqual(root.name, "blog_writer_coordinator")
        self.assertEqual(len(root.sub_agents), 1)

        pipeline = root.sub_agents[0]
        self.assertEqual(pipeline.name, "blog_production_pipeline")
        stage_names = [a.name for a in pipeline.sub_agents]
        self.assertEqual(
            stage_names,
            [
                "discovery_phase",
                "outline_architect",
                "draft_writer",
                "editorial_refinement_loop",
                "packaging_phase",
            ],
        )

        # Verify parallel discovery & packaging sub-agents
        discovery_names = [a.name for a in pipeline.sub_agents[0].sub_agents]
        self.assertEqual(discovery_names, ["topic_researcher", "seo_strategist"])

        loop_names = [a.name for a in pipeline.sub_agents[3].sub_agents]
        self.assertEqual(
            loop_names,
            ["editorial_critic", "quality_gate_checker", "draft_reviser"],
        )

        packaging_names = [a.name for a in pipeline.sub_agents[4].sub_agents]
        self.assertEqual(
            packaging_names,
            ["artifact_packager", "distribution_copywriter"],
        )

    def test_observability_plugin_lifecycle_hooks(self) -> None:
        from blog_writer_agent.observability.telemetry import TelemetryRecorder
        from blog_writer_agent.plugins.observability_plugin import create_observability_plugin

        recorder = TelemetryRecorder()
        plugin = create_observability_plugin(recorder=recorder)

        inv_ctx = stdlib_types.SimpleNamespace(
            invocation_id="inv-42",
            session=stdlib_types.SimpleNamespace(id="sess-42"),
        )
        cb_ctx = stdlib_types.SimpleNamespace(invocation_id="inv-42", agent_name="draft_writer")
        agent = stdlib_types.SimpleNamespace(name="draft_writer")
        llm_req = stdlib_types.SimpleNamespace(model="gemini-2.5-flash")
        llm_resp = stdlib_types.SimpleNamespace(
            usage_metadata=stdlib_types.SimpleNamespace(
                prompt_token_count=120,
                candidates_token_count=80,
            )
        )
        tool = stdlib_types.SimpleNamespace(name="analyze_seo_and_readability")

        async def _exercise() -> None:
            await plugin.before_run_callback(invocation_context=inv_ctx)
            await plugin.before_agent_callback(agent=agent, callback_context=cb_ctx)
            await plugin.before_model_callback(callback_context=cb_ctx, llm_request=llm_req)
            await plugin.after_model_callback(callback_context=cb_ctx, llm_response=llm_resp)
            await plugin.before_model_callback(callback_context=cb_ctx, llm_request=llm_req)
            await plugin.on_model_error_callback(
                callback_context=cb_ctx,
                llm_request=llm_req,
                error=RuntimeError("quota"),
            )
            await plugin.before_tool_callback(
                tool=tool,
                tool_args={"draft_markdown": "# Hi"},
                tool_context=cb_ctx,
            )
            await plugin.after_tool_callback(
                tool=tool,
                tool_args={"draft_markdown": "# Hi"},
                tool_context=cb_ctx,
                result={"status": "success"},
            )
            await plugin.before_tool_callback(tool=tool, tool_args={}, tool_context=cb_ctx)
            await plugin.on_tool_error_callback(
                tool=tool,
                tool_args={},
                tool_context=cb_ctx,
                error=ValueError("bad input"),
            )
            await plugin.after_agent_callback(agent=agent, callback_context=cb_ctx)
            await plugin.after_run_callback(invocation_context=inv_ctx)

        asyncio.run(_exercise())

        snap = recorder.snapshot()
        self.assertEqual(snap["total_runs"], 1)
        self.assertEqual(snap["llm"]["calls"], 2)
        self.assertEqual(snap["llm"]["errors"], 1)
        self.assertEqual(snap["llm"]["total_tokens"], 200)
        self.assertEqual(snap["agents"]["invocations"]["draft_writer"], 1)
        self.assertEqual(snap["tools"]["invocations"]["analyze_seo_and_readability"], 2)
        self.assertEqual(snap["tools"]["errors"]["analyze_seo_and_readability"], 1)

    def test_quality_gate_agent_run_async_impl(self) -> None:
        from blog_writer_agent.state import (
            KEY_QUALITY_REVIEW,
            KEY_REVISION_COUNT,
            KEY_SEO_REPORT,
            KEY_STRUCTURE_REPORT,
        )
        from blog_writer_agent.sub_agents.quality_gate import create_quality_gate_agent

        gate = create_quality_gate_agent(pass_threshold=85, max_revisions=3)
        ctx = stdlib_types.SimpleNamespace(
            session=stdlib_types.SimpleNamespace(
                state={
                    KEY_REVISION_COUNT: 1,
                    KEY_QUALITY_REVIEW: {"grade": "pass", "overall_score": 92},
                    KEY_SEO_REPORT: {"metrics": {"seo_score": 88}},
                    KEY_STRUCTURE_REPORT: {"valid": True},
                }
            )
        )

        async def _collect() -> list[object]:
            return [ev async for ev in gate._run_async_impl(ctx)]

        events = asyncio.run(_collect())
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0].actions.escalate)  # type: ignore[attr-defined]

    def test_service_bundle_in_memory_and_invalid_schemes(self) -> None:
        from blog_writer_agent.config import AgentSettings
        from blog_writer_agent.services import create_service_bundle

        bundle = create_service_bundle(AgentSettings())
        self.assertIsNotNone(bundle.session_service)
        self.assertIsNotNone(bundle.artifact_service)
        self.assertIsNotNone(bundle.memory_service)

        with self.assertRaises(ValueError):
            create_service_bundle(AgentSettings(session_service_uri="ftp://invalid"))
        with self.assertRaises(ValueError):
            create_service_bundle(AgentSettings(artifact_service_uri="s3://invalid"))
        with self.assertRaises(ValueError):
            create_service_bundle(AgentSettings(memory_service_uri="redis://invalid"))

    def test_server_health_and_metrics_routes(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from blog_writer_agent.config import AgentSettings
        from blog_writer_agent.server import create_server

        with patch("google.adk.cli.fast_api.get_fast_api_app", return_value=FastAPI()):
            app = create_server(AgentSettings(otel_traces_exporter="none", log_format="text"))

        client = TestClient(app)
        self.assertEqual(client.get("/healthz").status_code, 200)
        self.assertEqual(client.get("/readyz").json()["status"], "ready")
        self.assertIn("total_runs", client.get("/metrics/summary").json())

    def test_telemetry_console_exporter_setup(self) -> None:
        from blog_writer_agent.config import AgentSettings
        from blog_writer_agent.observability.telemetry import setup_telemetry

        provider = setup_telemetry(AgentSettings(otel_traces_exporter="console"))
        self.assertIsNotNone(provider)


if __name__ == "__main__":
    unittest.main()
