"""Narrative fluency grade value object."""

from __future__ import annotations

from app.module.shared.domain.error import ValidationError
from app.module.shared.domain.value_object import BaseValueObject


class NarrativeFluency(BaseValueObject[float]):
    """Fluency grade of a generated explanation on the rubric ``0..4``.

    The grade measures how well the text reads as natural plain prose:
    complete sentences, no lists, headings or labels. ``0`` is not fluent at
    all, ``4`` is very fluent.
    """

    _MIN_VALUE = 0.0
    _MAX_VALUE = 4.0

    def _normalize(self, value: float) -> float:
        return float(value)

    def _validate(self) -> None:
        if not self._MIN_VALUE <= self._value <= self._MAX_VALUE:
            message = f"Narrative fluency must be within [{self._MIN_VALUE}, {self._MAX_VALUE}], got {self._value}."
            raise ValidationError(message)


__all__ = ("NarrativeFluency",)
