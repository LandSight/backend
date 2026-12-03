"""Narrative accuracy grade value object."""

from __future__ import annotations

from app.module.shared.domain.error import ValidationError
from app.module.shared.domain.value_object import BaseValueObject


class NarrativeAccuracy(BaseValueObject[float]):
    """Accuracy grade of a generated explanation on the rubric ``0..1``.

    ``0`` means the explanation contains one or more errors in a value, a name
    or a direction; ``1`` means no errors, but information may be missing.
    """

    _MIN_VALUE = 0.0
    _MAX_VALUE = 1.0

    def _normalize(self, value: float) -> float:
        return float(value)

    def _validate(self) -> None:
        if not self._MIN_VALUE <= self._value <= self._MAX_VALUE:
            message = f"Narrative accuracy must be within [{self._MIN_VALUE}, {self._MAX_VALUE}], got {self._value}."
            raise ValidationError(message)


__all__ = ("NarrativeAccuracy",)
