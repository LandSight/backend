"""Tests for the LLM-backed interpreter."""

from __future__ import annotations

from dataclasses import replace
from uuid import UUID, uuid6

import pytest

from app.module.interpretation.application.error import InterpretationCancelledError, InterpretationGenerationError
from app.module.interpretation.application.port import GenerationProgress
from app.module.interpretation.domain.service import AspectExtractor, ConstraintExtractor, TopAspectSelector
from app.module.interpretation.domain.value_object import (
    Aspect,
    AspectMetric,
    Completion,
    ConstraintFinding,
    EvaluationBreakdown,
    GradeVerdict,
    MetricRole,
    NarrativeAccuracy,
    NarrativeCompleteness,
    NarrativeConciseness,
    NarrativeFluency,
    Prompt,
)
from app.module.interpretation.infrastructure.llm import (
    LLMClient,
    LlmGrader,
    LlmInterpreter,
    LlmPromptBuilder,
)


pytestmark = pytest.mark.anyio


def _uuid() -> UUID:
    return uuid6()


def _breakdown() -> EvaluationBreakdown:
    metric = AspectMetric(
        key="mean_slope",
        label="Mean slope",
        raw_value=6.2,
        normalized_value=0.85,
        weight=0.25,
        contribution=0.21,
        unit="deg",
        role=MetricRole.STRONG,
    )
    aspect = Aspect(
        key="relief",
        name="Relief",
        score=0.81,
        weight=0.2,
        contribution=0.162,
        points=1.62,
        max_points=2.0,
        metrics=(metric,),
    )
    return EvaluationBreakdown(total_score=7.2, scale_max=10.0, scenario="izhs", aspects=(aspect,))


class FakeLLMClient(LLMClient):
    """Returns queued answers and counts the calls."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.calls = 0

    async def complete(self, prompt: Prompt) -> Completion:
        """Return the next queued answer."""
        self.calls += 1
        return Completion(self.answers.pop(0) if self.answers else "done")


class FakeProgress(GenerationProgress):
    """Records the reported progress; raises once ``cancel_at`` reports were made."""

    def __init__(self, cancel_at: int | None = None) -> None:
        self.reports: list[tuple[int, int]] = []
        self._cancel_at = cancel_at

    async def report(self, done: int, total: int) -> None:
        """Record the progress, or raise like a cancelled attempt."""
        if self._cancel_at is not None and len(self.reports) >= self._cancel_at:
            message = "analysis"
            raise InterpretationCancelledError(message)
        self.reports.append((done, total))


class FailingLLMClient(LLMClient):
    """Fails like an unreachable model server."""

    async def complete(self, prompt: Prompt) -> Completion:
        """Raise the generation error."""
        message = "llm is down"
        raise InterpretationGenerationError(message)


def _accepted() -> GradeVerdict:
    """Return a verdict with every metric at its full rubric grade."""
    return GradeVerdict(
        accuracy=NarrativeAccuracy(1.0),
        completeness=NarrativeCompleteness(2.0),
        fluency=NarrativeFluency(4.0),
        conciseness=NarrativeConciseness(4.0),
    )


def _rejected(issues: tuple[str, ...] = ("wrong",)) -> GradeVerdict:
    """Return a verdict below the guardrail threshold with the given remarks."""
    return replace(
        _accepted(),
        accuracy=NarrativeAccuracy(0.0),
        issues=issues,
    )


class FakeGrader(LlmGrader):
    """Returns queued verdicts and counts the calls."""

    def __init__(self, verdicts: list[GradeVerdict]) -> None:
        self.verdicts = list(verdicts)
        self.calls = 0

    async def grade(self, facts: str, explanation: str, item_count: int) -> GradeVerdict:
        """Return the next queued verdict."""
        self.calls += 1
        return self.verdicts.pop(0) if self.verdicts else _accepted()


class FailingGrader(LlmGrader):
    """Fails like an unreachable grader server."""

    def __init__(self) -> None:
        """Standalone grader double without collaborators."""

    async def grade(self, facts: str, explanation: str, item_count: int) -> GradeVerdict:
        """Raise the generation error."""
        message = "grader is down"
        raise InterpretationGenerationError(message)


def _interpreter(llm: LLMClient, grader: LlmGrader) -> LlmInterpreter:
    return LlmInterpreter(
        llm,
        LlmPromptBuilder(),
        grader,
        AspectExtractor(),
        TopAspectSelector(),
        ConstraintExtractor(),
        model="test-model",
    )


class TestLlmInterpreter:
    """The interpreter owns drafting, grading, retry and fallback."""

    @staticmethod
    async def test_interprets_aspect_and_summary() -> None:
        """The aspect text and the summary are generated and stored."""
        llm = FakeLLMClient(["aspect", "summary"])
        grader = FakeGrader([_accepted(), _accepted()])

        interpretation = await _interpreter(llm, grader).explain(_uuid(), _breakdown(), FakeProgress())

        assert interpretation.model == "test-model"
        assert interpretation.explanation_for("relief") == "aspect"
        assert interpretation.summary == "summary"
        assert interpretation.constraints_explanation == ""
        assert llm.calls == 2

    @staticmethod
    async def test_reports_progress_after_every_text() -> None:
        """The total is known up front and every generated text is counted."""
        progress = FakeProgress()

        await _interpreter(FakeLLMClient(["aspect", "summary"]), FakeGrader([])).explain(
            _uuid(), _breakdown(), progress
        )

        assert progress.reports == [(0, 2), (1, 2), (2, 2)]

    @staticmethod
    async def test_stops_when_cancelled() -> None:
        """A cancelled attempt stops at its next report without further model calls."""
        llm = FakeLLMClient(["aspect", "summary"])

        with pytest.raises(InterpretationCancelledError):
            await _interpreter(llm, FakeGrader([])).explain(_uuid(), _breakdown(), FakeProgress(cancel_at=1))

        # The aspect text was generated, the summary never was.
        assert llm.calls == 1

    @staticmethod
    async def test_retry_is_skipped_when_cancelled() -> None:
        """A rejected draft is not regenerated for a cancelled report."""
        llm = FakeLLMClient(["draft"])
        grader = FakeGrader([_rejected()])

        with pytest.raises(InterpretationCancelledError):
            await _interpreter(llm, grader).explain(_uuid(), _breakdown(), FakeProgress(cancel_at=1))

        assert llm.calls == 1

    @staticmethod
    async def test_explains_constraints_when_present() -> None:
        """A breakdown with restrictions gets a third, graded text."""
        penalty = ConstraintFinding(
            kind="cemetery_szz",
            effect="penalty",
            factor=0.7,
            overlap_share=1.0,
            points_lost=1.62 * 0.3,
            label="sanitary protection zone of a cemetery",
        )
        breakdown = replace(_breakdown(), total_score=1.62 * 0.7, base_score=1.62, constraints=(penalty,))
        llm = FakeLLMClient(["aspect", "summary", "restrictions"])
        grader = FakeGrader([])

        interpretation = await _interpreter(llm, grader).explain(_uuid(), breakdown, FakeProgress())

        assert interpretation.constraints_explanation == "restrictions"
        assert llm.calls == 3
        assert grader.calls == 3

    @staticmethod
    async def test_constraints_fallback_states_the_effect() -> None:
        """Without the model the restrictions text is stated from the data."""
        penalty = ConstraintFinding(
            kind="cemetery_szz",
            effect="penalty",
            factor=0.7,
            overlap_share=1.0,
            points_lost=0.49,
            label="sanitary protection zone of a cemetery",
        )
        breakdown = replace(_breakdown(), total_score=1.13, base_score=1.62, constraints=(penalty,))

        interpretation = await _interpreter(FailingLLMClient(), FakeGrader([])).explain(
            _uuid(), breakdown, FakeProgress()
        )

        assert interpretation.constraints_explanation == (
            "Restrictions lowered the score from 1.62 to 1.13 of 10 "
            "(sanitary protection zone of a cemetery: penalty, 0.49 points)."
        )

    @staticmethod
    async def test_cleans_whitespace_and_quotes() -> None:
        """Whitespace is collapsed and wrapping quotes are stripped."""
        llm = FakeLLMClient(['  "done"  ', "summary"])

        interpretation = await _interpreter(llm, FakeGrader([_accepted(), _accepted()])).explain(
            _uuid(), _breakdown(), FakeProgress()
        )

        assert interpretation.explanation_for("relief") == "done"

    @staticmethod
    async def test_strips_copied_section_labels() -> None:
        """Labels copied from the prompt structure are removed."""
        llm = FakeLLMClient(["Aspect: The relief is good. Summary: It lost little.", "Summary: Overall fine."])

        interpretation = await _interpreter(llm, FakeGrader([_accepted(), _accepted()])).explain(
            _uuid(), _breakdown(), FakeProgress()
        )

        assert interpretation.explanation_for("relief") == "The relief is good. It lost little."
        assert interpretation.summary == "Overall fine."

    @staticmethod
    async def test_rejected_draft_is_regenerated_once() -> None:
        """A rejected draft triggers one retry."""
        llm = FakeLLMClient(["draft", "corrected", "summary"])
        grader = FakeGrader([_rejected(("hallucination",)), _accepted(), _accepted()])

        interpretation = await _interpreter(llm, grader).explain(_uuid(), _breakdown(), FakeProgress())

        assert interpretation.explanation_for("relief") == "corrected"
        assert llm.calls == 3

    @staticmethod
    async def test_empty_answer_falls_back() -> None:
        """An empty answer yields the fallback text."""
        llm = FakeLLMClient(["", ""])

        interpretation = await _interpreter(llm, FakeGrader([_accepted(), _accepted()])).explain(
            _uuid(), _breakdown(), FakeProgress()
        )

        assert interpretation.explanation_for("relief") == 'Could not generate an explanation for the "Relief" aspect.'
        assert interpretation.summary == "Could not generate the summary explanation."

    @staticmethod
    async def test_llm_failure_falls_back() -> None:
        """A model failure yields the fallback text instead of raising."""
        interpretation = await _interpreter(FailingLLMClient(), FakeGrader([_accepted()])).explain(
            _uuid(), _breakdown(), FakeProgress()
        )

        assert interpretation.explanation_for("relief") == 'Could not generate an explanation for the "Relief" aspect.'
        assert interpretation.summary == "Could not generate the summary explanation."

    @staticmethod
    async def test_grader_failure_accepts_draft() -> None:
        """A grader failure accepts the draft rather than failing the report."""
        llm = FakeLLMClient(["aspect", "summary"])

        interpretation = await _interpreter(llm, FailingGrader()).explain(_uuid(), _breakdown(), FakeProgress())

        assert interpretation.explanation_for("relief") == "aspect"
        assert interpretation.summary == "summary"
