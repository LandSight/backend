"""Narrative conciseness grade value object."""

from __future__ import annotations

from app.module.shared.domain.error import ValidationError
from app.module.shared.domain.value_object import BaseValueObject


class NarrativeConciseness(BaseValueObject[float]):
    """Conciseness grade of a generated explanation on the rubric ``0..4``.

    Unlike the other metrics this grade is computed deterministically from the
    word count: a full grade at the ideal word limit per fact item, zero at
    twice the limit, linear in between.
    """

    _MIN_VALUE = 0.0
    _MAX_VALUE = 4.0

    def _normalize(self, value: float) -> float:
        return float(value)

    def _validate(self) -> None:
        if not self._MIN_VALUE <= self._value <= self._MAX_VALUE:
            message = f"Narrative conciseness must be within [{self._MIN_VALUE}, {self._MAX_VALUE}], got {self._value}."
            raise ValidationError(message)


__all__ = ("NarrativeConciseness",)
