"""Advance only the installed, already-authorized periodic roster on the shared profile."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from eom_catalog_contracts.kakao_roster_coverage import ROSTER_COVERAGE_APPROVAL_REF
from eom_protocol.artifact_members import ArtifactMemberPointer

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_one_roster_collection import KakaoOneRosterCollection
from .kakao_roster_run_authorization import (
    ROSTER_APPROVAL_MEMBER,
    ROSTER_DUE_EXPIRED,
    ScheduledRosterActivation,
    ScheduledRosterExecution,
)
from .kakao_roster_run_service import ScheduledRosterCheckpoint

type ScheduledProgress = Literal["IDLE", "WAITING", "QUEUED", "STORED", "FAILED", "ERROR"]
_AUTHORITY_LOST = frozenset(
    {
        "KAKAO_ARCHIVE_ROSTER_PIN_STALE",
        "KAKAO_ARCHIVE_PERMISSION_DENIED",
        "KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID",
        "KAKAO_ARCHIVE_ROSTER_APPROVAL_INVALID",
    }
)
_WAIT = frozenset(
    {
        ROSTER_DUE_EXPIRED,
        "KAKAO_ARCHIVE_REMOTE_PROFILE_BUSY",
        "KAKAO_ARCHIVE_REMOTE_RUNTIME_UNAVAILABLE",
        "KAKAO_AUTO_INVENTORY_EXPIRED",
    }
)


def configured_roster_schedule(environment: Mapping[str, str]) -> ScheduledRosterActivation | None:
    """All-or-none pins from the installed Catalog service environment."""
    names = (
        "BINDING_ID",
        "BINDING_VERSION",
        "APPROVAL_ARTIFACT_ID",
        "APPROVAL_ARTIFACT_REVISION_ID",
        "APPROVAL_SHA256",
    )
    binding, version, artifact, revision, digest = (
        environment.get("EOM_KAKAO_PERIODIC_" + name) for name in names
    )
    if all(value is None for value in (binding, version, artifact, revision, digest)):
        return None
    try:
        if (
            binding is None
            or version is None
            or re.fullmatch(r"[1-9][0-9]{0,9}", version) is None
            or artifact is None
            or revision is None
            or digest is None
        ):
            raise ValueError
        return ScheduledRosterActivation(
            binding,
            int(version),
            ArtifactMemberPointer(
                artifact_id=artifact,
                artifact_revision_id=revision,
                sha256=digest,
                member_path=ROSTER_APPROVAL_MEMBER,
                media_type="application/json",
                schema_ref=ROSTER_COVERAGE_APPROVAL_REF,
            ),
        )
    except ValueError:
        raise ValueError("KAKAO_ARCHIVE_ROSTER_SCHEDULE_CONFIGURATION_INVALID") from None


@dataclass(frozen=True, slots=True)
class KakaoScheduledRoster:
    collection: KakaoOneRosterCollection
    activation: ScheduledRosterActivation
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    def reserve_if_due(self) -> ScheduledProgress:
        """After all existing work: reserve only, do not touch the browser in this tick."""
        try:
            status = self.collection.runs.accept_due(self.activation)
        except KakaoArchiveError:
            return "ERROR"
        return "QUEUED" if status is not None and status.state == "QUEUED" else "IDLE"

    def _release_unavailable(self, pending: ScheduledRosterCheckpoint) -> ScheduledProgress:
        if pending.browser_id is not None:
            self.collection.close(pending.browser_id)
        stopped = self.collection.runs.finish_unavailable_due(self.activation, pending.run_id)
        return "FAILED" if stopped is not None and stopped.state == "FAILED" else "WAITING"

    def advance_active(self, *, ordinary_room_pending: bool) -> ScheduledProgress:
        """Follow the exact active run, even if a room arrived after it acquired the profile."""
        runs = self.collection.runs
        pending = runs.pending_scheduled(self.activation)
        if pending is None:
            return "IDLE"
        if not pending.matches_activation:
            return self._release_unavailable(pending)
        if self.clock() >= pending.deadline:
            if pending.browser_id is None:
                stopped = runs.expire_unstarted_due(self.activation, pending.run_id)
                return "FAILED" if stopped is not None and stopped.state == "FAILED" else "WAITING"
            self.collection.close(pending.browser_id)
        elif pending.browser_id is None and ordinary_room_pending:
            return "IDLE"

        execution = ScheduledRosterExecution(self.activation, pending.run_id, runs.adapter_sha256)
        try:
            result = self.collection.advance(execution, pending.run_id)
        except KakaoArchiveError as error:
            if error.code in _AUTHORITY_LOST:
                # A browser may have been reserved during this step. Refresh
                # its exact identity before stopping, never infer from timeout.
                current = runs.pending_scheduled(self.activation)
                if current is None or current.run_id != pending.run_id:
                    return "WAITING"
                return self._release_unavailable(current)
            return "WAITING" if error.code in _WAIT else "ERROR"
        except ValueError as error:
            if str(error) not in _WAIT:
                raise
            return "WAITING"
        if result.state == "QUEUED":
            return "WAITING"
        return "STORED" if result.state == "COMPLETED" else "FAILED"
