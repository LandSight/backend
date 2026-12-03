"""Grade verdict value object."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from app.module.interpretation.domain.value_object.grader.narrative_accuracy import NarrativeAccuracy
from app.module.interpretation.domain.value_object.grader.narrative_completeness import NarrativeCompleteness
from app.module.interpretation.domain.value_object.grader.narrative_conciseness import NarrativeConciseness
from app.module.interpretation.domain.value_object.grader.narrative_fluency import NarrativeFluency
from app.module.shared.domain.error import ValidationError
from app.module.shared.domain.value_object import BaseCompositeValueObject


@dataclass(frozen=True, slots=True)
class GradeVerdict(BaseCompositeValueObject):
    """Outcome of grading a generated explanation, adapted from Explingo.

    A composite of the four rubric metric grades. Whether the explanation
    passes is not stored: the caller compares :attr:`weighted_score` against
    its own guardrail threshold, so the same verdict can serve different
    strictness levels.

    Attributes
    ----------
    accuracy : NarrativeAccuracy
        Rubric ``0..1``: every stated value, name and direction matches the
        facts; leaving information out is allowed.
    completeness : NarrativeCompleteness
        Rubric ``0..2``: how much of the facts listed in the prompt the
        explanation covers.
    fluency : NarrativeFluency
        Rubric ``0..4``: how well the text reads as natural plain prose.
    conciseness : NarrativeConciseness
        Rubric ``0..4``: deterministic word-count grade computed by the
        grader, not by the model.
    issues : tuple[str, ...]
        Remediation remarks: what to fix when the text was rejected. The
        grader never rewrites the text itself.
    """

    # Rubric weights of the metric grades, following the Explingo paper's
    # aggregation G = a*A + c*C + f*F + s*S (accuracy, completeness, fluency and
    # conciseness). The weighted score is normalized to 0..1 over the weighted
    # sum of the rubric maxima. The pass threshold is a deployment guardrail,
    # so it is deliberately left to the grader to compare against.
    _ACCURACY_WEIGHT: ClassVar[float] = 4.0
    _COMPLETENESS_WEIGHT: ClassVar[float] = 2.0
    _FLUENCY_WEIGHT: ClassVar[float] = 1.0
    _CONCISENESS_WEIGHT: ClassVar[float] = 1.0

    # Language grade at or above which the text is already acceptable, so the
    # remediation remarks stay silent.
    _ACCEPTABLE_GRADE: ClassVar[float] = 3.0

    accuracy: NarrativeAccuracy
    completeness: NarrativeCompleteness
    fluency: NarrativeFluency
    conciseness: NarrativeConciseness
    issues: tuple[str, ...] = field(default_factory=tuple)

    @property
    def weighted_score(self) -> float:
        """The total grade, normalized to ``0..1``.

        The weighted sum of the metric rubric grades over the weighted sum of
        their rubric maxima, so a threshold can be set in the same normalized
        range however the rubrics or weights change.
        """
        weighted = (
            self.accuracy.unwrap() * self._ACCURACY_WEIGHT
            + self.completeness.unwrap() * self._COMPLETENESS_WEIGHT
            + self.fluency.unwrap() * self._FLUENCY_WEIGHT
            + self.conciseness.unwrap() * self._CONCISENESS_WEIGHT
        )
        max_weighted = (
            NarrativeAccuracy._MAX_VALUE * self._ACCURACY_WEIGHT
            + NarrativeCompleteness._MAX_VALUE * self._COMPLETENESS_WEIGHT
            + NarrativeFluency._MAX_VALUE * self._FLUENCY_WEIGHT
            + NarrativeConciseness._MAX_VALUE * self._CONCISENESS_WEIGHT
        )
        return weighted / max_weighted

    def _validate(self) -> None:
        if any(not issue for issue in self.issues):
            message = "Grader issues must not contain empty entries."
            raise ValidationError(message)

    def remediation(self) -> tuple[str, ...]:
        """Build remediation remarks for the metrics below their full grade.

        Fluency and conciseness only complain when they fall below a fluent,
        reasonably short text (grade 3), because 3 is already acceptable.
        """
        remarks: list[str] = []
        accuracy = self.accuracy.unwrap()
        completeness = self.completeness.unwrap()
        fluency = self.fluency.unwrap()
        conciseness = self.conciseness.unwrap()
        if accuracy < NarrativeAccuracy._MAX_VALUE:
            remarks.append(f"Accuracy grade {accuracy:g} of 1: every number, name and direction must match the facts.")
        if completeness < NarrativeCompleteness._MAX_VALUE:
            remarks.append(
                f"Completeness grade {completeness:g} of 2: mention every listed metric, aspect or restriction "
                "with its value."
            )
        if fluency < self._ACCEPTABLE_GRADE:
            remarks.append(
                f"Fluency grade {fluency:g} of 4: write plain prose in complete sentences, without lists, "
                "headings or labels."
            )
        if conciseness < self._ACCEPTABLE_GRADE:
            remarks.append(f"Conciseness grade {conciseness:g} of 4: the text is too long; shorten it.")
        return tuple(remarks)


__all__ = ("GradeVerdict",)
