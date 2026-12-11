"""Command-line interface for running the Automated Blog Writer Agent locally."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from blog_writer_agent.config import get_settings
from blog_writer_agent.observability import get_telemetry_recorder
from blog_writer_agent.services import create_service_bundle


async def run_prompt(prompt: str, *, user_id: str, session_id: str | None) -> str:
    """Execute a single prompt against the ADK Runner with full session/artifact/memory services."""
    from google.adk.runners import Runner
    from google.genai import types

    from blog_writer_agent.agent import app

    settings = get_settings()
    services = create_service_bundle(settings)

    runner = Runner(
        app=app,
        session_service=services.session_service,
        artifact_service=services.artifact_service,
        memory_service=services.memory_service,
    )

    session = await services.session_service.create_session(
        app_name=settings.app_name,
        user_id=user_id,
        session_id=session_id,
    )

    user_message = types.Content(role="user", parts=[types.Part(text=prompt)])
    final_chunks: list[str] = []

    async for event in runner.run_async(
        user_id=user_id,
        session_id=session.id,
        new_message=user_message,
    ):
        if event.content and event.content.parts:
            for part in event.content.parts:
                text = getattr(part, "text", None)
                if isinstance(text, str) and text and event.is_final_response():
                    final_chunks.append(text)

    return "\n\n".join(final_chunks)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="blog-writer-agent",
        description="Run the Google ADK Automated Blog Writer Agent from the CLI.",
    )
    parser.add_argument("prompt", help="Blog topic, brief, or editorial instruction.")
    parser.add_argument(
        "--user-id", default="local-author", help="User ID for cross-session memory."
    )
    parser.add_argument("--session-id", default=None, help="Optional explicit session ID.")
    parser.add_argument(
        "--show-metrics",
        action="store_true",
        help="Print structured telemetry metrics summary to stderr after execution.",
    )
    args = parser.parse_args(argv)

    output = asyncio.run(run_prompt(args.prompt, user_id=args.user_id, session_id=args.session_id))
    print(output)

    if args.show_metrics:
        print(
            json.dumps(get_telemetry_recorder().snapshot(), indent=2),
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
