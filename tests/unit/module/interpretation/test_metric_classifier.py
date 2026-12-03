"""Tests for the rule-based metric classifier."""

from __future__ import annotations

from app.module.interpretation.domain.service import MetricClassifier
from app.module.interpretation.domain.value_object import AspectMetric, InterpretationPolicy, MetricRole


def _metric(*, normalized: float | None, key: str = "metric") -> AspectMetric:
    return AspectMetric(
        key=key,
        label="",
        raw_value=None,
        normalized_value=normalized,
        weight=0.2,
        contribution=None if normalized is None else normalized * 0.2,
        unit="",
        role=MetricRole.NEUTRAL,
    )


class TestMetricClassifier:
    """A metric is a strength when it earned its full points, otherwise a weakness."""

    @staticmethod
    def test_full_points_is_strong() -> None:
        """A metric in the optimal zone is a strength."""
        assert MetricClassifier().classify(_metric(normalized=1.0)) is MetricRole.STRONG

    @staticmethod
    def test_practically_full_points_is_strong() -> None:
        """A normalized value at the strong threshold is still a strength."""
        assert MetricClassifier().classify(_metric(normalized=0.95)) is MetricRole.STRONG

    @staticmethod
    def test_partial_points_is_weak() -> None:
        """A metric that lost part of its points is a weakness."""
        assert MetricClassifier().classify(_metric(normalized=0.87)) is MetricRole.WEAK

    @staticmethod
    def test_zero_points_is_weak() -> None:
        """A metric that earned nothing is a weakness."""
        assert MetricClassifier().classify(_metric(normalized=0.0)) is MetricRole.WEAK

    @staticmethod
    def test_missing_reading_is_weak() -> None:
        """A metric without a reading is normalized to zero and explained as a weakness."""
        assert MetricClassifier().classify(_metric(normalized=0.0)) is MetricRole.WEAK

    @staticmethod
    def test_placeholder_without_normalized_value_is_neutral() -> None:
        """A defensive placeholder without a normalized value stays neutral."""
        assert MetricClassifier().classify(_metric(normalized=None)) is MetricRole.NEUTRAL

    @staticmethod
    def test_threshold_comes_from_the_policy() -> None:
        """The strong threshold is configurable through the policy."""
        classifier = MetricClassifier(InterpretationPolicy(strong_threshold=0.8))

        assert classifier.classify(_metric(normalized=0.87)) is MetricRole.STRONG
