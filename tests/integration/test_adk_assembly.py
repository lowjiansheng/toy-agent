"""Integration tests validating ADK Agent, Workflow, App, and Plugin wiring.

Skipped automatically when `google-adk` is not installed in a minimal stdlib
environment; executes in full in local dev (`uv sync --extra dev`) and GitHub CI.
"""

from __future__ import annotations

import importlib.util
import unittest

HAS_ADK = importlib.util.find_spec("google.adk") is not None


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


if __name__ == "__main__":
    unittest.main()
