"""Tests for the restriction domain."""

from __future__ import annotations

from uuid import uuid6

import pytest

from app.module.restriction.domain.entity import RestrictionCheck
from app.module.restriction.domain.value_object import (
    LegalBasis,
    ParcelId,
    RestrictionCheckId,
    RestrictionHit,
    RestrictionKind,
    ZoneNames,
)
from app.module.shared.domain.error import ValidationError
from app.module.shared.domain.value_object import Area, SemanticVersion, Share


def _hit(kind: RestrictionKind = RestrictionKind.WETLAND) -> RestrictionHit:
    return RestrictionHit(
        kind=kind,
        overlap_area=Area(500.0),
        overlap_share=Share(0.5),
        zone_names=ZoneNames(()),
        legal_basis=LegalBasis("ВК РФ, ст. 67.1"),
    )


def _check(*hits: RestrictionHit) -> RestrictionCheck:
    return RestrictionCheck(
        id=RestrictionCheckId(uuid6()),
        parcel_id=ParcelId(uuid6()),
        hits=hits,
        rules_version=SemanticVersion("1.0.0"),
    )


class TestSharedValueObjects:
    """Area, share and version reject impossible values."""

    @staticmethod
    @pytest.mark.parametrize("value", [-0.1, 1.1])
    def test_share_out_of_range(value: float) -> None:
        """A share is a fraction of the whole."""
        with pytest.raises(ValidationError):
            Share(value)

    @staticmethod
    def test_negative_area() -> None:
        """An area is never negative."""
        with pytest.raises(ValidationError):
            Area(-1.0)

    @staticmethod
    @pytest.mark.parametrize("value", ["1.0", "1.0.0-beta", "01.0.0", "v1.0.0", ""])
    def test_invalid_version(value: str) -> None:
        """Only plain MAJOR.MINOR.PATCH versions are accepted."""
        with pytest.raises(ValidationError):
            SemanticVersion(value)

    @staticmethod
    def test_valid_version() -> None:
        """Surrounding whitespace is trimmed."""
        assert SemanticVersion(" 1.10.0 ").unwrap() == "1.10.0"


class TestRestrictionKind:
    """Every zone kind has a human-readable label owned by the module."""

    @staticmethod
    def test_labels_are_complete_and_readable() -> None:
        """Every kind has a non-empty English label."""
        labels = {kind.label for kind in RestrictionKind}

        assert len(labels) == len(RestrictionKind)
        assert all(label for label in labels)
        assert RestrictionKind.CEMETERY_SZZ.label == "sanitary protection zone of a cemetery"

    @staticmethod
    def test_label_of_raw_kind() -> None:
        """A raw kind string resolves to its label; an unknown kind degrades to spaces."""
        assert RestrictionKind.label_of("power_line_zone") == "power line protection zone"
        assert RestrictionKind.label_of("new_zone_kind") == "new zone kind"


class TestRestrictionValueObjects:
    """Zone names and legal basis normalize and limit their text."""

    @staticmethod
    def test_zone_names_are_cleaned() -> None:
        """Blank names are dropped, duplicates merged, the rest sorted."""
        assert ZoneNames(("Луга", "  ", "Белая  речка", "Луга")).unwrap() == ("Белая речка", "Луга")

    @staticmethod
    def test_too_many_zone_names() -> None:
        """Only a few names are kept as report context."""
        with pytest.raises(ValidationError):
            ZoneNames(tuple(f"name {index}" for index in range(ZoneNames.MAX_COUNT + 1)))

    @staticmethod
    @pytest.mark.parametrize("value", ["", "   ", "x" * (LegalBasis.MAX_LENGTH + 1)])
    def test_invalid_legal_basis(value: str) -> None:
        """A legal basis is a short, non-empty citation."""
        with pytest.raises(ValidationError):
            LegalBasis(value)


class TestRestrictionCheck:
    """A check holds one hit per kind and records the rules version."""

    @staticmethod
    def test_duplicate_kinds() -> None:
        """Zones of one kind are merged into a single hit."""
        with pytest.raises(ValidationError):
            _check(_hit(), _hit())

    @staticmethod
    def test_clear_parcel() -> None:
        """A parcel with no overlapping zones has an empty check."""
        check = _check()

        assert check.hits == ()
        assert check.rules_version == SemanticVersion("1.0.0")
