"""Tests for the scoring value objects of the interpretation domain."""

from __future__ import annotations

import pytest

from app.module.interpretation.domain.value_object import (
    Aspect,
    EvaluationBreakdown,
    Membership,
    ScoreScale,
    SuitabilityVerdict,
    ValuePosition,
)
from app.module.shared.domain.error import ValidationError


class TestMembership:
    """The raw value position is decided by the function zones."""

    @staticmethod
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (0.0, ValuePosition.OPTIMAL),
            (2.0, ValuePosition.OPTIMAL),
            (8.0, ValuePosition.PARTIAL_HIGH),
            (15.0, ValuePosition.OUT_HIGH),
            (40.0, ValuePosition.OUT_HIGH),
        ],
    )
    def test_z_shaped(value: float, expected: ValuePosition) -> None:
        """A decreasing function is optimal below its optimum."""
        membership = Membership(function="z_shaped", params={"optimal_max": 2.0, "acceptable_max": 15.0})

        assert membership.position(value) is expected

    @staticmethod
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (-1.0, ValuePosition.OUT_LOW),
            (0.0, ValuePosition.OUT_LOW),
            (5.0, ValuePosition.PARTIAL_LOW),
            (10.0, ValuePosition.OPTIMAL),
            (20.0, ValuePosition.OPTIMAL),
        ],
    )
    def test_s_shaped_with_zero_minimum(value: float, expected: ValuePosition) -> None:
        """A zero threshold is a valid threshold, not a missing one."""
        membership = Membership(function="s_shaped", params={"min": 0.0, "max": 10.0})

        assert membership.position(value) is expected

    @staticmethod
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (300.0, ValuePosition.OUT_LOW),
            (450.0, ValuePosition.PARTIAL_LOW),
            (500.0, ValuePosition.OPTIMAL),
            (700.0, ValuePosition.OPTIMAL),
            (800.0, ValuePosition.PARTIAL_HIGH),
            (900.0, ValuePosition.OUT_HIGH),
        ],
    )
    def test_trapezoidal(value: float, expected: ValuePosition) -> None:
        """A trapezoid has zones on both sides of its plateau."""
        membership = Membership(
            function="trapezoidal",
            params={"low": 300.0, "optimal_min": 500.0, "optimal_max": 700.0, "high": 900.0},
        )

        assert membership.position(value) is expected

    @staticmethod
    def test_missing_params_are_unknown() -> None:
        """A function without its parameters cannot place the value."""
        assert Membership(function="z_shaped", params={"optimal_max": 2.0}).position(1.0) is ValuePosition.UNKNOWN

    @staticmethod
    def test_unknown_function_is_unknown() -> None:
        """An unsupported function cannot place the value."""
        assert Membership(function="gaussian", params={}).position(1.0) is ValuePosition.UNKNOWN

    @staticmethod
    def test_rejects_empty_function() -> None:
        """The function name is required."""
        with pytest.raises(ValidationError):
            Membership(function="", params={})


class TestScoreScale:
    """Points are renormalized over the evaluated weights."""

    @staticmethod
    def test_points_and_max_points() -> None:
        """Weights that do not sum to one are renormalized."""
        scale = ScoreScale(scale_max=10.0, total_weight=0.5)

        assert scale.max_points(0.2) == pytest.approx(4.0)
        assert scale.points(0.16) == pytest.approx(3.2)

    @staticmethod
    @pytest.mark.parametrize(("scale_max", "total_weight"), [(0.0, 1.0), (10.0, 0.0)])
    def test_rejects_non_positive(scale_max: float, total_weight: float) -> None:
        """Both the scale and the total weight must be positive."""
        with pytest.raises(ValidationError):
            ScoreScale(scale_max=scale_max, total_weight=total_weight)


class TestSuitabilityVerdict:
    """The verdict is decided by fixed thresholds."""

    @staticmethod
    @pytest.mark.parametrize(
        ("ratio", "expected"),
        [
            (1.0, SuitabilityVerdict.VERY_HIGH),
            (0.8, SuitabilityVerdict.VERY_HIGH),
            (0.79, SuitabilityVerdict.HIGH),
            (0.65, SuitabilityVerdict.HIGH),
            (0.5, SuitabilityVerdict.MEDIUM),
            (0.35, SuitabilityVerdict.LOW),
            (0.34, SuitabilityVerdict.VERY_LOW),
            (0.0, SuitabilityVerdict.VERY_LOW),
        ],
    )
    def test_from_ratio(ratio: float, expected: SuitabilityVerdict) -> None:
        """Every threshold is inclusive from below."""
        assert SuitabilityVerdict.from_ratio(ratio) is expected

    @staticmethod
    def test_label() -> None:
        """Every verdict has a Russian label."""
        assert SuitabilityVerdict.HIGH.label == "high suitability"
        assert all(verdict.label for verdict in SuitabilityVerdict)

    @staticmethod
    def test_breakdown_verdict() -> None:
        """The breakdown derives its verdict from the score share."""
        breakdown = EvaluationBreakdown(total_score=7.2, scale_max=10.0, scenario="izhs")

        assert breakdown.verdict is SuitabilityVerdict.HIGH


class TestAspectPoints:
    """Loss is derived from the points."""

    @staticmethod
    def test_loss() -> None:
        """Loss is the gap to the maximum and its share."""
        aspect = Aspect(key="a", name="A", score=0.52, weight=0.4, contribution=0.208, points=2.08, max_points=4.0)

        assert aspect.loss == pytest.approx(1.92)
        assert aspect.loss_share == pytest.approx(0.48)

    @staticmethod
    @pytest.mark.parametrize(("points", "max_points"), [(5.0, 4.0), (-0.1, 4.0), (0.0, 0.0)])
    def test_rejects_invalid_points(points: float, max_points: float) -> None:
        """Points must lie within ``[0, max_points]`` and the maximum must be positive."""
        with pytest.raises(ValidationError):
            Aspect(key="a", name="A", score=0.5, weight=1.0, contribution=0.5, points=points, max_points=max_points)
