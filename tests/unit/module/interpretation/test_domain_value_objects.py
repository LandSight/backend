"""Tests for the interpretation domain value object invariants."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from uuid import uuid6

import pytest

from app.module.interpretation.domain.entity import Interpretation
from app.module.interpretation.domain.value_object import (
    Aspect,
    AspectExplanation,
    AspectMetric,
    Completion,
    EvaluationBreakdown,
    GradeVerdict,
    InterpretationId,
    MetricRole,
    NarrativeAccuracy,
    NarrativeCompleteness,
    NarrativeConciseness,
    NarrativeFluency,
    Prompt,
)
from app.module.shared.domain.error import InvariantViolationError, ValidationError


def _metric(**overrides: object) -> AspectMetric:
    defaults: dict[str, Any] = {
        "key": "mean_slope",
        "label": "Mean slope",
        "raw_value": 6.2,
        "normalized_value": 0.85,
        "weight": 0.25,
        "contribution": 0.21,
        "unit": "deg",
        "role": MetricRole.STRONG,
    }
    defaults.update(overrides)
    return AspectMetric(**defaults)


class TestAspectMetric:
    """Aspect metric invariants."""

    @staticmethod
    def test_accepts_valid_metric() -> None:
        """A well-formed metric is accepted."""
        assert _metric().role is MetricRole.STRONG

    @staticmethod
    def test_accepts_missing_reading() -> None:
        """A missing reading keeps no raw value and is normalized to zero."""
        assert _metric(raw_value=None, normalized_value=0.0, contribution=0.0).data_available is False

    @staticmethod
    def test_rejects_normalized_out_of_range() -> None:
        """A normalized value outside [0, 1] is rejected."""
        with pytest.raises(ValidationError):
            _metric(normalized_value=1.2)

    @staticmethod
    def test_rejects_negative_contribution() -> None:
        """A negative contribution is rejected."""
        with pytest.raises(ValidationError):
            _metric(contribution=-0.1)

    @staticmethod
    def test_rejects_non_positive_weight() -> None:
        """A non-positive weight is rejected."""
        with pytest.raises(ValidationError):
            _metric(weight=0)


class TestAspect:
    """Aspect invariants."""

    @staticmethod
    def test_rejects_score_out_of_range() -> None:
        """A score outside [0, 1] is rejected."""
        with pytest.raises(ValidationError):
            Aspect(key="relief", name="Relief", score=1.5, weight=1.0, contribution=0.5, points=5.0, max_points=10.0)


class TestEvaluationBreakdown:
    """Evaluation breakdown invariants."""

    @staticmethod
    def test_rejects_negative_total_score() -> None:
        """A negative total score is rejected."""
        with pytest.raises(ValidationError):
            EvaluationBreakdown(total_score=-1.0, scale_max=10.0, scenario="izhs")

    @staticmethod
    def test_rejects_empty_scenario() -> None:
        """An empty scenario is rejected."""
        with pytest.raises(ValidationError):
            EvaluationBreakdown(total_score=7.2, scale_max=10.0, scenario="")


class TestInterpretation:
    """Interpretation entity invariants and lookups."""

    @staticmethod
    def test_returns_explanation_by_key() -> None:
        """The explanation of an aspect is returned by its key."""
        interpretation = Interpretation(
            id=InterpretationId(uuid6()),
            analysis_id=uuid6(),
            model="llama",
            summary="summary",
            explanations=(AspectExplanation(key="relief", text="text"),),
        )

        assert interpretation.explanation_for("relief") == "text"
        assert not interpretation.explanation_for("missing")

    @staticmethod
    def test_rejects_empty_summary() -> None:
        """A report without a summary is rejected."""
        with pytest.raises(InvariantViolationError):
            Interpretation(id=InterpretationId(uuid6()), analysis_id=uuid6(), model="llama", summary="")

    @staticmethod
    def test_rejects_empty_model() -> None:
        """A report without a model is rejected."""
        with pytest.raises(InvariantViolationError):
            Interpretation(id=InterpretationId(uuid6()), analysis_id=uuid6(), model="", summary="summary")


class TestAspectExplanation:
    """Aspect explanation invariants."""

    @staticmethod
    def test_rejects_empty_key() -> None:
        """An explanation without an aspect key is rejected."""
        with pytest.raises(ValidationError):
            AspectExplanation(key="", text="text")


class TestPrompt:
    """Prompt invariants."""

    @staticmethod
    def test_strips_and_rejects_empty() -> None:
        """A prompt is stripped and must not be empty."""
        assert Prompt("  question  ").unwrap() == "question"
        with pytest.raises(ValidationError):
            Prompt("   ")


class TestCompletion:
    """Completion invariants."""

    @staticmethod
    def test_allows_empty_completion() -> None:
        """An empty completion is allowed."""
        assert not Completion("").unwrap()


class TestNarrativeMetrics:
    """Narrative metric grades are bound to their rubrics."""

    @staticmethod
    @pytest.mark.parametrize(
        ("vo", "value"),
        [
            (NarrativeAccuracy, 2.0),
            (NarrativeCompleteness, 3.0),
            (NarrativeFluency, 5.0),
            (NarrativeConciseness, -1.0),
        ],
    )
    def test_rejects_out_of_rubric_grades(vo: type, value: float) -> None:
        """A grade beyond its metric rubric is rejected."""
        with pytest.raises(ValidationError):
            vo(value)


class TestGradeVerdict:
    """Grade verdict invariants."""

    @staticmethod
    def _verdict(
        accuracy: NarrativeAccuracy | None = None,
        completeness: NarrativeCompleteness | None = None,
        fluency: NarrativeFluency | None = None,
        conciseness: NarrativeConciseness | None = None,
    ) -> GradeVerdict:
        """Return a verdict with every metric at its full rubric grade."""
        return GradeVerdict(
            accuracy=accuracy or NarrativeAccuracy(1.0),
            completeness=completeness or NarrativeCompleteness(2.0),
            fluency=fluency or NarrativeFluency(4.0),
            conciseness=conciseness or NarrativeConciseness(4.0),
        )

    @staticmethod
    def test_weighted_score_follows_the_rubric_weights() -> None:
        """The weighted score of a perfect verdict is the normalized maximum."""
        verdict = TestGradeVerdict._verdict()

        assert verdict.weighted_score == pytest.approx(1.0)

    @staticmethod
    def test_weighted_score_sums_the_metric_grades() -> None:
        """The weights follow the Explingo aggregation: 4*a + 2*c + f + s."""
        verdict = TestGradeVerdict._verdict(
            accuracy=NarrativeAccuracy(0.0),
            completeness=NarrativeCompleteness(1.0),
        )

        assert verdict.weighted_score == pytest.approx((2.0 + 4.0 + 4.0) / 16.0)

    @staticmethod
    def test_rejects_empty_issue() -> None:
        """An empty issue entry is rejected."""
        with pytest.raises(ValidationError):
            replace(TestGradeVerdict._verdict(), issues=("",))

    @staticmethod
    def test_remediation_names_only_the_weak_metrics() -> None:
        """Only the metrics below their acceptable grade get a remediation remark."""
        verdict = TestGradeVerdict._verdict(
            accuracy=NarrativeAccuracy(0.0),
            completeness=NarrativeCompleteness(1.0),
            fluency=NarrativeFluency(2.0),
            conciseness=NarrativeConciseness(1.0),
        )

        remarks = verdict.remediation()

        assert len(remarks) == 4
        assert remarks[0].startswith("Accuracy grade 0")
        assert remarks[3].startswith("Conciseness grade 1")
