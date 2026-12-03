"""Tests for the LLM prompt builder."""

from __future__ import annotations

import pytest

from app.module.interpretation.domain.value_object import (
    Aspect,
    AspectMetric,
    EvaluationBreakdown,
    Membership,
    MetricRole,
)
from app.module.interpretation.infrastructure.llm import LlmPromptBuilder


def _metrics() -> tuple[AspectMetric, ...]:
    strong = AspectMetric(
        key="grocery:min_distance_to",
        label="Distance to nearest grocery shop",
        raw_value=200.0,
        normalized_value=1.0,
        weight=0.2,
        contribution=0.2,
        unit="m",
        role=MetricRole.STRONG,
        membership=Membership(function="z_shaped", params={"optimal_max": 300.0, "acceptable_max": 1500.0}),
        max_points=0.8,
    )
    weak = AspectMetric(
        key="annual_precipitation",
        label="Annual precipitation",
        raw_value=450.0,
        normalized_value=0.25,
        weight=0.5,
        contribution=0.125,
        unit="mm",
        role=MetricRole.WEAK,
        membership=Membership(
            function="trapezoidal",
            params={"low": 300.0, "optimal_min": 500.0, "optimal_max": 700.0, "high": 900.0},
        ),
        max_points=1.0,
    )
    return strong, weak


def _aspect() -> Aspect:
    return Aspect(
        key="infrastructure",
        name="Infrastructure",
        score=0.52,
        weight=0.4,
        contribution=0.208,
        points=2.08,
        max_points=4.0,
        metrics=_metrics(),
    )


def _breakdown() -> EvaluationBreakdown:
    return EvaluationBreakdown(total_score=7.2, scale_max=10.0, scenario="izhs", aspects=(_aspect(),))


class TestLlmPromptBuilder:
    """Prompts and facts carry points, losses, the verdict and value zones."""

    @staticmethod
    def test_aspect_prompt_has_points_loss_and_zones() -> None:
        """The aspect prompt states the points of the aspect and of every metric, and why metrics lost points."""
        text = LlmPromptBuilder().aspect_prompt(_aspect(), _metrics()).unwrap()

        assert "It earned 2.08 of 4.00 points (52% of its maximum) and lost 1.92 points." in text
        assert "The weaknesses listed below account for 0.75 of the 1.92 points lost." in text
        # A single scale: no "of 1.0" aspect score and no in-aspect contribution.
        assert "0.52 of 1" not in text
        assert "contribution 0." not in text
        assert "Distance to nearest grocery shop: value 200 m; earned 0.80 of 0.80 points; zone:" in text
        assert "Annual precipitation: value 450 mm; earned 0.25 of 1.00 points, lost 0.75; zone:" in text
        assert "in the optimal zone (up to 300 m)" in text
        assert "below the optimal range (500 mm to 700 mm) but above the lower threshold (300 mm)" in text
        # The canonical key is never echoed, so the model cannot copy it.
        assert "grocery:min_distance_to" not in text

    @staticmethod
    def test_strengths_come_before_weaknesses() -> None:
        """Each metric is rendered in the block of its role."""
        text = LlmPromptBuilder().aspect_prompt(_aspect(), _metrics()).unwrap()

        strengths, weaknesses = text.split("Weaknesses (", 1)
        assert "Distance to nearest grocery shop" in strengths.split("Strengths (", 1)[1]
        assert "Annual precipitation" in weaknesses

    @staticmethod
    def test_aspect_prompt_marks_empty_weakness_block() -> None:
        """Without weak metrics the weakness block says none and no loss share is stated."""
        strong = _metrics()[:1]

        text = LlmPromptBuilder().aspect_prompt(_aspect(), strong).unwrap()

        assert "Weaknesses (metrics that lost points, the biggest loss first):\n  (none)" in text
        assert "account for" not in text

    @staticmethod
    def test_summary_prompt_has_verdict_and_breakdown() -> None:
        """The summary prompt states the verdict and the per-aspect points."""
        breakdown = _breakdown()

        text = LlmPromptBuilder().summary_prompt(breakdown, breakdown.aspects, {"infrastructure": "text"}).unwrap()

        assert "Total score: 7.20 of 10 (high suitability)" in text
        assert "- Infrastructure: earned 2.08 of 4.00 points (52% of its maximum), lost 1.92 points" in text
        assert "Top 1 aspects by contribution:" in text

    @staticmethod
    def test_facts_are_the_generator_input() -> None:
        """The grader facts are exactly the data the generator got, without the task."""
        builder = LlmPromptBuilder()
        breakdown = _breakdown()
        explanations = {"infrastructure": "Infrastructure text."}

        aspect_facts = builder.aspect_facts(_aspect(), _metrics())
        summary_facts = builder.summary_facts(breakdown, breakdown.aspects, explanations)

        assert aspect_facts in builder.aspect_prompt(_aspect(), _metrics()).unwrap()
        assert summary_facts in builder.summary_prompt(breakdown, breakdown.aspects, explanations).unwrap()
        assert "Explain:" not in aspect_facts
        assert "Explain:" not in summary_facts
        assert "Infrastructure text." in summary_facts

    @staticmethod
    def test_grader_prompts_ask_for_a_rubric_number() -> None:
        """Every grader metric has its own rubric prompt asking for a single number."""
        builder = LlmPromptBuilder()

        prompts = [
            builder.accuracy_prompt("facts", "explanation").unwrap(),
            builder.completeness_prompt("facts", "explanation").unwrap(),
            builder.fluency_prompt("facts", "explanation").unwrap(),
        ]

        for text in prompts:
            assert "FACTS:\nfacts" in text
            assert "EXPLANATION:\nexplanation" in text
            assert "Rubric:" in text
            assert "Assessment:" in text
            assert "Answer ONLY in English." in text
        assert "1 - no errors" in prompts[0]
        assert "2 - all of them are mentioned" in prompts[1]
        assert "4 - very fluent" in prompts[2]

    @staticmethod
    def test_retry_prompt_carries_draft_and_remarks() -> None:
        """The retry shows the rejected draft with every remark."""
        base = LlmPromptBuilder().aspect_prompt(_aspect(), _metrics())

        text = LlmPromptBuilder().retry_prompt(base, "old draft", ("wrong zone", "invented number")).unwrap()

        assert text.startswith(base.unwrap())
        assert "Your previous answer:\nold draft" in text
        assert "- wrong zone\n- invented number" in text

    @staticmethod
    @pytest.mark.parametrize(
        ("value", "unit", "expected"),
        [
            (6.2, "deg", "6.2°"),
            (-9.6, "degC", "-9.6°C"),
            (24497.5, "m2", "24497.5 m²"),
            (0.0258, "ratio", "2.58%"),
            (0.77, "", "0.77"),
            (135.2, "m", "135.2 m"),
        ],
    )
    def test_units_are_readable(value: float, unit: str, expected: str) -> None:
        """Unit codes are rendered as readable symbols."""
        metric = AspectMetric(
            key="k",
            label="Metric",
            raw_value=value,
            normalized_value=0.5,
            weight=1.0,
            contribution=0.5,
            unit=unit,
            role=MetricRole.WEAK,
            max_points=1.0,
        )

        facts = LlmPromptBuilder().aspect_facts(_aspect(), (metric,))

        assert f"Metric: value {expected}; earned 0.50 of 1.00 points, lost 0.50" in facts
