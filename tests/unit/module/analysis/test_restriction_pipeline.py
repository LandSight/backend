"""Tests for the restriction phase of the analysis pipeline."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid6

import pytest

from app.module.analysis.application.dto.command import CollectRestrictionsCommand, ScoreAnalysisCommand
from app.module.analysis.application.use_case import CollectRestrictionsUseCase, ScoreAnalysisUseCase
from app.module.analysis.domain.entity import Analysis, AnalysisEvaluation
from app.module.analysis.domain.event import AnalysisDeletedEvent
from app.module.analysis.domain.value_object.analysis import (
    AnalysisId,
    AnalysisName,
    AnalysisStage,
    AnalysisStatus,
    AnalysisType,
    ParcelId,
)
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
from app.module.analysis.domain.value_object.metric import AnalysisMetricRef, MetricType
from app.module.analysis.domain.value_object.restriction import RestrictionCheck, RestrictionCheckRef, RestrictionHit
from app.module.shared.domain.value_object import Area, Share


if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.module.analysis.application.port import (
        AnalysisRepository,
        AnalysisScorer,
        ConstraintEvaluator,
        InterpretationService,
        MetricsService,
        RestrictionService,
    )
    from app.module.shared.application.port import UnitOfWork


pytestmark = pytest.mark.anyio


def _analysis(stage: AnalysisStage = AnalysisStage.METRICS) -> Analysis:
    return Analysis(
        id=AnalysisId(uuid6()),
        parcel_id=ParcelId(uuid6()),
        name=AnalysisName("Plot analysis"),
        status=AnalysisStatus.RUNNING,
        stage=stage,
    )


class FakeRepository:
    """Keeps one analysis and its restriction check in memory."""

    def __init__(self, analysis: Analysis, restriction_check: RestrictionCheckRef | None = None) -> None:
        self.analysis = analysis
        self.restriction_check = restriction_check
        self.evaluation: AnalysisEvaluation | None = None

    async def get(self, analysis_id: AnalysisId) -> Analysis | None:
        """Return the analysis."""
        return self.analysis

    async def save(self, analysis: Analysis) -> Analysis:
        """Keep the analysis."""
        self.analysis = analysis
        return analysis

    async def save_restriction_check(self, analysis_id: AnalysisId, ref: RestrictionCheckRef) -> None:
        """Keep the restriction check."""
        self.restriction_check = ref

    async def get_restriction_check(self, analysis_id: AnalysisId) -> RestrictionCheckRef | None:
        """Return the restriction check."""
        return self.restriction_check

    async def get_metrics(self, analysis_id: AnalysisId) -> list[AnalysisMetricRef]:
        """No metric references."""
        return []

    async def save_evaluation(self, evaluation: AnalysisEvaluation) -> None:
        """Keep the evaluation."""
        self.evaluation = evaluation


class FakeUnitOfWork:
    """Counts commits and rollbacks."""

    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        """Count a commit."""
        self.commits += 1

    async def rollback(self) -> None:
        """Count a rollback."""
        self.rollbacks += 1


class FakeRestrictionService:
    """Returns a fixed check, or fails."""

    def __init__(self, *, fail: bool = False) -> None:
        self.check_id = uuid6()
        self.get_calls = 0
        self._fail = fail

    async def calculate(self, parcel_id: UUID, user_id: UUID) -> RestrictionCheckRef:
        """Return the check reference or fail."""
        if self._fail:
            message = "restriction module is down"
            raise RuntimeError(message)
        return RestrictionCheckRef(check_id=self.check_id)

    async def get(self, ref: RestrictionCheckRef, user_id: UUID) -> RestrictionCheck:
        """Return a check with one hit."""
        self.get_calls += 1
        return RestrictionCheck(
            ref=ref,
            hits=(RestrictionHit(kind="wetland", overlap_area=Area(100.0), overlap_share=Share(0.1)),),
        )


class TestCollectRestrictions:
    """The restriction check is recorded apart from the metrics."""

    @staticmethod
    async def test_records_the_check() -> None:
        """The check reference is stored for the analysis."""
        repository = FakeRepository(_analysis())
        service = FakeRestrictionService()
        use_case = CollectRestrictionsUseCase(
            cast("AnalysisRepository", repository),
            cast("RestrictionService", service),
            cast("UnitOfWork", FakeUnitOfWork()),
        )

        await use_case(CollectRestrictionsCommand(analysis_id=repository.analysis.id.unwrap(), current_user_id=uuid6()))

        assert repository.restriction_check == RestrictionCheckRef(check_id=service.check_id)

    @staticmethod
    async def test_failure_fails_the_analysis() -> None:
        """A failed check stops the pipeline with a user-safe reason."""
        repository = FakeRepository(_analysis())
        unit_of_work = FakeUnitOfWork()
        use_case = CollectRestrictionsUseCase(
            cast("AnalysisRepository", repository),
            cast("RestrictionService", FakeRestrictionService(fail=True)),
            cast("UnitOfWork", unit_of_work),
        )

        with pytest.raises(RuntimeError):
            await use_case(
                CollectRestrictionsCommand(analysis_id=repository.analysis.id.unwrap(), current_user_id=uuid6())
            )

        assert repository.analysis.status is AnalysisStatus.FAILED
        assert repository.analysis.status_reason is not None
        assert "restrictions" in repository.analysis.status_reason.unwrap()
        assert unit_of_work.rollbacks == 1


def _evaluation(analysis_id: AnalysisId) -> AnalysisEvaluation:
    metric = MetricContribution(
        key=AnalysisKey("mean_slope"),
        raw_value=3.0,
        normalized_value=NormalizedScore(0.5),
        weight=Weight(1.0),
        contribution=Contribution(0.5),
        unit="deg",
    )
    cluster = ClusterScore(
        key=AnalysisKey("relief"),
        score=NormalizedScore(0.5),
        weight=Weight(1.0),
        contribution=Contribution(0.5),
        subclusters=(),
        metrics=(metric,),
    )
    return AnalysisEvaluation(
        id=AnalysisEvaluationId(uuid6()),
        analysis_id=analysis_id,
        analysis_type=AnalysisType.IZHS,
        model_version="v2.0",
        total_score=AnalysisScore(5.0),
        clusters=(cluster,),
    )


class FakeScorer:
    """Scores the metrics only, at a fixed 5.0."""

    def evaluate(self, analysis_id: UUID, metrics: object, analysis_type: object, engine: object) -> AnalysisEvaluation:
        """Return a fixed evaluation."""
        return _evaluation(AnalysisId(analysis_id))


class FakeConstraintEvaluator:
    """Records the hits it was given and halves the score for each."""

    def __init__(self) -> None:
        self.hits: Sequence[RestrictionHit] | None = None

    def evaluate(self, analysis_type: object, hits: Sequence[RestrictionHit]) -> tuple[AppliedConstraint, ...]:
        """Return a 50% penalty per hit."""
        self.hits = hits
        return tuple(
            AppliedConstraint(
                kind=hit.kind,
                effect=ConstraintEffect.PENALTY,
                factor=0.5,
                overlap_share=hit.overlap_share,
                overlap_area=hit.overlap_area,
            )
            for hit in hits
        )


class FakeMetricsService:
    """Returns no metrics."""

    async def get_metrics(self, parcel_id: UUID, refs: list[AnalysisMetricRef], user_id: UUID) -> list[object]:
        """No metric values."""
        return []


class FakeInterpretationService:
    """Accepts the report start."""

    async def start(self, analysis_id: UUID, current_user_id: UUID) -> None:
        """Do nothing."""


async def _score(
    restriction_check: RestrictionCheckRef | None,
) -> tuple[FakeRepository, FakeConstraintEvaluator, FakeRestrictionService]:
    repository = FakeRepository(_analysis(AnalysisStage.SCORING), restriction_check)
    constraints = FakeConstraintEvaluator()
    service = FakeRestrictionService()
    use_case = ScoreAnalysisUseCase(
        cast("AnalysisRepository", repository),
        cast("MetricsService", FakeMetricsService()),
        cast("AnalysisScorer", FakeScorer()),
        cast("UnitOfWork", FakeUnitOfWork()),
        cast("InterpretationService", FakeInterpretationService()),
        cast("RestrictionService", service),
        cast("ConstraintEvaluator", constraints),
    )
    await use_case(ScoreAnalysisCommand(analysis_id=repository.analysis.id.unwrap(), current_user_id=uuid6()))
    return repository, constraints, service


class TestScoreWithRestrictions:
    """Constraints are applied to the scorer's result as a separate level."""

    @staticmethod
    async def test_constraints_lower_the_scorer_result() -> None:
        """The check's hits go to the constraint evaluator, not the scorer, and lower its score."""
        repository, constraints, service = await _score(RestrictionCheckRef(check_id=uuid6()))

        assert service.get_calls == 1
        assert [hit.kind for hit in constraints.hits or []] == ["wetland"]
        assert repository.evaluation is not None
        assert repository.evaluation.base_score.unwrap() == 5.0
        assert repository.evaluation.total_score.unwrap() == 2.5
        assert repository.analysis.score is not None
        assert repository.analysis.score.unwrap() == 2.5

    @staticmethod
    async def test_analysis_without_check() -> None:
        """An analysis started before restrictions existed keeps the scorer's result."""
        repository, constraints, service = await _score(None)

        assert service.get_calls == 0
        assert constraints.hits is None
        assert repository.evaluation is not None
        assert repository.evaluation.total_score.unwrap() == 5.0


class TestAnalysisDeletedEvent:
    """The deleted event carries the restriction check apart from the metrics."""

    @staticmethod
    @pytest.mark.parametrize("restriction_check", [None, RestrictionCheckRef(check_id=uuid6())])
    def test_round_trip(restriction_check: RestrictionCheckRef | None) -> None:
        """The event survives serialization with and without a restriction check."""
        event = AnalysisDeletedEvent(
            analysis_id=AnalysisId(uuid6()),
            metrics=(AnalysisMetricRef(metric_type=MetricType.CLIMATE, metric_id=uuid6()),),
            current_user_id=uuid6(),
            restriction_check=restriction_check,
        )

        assert AnalysisDeletedEvent.from_payload(event.to_payload()) == event
