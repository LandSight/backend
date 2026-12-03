"""Tests for the infrastructure metric catalog labels."""

from __future__ import annotations

import pytest

from app.module.infrastructure.domain.metric_catalog import CATEGORY_METRICS, CATEGORY_NOUNS


def _label(category: str, key: str) -> str:
    definition = next(definition for definition in CATEGORY_METRICS[category] if definition.key == key)
    return definition.label_for(category)


class TestMetricLabels:
    """Family labels are completed with the category noun."""

    @staticmethod
    @pytest.mark.parametrize(
        ("category", "key", "expected"),
        [
            ("power_line", "min_distance_to", "Distance to nearest power line"),
            ("bus_stop", "count", "Number of bus stops"),
            ("pharmacy", "count", "Number of pharmacies"),
            ("forest", "coverage_ratio", "Forest area density"),
            ("water_body", "distance_to_large_object", "Distance to nearest large water body"),
            ("hospital", "buffer", "Search radius"),
            ("road_accessibility", "distance_to_paved_road", "Distance to paved road"),
            ("geographic_position", "distance_to_settlement", "Distance to settlement"),
        ],
    )
    def test_label_for(category: str, key: str, expected: str) -> None:
        """Every label names the object it measures."""
        assert _label(category, key) == expected

    @staticmethod
    def test_every_templated_category_has_a_noun() -> None:
        """No label is left with an unfilled placeholder."""
        for category, definitions in CATEGORY_METRICS.items():
            for definition in definitions:
                label = definition.label_for(category)
                assert "{" not in label, (category, definition.key)
                if "{" in definition.label:
                    assert category in CATEGORY_NOUNS
