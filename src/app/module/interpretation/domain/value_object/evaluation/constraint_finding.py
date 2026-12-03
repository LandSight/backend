"""Constraint finding value object."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from app.module.shared.domain.error import ValidationError
from app.module.shared.domain.value_object import BaseCompositeValueObject


_PROHIBIT: Final = "prohibit"
_PENALTY: Final = "penalty"


@dataclass(frozen=True, slots=True)
class ConstraintFinding(BaseCompositeValueObject):
    """A restriction zone that barred the scenario or lowered the score.

    Attributes
    ----------
    kind : str
        Restriction zone kind (e.g. ``power_line_zone``).
    effect : str
        ``prohibit`` or ``penalty``.
    label : str
        Human-readable name of the zone kind, delivered from the restriction
        module with the evaluation; an empty label is shown as the kind with
        spaces by the readers.
    factor : float
        Multiplier applied to the score.
    overlap_share : float
        Share of the parcel inside the zone, in ``[0, 1]``.
    zone_names : tuple[str, ...]
        Names of the source objects, when known.
    legal_basis : str
        Short reference to the rule that defines the zone.
    points_lost : float
        Points of the total score attributed to the zone (see
        :class:`~app.module.interpretation.domain.service.ConstraintExtractor`);
        the points of all zones add up to the score the constraints took away.
    """

    kind: str
    effect: str
    factor: float
    overlap_share: float
    zone_names: tuple[str, ...] = field(default_factory=tuple)
    legal_basis: str = ""
    points_lost: float = 0.0
    label: str = ""

    def _validate(self) -> None:
        if self.effect not in {_PROHIBIT, _PENALTY}:
            message = f"Constraint '{self.kind}' effect must be '{_PROHIBIT}' or '{_PENALTY}', got '{self.effect}'."
            raise ValidationError(message)
        if not 0.0 <= self.factor <= 1.0:
            message = f"Constraint '{self.kind}' factor must be within [0, 1], got {self.factor}."
            raise ValidationError(message)
        if not 0.0 <= self.overlap_share <= 1.0:
            message = f"Constraint '{self.kind}' overlap share must be within [0, 1], got {self.overlap_share}."
            raise ValidationError(message)
        if self.points_lost < 0.0:
            message = f"Constraint '{self.kind}' points lost must not be negative, got {self.points_lost}."
            raise ValidationError(message)

    @property
    def prohibits(self) -> bool:
        """Whether the zone bars the scenario on the parcel."""
        return self.effect == _PROHIBIT

    @property
    def score_reduction(self) -> float:
        """Share of the score the zone takes away, in ``[0, 1]``."""
        return 1.0 - self.factor


__all__ = ("ConstraintFinding",)
