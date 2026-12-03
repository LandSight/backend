"""Tests for the analysis evaluation reader."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, cast
from uuid import uuid6

import pytest

from app.module.analysis.application.dto.response import (
    AnalysisEvaluationResponse,
    ClusterScoreResponse,
    EvaluationMetadataResponse,
    HierarchicalExtensionResponse,
    MetricContributionResponse,
)
from app.module.interpretation.domain.service import ConstraintExtractor, MetricClassifier
from app.module.interpretation.domain.value_object import MetricRole, ValuePosition
from app.module.interpretation.infrastructure.gateway import AnalysisServiceImpl


if TYPE_CHECKING:
    from app.module.analysis.interface.internal.port import AnalysisInternalAPI
    from app.module.interpretation.domain.value_object import EvaluationBreakdown


pytestmark = pytest.mark.anyio


class FakeAnalysisAPI:
    """Returns a fixed evaluation and counts the calls."""

    def __init__(self, response: AnalysisEvaluationResponse) -> None:
        self._response = response
        self.calls = 0

    async def get_analysis_evaluation(self, input_data: object) -> AnalysisEvaluationResponse:
        """Return the fixed evaluation."""
        self.calls += 1
        return self._response


def _response(*clusters: ClusterScoreResponse) -> AnalysisEvaluationResponse:
    return AnalysisEvaluationResponse(
        scenario="izhs",
        engine="baseline",
        model_version="v1.0",
        total_score=7.2,
        scale_max=10.0,
        metadata=EvaluationMetadataResponse(evaluated_at=None, parcel_id="parcel-1"),
        extensions={"hierarchical": HierarchicalExtensionResponse(clusters=clusters)},
        scenario_description="Plot for individual housing",
    )


def _metric(
    key: str,
    label: str,
    normalized: float | None,
    contribution: float | None,
    membership: tuple[str, dict[str, float]] | None = None,
) -> MetricContributionResponse:
    raw = None if normalized is None else 1.0
    return MetricContributionResponse(
        key=key,
        raw_value=raw,
        normalized_value=normalized,
        weight=0.2,
        contribution=contribution,
        unit="",
        data_available=raw is not None,
        membership_function=membership[0] if membership else None,
        membership_params=membership[1] if membership else None,
        label=label,
    )


def _weighted(
    key: str, normalized: float | None, weight: float, *, missing: bool = False
) -> MetricContributionResponse:
    metric = _metric(key, "", normalized, None if normalized is None else normalized * weight)
    if missing:
        # A missing reading keeps its normalized zero but has no raw value.
        metric = replace(metric, raw_value=None, data_available=False)
    return replace(metric, weight=weight)


async def _read(api: FakeAnalysisAPI) -> EvaluationBreakdown:
    reader = AnalysisServiceImpl(
        cast("AnalysisInternalAPI", api),
        MetricClassifier(),
        ConstraintExtractor(),
    )
    return await reader.read(analysis_id=uuid6(), current_user_id=uuid6())


class TestAnalysisEvaluationReader:
    """The recursive tree is flattened into aspects with roles."""

    @staticmethod
    async def test_flattens_subclusters_and_assigns_roles() -> None:
        """Leaf metrics of nested subclusters are collected and classified."""
        cluster = ClusterScoreResponse(
            key="relief",
            score=0.8,
            weight=0.2,
            contribution=0.16,
            name="Relief",
            subclusters=(
                ClusterScoreResponse(
                    key="slope",
                    score=0.9,
                    weight=1.0,
                    contribution=0.9,
                    name="Slope",
                    metrics=(_metric("mean_slope", "Mean slope", 1.0, 0.2),),
                ),
            ),
        )
        api = FakeAnalysisAPI(_response(cluster))

        breakdown = await _read(api)

        assert api.calls == 1
        assert breakdown.scenario_description == "Plot for individual housing"
        assert breakdown.aspects[0].name == "Relief"
        metric = breakdown.aspects[0].metrics[0]
        assert metric.key == "mean_slope"
        assert metric.label == "Mean slope"
        assert metric.role is MetricRole.STRONG

    @staticmethod
    async def test_uses_key_when_name_missing() -> None:
        """A cluster without a name falls back to its key."""
        cluster = ClusterScoreResponse(
            key="relief",
            score=0.5,
            weight=1.0,
            contribution=0.5,
            metrics=(_metric("mean_slope", "", 0.5, 0.1),),
        )
        api = FakeAnalysisAPI(_response(cluster))

        breakdown = await _read(api)

        assert breakdown.aspects[0].name == "relief"

    @staticmethod
    async def test_points_are_scaled_by_the_total_aspect_weight() -> None:
        """Aspect points sum up to the total score even when weights do not sum to one."""
        relief = ClusterScoreResponse(
            key="relief",
            score=0.8,
            weight=0.2,
            contribution=0.16,
            metrics=(_metric("mean_slope", "", 0.8, 0.16),),
        )
        climate = ClusterScoreResponse(
            key="climate",
            score=0.4,
            weight=0.3,
            contribution=0.12,
            metrics=(_metric("precipitation", "", 0.4, 0.12),),
        )
        api = FakeAnalysisAPI(_response(relief, climate))

        breakdown = await _read(api)

        relief_aspect, climate_aspect = breakdown.aspects
        assert relief_aspect.max_points == pytest.approx(4.0)
        assert relief_aspect.points == pytest.approx(3.2)
        assert climate_aspect.max_points == pytest.approx(6.0)
        assert climate_aspect.points == pytest.approx(2.4)
        assert climate_aspect.loss == pytest.approx(3.6)
        assert relief_aspect.points + climate_aspect.points == pytest.approx(5.6)

    @staticmethod
    async def test_membership_is_passed_through() -> None:
        """The membership function of a metric reaches the domain view."""
        cluster = ClusterScoreResponse(
            key="relief",
            score=1.0,
            weight=1.0,
            contribution=1.0,
            metrics=(
                _metric("mean_slope", "", 1.0, 0.2, ("z_shaped", {"optimal_max": 2.0, "acceptable_max": 15.0})),
                _metric("area", "", 1.0, 0.2),
            ),
        )
        api = FakeAnalysisAPI(_response(cluster))

        breakdown = await _read(api)

        slope, area = breakdown.aspects[0].metrics
        assert slope.membership is not None
        assert slope.membership.function == "z_shaped"
        assert slope.position is ValuePosition.OPTIMAL
        assert area.membership is None
        assert area.position is ValuePosition.UNKNOWN

    @staticmethod
    async def test_metric_points_follow_the_configured_weights() -> None:
        """A missing reading keeps its weight, loses all its points and is a weakness."""
        roads = ClusterScoreResponse(
            key="roads",
            score=0.8,
            weight=0.5,
            contribution=0.4,
            metrics=(
                _weighted("paved_road", 1.0, 0.8),
                _weighted("road_density", 0.0, 0.2),
            ),
        )
        services = ClusterScoreResponse(
            key="services",
            score=0.25,
            weight=0.5,
            contribution=0.125,
            metrics=(
                _weighted("hospital", 0.5, 0.5),
                _weighted("police", 0.0, 0.5, missing=True),
            ),
        )
        infrastructure = ClusterScoreResponse(
            key="infrastructure",
            score=0.525,
            weight=1.0,
            contribution=0.525,
            subclusters=(roads, services),
        )
        api = FakeAnalysisAPI(_response(infrastructure))

        breakdown = await _read(api)

        aspect = breakdown.aspects[0]
        paved, density, hospital, police = aspect.metrics
        assert paved.max_points == pytest.approx(4.0)
        assert density.max_points == pytest.approx(1.0)
        assert density.loss == pytest.approx(1.0)
        # The police station has no reading: it keeps its share and is the worst case.
        assert hospital.max_points == pytest.approx(2.5)
        assert hospital.points == pytest.approx(1.25)
        assert police.max_points == pytest.approx(2.5)
        assert police.loss == pytest.approx(2.5)
        assert police.data_available is False
        assert sum(metric.points for metric in aspect.metrics) == pytest.approx(aspect.points)
        assert aspect.points == pytest.approx(5.25)
        assert density.role is MetricRole.WEAK
        assert police.role is MetricRole.WEAK
