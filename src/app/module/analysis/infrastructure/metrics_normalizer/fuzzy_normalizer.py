"""Fuzzy metric normalizer."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from app.module.analysis.domain.value_object.evaluation import AnalysisKey, NormalizedMetric, NormalizedScore
from app.module.shared.domain.error import ValidationError


if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.module.analysis.infrastructure.metrics_normalizer import FuzzyFunction


class FuzzyNormalizer:
    """Normalizes metrics with configured fuzzy membership functions.

    A metric without a reading (``None`` or ``NaN``) is not imputed with a raw
    value: its raw reading stays unavailable, while its normalized value is set
    to zero, the worst case of every membership function. The aggregator then
    counts it with its configured weight, so missing data can only lower the
    score and is always visible as "no data" in the breakdown.
    """

    def __init__(self, functions: Mapping[str, FuzzyFunction]) -> None:
        self._functions: dict[str, FuzzyFunction] = dict(functions)

    def normalize(self, key: str, value: float | None, label: str = "") -> NormalizedMetric:
        """Normalize one metric reading.

        Parameters
        ----------
        key : str
            Canonical metric key.
        value : float | None
            Raw reading; ``None`` or ``NaN`` when the metric is unavailable. An
            unavailable reading keeps no raw value and is never replaced with a
            default, but is normalized to zero as the worst case.
        label : str
            Human-readable metric name; empty when not available.

        Returns
        -------
        NormalizedMetric
            The reading with its normalized value and provenance.

        Raises
        ------
        ValidationError
            If no fuzzy function is configured for ``key``.
        """
        function = self._functions.get(key)
        if function is None:
            message = f"No fuzzy function configured for metric '{key}'."
            raise ValidationError(message)
        analysis_key = AnalysisKey(key)
        if value is None or math.isnan(value):
            return NormalizedMetric(
                key=analysis_key,
                raw_value=None,
                normalized_value=NormalizedScore(0.0),
                unit=function.unit,
                label=label,
                function_name=function.name,
                function_params=function.params(),
            )
        raw_value = float(value)
        return NormalizedMetric(
            key=analysis_key,
            raw_value=raw_value,
            normalized_value=NormalizedScore(function(raw_value)),
            unit=function.unit,
            label=label,
            function_name=function.name,
            function_params=function.params(),
        )


__all__ = ("FuzzyNormalizer",)
