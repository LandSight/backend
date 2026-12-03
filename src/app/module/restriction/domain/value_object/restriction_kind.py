"""Restriction kind value object."""

from __future__ import annotations

from enum import StrEnum
from typing import Final


class RestrictionKind(StrEnum):
    """Kind of zone that restricts the use of land.

    Zones are facts: a regulatory buffer around an object or the object itself.
    Widths and legal grounds are in ``etl/zones.yaml`` and ``docs/restrictions.md``.

    The module owns the human-readable name of every kind
    (:attr:`label`): consumers such as the evaluation and interpretation
    modules receive it alongside the kind instead of keeping their own
    copies, so a new kind needs a label in exactly one place.
    """

    PROTECTED_AREA = "protected_area"
    PROTECTED_AREA_BUFFER = "protected_area_buffer"
    POWER_LINE_ZONE = "power_line_zone"
    GAS_DISTRIBUTION_ZONE = "gas_distribution_zone"
    TRUNK_PIPELINE_ZONE = "trunk_pipeline_zone"
    TRUNK_PIPELINE_MIN_DISTANCE = "trunk_pipeline_min_distance"
    RAILWAY_STRIP = "railway_strip"
    RAILWAY_SANITARY_GAP = "railway_sanitary_gap"
    ROAD_BODY = "road_body"
    ROADSIDE_STRIP = "roadside_strip"
    WATER_BODY = "water_body"
    SHORE_STRIP = "shore_strip"
    COASTAL_PROTECTION_STRIP = "coastal_protection_strip"
    WATER_PROTECTION_ZONE = "water_protection_zone"
    WETLAND = "wetland"
    CEMETERY = "cemetery"
    CEMETERY_SZZ = "cemetery_szz"
    LANDFILL = "landfill"
    LANDFILL_SZZ = "landfill_szz"
    WASTEWATER_SZZ = "wastewater_szz"
    INDUSTRIAL = "industrial"
    INDUSTRIAL_BUFFER = "industrial_buffer"
    AIRFIELD = "airfield"
    AIRFIELD_VICINITY = "airfield_vicinity"
    MILITARY = "military"
    PRISON = "prison"
    PRISON_BUFFER = "prison_buffer"

    @property
    def label(self) -> str:
        """Human-readable English name of the zone kind, for reports and prompts."""
        return _LABELS[self]

    @classmethod
    def label_of(cls, kind: str) -> str:
        """Return the label of a kind given as a raw string.

        An unknown kind degrades to its key with spaces, mirroring how the
        zone catalog is expected to stay in sync with the kind enum.
        """
        try:
            return cls(kind).label
        except ValueError:
            return kind.replace("_", " ")


# English names of the zone kinds
_LABELS: Final[dict[RestrictionKind, str]] = {
    RestrictionKind.PROTECTED_AREA: "protected natural area",
    RestrictionKind.PROTECTED_AREA_BUFFER: "buffer zone of a protected natural area",
    RestrictionKind.POWER_LINE_ZONE: "power line protection zone",
    RestrictionKind.GAS_DISTRIBUTION_ZONE: "gas pipeline protection zone",
    RestrictionKind.TRUNK_PIPELINE_ZONE: "trunk pipeline protection zone",
    RestrictionKind.TRUNK_PIPELINE_MIN_DISTANCE: "minimum distance zone of a trunk pipeline",
    RestrictionKind.RAILWAY_STRIP: "railway right-of-way",
    RestrictionKind.RAILWAY_SANITARY_GAP: "railway sanitary gap",
    RestrictionKind.ROAD_BODY: "road carriageway",
    RestrictionKind.ROADSIDE_STRIP: "roadside strip",
    RestrictionKind.WATER_BODY: "water body",
    RestrictionKind.SHORE_STRIP: "public shore strip",
    RestrictionKind.COASTAL_PROTECTION_STRIP: "coastal protection strip",
    RestrictionKind.WATER_PROTECTION_ZONE: "water protection zone",
    RestrictionKind.WETLAND: "wetland",
    RestrictionKind.CEMETERY: "cemetery",
    RestrictionKind.CEMETERY_SZZ: "sanitary protection zone of a cemetery",
    RestrictionKind.LANDFILL: "landfill",
    RestrictionKind.LANDFILL_SZZ: "sanitary protection zone of a landfill",
    RestrictionKind.WASTEWATER_SZZ: "sanitary protection zone of a wastewater plant",
    RestrictionKind.INDUSTRIAL: "industrial area",
    RestrictionKind.INDUSTRIAL_BUFFER: "buffer around an industrial area",
    RestrictionKind.AIRFIELD: "airfield",
    RestrictionKind.AIRFIELD_VICINITY: "airfield vicinity",
    RestrictionKind.MILITARY: "military area",
    RestrictionKind.PRISON: "prison",
    RestrictionKind.PRISON_BUFFER: "area around a prison",
}


__all__ = ("RestrictionKind",)
