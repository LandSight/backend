"""Tests for restriction constraints in the interpretation module."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING, cast
from uuid import uuid6

import pytest

from app.module.analysis.application.dto.response import (
    AnalysisEvaluationResponse,
    AppliedConstraintResponse,
    ConstraintExtensionResponse,
    EvaluationMetadataResponse,
    HierarchicalExtensionResponse,
)
from app.module.interpretation.domain.service import ConstraintExtractor, MetricClassifier
from app.module.interpretation.domain.value_object import (
    Aspect,
    ConstraintFinding,
    EvaluationBreakdown,
    InterpretationPolicy,
    SuitabilityVerdict,
)
from app.module.interpretation.infrastructure.gateway import AnalysisServiceImpl
from app.module.interpretation.infrastructure.llm import LlmPromptBuilder
from app.module.interpretation.infrastructure.llm.interpreter import LlmInterpreter
from app.module.shared.domain.error import ValidationError


if TYPE_CHECKING:
    from app.module.analysis.interface.internal.port import AnalysisInternalAPI


pytestmark = pytest.mark.anyio


_PROHIBITION = ConstraintFinding(
    kind="power_line_zone",
    effect="prohibit",
    factor=0.0,
    overlap_share=0.8,
    legal_basis="ПП РФ № 160",
    label="power line protection zone",
)
_PENALTY = ConstraintFinding(
    kind="cemetery_szz",
    effect="penalty",
    factor=0.7,
    overlap_share=1.0,
    zone_names=("Северное кладбище",),
    legal_basis="СанПиН 2.2.1/2.1.1.1200-03, п. 7.1.12",
    label="sanitary protection zone of a cemetery",
)


def _aspect() -> Aspect:
    return Aspect(
        key="relief",
        name="Relief",
        score=0.8,
        weight=1.0,
        contribution=0.8,
        points=8.0,
        max_points=10.0,
        metrics=(),
    )


def _breakdown(total: float, *constraints: ConstraintFinding) -> EvaluationBreakdown:
    return EvaluationBreakdown(
        total_score=total,
        scale_max=10.0,
        scenario="izhs",
        aspects=(_aspect(),),
        base_score=8.0,
        constraints=constraints,
    )


class TestConstraintFinding:
    """Findings carry a readable label and a valid effect."""

    @staticmethod
    def test_label_and_reduction() -> None:
        """The delivered label names the zone; the reduction is the lost share of the score."""
        assert _PENALTY.label == "sanitary protection zone of a cemetery"
        assert _PENALTY.score_reduction == pytest.approx(0.3)
        assert not _PENALTY.prohibits
        assert _PROHIBITION.prohibits

    @staticmethod
    def test_invalid_effect() -> None:
        """Only prohibitions and penalties exist."""
        with pytest.raises(ValidationError):
            replace(_PENALTY, effect="warning")


class TestVerdict:
    """A prohibition overrides the score thresholds."""

    @staticmethod
    def test_prohibited_verdict() -> None:
        """Any prohibiting zone makes the parcel unsuitable."""
        breakdown = _breakdown(0.0, _PROHIBITION)

        assert breakdown.prohibited
        assert breakdown.verdict is SuitabilityVerdict.PROHIBITED
        assert breakdown.aspects_score == 8.0

    @staticmethod
    def test_penalty_verdict_uses_the_lowered_score() -> None:
        """Penalties only lower the score the verdict is derived from."""
        assert _breakdown(5.6, _PENALTY).verdict is SuitabilityVerdict.MEDIUM

    @staticmethod
    def test_total_above_base() -> None:
        """Constraints never raise the score."""
        with pytest.raises(ValidationError):
            _breakdown(9.0)


class TestAttribution:
    """The lost points are split between the zones and add up to the loss."""

    @staticmethod
    def test_penalties_split_by_log_factor() -> None:
        """Multiplied penalties share the loss in proportion to -ln(factor), in any order."""
        a = replace(_PENALTY, factor=0.7)
        b = replace(_PENALTY, kind="roadside_strip", factor=0.9)
        total = 8.0 * 0.7 * 0.9

        forward = ConstraintExtractor.attribute(8.0, total, [a, b])
        backward = ConstraintExtractor.attribute(8.0, total, [b, a])

        assert sum(finding.points_lost for finding in forward) == pytest.approx(8.0 - total)
        assert forward[0].points_lost == pytest.approx(backward[1].points_lost)
        assert forward[0].points_lost / forward[1].points_lost == pytest.approx(math.log(0.7) / math.log(0.9))

    @staticmethod
    def test_prohibitions_take_the_whole_loss() -> None:
        """Prohibitions share the whole loss equally; penalties get nothing."""
        second = replace(_PROHIBITION, kind="cemetery")

        findings = ConstraintExtractor.attribute(8.0, 0.0, [_PROHIBITION, _PENALTY, second])

        assert [finding.points_lost for finding in findings] == [4.0, 0.0, 4.0]

    @staticmethod
    def test_no_loss() -> None:
        """Nothing lost, nothing attributed."""
        assert ConstraintExtractor.attribute(8.0, 8.0, [_PENALTY])[0].points_lost == 0.0
        assert ConstraintExtractor.attribute(8.0, 8.0, []) == ()

    @staticmethod
    def test_top_constraints_order_and_limit() -> None:
        """Prohibitions first, then by points lost, cut at the policy limit."""
        small = replace(_PENALTY, kind="roadside_strip", factor=0.9, points_lost=0.5)
        big = replace(_PENALTY, points_lost=2.0)
        prohibition = replace(_PROHIBITION, points_lost=0.0)
        breakdown = _breakdown(0.0, small, big, prohibition)

        top = ConstraintExtractor(InterpretationPolicy(constraint_limit=2)).top_constraints(breakdown)

        assert [finding.kind for finding in top] == ["power_line_zone", "cemetery_szz"]


class TestPrompts:
    """The restrictions get their own prompt; the summary only states their effect."""

    @staticmethod
    def test_summary_states_only_the_effect() -> None:
        """The summary gets the base score and the loss, not the zones."""
        breakdown = _breakdown(5.6, replace(_PENALTY, points_lost=2.4))
        prompt = LlmPromptBuilder().summary_prompt(breakdown, (_aspect(),), {}).unwrap()

        assert "Score of the aspects before restrictions: 8.00 of 10" in prompt
        assert "Restrictions took away 2.40 points (they are explained separately)." in prompt
        assert "sanitary protection zone of a cemetery" not in prompt
        assert "4. In one sentence, how many points the restrictions took away" in prompt

    @staticmethod
    def test_summary_prohibition_leads() -> None:
        """A prohibited parcel's summary opens with the prohibition."""
        prompt = LlmPromptBuilder().summary_prompt(_breakdown(0.0, _PROHIBITION), (_aspect(),), {}).unwrap()

        assert "unsuitable: building is barred by a restriction zone" in prompt
        assert "Building is prohibited by: power line protection zone; the total score is set to 0." in prompt
        assert "1. In one sentence, that a restriction makes the parcel unsuitable" in prompt

    @staticmethod
    def test_no_restrictions_when_clear() -> None:
        """A parcel without restrictions keeps the original prompt."""
        breakdown = EvaluationBreakdown(total_score=8.0, scale_max=10.0, scenario="izhs", aspects=(_aspect(),))
        prompt = LlmPromptBuilder().summary_prompt(breakdown, (_aspect(),), {}).unwrap()

        assert "restrictions" not in prompt.split("\n\n", 1)[1].lower()

    @staticmethod
    def test_constraints_facts() -> None:
        """Every listed zone has its share, effect, points and basis."""
        penalty = replace(_PENALTY, points_lost=2.4)
        breakdown = _breakdown(5.6, penalty)
        facts = LlmPromptBuilder().constraints_facts(breakdown, (penalty,))

        assert "Score of the aspects before restrictions: 8.00 of 10" in facts
        assert "Total score after restrictions: 5.60 of 10 (medium suitability)" in facts
        assert "The restrictions took away 2.40 points." in facts
        assert "This is the only restriction that applies." in facts
        assert (
            "- sanitary protection zone of a cemetery (Северное кладбище): covers 100% of the parcel; "
            "penalty: lowers the score by 30%; took away 2.40 points; basis: СанПиН 2.2.1/2.1.1.1200-03, п. 7.1.12"
        ) in facts

    @staticmethod
    def test_constraints_facts_state_the_unlisted_share() -> None:
        """When the list is cut, the facts say how much the listed zones account for."""
        big = replace(_PENALTY, points_lost=2.0)
        small = replace(_PENALTY, kind="roadside_strip", factor=0.95, points_lost=0.4)
        breakdown = _breakdown(5.6, big, small)

        facts = LlmPromptBuilder().constraints_facts(breakdown, (big,))

        assert "2 restrictions apply; the 1 listed below account for 2.00 of the 2.40 points." in facts
        assert "roadside strip" not in facts

    @staticmethod
    def test_constraints_prompt_prohibition() -> None:
        """A prohibition leads the restrictions explanation; outweighed penalties are flagged."""
        prohibition = replace(_PROHIBITION, points_lost=8.0)
        breakdown = _breakdown(0.0, prohibition, _PENALTY)

        prompt = LlmPromptBuilder().constraints_prompt(breakdown, (prohibition, _PENALTY)).unwrap()

        assert "prohibition: bars the scenario and sets the total score to 0; took away 8.00 points" in prompt
        assert "so the penalties take away no points" in prompt
        assert "1. Which restriction prohibits the scenario" in prompt

    @staticmethod
    def test_tiny_overlap_is_not_zero_percent() -> None:
        """A sliver of overlap is not reported as 0%."""
        sliver = replace(_PENALTY, overlap_share=0.002, points_lost=0.1)
        facts = LlmPromptBuilder().constraints_facts(_breakdown(7.9, sliver), (sliver,))

        assert "covers less than 1% of the parcel" in facts

    @staticmethod
    def test_fallback_states_the_prohibition() -> None:
        """Without the model, a prohibition still reaches the reader."""
        text = LlmInterpreter.summary_fallback(_breakdown(0.0, _PROHIBITION))

        assert text.startswith("The parcel is unsuitable")
        assert "power line protection zone" in text
        assert LlmInterpreter.summary_fallback(_breakdown(5.6, _PENALTY)) == LlmInterpreter.summary_fallback()


class FakeAnalysisAPI:
    """Returns a fixed evaluation."""

    def __init__(self, response: AnalysisEvaluationResponse) -> None:
        self._response = response

    async def get_analysis_evaluation(self, input_data: object) -> AnalysisEvaluationResponse:
        """Return the fixed evaluation."""
        return self._response


class TestGateway:
    """The analysis gateway reads the constraint extension."""

    @staticmethod
    async def test_constraint_extension_is_read() -> None:
        """Base score and applied constraints reach the breakdown."""
        response = AnalysisEvaluationResponse(
            scenario="izhs",
            engine="baseline",
            model_version="v2.0",
            total_score=0.0,
            scale_max=10.0,
            metadata=EvaluationMetadataResponse(evaluated_at=None, parcel_id="parcel-1"),
            extensions={
                "hierarchical": HierarchicalExtensionResponse(clusters=()),
                "constraint": ConstraintExtensionResponse(
                    base_score=7.4,
                    prohibited=True,
                    applied_constraints=(
                        AppliedConstraintResponse(
                            kind="protected_area",
                            effect="prohibit",
                            factor=0.0,
                            overlap_share=1.0,
                            overlap_area_m2=1200.0,
                            zone_names=("Линдуловская роща",),
                            legal_basis="33-ФЗ",
                            label="protected natural area",
                        ),
                        AppliedConstraintResponse(
                            kind="new_zone_kind",
                            effect="penalty",
                            factor=0.9,
                            overlap_share=1.0,
                            overlap_area_m2=800.0,
                        ),
                    ),
                ),
            },
        )
        service = AnalysisServiceImpl(
            cast("AnalysisInternalAPI", FakeAnalysisAPI(response)),
            MetricClassifier(),
            ConstraintExtractor(),
        )

        breakdown = await service.read(analysis_id=uuid6(), current_user_id=uuid6())

        assert breakdown.base_score == 7.4
        assert breakdown.verdict is SuitabilityVerdict.PROHIBITED
        assert breakdown.constraints[0].zone_names == ("Линдуловская роща",)
        # The label delivered by the restriction module is kept as is.
        assert breakdown.constraints[0].label == "protected natural area"
        # An unknown kind without a label degrades to its key with spaces.
        assert breakdown.constraints[1].label == "new zone kind"
        assert breakdown.constraints[0].points_lost == pytest.approx(7.4)
        assert breakdown.constraints_loss == pytest.approx(7.4)
