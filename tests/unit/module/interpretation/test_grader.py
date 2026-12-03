"""Tests for the LLM-backed interpretation grader."""

from __future__ import annotations

import pytest

from app.module.interpretation.domain.value_object import Completion, Prompt
from app.module.interpretation.infrastructure.llm import LLMClient, LlmGrader, LlmPromptBuilder


pytestmark = pytest.mark.anyio


class FakeLLMClient(LLMClient):
    """Returns queued raw answers."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)

    async def complete(self, prompt: Prompt) -> Completion:
        """Return the next queued answer."""
        return Completion(self.answers.pop(0) if self.answers else "")


def _grader(*answers: str, samples: int = 1) -> LlmGrader:
    return LlmGrader(FakeLLMClient(list(answers)), LlmPromptBuilder(), samples=samples)


class TestLlmGrader:
    """The grader grades every metric on its rubric and applies the threshold."""

    @staticmethod
    async def test_parses_metric_grades() -> None:
        """The rubric numbers of the three language metrics are parsed in call order."""
        verdict = await _grader("1", "2", "4").grade("facts", "short text", 1)

        assert verdict.weighted_score == pytest.approx(1.0)
        assert verdict.issues == ()
        assert verdict.accuracy.unwrap() == 1.0
        assert verdict.completeness.unwrap() == 2.0
        assert verdict.fluency.unwrap() == 4.0
        assert verdict.conciseness.unwrap() == 4.0

    @staticmethod
    async def test_extracts_number_from_prose() -> None:
        """A number wrapped in prose or fences is extracted."""
        verdict = await _grader("Assessment:\n```0```", "2", "3").grade("facts", "text", 1)

        assert verdict.accuracy.unwrap() == 0.0
        assert verdict.fluency.unwrap() == 3.0

    @staticmethod
    async def test_averages_the_samples_of_a_metric() -> None:
        """A metric grade is the average of its samples, as in the paper."""
        verdict = await _grader("1", "0", "1", "2", "4", samples=3).grade("facts", "text", 1)

        assert verdict.accuracy.unwrap() == pytest.approx(2 / 3)

    @staticmethod
    async def test_clamps_out_of_rubric_answers() -> None:
        """An answer beyond its rubric is clamped to the rubric bounds."""
        verdict = await _grader("5", "-1", "9").grade("facts", "text", 1)

        assert verdict.accuracy.unwrap() == 1.0
        assert verdict.completeness.unwrap() == 0.0
        assert verdict.fluency.unwrap() == 4.0

    @staticmethod
    async def test_unparseable_metric_takes_the_neutral_grade() -> None:
        """An unmeasurable metric takes its full neutral grade instead of rejecting the text."""
        verdict = await _grader("not a number", "2", "4").grade("facts", "text", 1)

        assert LlmGrader.passes(verdict) is True
        assert verdict.accuracy.unwrap() == 1.0
        assert verdict.issues == ()

    @staticmethod
    async def test_low_accuracy_rejects_the_text() -> None:
        """A weighted score below the threshold is rejected with remediation remarks."""
        verdict = await _grader("0", "2", "4").grade("facts", "text", 1)

        assert LlmGrader.passes(verdict) is False
        assert verdict.issues
        assert "Accuracy" in verdict.issues[0]

    @staticmethod
    async def test_conciseness_is_deterministic() -> None:
        """The conciseness grade follows the word-count rubric, not the model."""
        long_text = " ".join(["word"] * 100)  # beyond twice the 40-word limit of one item

        verdict = await _grader("1", "2", "4").grade("facts", long_text, 1)
        assert verdict.conciseness.unwrap() == 0.0
        assert LlmGrader.passes(verdict) is False

        middle_text = " ".join(["word"] * 60)  # linear between the limit and twice the limit

        verdict = await _grader("1", "2", "4").grade("facts", middle_text, 1)
        assert verdict.conciseness.unwrap() == pytest.approx(2.0)

    @staticmethod
    async def test_passes_reads_the_threshold() -> None:
        """The guardrail threshold separates the weighted scores."""
        perfect = await _grader("1", "2", "4").grade("facts", "text", 1)
        broken = await _grader("0", "0", "0").grade("facts", "text", 1)

        assert LlmGrader.passes(perfect) is True
        assert LlmGrader.passes(broken) is False
