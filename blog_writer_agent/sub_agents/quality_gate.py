"""Custom BaseAgent implementing the deterministic editorial quality gate.

Inspects the structured `QualityReview` plus objective SEO/structure tool
reports in session state and emits `EventActions(escalate=True)` to exit the
`LoopAgent` cleanly once publication quality criteria are satisfied.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Mapping
import logging
from typing import TYPE_CHECKING, Any

from blog_writer_agent.state import (
    KEY_QUALITY_REVIEW,
    KEY_REVISION_COUNT,
    KEY_SEO_REPORT,
    KEY_STRUCTURE_REPORT,
)

if TYPE_CHECKING:
    from google.adk.agents.invocation_context import InvocationContext
    from google.adk.events import Event

logger = logging.getLogger(__name__)


def evaluate_quality_gate(
    state: Mapping[str, Any],
    *,
    pass_threshold: int = 85,
    min_seo_score: int = 75,
    max_revisions: int = 3,
) -> tuple[bool, str]:
    """Deterministically decide whether the draft should exit the refinement loop.

    Returns:
        Tuple of `(should_escalate, reason)`.
    """
    revision_count = int(state.get(KEY_REVISION_COUNT, 0))
    review = state.get(KEY_QUALITY_REVIEW)
    seo_report = state.get(KEY_SEO_REPORT) or {}
    structure_report = state.get(KEY_STRUCTURE_REPORT) or {}

    if isinstance(review, Mapping):
        grade = str(review.get("grade", "revise")).lower()
        overall_score = int(review.get("overall_score", 0))
    elif hasattr(review, "grade") and hasattr(review, "overall_score"):
        grade = str(review.grade).lower()
        overall_score = int(review.overall_score)
    else:
        grade = "revise"
        overall_score = 0

    structure_valid = (
        bool(structure_report.get("valid", True))
        if isinstance(structure_report, Mapping) and structure_report
        else True
    )
    seo_metrics = (
        seo_report.get("metrics", {})
        if isinstance(seo_report, Mapping)
        else {}
    )
    seo_score = (
        int(seo_metrics.get("seo_score", 100))
        if isinstance(seo_metrics, Mapping) and seo_metrics
        else 100
    )

    if (
        grade == "pass"
        and overall_score >= pass_threshold
        and structure_valid
        and seo_score >= min_seo_score
    ):
        return (
            True,
            (
                f"Quality gate PASSED (editorial={overall_score}/100, "
                f"seo={seo_score}/100, structure_valid={structure_valid}, "
                f"revisions={revision_count})."
            ),
        )

    if revision_count >= max_revisions:
        return (
            True,
            (
                f"Reached max_revisions={max_revisions}; proceeding with best draft "
                f"(editorial={overall_score}/100, seo={seo_score}/100)."
            ),
        )

    return (
        False,
        (
            f"Quality gate requires revision #{revision_count + 1} "
            f"(grade={grade}, editorial={overall_score}/{pass_threshold}, "
            f"seo={seo_score}/{min_seo_score}, structure_valid={structure_valid})."
        ),
    )


def create_quality_gate_agent(
    *,
    name: str = "quality_gate_checker",
    pass_threshold: int = 85,
    min_seo_score: int = 75,
    max_revisions: int = 3,
) -> Any:
    """Instantiate the ADK `BaseAgent` subclass for the refinement loop gate."""
    from google.adk.agents import BaseAgent
    from google.adk.events import Event, EventActions
    from google.genai import types
    from pydantic import Field

    class QualityGateChecker(BaseAgent):
        """Deterministic BaseAgent that escalates out of LoopAgent when quality passes."""

        pass_threshold: int = Field(default=85)
        min_seo_score: int = Field(default=75)
        max_revisions: int = Field(default=3)

        async def _run_async_impl(
            self,
            ctx: InvocationContext,
        ) -> AsyncGenerator[Event, None]:
            should_exit, reason = evaluate_quality_gate(
                ctx.session.state,
                pass_threshold=self.pass_threshold,
                min_seo_score=self.min_seo_score,
                max_revisions=self.max_revisions,
            )
            logger.info("[%s] %s", self.name, reason)
            content = types.Content(
                role="model",
                parts=[types.Part(text=reason)],
            )
            yield Event(
                author=self.name,
                content=content,
                actions=EventActions(escalate=should_exit),
            )

    return QualityGateChecker(
        name=name,
        description="Evaluates editorial, SEO, and structural gates to exit the refinement loop.",
        pass_threshold=pass_threshold,
        min_seo_score=min_seo_score,
        max_revisions=max_revisions,
    )
