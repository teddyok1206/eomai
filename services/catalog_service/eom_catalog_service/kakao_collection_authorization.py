"""Shared current-owner and exact-pin checks for accepted collection preparation."""

from typing import Literal, cast

from eom_catalog_contracts.kakao_capability import CAPABILITY_VERIFICATION_REFS
from eom_catalog_contracts.kakao_roster_room_capability import ROSTER_ROOM_CAPABILITY_REFS
from eom_operator_identity import PermissionKey
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .kakao_archive_authorization import KakaoArchiveError, authorize_kakao_current_operator
from .kakao_archive_commands import PERIODIC_ROOM_KEY_PREFIX, lock_kakao_intent
from .kakao_archive_models import KakaoChannelBindingRecord, KakaoCollectionPolicyRevisionRecord
from .kakao_capability_models import KakaoCapabilityAcceptanceRecord
from .kakao_collection_attempt_models import KakaoCollectionAttemptRecord as Attempt
from .kakao_collection_browser_models import KakaoCollectionBrowserRecord
from .kakao_collection_models import KakaoCollectionRunRecord
from .kakao_collection_models import KakaoCollectionTaskRecord as Task
from .kakao_manual_models import KakaoProfileRuntimeRecord
from .kakao_periodic_models import KakaoPeriodicRoomRunRecord, KakaoPeriodicWindowRecord
from .kakao_room_models import KakaoRoomRecord
from .kakao_roster_run_authorization import read_current_completed_roster
from .kakao_roster_run_models import KakaoRosterRunRecord
from .kakao_source_pointers import resolve_pinned_kakao_json_member

type AutoBrowserOwner = KakaoCollectionRunRecord | KakaoRosterRunRecord


def require_kakao_auto_browser_owner(
    session: Session,
    model: type[AutoBrowserOwner],
    run_id: str,
    *,
    lock: bool = False,
) -> AutoBrowserOwner:
    # Both mapped owners have the same single-column primary key.
    row = cast(
        AutoBrowserOwner | None,
        session.get(model, run_id, with_for_update=True if lock else None, populate_existing=lock),
    )
    if row is None:
        raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
    return row


def lock_kakao_collection_profile_gate(session: Session, run: AutoBrowserOwner) -> None:
    binding = session.scalar(
        select(KakaoChannelBindingRecord)
        .where(
            KakaoChannelBindingRecord.source_binding_id == run.source_binding_id,
            KakaoChannelBindingRecord.owner_operator_id == run.owner_operator_id,
        )
        .with_for_update(read=True)
    )
    if binding is None:
        raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
    lock_kakao_intent(session, "installed-profile", "manual-start", "primary")


def lock_kakao_auto_browser(
    session: Session, browser_run_id: str, *, profile_id: str
) -> tuple[KakaoCollectionBrowserRecord, KakaoProfileRuntimeRecord, AutoBrowserOwner]:
    """Shared binding→profile→run→browser order; lifecycle checks remain the caller's use case."""
    seed = session.get(KakaoCollectionBrowserRecord, browser_run_id)
    if seed is None:
        raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
    parents = (seed.run_id, seed.roster_run_id)
    owner_model = KakaoCollectionRunRecord if parents[0] is not None else KakaoRosterRunRecord
    owner_id = parents[0] or parents[1]
    if owner_id is None:
        raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_FENCE_STALE")
    run = require_kakao_auto_browser_owner(session, owner_model, owner_id)
    lock_kakao_collection_profile_gate(session, run)
    profile = session.scalar(
        select(KakaoProfileRuntimeRecord)
        .where(KakaoProfileRuntimeRecord.slot_key == "primary")
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if profile is None or profile.profile_id != profile_id or seed.profile_id != profile_id:
        raise KakaoArchiveError("KAKAO_ARCHIVE_REMOTE_PROFILE_UNAVAILABLE")
    run = require_kakao_auto_browser_owner(session, owner_model, owner_id, lock=True)
    row = session.scalar(
        select(KakaoCollectionBrowserRecord)
        .where(KakaoCollectionBrowserRecord.browser_run_id == browser_run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert row is not None
    if (row.run_id, row.roster_run_id) != parents:
        raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_FENCE_STALE")
    return row, profile, run


def lock_kakao_collection_browser(
    session: Session, browser_run_id: str, *, profile_id: str
) -> tuple[KakaoCollectionBrowserRecord, KakaoProfileRuntimeRecord, KakaoCollectionRunRecord]:
    row, profile, run = lock_kakao_auto_browser(session, browser_run_id, profile_id=profile_id)
    if not isinstance(run, KakaoCollectionRunRecord):
        raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
    return row, profile, run


def read_kakao_collection_capability_pin(
    session: Session,
    *,
    owner: str,
    binding_id: str,
    room_id: str,
    capability_revision_id: str,
    adapter_sha256: str,
    origin: Literal["MANUAL", "PERIODIC"] = "MANUAL",
) -> ArtifactMemberPointer:
    capability = session.get(KakaoCapabilityAcceptanceRecord, capability_revision_id)
    if (
        capability is None
        or capability.owner_operator_id != owner
        or capability.source_binding_id != binding_id
        or capability.room_id != room_id
        or capability.adapter_release_sha256 != adapter_sha256
    ):
        raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_PIN_INVALID")
    return resolve_pinned_kakao_json_member(
        session,
        artifact_id=capability.manifest_artifact_id,
        revision_id=capability.manifest_artifact_revision_id,
        member_path="verification.json",
        sha256=capability.manifest_sha256,
        permitted_schemas=(
            (*CAPABILITY_VERIFICATION_REFS, *ROSTER_ROOM_CAPABILITY_REFS)
            if origin == "PERIODIC"
            else CAPABILITY_VERIFICATION_REFS
        ),
    )


def validate_kakao_collection_pins(
    session: Session, row: KakaoCollectionRunRecord
) -> ArtifactMemberPointer:
    policy = session.get(KakaoCollectionPolicyRevisionRecord, row.policy_revision_id)
    if policy is None or (policy.source_binding_id, policy.sha256) != (
        row.source_binding_id,
        row.policy_sha256,
    ):
        raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_PIN_INVALID")
    return read_kakao_collection_capability_pin(
        session,
        owner=row.owner_operator_id,
        binding_id=row.source_binding_id,
        room_id=row.anchor_room_id,
        capability_revision_id=row.capability_revision_id,
        adapter_sha256=row.adapter_release_sha256,
        origin="PERIODIC" if row.idempotency_key.startswith(PERIODIC_ROOM_KEY_PREFIX) else "MANUAL",
    )


def collection_auth_refusal_browser(session: Session, row: KakaoCollectionRunRecord) -> str | None:
    """The browser of an accepted refusal, never an inference from a wait or exit."""
    if row.state != "FAILED" or row.current_browser_run_id is not None:
        return None
    return session.scalar(
        select(Attempt.browser_run_id)
        .join(Task, Task.task_id == Attempt.task_id)
        .where(
            Task.run_id == row.run_id,
            Task.ordinal == 1,
            Task.room_id == row.anchor_room_id,
            Task.state == "FAILED",
            Attempt.run_id == Task.run_id,
            Attempt.room_id == Task.room_id,
            Attempt.state == "RESULT_ACCEPTED",
            Attempt.result_status == "FAILED",
            Attempt.error_code == "AUTH_REQUIRED",
        )
        .limit(1)
    )


def collection_login_required(session: Session, row: KakaoCollectionRunRecord) -> bool:
    return collection_auth_refusal_browser(session, row) is not None


def authorize_kakao_collection_preparation(
    session: Session, row: KakaoCollectionRunRecord, *, adapter_release_sha256: str
) -> ArtifactMemberPointer:
    """Owner is read from an accepted row; this is not actual capture/source authority."""
    for permission in (PermissionKey.KAKAO_ARCHIVE_READ, PermissionKey.KAKAO_ARCHIVE_COLLECT):
        authorize_kakao_current_operator(
            session, operator_id=row.owner_operator_id, permission=permission, admin_only=True
        )
    binding = session.get(KakaoChannelBindingRecord, row.source_binding_id)
    if binding is None or binding.owner_operator_id != row.owner_operator_id:
        raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
    if binding.state == "RETIRED":
        raise KakaoArchiveError("KAKAO_ARCHIVE_BINDING_RETIRED")
    if row.state in {"COMPLETED", "PARTIAL", "FAILED", "CANCELLED"}:
        raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_TERMINAL")
    if binding.current_policy_revision_id != row.policy_revision_id:
        raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_POLICY_CHANGED")
    if row.adapter_release_sha256 != adapter_release_sha256:
        raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_ADAPTER_CHANGED")
    pointer = validate_kakao_collection_pins(session, row)
    if pointer.schema_ref in ROSTER_ROOM_CAPABILITY_REFS:
        window = session.execute(
            select(KakaoPeriodicWindowRecord.roster_run_id)
            .join(
                KakaoPeriodicRoomRunRecord,
                KakaoPeriodicRoomRunRecord.window_key == KakaoPeriodicWindowRecord.window_key,
            )
            .where(
                KakaoPeriodicRoomRunRecord.run_id == row.run_id,
                KakaoPeriodicRoomRunRecord.source_binding_id == row.source_binding_id,
                KakaoPeriodicRoomRunRecord.owner_operator_id == row.owner_operator_id,
            )
        ).one_or_none()
        if window is None:
            raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_PIN_INVALID")
        (roster_run_id,) = window
        if roster_run_id is not None:
            pin, _ = read_current_completed_roster(
                session,
                roster_run_id,
                adapter_release_sha256=adapter_release_sha256,
            )
            if (
                pin.owner_operator_id,
                pin.source_binding_id,
                pin.policy_revision_id,
                pin.binding_version,
            ) != (
                row.owner_operator_id,
                row.source_binding_id,
                row.policy_revision_id,
                row.accepted_binding_version,
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_COLLECTION_PIN_INVALID")
    room = session.get(KakaoRoomRecord, row.anchor_room_id)
    if (
        room is None
        or room.owner_operator_id != row.owner_operator_id
        or room.source_binding_id != row.source_binding_id
        or room.state != "ACTIVE"
    ):
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROOM_RETIRED")
    return pointer
