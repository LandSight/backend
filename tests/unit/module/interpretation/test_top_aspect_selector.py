"""Tests for the top aspect selector."""

from __future__ import annotations

from app.module.interpretation.domain.service import TopAspectSelector
from app.module.interpretation.domain.value_object import Aspect


def _aspect(key: str, points: float) -> Aspect:
    return Aspect(key=key, name=key, score=0.5, weight=1.0, contribution=0.5, points=points, max_points=10.0)


class TestTopAspectSelector:
    """Top aspects are ordered by points."""

    @staticmethod
    def test_sorted_and_capped() -> None:
        """Aspects are ordered by points and capped at the limit."""
        aspects = [_aspect(f"a{i}", float(i)) for i in range(8)]

        selected = TopAspectSelector().top_aspects(aspects)

        assert [aspect.key for aspect in selected] == ["a7", "a6", "a5", "a4", "a3"]
