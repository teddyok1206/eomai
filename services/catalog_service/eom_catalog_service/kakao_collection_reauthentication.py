"""Validate actual current provider access after a fully stopped failed collection."""

from datetime import datetime, timedelta

from eom_catalog_contracts.kakao_room_intake import manual_channel_identity_sha256
from eom_operator_identity import ActorContext
from sqlalchemy import select
from sqlalchemy.orm import Session

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_archive_models import KakaoChannelBindingRecord
from .kakao_collection_browser_models import KakaoCollectionBrowserRecord
from .kakao_manual_capture_access import authorize_owned_manual_capture
from .kakao_manual_models import KakaoManualSessionRecord, KakaoProfileRuntimeRecord
from .kakao_periodic_models import KakaoPeriodicResumeRecord
from .kakao_room_intake import AcceptedKakaoRoomConfirmation
from .kakao_roster_run_models import KakaoRosterScheduleResumeRecord
from .kakao_source_pointers import validate_source_pointer_metadata_batch

REAUTH_UNVERIFIED = "KAKAO_ARCHIVE_PERIODIC_REAUTH_UNVERIFIED"
_MAX_PROOF_AGE = timedelta(minutes=20)


def lock_reauthentication_profile(
    session: Session, binding: KakaoChannelBindingRecord, evidence: AcceptedKakaoRoomConfirmation
) -> KakaoProfileRuntimeRecord | None:
    return session.scalar(
        select(KakaoProfileRuntimeRecord)
        .where(
            KakaoProfileRuntimeRecord.profile_id == evidence.proof.profile_id,
            KakaoProfileRuntimeRecord.source_binding_id == binding.source_binding_id,
            KakaoProfileRuntimeRecord.owner_operator_id == binding.owner_operator_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def require_fresh_collection_reauthentication(
    session: Session,
    actor: ActorContext,
    profile: KakaoProfileRuntimeRecord | None,
    browser: KakaoCollectionBrowserRecord,
    evidence: AcceptedKakaoRoomConfirmation,
    *,
    paused_at: datetime,
    channel_sha256: str,
    now: datetime,
) -> str:
    proof = evidence.proof
    if (
        profile is None
        or profile.mode != "STOPPED"
        or profile.fence_epoch != proof.fence_epoch
        or profile.current_lease_id is not None
        or profile.current_collection_browser_run_id is not None
        or browser.profile_id != proof.profile_id
        or browser.phase != "CLOSED"
        or browser.close_kind != "STOPPED"
        or browser.closed_at is None
        or browser.fence_epoch >= proof.fence_epoch
        or channel_sha256 != manual_channel_identity_sha256(proof.confirmation.expected_channel_key)
    ):
        raise KakaoArchiveError(REAUTH_UNVERIFIED)
    grant = authorize_owned_manual_capture(session, actor, proof.confirmation)
    grant.validate_evidence(proof)
    lease = session.get(KakaoManualSessionRecord, grant.lease_id, populate_existing=True)
    if (
        lease is None
        or lease.phase != "ENDED"
        or lease.ended_reason != "USER_ENDED"
        or lease.last_error is not None
        or lease.closed_at is None
        or lease.grant_revision == 0
        or not max(paused_at, browser.closed_at)
        <= lease.created_at
        <= proof.capture_started_at
        <= proof.capture_completed_at
        <= lease.closed_at
        <= now
        or now - proof.capture_completed_at > _MAX_PROOF_AGE
        or proof.confirmation.expected_binding_version != grant.binding_version
    ):
        raise KakaoArchiveError(REAUTH_UNVERIFIED)
    validate_source_pointer_metadata_batch(
        session, (evidence.evidence, evidence.observation.source_evidence)
    )
    consumed = (
        select(KakaoPeriodicResumeRecord.manual_lease_id)
        .where(KakaoPeriodicResumeRecord.manual_lease_id == grant.lease_id)
        .exists()
        | select(KakaoRosterScheduleResumeRecord.manual_lease_id)
        .where(KakaoRosterScheduleResumeRecord.manual_lease_id == grant.lease_id)
        .exists()
    )
    if session.scalar(select(consumed)):
        raise KakaoArchiveError(REAUTH_UNVERIFIED)
    return grant.lease_id
