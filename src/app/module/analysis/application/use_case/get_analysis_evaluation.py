"""Get analysis evaluation use case."""

from __future__ import annotations

from typing import TYPE_CHECKING, override

from app.module.analysis.application.dto.command import GetAnalysisEvaluationCommand
from app.module.analysis.application.dto.response import (
    AnalysisEvaluationResponse,
    AppliedConstraintResponse,
    ClusterScoreResponse,
    ConstraintExtensionResponse,
    EvaluationMetadataResponse,
    HierarchicalExtensionResponse,
    MetricContributionResponse,
)
from app.module.analysis.application.error import (
    AnalysisEvaluationNotAvailableError,
    AnalysisNotFoundError,
)
from app.module.analysis.domain.value_object.analysis import AnalysisId
from app.module.restriction.domain.value_object.restriction_kind import RestrictionKind
from app.module.shared.application.use_case import BaseUseCase
from app.platform.logging import get_logger


if TYPE_CHECKING:
    from typing import NoReturn
    from uuid import UUID

    from app.module.analysis.application.port import (
        AnalysisPermissionService,
        AnalysisProfileProvider,
        AnalysisRepository,
    )
    from app.module.analysis.domain.entity import Analysis, AnalysisEvaluation
    from app.module.analysis.domain.value_object.evaluation import ClusterScore, MetricContribution


class GetAnalysisEvaluationUseCase(
    BaseUseCase[GetAnalysisEvaluationCommand, AnalysisEvaluationResponse],
):
    """Retrieve the stored evaluation tree of a completed analysis.

    Access is granted only when the current user owns the underlying parcel.
    """

    def __init__(
        self,
        analysis_repository: AnalysisRepository,
        permission_service: AnalysisPermissionService,
        profile_provider: AnalysisProfileProvider,
    ) -> None:
        self._analysis_repository = analysis_repository
        self._permission_service = permission_service
        self._profile_provider = profile_provider
        self._logger = get_logger("app.analysis.use_case.get_analysis_evaluation")

    @override
    async def __call__(self, command: GetAnalysisEvaluationCommand) -> AnalysisEvaluationResponse:
        self._logger.info("Getting analysis evaluation: analysis_id=%s", command.analysis_id)

        analysis = await self._analysis_repository.get(AnalysisId(command.analysis_id))
        if analysis is None:
            self._raise_not_found(command.analysis_id)

        if not await self._permission_service.user_can_view_parcel(
            command.current_user_id,
            analysis.parcel_id.unwrap(),
        ):
            self._logger.warning(
                "User %s is not allowed to view analysis %s",
                command.current_user_id,
                command.analysis_id,
            )
            self._raise_not_found(command.analysis_id)

        evaluation = await self._analysis_repository.get_evaluation(analysis.id)
        if evaluation is None:
            raise AnalysisEvaluationNotAvailableError(str(command.analysis_id))

        return self._to_response(analysis, evaluation)

    @staticmethod
    def _raise_not_found(analysis_id: UUID) -> NoReturn:
        """Raise a not-found error for the given analysis ID."""
        raise AnalysisNotFoundError(str(analysis_id))

    def _to_response(self, analysis: Analysis, evaluation: AnalysisEvaluation) -> AnalysisEvaluationResponse:
        """Map a domain evaluation to the universal response DTO."""
        return AnalysisEvaluationResponse(
            scenario=evaluation.analysis_type.value,
            engine=evaluation.engine.value,
            model_version=evaluation.model_version,
            total_score=evaluation.total_score.unwrap(),
            scale_max=evaluation.total_score.scale_max,
            metadata=EvaluationMetadataResponse(
                evaluated_at=evaluation.created_at,
                parcel_id=str(analysis.parcel_id.unwrap()),
            ),
            extensions={
                "hierarchical": HierarchicalExtensionResponse(
                    clusters=tuple(self._to_cluster(cluster) for cluster in evaluation.clusters),
                ),
                "constraint": ConstraintExtensionResponse(
                    base_score=evaluation.base_score.unwrap(),
                    prohibited=evaluation.prohibited,
                    applied_constraints=tuple(
                        AppliedConstraintResponse(
                            kind=constraint.kind,
                            effect=constraint.effect.value,
                            label=RestrictionKind.label_of(constraint.kind),
                            factor=constraint.factor,
                            overlap_share=constraint.overlap_share.unwrap(),
                            overlap_area_m2=constraint.overlap_area.unwrap(),
                            zone_names=constraint.zone_names,
                            legal_basis=constraint.legal_basis,
                        )
                        for constraint in evaluation.applied_constraints
                    ),
                ),
            },
            scenario_description=self._profile_provider.description(evaluation.analysis_type),
        )

    @classmethod
    def _to_cluster(cls, cluster: ClusterScore) -> ClusterScoreResponse:
        """Map a group score, recursing into nested subclusters."""
        return ClusterScoreResponse(
            key=cluster.key.unwrap(),
            score=cluster.score.unwrap(),
            weight=cluster.weight.unwrap(),
            contribution=cluster.contribution.unwrap(),
            subclusters=tuple(cls._to_cluster(subcluster) for subcluster in cluster.subclusters),
            metrics=tuple(cls._to_metric(metric) for metric in cluster.metrics),
            name=cluster.name,
        )

    @classmethod
    def _to_metric(cls, metric: MetricContribution) -> MetricContributionResponse:
        """Map a metric contribution."""
        return MetricContributionResponse(
            key=metric.key.unwrap(),
            raw_value=metric.raw_value,
            normalized_value=(None if metric.normalized_value is None else metric.normalized_value.unwrap()),
            weight=metric.weight.unwrap(),
            contribution=None if metric.contribution is None else metric.contribution.unwrap(),
            unit=metric.unit,
            data_available=metric.data_available,
            membership_function=metric.membership_function,
            membership_params=metric.membership_params,
            label=metric.label,
        )


__all__ = ("GetAnalysisEvaluationUseCase",)
