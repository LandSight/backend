"""Tests for cluster name and metric label propagation through aggregation."""

from __future__ import annotations

from app.module.analysis.infrastructure.metrics_normalizer.fuzzy_normalizer import FuzzyNormalizer
from app.module.analysis.infrastructure.metrics_normalizer.z_shaped import ZShaped
from app.module.analysis.infrastructure.scorer.hmcda.config.models import Hierarchy, HierarchyNode
from app.module.analysis.infrastructure.scorer.hmcda.hierarchical_aggregator import HierarchicalAggregator


def _normalizer() -> FuzzyNormalizer:
    return FuzzyNormalizer({"mean_slope": ZShaped(unit="deg", optimal_max=2, acceptable_max=15)})


class TestMetricLabelPropagation:
    """The label reported by a source module must survive normalization."""

    @staticmethod
    def test_normalized_metric_keeps_label() -> None:
        """A normalized metric keeps the label passed by the source module."""
        metric = _normalizer().normalize("mean_slope", 6.2, "Mean slope")

        assert metric.label == "Mean slope"

    @staticmethod
    def test_missing_reading_keeps_label() -> None:
        """A metric without a reading still keeps its label and the worst case score."""
        metric = _normalizer().normalize("mean_slope", None, "Mean slope")

        assert metric.label == "Mean slope"
        assert metric.raw_value is None
        assert metric.normalized_value is not None
        assert metric.normalized_value.unwrap() == 0.0


class TestClusterNamePropagation:
    """A group name from the hierarchy must reach the aggregated cluster."""

    @staticmethod
    def test_aggregated_cluster_keeps_name_and_metric_label() -> None:
        """Aggregation keeps the cluster name and the metric label."""
        hierarchy = Hierarchy(
            clusters=[
                HierarchyNode(
                    key="relief",
                    weight=1.0,
                    name="Relief",
                    components=[HierarchyNode(key="mean_slope", weight=1.0)],
                )
            ]
        )
        normalized = {"mean_slope": _normalizer().normalize("mean_slope", 6.2, "Mean slope")}

        clusters = HierarchicalAggregator(hierarchy).aggregate(normalized)

        assert clusters[0].name == "Relief"
        assert clusters[0].metrics[0].label == "Mean slope"

    @staticmethod
    def test_leaf_name_defaults_to_empty() -> None:
        """A leaf node without an explicit name defaults to an empty string."""
        node = HierarchyNode(key="mean_slope", weight=1.0)

        assert not node.name
