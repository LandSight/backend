"""Tests for the interpretation use cases."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid6

import pytest

from app.module.interpretation.application.dto.command import (
    CancelInterpretationCommand,
    GenerateInterpretationCommand,
    GetInterpretationCommand,
)
from app.module.interpretation.application.error import (
    InterpretationGenerationError,
    InterpretationNotAvailableError,
)
from app.module.interpretation.application.port import (
    AnalysisService,
    GenerationProgress,
    InterpretationRepository,
    Interpreter,
)
from app.module.interpretation.application.service import ReportAssembler
from app.module.interpretation.application.use_case import (
    CancelInterpretationUseCase,
    GenerateInterpretationUseCase,
    GetInterpretationUseCase,
    StartInterpretationUseCase,
)
from app.module.interpretation.domain.entity import Interpretation
from app.module.interpretation.domain.event import INTERPRETATION_STARTED_EVENT
from app.module.interpretation.domain.service import AspectExtractor, ConstraintExtractor
from app.module.interpretation.domain.value_object import (
    Aspect,
    AspectExplanation,
    AspectMetric,
    EvaluationBreakdown,
    InterpretationId,
    InterpretationStatus,
    MetricRole,
    SuitabilityVerdict,
)
from app.module.shared.application.error import ApplicationError
from app.module.shared.application.port import EventPublisher, UnitOfWork


if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from app.module.interpretation.application.dto.response import InterpretationResultResponse


pytestmark = pytest.mark.anyio


def _uuid() -> UUID:
    return uuid6()


def _breakdown() -> EvaluationBreakdown:
    metric = AspectMetric(
        key="mean_slope",
        label="Mean slope",
        raw_value=6.2,
        normalized_value=0.85,
        weight=0.25,
        contribution=0.21,
        unit="deg",
        role=MetricRole.STRONG,
    )
    aspect = Aspect(
        key="relief",
        name="Relief",
        score=0.81,
        weight=0.2,
        contribution=0.162,
        points=1.62,
        max_points=2.0,
        metrics=(metric,),
    )
    return EvaluationBreakdown(
        total_score=7.2,
        scale_max=10.0,
        scenario="izhs",
        aspects=(aspect,),
        scenario_description="Plot for individual housing",
    )


def _interpretation(
    analysis_id: UUID,
    summary: str = "stored",
    explanations: dict[str, str] | None = None,
    constraints_explanation: str = "",
) -> Interpretation:
    texts = explanations if explanations is not None else {"relief": "explanation"}
    return Interpretation(
        id=InterpretationId(_uuid()),
        analysis_id=analysis_id,
        model="test-model",
        summary=summary,
        explanations=tuple(AspectExplanation(key=key, text=text) for key, text in texts.items()),
        constraints_explanation=constraints_explanation,
    )


class FakeRepository(InterpretationRepository):
    """In-memory report repository double."""

    def __init__(self) -> None:
        self.stored: dict[UUID, Interpretation] = {}
        self.progress: list[tuple[int, int]] = []

    async def get(self, analysis_id: UUID) -> Interpretation | None:
        """Return the stored report, if any."""
        return self.stored.get(analysis_id)

    async def save(self, interpretation: Interpretation) -> Interpretation:
        """Store the entity and return it, like the real repository."""
        self.stored[interpretation.analysis_id] = interpretation
        return interpretation

    async def update_progress(self, analysis_id: UUID, attempt_id: UUID, done: int, total: int) -> bool:
        """Record the progress while the attempt owns the report, like the conditional update."""
        if not self._owned(analysis_id, attempt_id):
            return False
        self.progress.append((done, total))
        return True

    async def complete_attempt(self, interpretation: Interpretation) -> bool:
        """Store the result only while its attempt owns the report."""
        if interpretation.attempt_id is None or not self._owned(interpretation.analysis_id, interpretation.attempt_id):
            return False
        self.stored[interpretation.analysis_id] = interpretation
        return True

    def _owned(self, analysis_id: UUID, attempt_id: UUID) -> bool:
        report = self.stored.get(analysis_id)
        return report is not None and report.status is InterpretationStatus.RUNNING and report.attempt_id == attempt_id

    async def delete(self, analysis_id: UUID) -> None:
        """Remove the report."""
        self.stored.pop(analysis_id, None)


class FakeEvaluationReader(AnalysisService):
    """Returns a fixed breakdown and counts the calls."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls = 0
        self._error = error

    async def read(self, analysis_id: UUID, current_user_id: UUID) -> EvaluationBreakdown:
        """Count the call and optionally fail."""
        self.calls += 1
        if self._error is not None:
            raise self._error
        return _breakdown()


class FakeInterpreter(Interpreter):
    """Returns a fixed report and counts the calls."""

    def __init__(
        self,
        summary: str = "summary",
        explanations: dict[str, str] | None = None,
        during: Callable[[], object] | None = None,
    ) -> None:
        self.summary = summary
        self.explanations = explanations
        self.calls = 0
        self._during = during

    async def explain(
        self,
        analysis_id: UUID,
        breakdown: EvaluationBreakdown,
        progress: GenerationProgress,
    ) -> Interpretation:
        """Report one text, run the ``during`` hook, report the end and return a fixed interpretation."""
        self.calls += 1
        await progress.report(0, 1)
        if self._during is not None:
            self._during()
        await progress.report(1, 1)
        return _interpretation(analysis_id, self.summary, self.explanations, "restrictions")


class FakeEventPublisher(EventPublisher):
    """Records the published events."""

    def __init__(self) -> None:
        self.events: list[tuple[str, Mapping[str, object]]] = []

    async def publish(self, event_type: str, payload: Mapping[str, object]) -> None:
        """Record the event."""
        self.events.append((event_type, payload))


class FakeUnitOfWork(UnitOfWork):
    """Records commits and rollbacks."""

    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        """See :meth:`UnitOfWork.commit`."""
        self.commits += 1

    async def rollback(self) -> None:
        """See :meth:`UnitOfWork.rollback`."""
        self.rollbacks += 1


def _ordered_report(analysis_id: UUID) -> Interpretation:
    """Return an ordered placeholder row, as created by the start use case."""
    return Interpretation(
        id=InterpretationId(_uuid()),
        analysis_id=analysis_id,
        model="",
        summary="",
        status=InterpretationStatus.ORDERED,
    )


def _generate_case(
    reader: object,
    repository: object,
    interpreter: Interpreter,
    unit_of_work: FakeUnitOfWork | None = None,
) -> tuple[GenerateInterpretationUseCase, FakeUnitOfWork]:
    uow = unit_of_work if unit_of_work is not None else FakeUnitOfWork()
    return (
        GenerateInterpretationUseCase(
            cast("InterpretationRepository", repository),
            cast("AnalysisService", reader),
            interpreter,
            uow,
        ),
        uow,
    )


def _get_case(reader: object, repository: object) -> GetInterpretationUseCase:
    return GetInterpretationUseCase(
        cast("InterpretationRepository", repository),
        cast("AnalysisService", reader),
        ReportAssembler(AspectExtractor(), ConstraintExtractor()),
    )


class TestStartInterpretationUseCase:
    """Starting creates the ordered placeholder and publishes the event."""

    @staticmethod
    async def test_creates_ordered_placeholder() -> None:
        """A fresh analysis gets an ordered report row and a started event."""
        repository = FakeRepository()
        events = FakeEventPublisher()
        use_case = StartInterpretationUseCase(cast("InterpretationRepository", repository), events)
        analysis_id = _uuid()

        result = await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        stored = repository.stored[analysis_id]
        assert stored.status == InterpretationStatus.ORDERED
        assert stored.model == ""
        assert stored.summary == ""
        assert result.status == InterpretationStatus.ORDERED
        assert [event_type for event_type, _ in events.events] == [INTERPRETATION_STARTED_EVENT]

    @staticmethod
    async def test_resets_existing_report() -> None:
        """Regeneration resets a stored report in place, keeping its identity."""
        repository = FakeRepository()
        analysis_id = _uuid()
        existing = _interpretation(analysis_id, "old")
        repository.stored[analysis_id] = existing
        use_case = StartInterpretationUseCase(cast("InterpretationRepository", repository), FakeEventPublisher())

        result = await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        stored = repository.stored[analysis_id]
        assert stored.id == existing.id
        assert stored.status == InterpretationStatus.ORDERED
        assert stored.summary == ""
        assert result.status == InterpretationStatus.ORDERED


class TestGenerateInterpretationUseCase:
    """Generation reads the evaluation, generates and stores the report."""

    @staticmethod
    async def test_generates_and_saves() -> None:
        """The interpreter result is persisted."""
        reader = FakeEvaluationReader()
        repository = FakeRepository()
        interpreter = FakeInterpreter("summary", {"relief": "aspect"})
        use_case, uow = _generate_case(reader, repository, interpreter)

        await use_case(GenerateInterpretationCommand(analysis_id=_uuid(), current_user_id=_uuid()))

        assert interpreter.calls == 1
        assert reader.calls == 1
        assert len(repository.stored) == 1
        stored = next(iter(repository.stored.values()))
        assert stored.status == InterpretationStatus.COMPLETED
        assert stored.summary == "summary"
        assert stored.explanation_for("relief") == "aspect"
        assert stored.constraints_explanation == "restrictions"
        assert repository.progress == [(0, 1), (1, 1)]
        # The running and completed transitions are committed separately.
        assert uow.commits >= 2

    @staticmethod
    async def test_regenerates_ordered_report() -> None:
        """An ordered report is regenerated in place, keeping its identity."""
        reader = FakeEvaluationReader()
        repository = FakeRepository()
        analysis_id = _uuid()
        existing = _ordered_report(analysis_id)
        repository.stored[analysis_id] = existing
        interpreter = FakeInterpreter("summary")
        use_case, _ = _generate_case(reader, repository, interpreter)

        await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        assert interpreter.calls == 1
        assert reader.calls == 1
        stored = repository.stored[analysis_id]
        assert stored.id == existing.id
        assert stored.status == InterpretationStatus.COMPLETED

    @staticmethod
    async def test_skips_completed_report() -> None:
        """A stray duplicate task does not clobber an already generated report."""
        reader = FakeEvaluationReader()
        repository = FakeRepository()
        analysis_id = _uuid()
        repository.stored[analysis_id] = _interpretation(analysis_id, "cached")
        interpreter = FakeInterpreter("summary")
        use_case, uow = _generate_case(reader, repository, interpreter)

        await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        assert interpreter.calls == 0
        # A skipped generation does not even read the evaluation.
        assert reader.calls == 0
        assert repository.stored[analysis_id].summary == "cached"
        assert uow.commits == 1

    @staticmethod
    async def test_marks_failed_on_error() -> None:
        """A generation failure transitions the report to FAILED, like the analysis pipeline."""
        reader = FakeEvaluationReader(error=RuntimeError("boom"))
        repository = FakeRepository()
        analysis_id = _uuid()
        repository.stored[analysis_id] = _ordered_report(analysis_id)
        interpreter = FakeInterpreter("summary")
        use_case, uow = _generate_case(reader, repository, interpreter)

        with pytest.raises(RuntimeError):
            await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        assert repository.stored[analysis_id].status == InterpretationStatus.FAILED
        assert uow.rollbacks == 1


class TestCancellation:
    """A cancelled, regenerated or deleted report stops the attempt and keeps no result."""

    @staticmethod
    async def test_cancelled_while_running_is_discarded() -> None:
        """The attempt stops at its next report; the cancelled report keeps no text."""
        repository = FakeRepository()
        analysis_id = _uuid()
        repository.stored[analysis_id] = _ordered_report(analysis_id)
        interpreter = FakeInterpreter("summary", during=repository.stored[analysis_id].cancel)
        use_case, uow = _generate_case(FakeEvaluationReader(), repository, interpreter)

        await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        stored = repository.stored[analysis_id]
        assert stored.status is InterpretationStatus.CANCELLED
        assert stored.summary == ""
        assert repository.progress == [(0, 1)]
        assert uow.rollbacks == 1

    @staticmethod
    async def test_deleted_while_running_is_not_resurrected() -> None:
        """A report deleted with its analysis is not inserted again."""
        repository = FakeRepository()
        analysis_id = _uuid()
        repository.stored[analysis_id] = _ordered_report(analysis_id)
        interpreter = FakeInterpreter("summary", during=lambda: repository.stored.pop(analysis_id))
        use_case, _ = _generate_case(FakeEvaluationReader(), repository, interpreter)

        await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        assert analysis_id not in repository.stored

    @staticmethod
    async def test_regenerated_while_running_keeps_the_new_attempt() -> None:
        """A stale attempt neither overwrites nor fails the report of a newer one."""
        repository = FakeRepository()
        analysis_id = _uuid()
        repository.stored[analysis_id] = _ordered_report(analysis_id)
        newer = _uuid()

        def regenerate() -> None:
            report = repository.stored[analysis_id]
            report.cancel()
            report.reset_to_ordered()
            report.mark_running(newer)

        use_case, _ = _generate_case(FakeEvaluationReader(), repository, FakeInterpreter("stale", during=regenerate))

        await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        stored = repository.stored[analysis_id]
        assert stored.status is InterpretationStatus.RUNNING
        assert stored.attempt_id == newer
        assert stored.summary == ""

    @staticmethod
    async def test_cancelled_while_queued_is_skipped() -> None:
        """A task picked up after the cancellation does not generate anything."""
        repository = FakeRepository()
        analysis_id = _uuid()
        report = _ordered_report(analysis_id)
        report.cancel()
        repository.stored[analysis_id] = report
        interpreter = FakeInterpreter()
        use_case, _ = _generate_case(FakeEvaluationReader(), repository, interpreter)

        await use_case(GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid()))

        assert interpreter.calls == 0
        assert repository.stored[analysis_id].status is InterpretationStatus.CANCELLED


class TestCancelInterpretationUseCase:
    """Cancelling marks an unfinished report cancelled and leaves a finished one alone."""

    @staticmethod
    def _case(repository: FakeRepository) -> CancelInterpretationUseCase:
        return CancelInterpretationUseCase(
            cast("InterpretationRepository", repository),
            cast("AnalysisService", FakeEvaluationReader()),
        )

    @staticmethod
    async def test_cancels_running_report() -> None:
        """A running report is cancelled and loses its attempt."""
        repository = FakeRepository()
        analysis_id = _uuid()
        report = _ordered_report(analysis_id)
        report.mark_running(_uuid())
        repository.stored[analysis_id] = report

        result = await TestCancelInterpretationUseCase._case(repository)(
            CancelInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid())
        )

        assert result.status is InterpretationStatus.CANCELLED
        assert repository.stored[analysis_id].attempt_id is None

    @staticmethod
    async def test_completed_report_is_left_alone() -> None:
        """Cancelling a finished report is a no-op."""
        repository = FakeRepository()
        analysis_id = _uuid()
        repository.stored[analysis_id] = _interpretation(analysis_id)

        result = await TestCancelInterpretationUseCase._case(repository)(
            CancelInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid())
        )

        assert result.status is InterpretationStatus.COMPLETED

    @staticmethod
    async def test_missing_report_raises() -> None:
        """There is nothing to cancel without a report."""
        with pytest.raises(InterpretationNotAvailableError):
            await TestCancelInterpretationUseCase._case(FakeRepository())(
                CancelInterpretationCommand(analysis_id=_uuid(), current_user_id=_uuid())
            )


class TestGetInterpretationUseCase:
    """Reading enforces access and the report existence."""

    @staticmethod
    async def test_returns_stored_report() -> None:
        """The report is assembled from the evaluation and the stored text."""
        reader = FakeEvaluationReader()
        repository = FakeRepository()
        analysis_id = _uuid()
        repository.stored[analysis_id] = _interpretation(analysis_id, "stored", {"relief": "stored text"})
        use_case = _get_case(reader, repository)

        result: InterpretationResultResponse = await use_case(
            GetInterpretationCommand(analysis_id=analysis_id, current_user_id=_uuid())
        )

        assert result.total_score == pytest.approx(7.2)
        assert result.top_aspects_summary == "stored"
        assert result.aspects[0].explanation == "stored text"
        assert result.aspects[0].top_metrics[0].key == "mean_slope"
        assert result.aspects[0].metrics[0].key == "mean_slope"
        assert result.aspects[0].points == pytest.approx(1.62)
        assert result.aspects[0].loss == pytest.approx(0.38)
        assert result.verdict is SuitabilityVerdict.HIGH
        assert reader.calls == 1

    @staticmethod
    async def test_missing_report_raises() -> None:
        """A missing report raises the not-available error."""
        use_case = _get_case(FakeEvaluationReader(), FakeRepository())

        with pytest.raises(InterpretationNotAvailableError):
            await use_case(GetInterpretationCommand(analysis_id=_uuid(), current_user_id=_uuid()))


class TestPortErrors:
    """Port errors participate in the application error hierarchy."""

    @staticmethod
    def test_generation_error_is_application_error() -> None:
        """InterpretationGenerationError is an ApplicationError."""
        assert issubclass(InterpretationGenerationError, ApplicationError)
