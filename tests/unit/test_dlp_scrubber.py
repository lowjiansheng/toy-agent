"""Unit tests for Google Cloud DLP PII scrubbing, fallback rules, and log/callback integration."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import types as stdlib_types
import unittest
from dataclasses import dataclass
from typing import Any
from unittest.mock import MagicMock, patch

from blog_writer_agent.callbacks import (
    input_safety_guardrail,
    output_brand_and_secret_guardrail,
    scrub_sensitive_data,
)
from blog_writer_agent.config import AgentSettings
from blog_writer_agent.observability.dlp import (
    PiiScrubber,
    get_pii_scrubber,
    reset_pii_scrubber,
    scrub_pii_local,
)
from blog_writer_agent.observability.logging_config import StructuredJsonFormatter
from blog_writer_agent.observability.telemetry import TelemetryRecorder


def _make_dlp_response(
    deidentified_value: str,
    summaries: list[tuple[str, int]],
) -> Any:
    summary_objs = [
        stdlib_types.SimpleNamespace(
            info_type=stdlib_types.SimpleNamespace(name=info_type),
            results=[stdlib_types.SimpleNamespace(count=count)],
        )
        for info_type, count in summaries
    ]
    return stdlib_types.SimpleNamespace(
        item=stdlib_types.SimpleNamespace(value=deidentified_value),
        overview=stdlib_types.SimpleNamespace(transformation_summaries=summary_objs),
    )


class TestCloudDlpScrubber(unittest.TestCase):
    def tearDown(self) -> None:
        reset_pii_scrubber()

    def test_cloud_dlp_inline_config_deidentifies_pii(self) -> None:
        fake_client = MagicMock()
        fake_client.deidentify_content.return_value = _make_dlp_response(
            "Contact [EMAIL_ADDRESS] or call [PHONE_NUMBER].",
            [("EMAIL_ADDRESS", 1), ("PHONE_NUMBER", 1)],
        )

        scrubber = PiiScrubber(
            enabled=True,
            project_id="demo-gcp-project",
            location="us-central1",
            dlp_client=fake_client,
        )

        res = scrubber.scrub_text("Contact alice@example.com or call 415-555-0199.")
        self.assertEqual(res.backend, "cloud_dlp")
        self.assertEqual(res.redaction_count, 2)
        self.assertEqual(res.findings, ("EMAIL_ADDRESS", "PHONE_NUMBER"))
        self.assertEqual(res.text, "Contact [EMAIL_ADDRESS] or call [PHONE_NUMBER].")

        call_kwargs = fake_client.deidentify_content.call_args.kwargs
        req = call_kwargs["request"]
        self.assertEqual(req["parent"], "projects/demo-gcp-project/locations/us-central1")
        self.assertIn("inspect_config", req)
        self.assertIn("deidentify_config", req)

    def test_cloud_dlp_uses_managed_templates_when_configured(self) -> None:
        fake_client = MagicMock()
        fake_client.deidentify_content.return_value = _make_dlp_response(
            "Author [PERSON_NAME] saved draft.",
            [("PERSON_NAME", 1)],
        )

        scrubber = PiiScrubber(
            enabled=True,
            project_id="demo-gcp-project",
            location="us-central1",
            inspect_template_name="projects/demo-gcp-project/locations/us-central1/inspectTemplates/t1",
            deidentify_template_name="projects/demo-gcp-project/locations/us-central1/deidentifyTemplates/d1",
            dlp_client=fake_client,
        )

        res = scrubber.scrub_text("Author Jane Doe saved draft.")
        self.assertEqual(res.backend, "cloud_dlp")
        self.assertEqual(res.redaction_count, 1)

        req = fake_client.deidentify_content.call_args.kwargs["request"]
        self.assertEqual(
            req["inspect_template_name"],
            "projects/demo-gcp-project/locations/us-central1/inspectTemplates/t1",
        )
        self.assertEqual(
            req["deidentify_template_name"],
            "projects/demo-gcp-project/locations/us-central1/deidentifyTemplates/d1",
        )
        self.assertNotIn("inspect_config", req)
        self.assertNotIn("deidentify_config", req)

    def test_cloud_dlp_falls_back_locally_on_error_when_fail_open(self) -> None:
        fake_client = MagicMock()
        fake_client.deidentify_content.side_effect = RuntimeError("transient DLP outage")

        scrubber = PiiScrubber(
            enabled=True,
            project_id="demo-gcp-project",
            fail_closed=False,
            dlp_client=fake_client,
        )
        res = scrubber.scrub_text("Reach me at bob@example.com")
        self.assertEqual(res.backend, "local_fallback")
        self.assertEqual(res.text, "Reach me at [EMAIL_ADDRESS]")
        self.assertEqual(res.redaction_count, 1)

    def test_cloud_dlp_raises_when_fail_closed(self) -> None:
        fake_client = MagicMock()
        fake_client.deidentify_content.side_effect = RuntimeError("DLP unreachable")

        scrubber = PiiScrubber(
            enabled=True,
            project_id="demo-gcp-project",
            fail_closed=True,
            dlp_client=fake_client,
        )
        with self.assertRaises(RuntimeError):
            scrubber.scrub_text("Sensitive email alice@example.com")

        missing_project_scrubber = PiiScrubber(enabled=True, project_id=None, fail_closed=True)
        with self.assertRaises(RuntimeError):
            missing_project_scrubber.scrub_text("Sensitive email alice@example.com")

    def test_local_fallback_scrubs_comprehensive_pii_and_secrets(self) -> None:
        sample = (
            "Email: alice.smith@company.org, Phone: +1 (415) 555-0199, "
            "SSN: 123-45-6789, Card: 4532-0151-1283-0366, NotCard: 1234-5678-9012-3456, "
            "ClientIP: 203.0.113.42, Loopback: 127.0.0.1, "
            "Header: Bearer abcdefghijklmnopqrstuvwxyz123456, "
            "JWT: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signaturevalue12345"
        )
        res = scrub_pii_local(sample)
        self.assertEqual(res.backend, "local_fallback")
        self.assertIn("[EMAIL_ADDRESS]", res.text)
        self.assertIn("[PHONE_NUMBER]", res.text)
        self.assertIn("[US_SOCIAL_SECURITY_NUMBER]", res.text)
        self.assertIn("[CREDIT_CARD_NUMBER]", res.text)
        # Non-Luhn 16-digit sequence should not trigger a false positive
        self.assertIn("1234-5678-9012-3456", res.text)
        self.assertIn("[IP_ADDRESS]", res.text)
        self.assertIn("127.0.0.1", res.text)
        self.assertIn("Bearer [AUTH_TOKEN]", res.text)
        self.assertIn("[JSON_WEB_TOKEN]", res.text)
        self.assertNotIn("alice.smith@company.org", res.text)
        self.assertNotIn("123-45-6789", res.text)
        self.assertNotIn("4532-0151-1283-0366", res.text)

    def test_scrub_value_recursively_sanitizes_nested_structures(self) -> None:
        scrubber = PiiScrubber(enabled=False)
        payload = {
            "user": "alice@example.com",
            "items": ["SSN 123-45-6789", ("203.0.113.7", 42)],
        }
        scrubbed, count, findings = scrubber.scrub_value(payload)
        self.assertEqual(count, 3)
        self.assertEqual(scrubbed["user"], "[EMAIL_ADDRESS]")
        self.assertEqual(scrubbed["items"][0], "SSN [US_SOCIAL_SECURITY_NUMBER]")
        self.assertEqual(scrubbed["items"][1], ("[IP_ADDRESS]", 42))
        self.assertIn("EMAIL_ADDRESS", findings)
        self.assertIn("US_SOCIAL_SECURITY_NUMBER", findings)
        self.assertIn("IP_ADDRESS", findings)

    def test_from_settings_and_global_accessor(self) -> None:
        settings = AgentSettings(
            dlp_enabled=False,
            google_cloud_project="proj-1",
            dlp_location="us-central1",
        )
        scrubber = get_pii_scrubber(settings)
        self.assertEqual(scrubber.parent, "projects/proj-1/locations/us-central1")
        self.assertEqual(scrub_sensitive_data("", scrubber=scrubber).backend, "noop")


class TestDlpIntegrationWithLogsTelemetryAndCallbacks(unittest.TestCase):
    def test_structured_json_formatter_scrubs_message_extras_and_exceptions(self) -> None:
        formatter = StructuredJsonFormatter(
            project_id="demo-project",
            scrubber=PiiScrubber(enabled=False),
        )
        try:
            raise RuntimeError("Failed for user alice@example.com with SSN 123-45-6789")
        except RuntimeError:
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="blog_writer_agent.security",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Processing request for bob@example.com from 198.51.100.10",
            args=(),
            exc_info=exc_info,
        )
        record.author_contact = "carol@example.com"

        parsed = json.loads(formatter.format(record))
        self.assertNotIn("bob@example.com", parsed["message"])
        self.assertIn("[EMAIL_ADDRESS]", parsed["message"])
        self.assertIn("[IP_ADDRESS]", parsed["message"])
        self.assertEqual(parsed["author_contact"], "[EMAIL_ADDRESS]")
        self.assertNotIn("alice@example.com", parsed["exception"])
        self.assertNotIn("123-45-6789", parsed["exception"])

    def test_telemetry_recorder_tracks_pii_redactions(self) -> None:
        recorder = TelemetryRecorder()
        recorder.record_pii_redaction(
            2,
            info_types=("EMAIL_ADDRESS", "PHONE_NUMBER"),
            backend="cloud_dlp",
        )
        snap = recorder.snapshot()
        self.assertEqual(snap["security"]["pii_redactions"], 2)
        self.assertEqual(snap["security"]["redactions_by_type"]["EMAIL_ADDRESS"], 1)
        self.assertEqual(snap["security"]["redactions_by_backend"]["cloud_dlp"], 2)
        recorder.reset()
        self.assertEqual(recorder.snapshot()["security"]["pii_redactions"], 0)

    def test_input_and_output_guardrails_scrub_pii_in_place(self) -> None:
        @dataclass
        class _Part:
            text: str | None

        @dataclass
        class _Content:
            role: str
            parts: list[_Part]

        @dataclass
        class _Req:
            contents: list[_Content]

        @dataclass
        class _Resp:
            content: _Content

        ctx = stdlib_types.SimpleNamespace(state={}, agent_name="draft_writer")
        req = _Req(
            contents=[
                _Content(
                    role="user",
                    parts=[_Part(text="Write a blog referencing contact alice@example.com.")],
                )
            ]
        )

        fake_genai = stdlib_types.ModuleType("google.genai")
        fake_genai.types = stdlib_types.SimpleNamespace(Content=_Content, Part=_Part)  # type: ignore[attr-defined]
        fake_llm_resp = stdlib_types.ModuleType("google.adk.models.llm_response")
        fake_llm_resp.LlmResponse = _Resp  # type: ignore[attr-defined]

        with patch.dict(
            sys.modules,
            {
                "google.genai": fake_genai,
                "google.adk.models.llm_response": fake_llm_resp,
            },
        ):
            res = asyncio.run(input_safety_guardrail(ctx, req))  # type: ignore[arg-type]
        self.assertIsNone(res)
        self.assertEqual(
            req.contents[0].parts[0].text,
            "Write a blog referencing contact [EMAIL_ADDRESS].",
        )
        self.assertEqual(ctx.state["temp:input_pii_redactions"], 1)

        resp = _Resp(
            content=_Content(
                role="model",
                parts=[_Part(text="Call 415-555-0199 for details.")],
            )
        )
        out = asyncio.run(output_brand_and_secret_guardrail(ctx, resp))  # type: ignore[arg-type]
        self.assertIs(out, resp)
        self.assertEqual(resp.content.parts[0].text, "Call [PHONE_NUMBER] for details.")
        self.assertEqual(ctx.state["temp:output_pii_redactions"], 1)


if __name__ == "__main__":
    unittest.main()
