"""Narrative completeness grade value object."""

from __future__ import annotations

from app.module.shared.domain.error import ValidationError
from app.module.shared.domain.value_object import BaseValueObject


class NarrativeCompleteness(BaseValueObject[float]):
    """Completeness grade of a generated explanation on the rubric ``0..2``.

    ``0`` means a listed fact item (metric, aspect or restriction) is not
    mentioned at all; ``1`` means every item is mentioned but some values or
    directions are missing; ``2`` means every item is mentioned with at least
    an approximation of its value and direction.
    """

    _MIN_VALUE = 0.0
    _MAX_VALUE = 2.0

    def _normalize(self, value: float) -> float:
        return float(value)

    def _validate(self) -> None:
        if not self._MIN_VALUE <= self._value <= self._MAX_VALUE:
            message = (
                f"Narrative completeness must be within [{self._MIN_VALUE}, {self._MAX_VALUE}], got {self._value}."
            )
            raise ValidationError(message)


__all__ = ("NarrativeCompleteness",)
