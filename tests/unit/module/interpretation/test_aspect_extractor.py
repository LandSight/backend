"""Tests for the aspect top-metrics extractor."""

from __future__ import annotations

from app.module.interpretation.domain.service import AspectExtractor
from app.module.interpretation.domain.value_object import Aspect, AspectMetric, MetricRole


def _metric(key: str, role: MetricRole, max_points: float, normalized: float | None = 1.0) -> AspectMetric:
    return AspectMetric(
        key=key,
        label="",
        raw_value=None,
        normalized_value=normalized,
        weight=0.2,
        contribution=None if normalized is None else normalized * 0.2,
        unit="",
        role=role,
        max_points=max_points,
    )


def _strong(key: str, max_points: float) -> AspectMetric:
    return _metric(key, MetricRole.STRONG, max_points)


def _weak(key: str, max_points: float, normalized: float) -> AspectMetric:
    return _metric(key, MetricRole.WEAK, max_points, normalized)


def _aspect(metrics: tuple[AspectMetric, ...]) -> Aspect:
    return Aspect(
        key="a", name="A", score=0.5, weight=1.0, contribution=0.5, points=5.0, max_points=10.0, metrics=metrics
    )


def _keys(aspect: Aspect) -> list[str]:
    return [metric.key for metric in AspectExtractor().top_metrics(aspect)]


class TestAspectExtractor:
    """The selection balances the strongest strengths and the biggest losses."""

    @staticmethod
    def test_balances_strengths_and_weaknesses() -> None:
        """With both sides plentiful, weaknesses take three slots and strengths two."""
        aspect = _aspect(
            (
                *(_strong(f"s{i}", 1.0 - i / 10) for i in range(4)),
                _weak("small_loss", 1.0, normalized=0.9),
                _weak("big_loss", 1.0, normalized=0.0),
                _weak("mid_loss", 1.0, normalized=0.5),
                _weak("tiny_loss", 1.0, normalized=0.94),
            )
        )

        assert _keys(aspect) == ["s0", "s1", "big_loss", "mid_loss", "small_loss"]

    @staticmethod
    def test_weaknesses_are_ordered_by_lost_points() -> None:
        """A heavy metric with a moderate score loses more than a light metric with zero."""
        aspect = _aspect(
            (
                _weak("light_zero", 0.1, normalized=0.0),
                _weak("heavy_half", 1.0, normalized=0.5),
            )
        )

        assert _keys(aspect) == ["heavy_half", "light_zero"]

    @staticmethod
    def test_strengths_fill_free_weakness_slots() -> None:
        """When there are few weaknesses, strengths take the free slots."""
        aspect = _aspect(
            (
                *(_strong(f"s{i}", 1.0 - i / 10) for i in range(6)),
                _weak("loss", 1.0, normalized=0.5),
            )
        )

        assert _keys(aspect) == ["s0", "s1", "s2", "s3", "loss"]

    @staticmethod
    def test_weaknesses_fill_free_strength_slots() -> None:
        """When there are no strengths, weaknesses take every slot."""
        aspect = _aspect(tuple(_weak(f"w{i}", 1.0, normalized=i / 10) for i in range(7)))

        assert _keys(aspect) == ["w0", "w1", "w2", "w3", "w4"]

    @staticmethod
    def test_metrics_without_data_are_selected_as_weaknesses() -> None:
        """A metric without a reading lost all its points, so it is explained as a weakness."""
        aspect = _aspect(
            (
                _weak("no_data", 0.6, normalized=0.0),
                _strong("strong", 0.4),
            )
        )

        assert _keys(aspect) == ["strong", "no_data"]

    @staticmethod
    def test_all_metrics_keep_every_metric_in_explanation_order() -> None:
        """Every metric is returned: strengths, then weaknesses by lost points."""
        aspect = _aspect(
            (
                _weak("no_data_a", 0.3, normalized=0.0),
                _weak("mid_loss", 1.0, normalized=0.5),
                *(_strong(f"s{i}", 0.4 + i / 10) for i in range(4)),
                _weak("no_data_b", 0.2, normalized=0.0),
                _weak("big_loss", 1.0, normalized=0.0),
            )
        )

        keys = [metric.key for metric in AspectExtractor().all_metrics(aspect)]

        assert keys == ["s3", "s2", "s1", "s0", "big_loss", "mid_loss", "no_data_a", "no_data_b"]
