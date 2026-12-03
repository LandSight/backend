"""Tests for the constraint evaluator, the constraint policy and applying constraints to a score."""

from __future__ import annotations

from typing import Literal
from uuid import uuid6

import pytest

from app.module.analysis.domain.entity import AnalysisEvaluation
from app.module.analysis.domain.value_object.analysis import AnalysisId, AnalysisType
from app.module.analysis.domain.value_object.constraint import AppliedConstraint, ConstraintEffect
from app.module.analysis.domain.value_object.evaluation import (
    AnalysisEvaluationId,
    AnalysisKey,
    AnalysisScore,
    ClusterScore,
    Contribution,
    MetricContribution,
    NormalizedScore,
    Weight,
)
from app.module.analysis.domain.value_object.restriction import RestrictionHit
from app.module.analysis.infrastructure.constrainer import PolicyConstraintEvaluator
from app.module.analysis.infrastructure.constrainer.config import (
    ConstraintProfileConfig,
    ConstraintRuleConfig,
    ConstraintsConfig,
    load_constraints_config,
)
from app.module.restriction.domain.value_object import RestrictionKind
from app.module.shared.domain.error import InvariantViolationError
from app.module.shared.domain.value_object import Area, Share


def _rule(
    effect: Literal["prohibit", "penalty"], *, min_share: float = 0.0, penalty: float | None = None, scale: bool = False
) -> ConstraintRuleConfig:
    return ConstraintRuleConfig(effect=effect, min_share=min_share, penalty=penalty, scale_by_share=scale)


def _hit(kind: str, share: float) -> RestrictionHit:
    return RestrictionHit(kind=kind, overlap_area=Area(share * 1000), overlap_share=Share(share), legal_basis="basis")


def _evaluator() -> PolicyConstraintEvaluator:
    rules = {
        "power_line_zone": _rule("prohibit", min_share=0.5, penalty=0.6, scale=True),
        "protected_area": _rule("prohibit"),
        "military": _rule("prohibit", min_share=0.3),
        "cemetery_szz": _rule("penalty", penalty=0.3),
        "landfill_szz": _rule("penalty", penalty=0.5),
        "shore_strip": _rule("penalty", penalty=0.3, scale=True),
    }
    return PolicyConstraintEvaluator(
        ConstraintsConfig(profiles={AnalysisType.IZHS: ConstraintProfileConfig(constraints=rules)})
    )


def _apply(base: float, hits: list[RestrictionHit]) -> tuple[AnalysisScore, tuple[AppliedConstraint, ...]]:
    """Evaluate the hits and apply them to an evaluation scored ``base``, as the pipeline does."""
    applied = _evaluator().evaluate(AnalysisType.IZHS, hits)
    evaluation = _evaluation(base, base)
    evaluation.apply_constraints(applied)
    return evaluation.total_score, applied


class TestConstraintEvaluator:
    """Restriction hits become prohibitions and penalties."""

    @staticmethod
    def test_no_hits_keeps_the_score() -> None:
        """Without restriction zones the total equals the multi-criteria score."""
        total, applied = _apply(7.5, [])

        assert total.unwrap() == 7.5
        assert applied == ()

    @staticmethod
    def test_prohibition_zeroes_the_score() -> None:
        """A prohibiting zone sets the total to 0 whatever the breakdown."""
        total, applied = _apply(9.1, [_hit("protected_area", 0.2)])

        assert total.unwrap() == 0.0
        assert [(c.kind, c.effect, c.factor) for c in applied] == [("protected_area", ConstraintEffect.PROHIBIT, 0.0)]

    @staticmethod
    def test_partial_overlap_falls_back_to_scaled_penalty() -> None:
        """Below min_share a covered corner only shrinks the buildable area."""
        total, applied = _apply(8.0, [_hit("power_line_zone", 0.25)])

        assert applied[0].effect is ConstraintEffect.PENALTY
        assert applied[0].factor == pytest.approx(1 - 0.6 * 0.25)
        assert total.unwrap() == pytest.approx(8.0 * 0.85)

    @staticmethod
    def test_partial_overlap_without_penalty_has_no_effect() -> None:
        """A prohibition below its share and without a fallback penalty changes nothing."""
        total, applied = _apply(6.0, [_hit("military", 0.1)])

        assert total.unwrap() == 6.0
        assert applied == ()

    @staticmethod
    def test_penalties_multiply() -> None:
        """Nuisance buffers apply in full and compound."""
        total, applied = _apply(
            8.0,
            [_hit("cemetery_szz", 0.1), _hit("landfill_szz", 1.0)],
        )

        assert total.unwrap() == pytest.approx(8.0 * 0.7 * 0.5)
        assert [constraint.kind for constraint in applied] == ["landfill_szz", "cemetery_szz"]

    @staticmethod
    def test_prohibitions_are_listed_first() -> None:
        """Prohibitions lead the list, then penalties from the strongest."""
        _, applied = _apply(
            8.0,
            [_hit("cemetery_szz", 1.0), _hit("protected_area", 1.0), _hit("landfill_szz", 1.0)],
        )

        assert [constraint.kind for constraint in applied] == ["protected_area", "landfill_szz", "cemetery_szz"]

    @staticmethod
    def test_unknown_kind_is_ignored() -> None:
        """A zone kind without a rule has no effect."""
        total, applied = _apply(5.0, [_hit("unknown_zone", 1.0)])

        assert total.unwrap() == 5.0
        assert applied == ()

    @staticmethod
    def test_negligible_scaled_penalty_is_dropped() -> None:
        """A sliver of a strip does not show up as a constraint."""
        _, applied = _apply(5.0, [_hit("shore_strip", 0.001)])

        assert applied == ()


class TestConstraintRuleConfig:
    """The constraint policy schema rejects inconsistent rules."""

    @staticmethod
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"effect": "penalty"},
            {"effect": "penalty", "penalty": 0.2, "min_share": 0.5},
            {"effect": "prohibit", "scale_by_share": True},
            {"effect": "prohibit", "penalty": 1.0},
        ],
    )
    def test_invalid_rules(kwargs: dict[str, object]) -> None:
        """Penalties need a value, min_share is for prohibitions, scaling needs a penalty."""
        with pytest.raises(ValueError, match=r"."):
            ConstraintRuleConfig.model_validate(kwargs)


class TestPackagedPolicy:
    """The IZHS profile has a policy for exactly the zone kinds the restriction module reports."""

    @staticmethod
    def test_policy_covers_every_restriction_kind() -> None:
        """No zone kind silently goes unscored, and no rule names an unknown kind."""
        constraints = load_constraints_config().profiles[AnalysisType.IZHS].constraints

        assert set(constraints) == {kind.value for kind in RestrictionKind}

    @staticmethod
    @pytest.mark.parametrize("kind", ["protected_area", "cemetery", "military", "airfield"])
    def test_barred_sites_prohibit(kind: str) -> None:
        """Building inside these sites is barred."""
        rule = load_constraints_config().profiles[AnalysisType.IZHS].constraints[kind]

        assert rule.effect == "prohibit"


def _cluster() -> ClusterScore:
    return ClusterScore(
        key=AnalysisKey("relief"),
        score=NormalizedScore(0.5),
        weight=Weight(1.0),
        contribution=Contribution(0.5),
        subclusters=(),
        metrics=(
            MetricContribution(
                key=AnalysisKey("mean_slope"),
                raw_value=3.0,
                normalized_value=NormalizedScore(0.5),
                weight=Weight(1.0),
                contribution=Contribution(0.5),
                unit="deg",
            ),
        ),
    )


def _evaluation(total: float, base: float, *constraints: AppliedConstraint) -> AnalysisEvaluation:
    return AnalysisEvaluation(
        id=AnalysisEvaluationId(uuid6()),
        analysis_id=AnalysisId(uuid6()),
        analysis_type=AnalysisType.IZHS,
        model_version="v2.0",
        total_score=AnalysisScore(total),
        clusters=(_cluster(),),
        base_score=AnalysisScore(base),
        applied_constraints=constraints,
    )


class TestEvaluationInvariants:
    """An evaluation keeps the constraints consistent with its scores."""

    @staticmethod
    def test_constraints_cannot_raise_the_score() -> None:
        """The total never exceeds the base score."""
        with pytest.raises(InvariantViolationError):
            _evaluation(6.0, 5.0)

    @staticmethod
    def test_prohibited_evaluation_scores_zero() -> None:
        """A prohibition with a non-zero total is inconsistent."""
        prohibition = AppliedConstraint(
            kind="protected_area",
            effect=ConstraintEffect.PROHIBIT,
            factor=0.0,
            overlap_share=Share(1.0),
            overlap_area=Area(1000.0),
        )

        with pytest.raises(InvariantViolationError):
            _evaluation(3.0, 5.0, prohibition)
        assert _evaluation(0.0, 5.0, prohibition).prohibited

    @staticmethod
    def test_base_score_defaults_to_total() -> None:
        """Evaluations stored before constraints existed read back with base equal to total."""
        evaluation = AnalysisEvaluation(
            id=AnalysisEvaluationId(uuid6()),
            analysis_id=AnalysisId(uuid6()),
            analysis_type=AnalysisType.IZHS,
            model_version="v1.1",
            total_score=AnalysisScore(6.4),
            clusters=(_cluster(),),
        )

        assert evaluation.base_score == evaluation.total_score
        assert not evaluation.prohibited
