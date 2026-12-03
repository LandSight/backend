"""Tests for the interpretation domain policy."""

from __future__ import annotations

import pytest

from app.module.interpretation.domain.value_object import InterpretationPolicy
from app.module.shared.domain.error import ValidationError


class TestInterpretationPolicy:
    """Defaults are fixed and invalid values are rejected."""

    @staticmethod
    def test_defaults() -> None:
        """The default policy matches the documented thresholds and limits."""
        policy = InterpretationPolicy()

        assert policy.strong_threshold == pytest.approx(0.95)
        assert policy.metric_limit == 5
        assert policy.aspect_limit == 5

    @staticmethod
    @pytest.mark.parametrize("threshold", [0.0, 1.5])
    def test_rejects_out_of_range_strong_threshold(threshold: float) -> None:
        """A strong threshold outside (0, 1] is rejected."""
        with pytest.raises(ValidationError):
            InterpretationPolicy(strong_threshold=threshold)

    @staticmethod
    def test_rejects_non_positive_metric_limit() -> None:
        """A non-positive metric limit is rejected."""
        with pytest.raises(ValidationError):
            InterpretationPolicy(metric_limit=0)
