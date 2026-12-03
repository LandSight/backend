"""Tests for power line classification and protection zone clearance."""

from __future__ import annotations

import math

import pytest

from app.module.infrastructure.domain.entity import InfrastructureObject
from app.module.infrastructure.domain.metric_policy import power_line_protection_zone_m
from app.module.infrastructure.domain.value_object import Category, InfrastructureObjectId
from app.module.infrastructure.infrastructure.classification.osm_object_classifier import (
    OsmInfrastructureObjectClassifier,
)
from app.module.infrastructure.infrastructure.geo.shapely_infrastructure_metrics_service import (
    ShapelyInfrastructureMetricsService,
)
from app.module.shared.domain.value_object import GeoPoint, LineString, Polygon


_METERS_PER_DEGREE_LAT = 111_320.0
_LAT = 60.0
_LON = 30.0


def _east(meters: float) -> float:
    """Longitude offset of ``meters`` east of the test origin."""
    return meters / (_METERS_PER_DEGREE_LAT * math.cos(math.radians(_LAT)))


def _parcel() -> Polygon:
    """Build a 100 m square whose east edge is at the test origin."""
    north = 100 / _METERS_PER_DEGREE_LAT
    return Polygon(
        (
            GeoPoint.create(_LAT, _LON - _east(100)),
            GeoPoint.create(_LAT, _LON),
            GeoPoint.create(_LAT + north, _LON),
            GeoPoint.create(_LAT + north, _LON - _east(100)),
        )
    )


def _line(east_m: float, tags: dict[str, str]) -> InfrastructureObject:
    """Build a north-south power line ``east_m`` meters east of the parcel."""
    lon = _LON + _east(east_m)
    return InfrastructureObject(
        id=InfrastructureObjectId(f"line-{east_m}"),
        category=Category.POWER_LINE,
        geometry=LineString((GeoPoint.create(_LAT - 0.01, lon), GeoPoint.create(_LAT + 0.01, lon))),
        tags=tags,
    )


class TestProtectionZone:
    """Zone widths follow the voltage classes of the protection zone rules."""

    @staticmethod
    @pytest.mark.parametrize(
        ("voltage_kv", "expected"),
        [(0.4, 3), (10, 12), (35, 18), (110, 25), (220, 30), (330, 40), (500, 40), (750, 55), (1150, 75)],
    )
    def test_zone_width(voltage_kv: float, expected: float) -> None:
        """Higher voltage, wider zone."""
        assert power_line_protection_zone_m(voltage_kv) == expected


class TestVoltage:
    """Voltage is read from OSM tags with a per-kind fallback."""

    @staticmethod
    @pytest.mark.parametrize(
        ("tags", "expected"),
        [
            ({"power": "line", "voltage": "330000"}, 330),
            ({"power": "line", "voltage": "110000;35000"}, 110),
            ({"power": "line"}, 110),
            ({"power": "line", "voltage": "unknown"}, 110),
            ({"power": "minor_line"}, 10),
            ({"power": "minor_line", "voltage": "400"}, 0.4),
        ],
    )
    def test_voltage(tags: dict[str, str], expected: float) -> None:
        """The highest circuit wins; a missing voltage falls back by kind."""
        classifier = OsmInfrastructureObjectClassifier()
        assert classifier.power_line_voltage_kv(_line(0, tags)) == pytest.approx(expected)


class TestClearance:
    """Clearance is the distance to a line minus its protection zone."""

    @staticmethod
    def test_clearance_subtracts_zone() -> None:
        """356 m from a 330 kV line leaves 316 m beyond its 40 m zone."""
        service = ShapelyInfrastructureMetricsService()
        clearance = service.min_clearance([_line(356, {})], _parcel(), [40])

        assert clearance is not None
        assert clearance.unwrap() == pytest.approx(316, abs=1)

    @staticmethod
    def test_parcel_inside_zone_is_zero() -> None:
        """A parcel reaching into the zone has no clearance."""
        service = ShapelyInfrastructureMetricsService()
        clearance = service.min_clearance([_line(10, {}), _line(500, {})], _parcel(), [25, 40])

        assert clearance is not None
        assert clearance.unwrap() == pytest.approx(0.0)

    @staticmethod
    def test_nearest_zone_wins() -> None:
        """A far line with a wide zone can be the binding one."""
        service = ShapelyInfrastructureMetricsService()
        clearance = service.min_clearance([_line(100, {}), _line(120, {})], _parcel(), [12, 75])

        assert clearance is not None
        assert clearance.unwrap() == pytest.approx(45, abs=1)

    @staticmethod
    def test_no_lines() -> None:
        """Without lines there is nothing to measure."""
        assert ShapelyInfrastructureMetricsService().min_clearance([], _parcel(), []) is None
