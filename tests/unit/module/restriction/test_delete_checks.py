"""Tests for deleting restriction checks on behalf of a user."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid6

import pytest

from app.module.restriction.application.dto.command import DeleteRestrictionChecksCommand
from app.module.restriction.application.error import RestrictionCheckNotFoundError
from app.module.restriction.application.use_case import DeleteRestrictionChecksUseCase


if TYPE_CHECKING:
    from app.module.restriction.application.port import CheckRepository, RestrictionPermissionService


pytestmark = pytest.mark.anyio


class FakeCheckRepository:
    """Holds checks as a check ID to parcel ID mapping."""

    def __init__(self, checks: dict[UUID, UUID]) -> None:
        self.checks = dict(checks)

    async def get_parcel_ids(self, check_ids: list[UUID]) -> dict[UUID, UUID]:
        """Return the parcels of the existing checks."""
        return {check_id: self.checks[check_id] for check_id in check_ids if check_id in self.checks}

    async def delete(self, check_ids: list[UUID]) -> None:
        """Remove the checks."""
        for check_id in check_ids:
            self.checks.pop(check_id, None)


class FakePermissionService:
    """Grants access to a fixed set of parcels."""

    def __init__(self, owned: set[UUID]) -> None:
        self._owned = owned

    async def user_can_view_parcel(self, user_id: UUID, parcel_id: UUID) -> bool:
        """Return whether the parcel is owned."""
        return parcel_id in self._owned


def _use_case(repository: FakeCheckRepository, owned: set[UUID]) -> DeleteRestrictionChecksUseCase:
    return DeleteRestrictionChecksUseCase(
        cast("CheckRepository", repository),
        cast("RestrictionPermissionService", FakePermissionService(owned)),
    )


class TestDeleteRestrictionChecks:
    """Only the checks of the user's parcels are deleted."""

    @staticmethod
    async def test_deletes_own_checks_and_skips_missing() -> None:
        """Own checks go, checks already removed with their parcel are skipped."""
        parcel, own, missing = uuid6(), uuid6(), uuid6()
        repository = FakeCheckRepository({own: parcel})

        await _use_case(repository, {parcel})(
            DeleteRestrictionChecksCommand(check_ids=[own, missing], current_user_id=uuid6())
        )

        assert repository.checks == {}

    @staticmethod
    async def test_foreign_check_blocks_the_deletion() -> None:
        """A check of someone else's parcel is reported as not found and nothing is deleted."""
        own_parcel, foreign_parcel, own, foreign = uuid6(), uuid6(), uuid6(), uuid6()
        repository = FakeCheckRepository({own: own_parcel, foreign: foreign_parcel})

        with pytest.raises(RestrictionCheckNotFoundError):
            await _use_case(repository, {own_parcel})(
                DeleteRestrictionChecksCommand(check_ids=[own, foreign], current_user_id=uuid6())
            )

        assert set(repository.checks) == {own, foreign}
