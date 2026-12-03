"""Tests for the interpretation internal API."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid6

import pytest

from app.module.interpretation.application.dto.command import (
    GenerateInterpretationCommand,
    GetInterpretationCommand,
)
from app.module.interpretation.application.dto.response import (
    AspectInterpretationResponse,
    ConstraintInterpretationResponse,
    InterpretationResultResponse,
)
from app.module.interpretation.domain.value_object import (
    AspectMetric,
    Membership,
    MetricRole,
    SuitabilityVerdict,
    ValuePosition,
)
from app.module.interpretation.interface.internal.api import InterpretationInternal
from app.module.interpretation.interface.internal.dto import (
    GenerateInterpretationInput,
    GetInterpretationInput,
)


if TYPE_CHECKING:
    from app.module.interpretation.application.use_case import (
        CancelInterpretationUseCase,
        GetInterpretationUseCase,
        StartInterpretationUseCase,
    )


pytestmark = pytest.mark.anyio


def _uuid() -> UUID:
    return uuid6()


def _response() -> InterpretationResultResponse:
    metric = AspectMetric(
        key="mean_slope",
        label="Mean slope",
        raw_value=6.2,
        normalized_value=0.85,
        weight=0.25,
        contribution=0.21,
        unit="deg",
        role=MetricRole.STRONG,
        membership=Membership(function="z_shaped", params={"optimal_max": 2.0, "acceptable_max": 15.0}),
    )
    aspect = AspectInterpretationResponse(
        key="relief",
        name="Relief",
        score=0.81,
        weight=0.2,
        contribution=0.162,
        points=1.62,
        max_points=2.0,
        loss=0.38,
        loss_share=0.19,
        explanation="text",
        top_metrics=(metric,),
        metrics=(metric,),
    )
    return InterpretationResultResponse(
        total_score=7.2,
        scale_max=10.0,
        scenario="izhs",
        aspects=(aspect,),
        top_aspects_summary="summary",
        verdict=SuitabilityVerdict.HIGH,
        base_score=8.0,
        constraints_loss=0.8,
        constraints_explanation="restrictions",
        constraints=(
            ConstraintInterpretationResponse(
                kind="roadside_strip",
                label="roadside strip",
                effect="penalty",
                factor=0.9,
                overlap_share=1.0,
                score_reduction=0.1,
                points_lost=0.8,
            ),
        ),
    )


class StubUseCase:
    """Returns a fixed response and records the command it received."""

    def __init__(self, result: InterpretationResultResponse) -> None:
        self.result = result
        self.commands: list[object] = []

    async def __call__(self, command: object) -> InterpretationResultResponse:
        """Record the command and return the fixed response."""
        self.commands.append(command)
        return self.result


def _api() -> tuple[InterpretationInternal, StubUseCase, StubUseCase]:
    get = StubUseCase(_response())
    start = StubUseCase(_response())
    api = InterpretationInternal(
        cast("GetInterpretationUseCase", get),
        cast("StartInterpretationUseCase", start),
        cast("CancelInterpretationUseCase", StubUseCase(_response())),
    )
    return api, get, start


class TestInterpretationInternal:
    """The internal API maps commands and application responses."""

    @staticmethod
    async def test_get_maps_command_and_result() -> None:
        """Reading passes the input through and maps the result."""
        api, get, _ = _api()
        analysis_id = _uuid()
        user_id = _uuid()

        result = await api.get_interpretation(
            GetInterpretationInput(analysis_id=analysis_id, current_user_id=user_id),
        )

        assert get.commands == [GetInterpretationCommand(analysis_id=analysis_id, current_user_id=user_id)]
        assert result.total_score == pytest.approx(7.2)
        assert result.aspects[0].name == "Relief"
        assert result.aspects[0].top_metrics[0].key == "mean_slope"
        assert result.aspects[0].top_metrics[0].role is MetricRole.STRONG
        assert result.top_aspects_summary == "summary"
        assert result.verdict is SuitabilityVerdict.HIGH
        assert result.constraints_loss == pytest.approx(0.8)
        assert result.constraints_explanation == "restrictions"
        assert result.constraints[0].points_lost == pytest.approx(0.8)
        assert result.constraints[0].score_reduction == pytest.approx(0.1)
        assert result.aspects[0].points == pytest.approx(1.62)
        assert result.aspects[0].loss_share == pytest.approx(0.19)
        assert result.aspects[0].top_metrics[0].position is ValuePosition.PARTIAL_HIGH
        assert result.aspects[0].top_metrics[0].membership_function == "z_shaped"
        assert [metric.key for metric in result.aspects[0].metrics] == ["mean_slope"]

    @staticmethod
    async def test_start_maps_command() -> None:
        """Starting passes the input through and maps the result."""
        api, _, start = _api()
        analysis_id = _uuid()
        user_id = _uuid()

        await api.start_interpretation(
            GenerateInterpretationInput(analysis_id=analysis_id, current_user_id=user_id),
        )

        assert start.commands == [GenerateInterpretationCommand(analysis_id=analysis_id, current_user_id=user_id)]
