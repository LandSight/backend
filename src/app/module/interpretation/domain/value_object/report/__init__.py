"""Report value objects: the identity, status and texts of an interpretation report."""

from __future__ import annotations

from .aspect_explanation import AspectExplanation
from .interpretation_id import InterpretationId
from .interpretation_status import InterpretationStatus


__all__ = ("AspectExplanation", "InterpretationId", "InterpretationStatus")
