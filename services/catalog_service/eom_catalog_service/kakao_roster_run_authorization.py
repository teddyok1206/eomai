"""Revalidate durable roster authority before any externally observable effect."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from eom_catalog_contracts.kakao_room_intake import MANUAL_ROOM_EVIDENCE_REFS
from eom_catalog_contracts.kakao_roster_coverage import (
    ROSTER_COVERAGE_APPROVAL_ARTIFACT,
    ROSTER_COVERAGE_APPROVAL_REF,
)
from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_operator_identity import ActorContext, PermissionKey
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .kakao_archive_authorization import KakaoArchiveError, authorize_kakao_current_operator
from .kakao_archive_models import KakaoChannelBindingRecord, KakaoCollectionPolicyRevisionRecord
from .kakao_periodic_plan import RosterDueWindow, roster_due_window
from .kakao_room_intake_models import KakaoManualChannelPinRecord
from .kakao_roster_inventory import ROSTER_INVENTORY_ARTIFACT_TYPE, ROSTER_INVENTORY_MEMBER
from .kakao_roster_run_models import KakaoRosterRunRecord
from .kakao_source_pointers import (
    resolve_pinned_kakao_json_member,
    validate_source_pointer_metadata,
)

ROSTER_APPROVAL_MEMBER = "approval.json"
_STALE = "KAKAO_ARCHIVE_ROSTER_PIN_STALE"
ROSTER_DUE_EXPIRED = "KAKAO_ARCHIVE_ROSTER_DUE_EXPIRED"


@dataclass(frozen=True, slots=True)
class ScheduledRosterActivation:
    """Installed Catalog-only pin. No browser settings or login material."""

    source_binding_id: str
    binding_version: int
    approval: ArtifactMemberPointer

    def __post_init__(self) -> None:
        if (
            re.fullmatch(r"kakaobinding_[0-9a-f]{32}", self.source_binding_id) is None
            or type(self.binding_version) is not int
            or not 1 <= self.binding_version <= 2147483647
            or (self.approval.member_path, self.approval.schema_ref, self.approval.media_type)
            != (ROSTER_APPROVAL_MEMBER, ROSTER_COVERAGE_APPROVAL_REF, "application/json")
        ):
            raise ValueError("KAKAO_ARCHIVE_ROSTER_SCHEDULE_CONFIGURATION_INVALID")


@dataclass(frozen=True, slots=True)
class ScheduledRosterExecution:
    activation: ScheduledRosterActivation
    run_id: str
    adapter_release_sha256: str


type RosterExecutionPrincipal = ActorContext | ScheduledRosterExecution


def matches_scheduled_roster(
    row: KakaoRosterRunRecord, execution: ScheduledRosterExecution
) -> bool:
    config = execution.activation
    return row.due_window_started_at is not None and (
        row.run_id,
        row.source_binding_id,
        row.binding_version,
        row.adapter_release_sha256,
        roster_approval_pointer(row),
    ) == (
        execution.run_id,
        config.source_binding_id,
        config.binding_version,
        execution.adapter_release_sha256,
        config.approval,
    )


def authorize_scheduled_roster_execution(
    session: Session,
    execution: ScheduledRosterExecution,
    *,
    lock: bool,
    require_queued: bool,
) -> tuple[KakaoRosterRunRecord, KakaoChannelBindingRecord]:
    """A private installed command must match an actual admitted roster and current owner."""
    if lock:
        authorize_installed_roster_activation(session, execution.activation, lock=True)
    row = session.get(KakaoRosterRunRecord, execution.run_id, populate_existing=True)
    if row is None or not matches_scheduled_roster(row, execution):
        raise KakaoArchiveError(_STALE)
    if row.state == "QUEUED":
        binding, _, _ = _roster_scope(
            session,
            row,
            adapter_release_sha256=execution.adapter_release_sha256,
            state="QUEUED",
            lock_binding=lock,
        )
    elif require_queued:
        raise KakaoArchiveError(_STALE)
    else:
        binding, _ = authorize_installed_roster_activation(session, execution.activation, lock=lock)
    return row, binding


def pinned_roster_due_window(
    session: Session,
    row: KakaoRosterRunRecord,
) -> RosterDueWindow | None:
    if row.due_window_started_at is None:
        return None
    policy = session.get(KakaoCollectionPolicyRevisionRecord, row.policy_revision_id)
    if policy is None or (policy.source_binding_id, policy.sha256) != (
        row.source_binding_id,
        row.policy_sha256,
    ):
        raise KakaoArchiveError(_STALE)
    slot = roster_due_window(
        row.source_binding_id, row.policy_revision_id, policy.interval_minutes, row.created_at
    )
    if (slot.starts_at, slot.key) != (row.due_window_started_at, row.request_key):
        raise KakaoArchiveError(_STALE)
    return slot


def require_roster_launch_window(
    session: Session, row: KakaoRosterRunRecord, now: datetime
) -> None:
    slot = pinned_roster_due_window(session, row)
    if slot is not None and not slot.starts_at <= now < slot.ends_at:
        raise KakaoArchiveError(ROSTER_DUE_EXPIRED)


def authorize_installed_roster_activation(
    session: Session,
    activation: ScheduledRosterActivation,
    *,
    lock: bool,
) -> tuple[KakaoChannelBindingRecord, KakaoCollectionPolicyRevisionRecord]:
    stmt = select(KakaoChannelBindingRecord).where(
        KakaoChannelBindingRecord.source_binding_id == activation.source_binding_id,
    )
    binding = session.scalar(
        (stmt.with_for_update() if lock else stmt).execution_options(populate_existing=True)
    )
    if (
        binding is None
        or binding.state == "RETIRED"
        or binding.resource_version != activation.binding_version
    ):
        raise KakaoArchiveError(_STALE)
    for permission in (PermissionKey.KAKAO_ARCHIVE_READ, PermissionKey.KAKAO_ARCHIVE_COLLECT):
        authorize_kakao_current_operator(
            session,
            operator_id=binding.owner_operator_id,
            permission=permission,
            admin_only=True,
        )
    policy = session.get(KakaoCollectionPolicyRevisionRecord, binding.current_policy_revision_id)
    if policy is None or policy.source_binding_id != binding.source_binding_id:
        raise KakaoArchiveError(_STALE)
    validate_roster_approval_metadata(session, activation.approval)
    return binding, policy


@dataclass(frozen=True, slots=True)
class CompletedRosterPin:
    """Durable Catalog provenance, not an authenticated HTTP actor or browser grant."""

    run_id: str
    owner_operator_id: str
    source_binding_id: str
    binding_version: int
    policy_revision_id: str
    adapter_release_sha256: str
    inventory: ArtifactMemberPointer


def roster_inventory_pointer(row: KakaoRosterRunRecord) -> ArtifactMemberPointer:
    if (
        row.state != "COMPLETED"
        or row.result_artifact_id is None
        or row.result_artifact_revision_id is None
        or row.result_sha256 is None
    ):
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_RESULT_INVALID")
    return ArtifactMemberPointer(
        artifact_id=row.result_artifact_id,
        artifact_revision_id=row.result_artifact_revision_id,
        member_path=ROSTER_INVENTORY_MEMBER,
        schema_ref=CAPTURE_REF,
        media_type="application/json",
        sha256=row.result_sha256,
    )


def roster_approval_pointer(row: KakaoRosterRunRecord) -> ArtifactMemberPointer:
    return ArtifactMemberPointer(
        artifact_id=row.approval_artifact_id,
        artifact_revision_id=row.approval_artifact_revision_id,
        member_path=ROSTER_APPROVAL_MEMBER,
        schema_ref=ROSTER_COVERAGE_APPROVAL_REF,
        media_type="application/json",
        sha256=row.approval_sha256,
    )


def validate_roster_approval_metadata(session: Session, pointer: ArtifactMemberPointer) -> None:
    if (pointer.member_path, pointer.schema_ref, pointer.media_type) != (
        ROSTER_APPROVAL_MEMBER,
        ROSTER_COVERAGE_APPROVAL_REF,
        "application/json",
    ):
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_APPROVAL_INVALID")
    logical, _ = validate_source_pointer_metadata(session, pointer)
    if logical.artifact_type != ROSTER_COVERAGE_APPROVAL_ARTIFACT:
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_APPROVAL_INVALID")


def _roster_scope(
    session: Session,
    row: KakaoRosterRunRecord,
    *,
    adapter_release_sha256: str,
    state: Literal["QUEUED", "COMPLETED"],
    lock_binding: bool = False,
) -> tuple[KakaoChannelBindingRecord, KakaoCollectionPolicyRevisionRecord, ArtifactMemberPointer]:
    for permission in (PermissionKey.KAKAO_ARCHIVE_READ, PermissionKey.KAKAO_ARCHIVE_COLLECT):
        authorize_kakao_current_operator(
            session,
            operator_id=row.owner_operator_id,
            permission=permission,
            admin_only=True,
        )
    statement = select(KakaoChannelBindingRecord).where(
        KakaoChannelBindingRecord.source_binding_id == row.source_binding_id,
    )
    binding = session.scalar(
        (statement.with_for_update() if lock_binding else statement).execution_options(
            populate_existing=True
        )
    )
    policy = session.get(KakaoCollectionPolicyRevisionRecord, row.policy_revision_id)
    channel = session.get(KakaoManualChannelPinRecord, row.source_binding_id)
    if (
        binding is None
        or binding.owner_operator_id != row.owner_operator_id
        or binding.state == "RETIRED"
        or row.state != state
        or (binding.resource_version, binding.current_policy_revision_id)
        != (
            row.binding_version,
            row.policy_revision_id,
        )
        or policy is None
        or (policy.source_binding_id, policy.sha256)
        != (
            row.source_binding_id,
            row.policy_sha256,
        )
        or row.adapter_release_sha256 != adapter_release_sha256
        or channel is None
        or (channel.owner_operator_id, channel.channel_key_sha256)
        != (
            row.owner_operator_id,
            row.channel_sha256,
        )
    ):
        raise KakaoArchiveError(_STALE)
    resolve_pinned_kakao_json_member(
        session,
        artifact_id=channel.evidence_artifact_id,
        revision_id=channel.evidence_artifact_revision_id,
        member_path="proof.json",
        sha256=channel.evidence_sha256,
        permitted_schemas=MANUAL_ROOM_EVIDENCE_REFS,
    )
    pointer = roster_approval_pointer(row)
    validate_roster_approval_metadata(session, pointer)
    return binding, policy, pointer


def authorize_kakao_roster_preparation(
    session: Session,
    row: KakaoRosterRunRecord,
    *,
    adapter_release_sha256: str,
) -> ArtifactMemberPointer:
    return _roster_scope(
        session, row, adapter_release_sha256=adapter_release_sha256, state="QUEUED"
    )[2]


def completed_roster_pin(
    session: Session,
    row: KakaoRosterRunRecord,
    *,
    adapter_release_sha256: str,
    lock: bool = False,
) -> tuple[
    CompletedRosterPin,
    KakaoChannelBindingRecord,
    KakaoCollectionPolicyRevisionRecord,
    ArtifactMemberPointer,
]:
    binding, policy, approval = _roster_scope(
        session,
        row,
        adapter_release_sha256=adapter_release_sha256,
        state="COMPLETED",
        lock_binding=lock,
    )
    inventory = roster_inventory_pointer(row)
    logical, revision = validate_source_pointer_metadata(session, inventory)
    if logical.artifact_type != ROSTER_INVENTORY_ARTIFACT_TYPE or (
        revision.manifest.get("primary_file"),
        revision.content_hash,
    ) != (inventory.member_path, inventory.sha256):
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_RESULT_INVALID")
    pin = CompletedRosterPin(
        row.run_id,
        row.owner_operator_id,
        row.source_binding_id,
        row.binding_version,
        row.policy_revision_id,
        row.adapter_release_sha256,
        inventory,
    )
    return pin, binding, policy, approval


def require_current_completed_roster(
    session: Session,
    pin: CompletedRosterPin,
    *,
    adapter_release_sha256: str,
    lock: bool = False,
) -> KakaoChannelBindingRecord:
    actual, binding = read_current_completed_roster(
        session,
        pin.run_id,
        adapter_release_sha256=adapter_release_sha256,
        lock=lock,
    )
    if actual != pin:
        raise KakaoArchiveError(_STALE)
    return binding


def read_current_completed_roster(
    session: Session,
    run_id: str,
    *,
    adapter_release_sha256: str,
    lock: bool = False,
) -> tuple[CompletedRosterPin, KakaoChannelBindingRecord]:
    row = session.get(KakaoRosterRunRecord, run_id, populate_existing=True)
    if row is None:
        raise KakaoArchiveError(_STALE)
    actual, binding, _, _ = completed_roster_pin(
        session,
        row,
        adapter_release_sha256=adapter_release_sha256,
        lock=lock,
    )
    return actual, binding
