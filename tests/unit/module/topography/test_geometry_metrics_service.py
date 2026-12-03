"""Tests for the parcel shape metrics."""

from __future__ import annotations

import math

import pytest

from app.module.shared.application.dto.geojson import GeoJSONPolygon
from app.module.topography.infrastructure.geo.shapely_geometry_metrics_service import ShapelyGeometryMetricsService


_METERS_PER_DEGREE_LAT = 111_320.0
_LAT = 60.0


def _rectangle(width_m: float, length_m: float) -> GeoJSONPolygon:
    """Build an axis-aligned rectangle near 60°N with sides in meters."""
    dlat = length_m / _METERS_PER_DEGREE_LAT
    dlon = width_m / (_METERS_PER_DEGREE_LAT * math.cos(math.radians(_LAT)))
    lon, lat = 30.0, _LAT
    return GeoJSONPolygon(
        coordinates=[[[lon, lat], [lon + dlon, lat], [lon + dlon, lat + dlat], [lon, lat + dlat], [lon, lat]]],
    )


def _circle(radius_m: float, vertices: int = 256) -> GeoJSONPolygon:
    """Build a near-circular polygon near 60°N."""
    ring = [
        [
            30.0 + radius_m * math.cos(angle) / (_METERS_PER_DEGREE_LAT * math.cos(math.radians(_LAT))),
            _LAT + radius_m * math.sin(angle) / _METERS_PER_DEGREE_LAT,
        ]
        for angle in (2 * math.pi * i / vertices for i in range(vertices))
    ]
    return GeoJSONPolygon(coordinates=[[*ring, ring[0]]])


def _compactness(polygon: GeoJSONPolygon) -> float:
    service = ShapelyGeometryMetricsService()
    return service.calculate_compactness(service.calculate_area(polygon), service.calculate_perimeter(polygon))


class TestCompactness:
    """Compactness is measured relative to a square."""

    @staticmethod
    def test_square_scores_one() -> None:
        """A square, the reference plot shape, scores 1."""
        assert _compactness(_rectangle(100, 100)) == pytest.approx(1.0, abs=1e-3)

    @staticmethod
    @pytest.mark.parametrize(("ratio", "expected"), [(2, 8 / 9), (3, 0.75)])
    def test_rectangle_scores_below_one(ratio: float, expected: float) -> None:
        """An elongated rectangle scores 4·ratio / (1 + ratio)², i.e. 0.89 for 1:2."""
        assert _compactness(_rectangle(50, 50 * ratio)) == pytest.approx(expected, abs=1e-3)

    @staticmethod
    def test_circle_is_capped_at_one() -> None:
        """Shapes rounder than a square do not exceed 1."""
        assert _compactness(_circle(60)) == pytest.approx(1.0)

    @staticmethod
    def test_degenerate_shape_scores_zero() -> None:
        """A zero perimeter yields 0 instead of a division error."""
        assert ShapelyGeometryMetricsService().calculate_compactness(0.0, 0.0) == pytest.approx(0.0)


class TestElongation:
    """Elongation is the width to length ratio of the minimum bounding rectangle."""

    @staticmethod
    @pytest.mark.parametrize(("width", "length", "expected"), [(100, 100, 1.0), (50, 100, 0.5), (20, 100, 0.2)])
    def test_width_to_length_ratio(width: float, length: float, expected: float) -> None:
        """The ratio is at most 1 and falls as the plot gets longer."""
        assert ShapelyGeometryMetricsService().calculate_elongation(_rectangle(width, length)) == pytest.approx(
            expected, abs=1e-2
        )
