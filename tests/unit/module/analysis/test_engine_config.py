"""Tests for the packaged HMCDA engine configuration and missing readings."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.module.analysis.domain.value_object.analysis import AnalysisType
from app.module.analysis.infrastructure.metrics_normalizer.fuzzy_normalizer import FuzzyNormalizer
from app.module.analysis.infrastructure.metrics_normalizer.s_shaped import SShaped
from app.module.analysis.infrastructure.scorer.hmcda.config.loader import load_engine_config


if TYPE_CHECKING:
    from app.module.analysis.infrastructure.scorer.hmcda.config.models import HierarchyNode, ProfileConfig


def _profile() -> ProfileConfig:
    return load_engine_config().profiles[AnalysisType.IZHS]


def _normalizer() -> FuzzyNormalizer:
    return FuzzyNormalizer(_profile().to_fuzzy_functions())


def _mu(key: str, value: float | None) -> float | None:
    metric = _normalizer().normalize(key, value)
    return None if metric.normalized_value is None else metric.normalized_value.unwrap()


class TestMissingValues:
    """A missing reading keeps no raw value and is normalized to the worst case."""

    @staticmethod
    def test_missing_reading_is_normalized_to_zero() -> None:
        """An absent reading is not imputed; it is normalized to the worst case."""
        normalizer = FuzzyNormalizer({"clearance": SShaped(0, 200, unit="m")})

        metric = normalizer.normalize("clearance", None)

        assert metric.raw_value is None
        assert metric.data_available is False
        assert metric.normalized_value is not None
        assert metric.normalized_value.unwrap() == pytest.approx(0.0)

    @staticmethod
    def test_nan_reading_is_normalized_to_zero() -> None:
        """A NaN reading is treated like an absent reading."""
        normalizer = FuzzyNormalizer({"clearance": SShaped(0, 200, unit="m")})

        metric = normalizer.normalize("clearance", float("nan"))

        assert metric.raw_value is None
        assert metric.data_available is False
        assert metric.normalized_value is not None
        assert metric.normalized_value.unwrap() == pytest.approx(0.0)

    @staticmethod
    def test_missing_metric_has_no_data_but_scores_zero() -> None:
        """The metric is visibly unavailable and still counts as the worst case."""
        metric = _normalizer().normalize("power_line:distance_to_distribution_line", None)

        assert metric.data_available is False
        assert metric.normalized_value is not None
        assert metric.normalized_value.unwrap() == pytest.approx(0.0)

    @staticmethod
    @pytest.mark.parametrize(
        ("key", "expected"),
        [
            # No protected area within 10 km: no nature reserve nearby.
            ("protected_area:min_distance_to", 0.0),
            # No forest or water within the buffer: the worst case for every metric.
            ("forest:min_distance_to", 0.0),
            ("water_body:min_distance_to", 0.0),
            ("water_body:distance_to_large_object", 0.0),
        ],
    )
    def test_nothing_found_in_buffer(key: str, expected: float) -> None:
        """Finding nothing scores the worst case."""
        assert _mu(key, None) == expected


class TestScoringFunctions:
    """The configured functions match the intended semantics."""

    @staticmethod
    @pytest.mark.parametrize(("value", "expected"), [(1.0, 1.0), (0.89, 1.0), (0.75, pytest.approx(0.714, abs=1e-3))])
    def test_compactness(value: float, expected: float) -> None:
        """A square and a 1:2 rectangle are optimal."""
        assert _mu("compactness_index", value) == expected

    @staticmethod
    @pytest.mark.parametrize(("value", "expected"), [(1.0, 1.0), (0.5, 1.0), (0.2, 0.0)])
    def test_elongation(value: float, expected: float) -> None:
        """Width to length 1:2 or squarer is optimal, 1:5 is unusable."""
        assert _mu("elongation_index", value) == expected

    @staticmethod
    @pytest.mark.parametrize(("value", "expected"), [(0, 1.0), (3000, 1.0), (6500, 0.5), (10000, 0.0)])
    def test_protected_area(value: float, expected: float) -> None:
        """Up to 3 km is optimal, far away fades out; inside is a restriction, not a score."""
        assert _mu("protected_area:min_distance_to", value) == expected

    @staticmethod
    def test_transmission_line_is_not_scored() -> None:
        """Transmission lines are a restriction zone, not an MCDA metric."""
        assert "power_line:transmission_line_clearance" not in _profile().hierarchy.leaf_keys()

    @staticmethod
    @pytest.mark.parametrize("key", ["water_source:min_distance_to", "water_source:count"])
    def test_missing_water_source_is_worst_case(key: str) -> None:
        """Water sources are sparse in OSM, so finding none scores the worst case."""
        assert _mu(key, None) == 0.0


class TestWeights:
    """Weights of the reworked groups stay normalized."""

    @staticmethod
    def test_clusters_sum_to_one() -> None:
        """Top-level cluster weights sum to 1."""
        assert sum(cluster.weight for cluster in _profile().hierarchy.clusters) == pytest.approx(1.0)

    @staticmethod
    def _all_groups(nodes: list[HierarchyNode]) -> list[HierarchyNode]:
        groups: list[HierarchyNode] = []
        for node in nodes:
            if node.components:
                groups.append(node)
                groups.extend(TestWeights._all_groups(node.components))
        return groups

    @staticmethod
    def test_every_group_sums_to_one() -> None:
        """Component weights within every group sum to 1, so stored contributions add up."""
        for group in TestWeights._all_groups(_profile().hierarchy.clusters):
            total = sum(component.weight for component in group.components)
            assert total == pytest.approx(1.0), group.key
