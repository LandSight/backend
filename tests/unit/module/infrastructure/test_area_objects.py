"""Tests for multi-part area objects with holes."""

from __future__ import annotations

import pytest
from shapely.geometry import MultiPolygon as ShapelyMultiPolygon, Point, Polygon as ShapelyPolygon

from app.module.infrastructure.domain.entity import InfrastructureObject
from app.module.infrastructure.domain.value_object import BufferZone, Category, InfrastructureObjectId
from app.module.infrastructure.infrastructure.geo.shapely_infrastructure_metrics_service import (
    ShapelyInfrastructureMetricsService,
)
from app.module.infrastructure.infrastructure.repository.postgres_local_infrastructure_repository import (
    PostgresLocalInfrastructureRepository,
)
from app.module.shared.domain.value_object import GeoPoint, MultiPolygon, Polygon


def _square(lon: float, lat: float, half: float) -> ShapelyPolygon:
    return ShapelyPolygon(
        [
            (lon - half, lat - half),
            (lon + half, lat - half),
            (lon + half, lat + half),
            (lon - half, lat + half),
        ]
    )


def _domain_square(lon: float, lat: float, half: float) -> Polygon:
    return Polygon(
        (
            GeoPoint.create(lat - half, lon - half),
            GeoPoint.create(lat - half, lon + half),
            GeoPoint.create(lat + half, lon + half),
            GeoPoint.create(lat + half, lon - half),
        )
    )


def _to_domain(geom: object) -> object:
    return PostgresLocalInfrastructureRepository._to_domain_geometry(geom)


def _forest(geometry: Polygon | MultiPolygon) -> InfrastructureObject:
    return InfrastructureObject(id=InfrastructureObjectId("forest"), category=Category.FOREST, geometry=geometry)


class TestPolygonConversion:
    """OSM polygons keep all their parts and holes."""

    @staticmethod
    def test_simple_polygon_stays_polygon() -> None:
        """A single part without holes maps to a plain Polygon."""
        assert isinstance(_to_domain(_square(30, 60, 0.01)), Polygon)

    @staticmethod
    def test_holes_and_parts_are_kept() -> None:
        """Every part and every hole survives the conversion."""
        with_hole = ShapelyPolygon(_square(30, 60, 0.02).exterior.coords, [_square(30, 60, 0.01).exterior.coords])
        geometry = _to_domain(ShapelyMultiPolygon([with_hole, _square(30.1, 60, 0.01)]))

        assert isinstance(geometry, MultiPolygon)
        assert [len(part) for part in geometry.parts] == [2, 1]

    @staticmethod
    def test_degenerate_hole_is_dropped() -> None:
        """A hole collapsed to a sliver is ignored instead of failing."""
        sliver = [(30.0, 60.0), (30.001, 60.0), (30.0, 60.0)]
        geometry = _to_domain(ShapelyPolygon(_square(30, 60, 0.02).exterior.coords, [sliver]))

        assert isinstance(geometry, Polygon)


class TestAreaMetrics:
    """Coverage and distance honour holes and every part."""

    @staticmethod
    def _zone() -> BufferZone:
        return BufferZone((_domain_square(30, 60, 0.03), _domain_square(30, 60, 0.001)))

    @staticmethod
    def test_coverage_excludes_holes() -> None:
        """A forest with a clearing covers less than its outline."""
        service = ShapelyInfrastructureMetricsService()
        outline = _forest(_domain_square(30, 60, 0.03))
        with_clearing = _forest(MultiPolygon(((_domain_square(30, 60, 0.03), _domain_square(30, 60, 0.015)),)))

        full = service.coverage_ratio([outline], TestAreaMetrics._zone()).unwrap()
        holed = service.coverage_ratio([with_clearing], TestAreaMetrics._zone()).unwrap()

        assert full == pytest.approx(1.0)
        assert holed == pytest.approx(0.75, abs=0.01)

    @staticmethod
    def test_coverage_counts_every_part() -> None:
        """Two forest parts both count, not only the largest."""
        service = ShapelyInfrastructureMetricsService()
        parts = _forest(MultiPolygon(((_domain_square(29.99, 60, 0.005),), (_domain_square(30.01, 60, 0.004),))))
        largest = _forest(_domain_square(29.99, 60, 0.005))

        assert (
            service.coverage_ratio([parts], TestAreaMetrics._zone()).unwrap()
            > service.coverage_ratio([largest], TestAreaMetrics._zone()).unwrap()
        )

    @staticmethod
    def test_parcel_in_clearing_is_not_in_forest() -> None:
        """A parcel inside a hole is some distance away from the forest."""
        service = ShapelyInfrastructureMetricsService()
        with_clearing = _forest(MultiPolygon(((_domain_square(30, 60, 0.03), _domain_square(30, 60, 0.015)),)))

        distance = service.min_distance([with_clearing], _domain_square(30, 60, 0.001))

        assert distance is not None
        assert distance.unwrap() > 500

    @staticmethod
    def test_area_object_reduces_to_point_inside() -> None:
        """A multi-part object reduces to a representative point on it."""
        service = ShapelyInfrastructureMetricsService()
        parts = _forest(MultiPolygon(((_domain_square(29.99, 60, 0.005),), (_domain_square(30.01, 60, 0.004),))))

        (point_object,) = service.to_point_objects([parts])

        assert isinstance(point_object.geometry, GeoPoint)
        point = Point(point_object.geometry.longitude.unwrap(), point_object.geometry.latitude.unwrap())
        assert _square(29.99, 60, 0.005).union(_square(30.01, 60, 0.004)).contains(point)
