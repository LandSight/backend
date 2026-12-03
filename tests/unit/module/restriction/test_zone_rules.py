"""Tests for the restriction zone rules and their SQL."""

from __future__ import annotations

import pytest

from app.module.restriction.domain.value_object import RestrictionKind
from app.module.restriction.etl.rules import (
    DerivedAttribute,
    OsmLayer,
    StepWidth,
    TagWidth,
    load_zone_rules,
    parse_zone_rules,
)
from app.module.restriction.etl.sql import build_insert
from app.module.shared.domain.error import ValidationError


_RULE = """
version: 1.0.0
zones:
  - id: sample
    kind: cemetery_szz
    layer: polygon
    match: { landuse: [cemetery] }
    width:
      by: area_ha
      steps:
        - { max: 10, width_m: 100 }
        - { width_m: 500 }
    legal_basis: "basis"
"""


class TestPackagedRules:
    """The packaged zones.yaml is valid and complete."""

    @staticmethod
    def test_every_kind_has_a_rule() -> None:
        """Each zone kind the module reports is built by at least one rule."""
        rules = load_zone_rules()

        assert {rule.kind for rule in rules.rules} == set(RestrictionKind)

    @staticmethod
    def test_version_is_semantic() -> None:
        """The packaged rules declare a MAJOR.MINOR.PATCH version."""
        assert load_zone_rules().version.count(".") == 2

    @staticmethod
    @pytest.mark.parametrize("version", ["", "2", "latest"])
    def test_invalid_version(version: str) -> None:
        """Rules without a semantic version do not load."""
        with pytest.raises(ValidationError):
            parse_zone_rules(_RULE.replace("version: 1.0.0", f"version: '{version}'"))

    @staticmethod
    def test_every_rule_builds() -> None:
        """Every packaged rule produces SQL with all values bound."""
        rules = load_zone_rules()
        for rule in rules.rules:
            sql, params = build_insert(rule, rules.version)
            assert "INSERT INTO restriction.zones" in sql
            assert rule.legal_basis not in sql
            assert rule.legal_basis in params.values()

    @staticmethod
    def test_power_line_widths_follow_voltage() -> None:
        """Power line zones widen with voltage, with defaults for untagged lines."""
        rule = next(rule for rule in load_zone_rules().rules if rule.kind is RestrictionKind.POWER_LINE_ZONE)

        assert isinstance(rule.width, StepWidth)
        assert rule.width.by is DerivedAttribute.VOLTAGE_KV
        assert rule.width.default_kv == {"line": 110, "minor_line": 10}
        widths = [step.width_m for step in rule.width.steps]
        assert widths == sorted(widths)


class TestRuleValidation:
    """Inconsistent rules are rejected when the file loads."""

    @staticmethod
    def test_legal_basis_too_long() -> None:
        """A legal basis longer than the domain allows does not load."""
        with pytest.raises(ValidationError):
            parse_zone_rules(_RULE.replace('legal_basis: "basis"', f'legal_basis: "{"x" * 300}"'))

    @staticmethod
    @pytest.mark.parametrize(
        ("patch", "reason"),
        [
            ("    width_m: 10\n", "both widths"),
            ("", "unknown kind"),
        ],
    )
    def test_invalid_rule(patch: str, reason: str) -> None:
        """A rule with both widths or an unknown kind does not load."""
        text = _RULE.replace("    legal_basis", patch + "    legal_basis")
        if reason == "unknown kind":
            text = text.replace("cemetery_szz", "graveyard_zone")

        with pytest.raises(ValidationError):
            parse_zone_rules(text)

    @staticmethod
    def test_unordered_steps() -> None:
        """Width steps must ascend."""
        text = _RULE.replace("max: 10, width_m: 100", "max: 10, width_m: 100 }\n        - { max: 5, width_m: 50")

        with pytest.raises(ValidationError):
            parse_zone_rules(text)

    @staticmethod
    def test_point_needs_a_width() -> None:
        """A point without a buffer has no area to intersect."""
        text = """
version: 1.0.0
zones:
  - id: point
    kind: wastewater_szz
    layer: point
    match: { man_made: [wastewater_plant] }
    width_m: 0
    legal_basis: "basis"
"""
        with pytest.raises(ValidationError):
            parse_zone_rules(text)

    @staticmethod
    def test_area_width_needs_polygons() -> None:
        """A width by area only applies to polygons."""
        with pytest.raises(ValidationError):
            parse_zone_rules(_RULE.replace("layer: polygon", "layer: line"))

    @staticmethod
    def test_duplicate_ids() -> None:
        """Rule ids are unique."""
        body = _RULE.split("zones:\n", 1)[1]

        with pytest.raises(ValidationError):
            parse_zone_rules("version: 1.0.0\nzones:\n" + body + body)


class TestSql:
    """Rules translate into parameterized SQL."""

    @staticmethod
    def test_match_alternatives_are_or_ed() -> None:
        """A list of tag sets selects objects matching any of them."""
        rules = parse_zone_rules(
            _RULE.replace(
                "match: { landuse: [cemetery] }",
                "match:\n      - { landuse: [cemetery] }\n      - { amenity: [grave_yard] }",
            )
        )
        sql, params = build_insert(rules.rules[0], rules.version)

        assert " OR " in sql
        assert {"landuse", "cemetery", "amenity", "grave_yard"} <= set(params.values())

    @staticmethod
    def test_step_width_uses_area() -> None:
        """A width by area computes the polygon area in hectares."""
        rules = parse_zone_rules(_RULE)
        sql, params = build_insert(rules.rules[0], rules.version)

        assert "ST_Area(ST_Transform(way, 4326)::geography) / 10000.0" in sql
        assert {10.0, 100.0, 500.0} <= set(params.values())

    @staticmethod
    def test_tag_width_and_exclusions() -> None:
        """A width by tag looks the value up, exclusions drop objects with the tag."""
        text = """
version: 1.0.0
zones:
  - id: road
    kind: roadside_strip
    layer: line
    match: { highway: [primary, tertiary] }
    exclude: { tunnel: ["*"] }
    width: { by: tag, tag: highway, values: { primary: 50, tertiary: 25 } }
    legal_basis: "basis"
"""
        rule = parse_zone_rules(text).rules[0]
        sql, _ = build_insert(rule, "v")

        assert isinstance(rule.width, TagWidth)
        assert rule.layer is OsmLayer.LINE
        assert "infrastructure.planet_osm_line" in sql
        assert "NOT coalesce(tags ?" in sql
        assert "ELSE NULL END" in sql

    @staticmethod
    def test_river_length_clusters_same_named_ways() -> None:
        """River length sums the chained ways of one named river."""
        rule = next(rule for rule in load_zone_rules().rules if rule.id == "water_protection_zone_rivers")
        sql, _ = build_insert(rule, "v")

        assert "ST_ClusterDBSCAN" in sql
        assert "PARTITION BY grp, cid" in sql
