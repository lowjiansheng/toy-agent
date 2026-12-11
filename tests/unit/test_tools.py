"""Unit tests for deterministic SEO, readability, and Markdown structure tools."""

from __future__ import annotations

import unittest

from blog_writer_agent.tools.artifact_tools import sanitize_slug
from blog_writer_agent.tools.publishing_tools import (
    SUPPORTED_PLATFORMS,
    needs_publish_approval,
)
from blog_writer_agent.tools.seo_tools import (
    compute_seo_and_readability,
    validate_markdown_structure,
)

SAMPLE_VALID_POST = """---
title: "Scaling Production AI Agents with Google ADK"
description: "Learn how to build, trace, and deploy reliable multi-agent workflows with Google ADK."
slug: "scaling-production-ai-agents-with-google-adk"
tags: ["google-adk", "ai-agents", "observability"]
---

# Scaling Production AI Agents with Google ADK

Building production AI agents requires deterministic orchestration, strong tool interfaces,
and clear observability. Google ADK provides clean workflow primitives that help teams move
beyond fragile single-prompt scripts.

## Designing Reliable Tool Interfaces

Every tool should accept strictly typed parameters and return predictable JSON dictionaries.
Clear docstrings help the model pick the right tool at the right time. Separating read-only
previews from mutating actions keeps automation safe.

```python
def analyze_draft(text: str) -> dict:
    return {"status": "success", "words": len(text.split())}
```

## Managing Context and Long-Term Memory

Short-term workflow state lives in session state, while brand voice preferences persist across
sessions using user-scoped keys and long-term memory services. Compaction prevents long
conversations from overflowing the context window.

## Orchestrating Quality Loops

Combining parallel research, sequential drafting, and an iterative critique loop raises blog
quality consistently. A deterministic quality gate stops the loop as soon as objective scores
meet the editorial bar.

## Tracing and Shipping to Production

OpenTelemetry spans capture every agent step, model call, and tool execution. Exporting traces
to Cloud Trace and automating deployments with Terraform and CI/CD makes releases boring and
repeatable.
"""


class TestSeoAndStructureTools(unittest.TestCase):
    def test_compute_seo_and_readability_happy_path(self) -> None:
        # Repeat body prose slightly to exceed 800-word depth threshold
        long_post = SAMPLE_VALID_POST + (
            "\n\n"
            + "Clear engineering examples help readers apply Google ADK patterns quickly. " * 90
        )
        result = compute_seo_and_readability(
            long_post,
            target_keywords=["Google ADK", "AI agents", "observability"],
        )

        self.assertEqual(result["status"], "success")
        metrics = result["metrics"]
        self.assertGreaterEqual(metrics["word_count"], 800)
        self.assertEqual(metrics["h1_count"], 1)
        self.assertGreaterEqual(metrics["h2_count"], 4)
        self.assertGreaterEqual(metrics["seo_score"], 85)
        self.assertTrue(metrics["keywords"]["Google ADK"]["in_h1"])
        self.assertTrue(metrics["keywords"]["Google ADK"]["in_intro"])

    def test_compute_seo_flags_empty_and_missing_keywords(self) -> None:
        empty_res = compute_seo_and_readability("   ", ["adk"])
        self.assertEqual(empty_res["status"], "error")

        res = compute_seo_and_readability(
            SAMPLE_VALID_POST,
            target_keywords=["Google ADK", "nonexistent-keyword"],
        )
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["metrics"]["keywords"]["nonexistent-keyword"]["occurrences"], 0)
        self.assertTrue(any("nonexistent-keyword" in rec for rec in res["recommendations"]))

    def test_validate_markdown_structure_valid(self) -> None:
        res = validate_markdown_structure(
            SAMPLE_VALID_POST,
            required_sections=[
                "Designing Reliable Tool Interfaces",
                "Managing Context and Long-Term Memory",
                "Orchestrating Quality Loops",
            ],
        )
        self.assertEqual(res["status"], "success")
        self.assertTrue(res["valid"])
        self.assertEqual(res["issues"], [])
        self.assertEqual(res["code_blocks"], 1)

    def test_validate_markdown_structure_detects_issues(self) -> None:
        broken_md = """# Title One
### Skipped H2 Heading
Here is a [broken link]() and an unclosed fence:
```python
print("oops")
"""
        res = validate_markdown_structure(broken_md, required_sections=["Conclusion"])
        self.assertFalse(res["valid"])
        joined = " ".join(res["issues"])
        self.assertIn("frontmatter", joined.lower())
        self.assertIn("skipped heading level", joined.lower())
        self.assertIn("unclosed fenced code block", joined.lower())
        self.assertIn("empty urls", joined.lower())
        self.assertIn("Conclusion", res["missing_sections"])

    def test_sanitize_slug_and_hitl_publish_confirmation(self) -> None:
        self.assertEqual(sanitize_slug("  Hello, World!! ADK_2026 "), "hello-world-adk-2026")
        self.assertEqual(sanitize_slug("!!!"), "untitled-blog-post")

        self.assertIn("markdown_artifact", SUPPORTED_PLATFORMS)
        self.assertFalse(
            needs_publish_approval(slug="my-post", target_platform="devto", dry_run=True)
        )
        self.assertTrue(
            needs_publish_approval(slug="my-post", target_platform="devto", dry_run=False)
        )


if __name__ == "__main__":
    unittest.main()
