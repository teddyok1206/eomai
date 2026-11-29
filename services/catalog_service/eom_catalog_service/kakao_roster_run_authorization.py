"""Revalidate durable roster authority before any externally observable effect."""

from eom_catalog_contracts.kakao_room_intake import MANUAL_ROOM_EVIDENCE_REFS
from eom_catalog_contracts.kakao_roster_coverage import (
    ROSTER_COVERAGE_APPROVAL_ARTIFACT,
    ROSTER_COVERAGE_APPROVAL_REF,
)
from eom_operator_identity import PermissionKey
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy.orm import Session

from .kakao_archive_authorization import KakaoArchiveError, authorize_kakao_current_operator
from .kakao_archive_models import KakaoChannelBindingRecord, KakaoCollectionPolicyRevisionRecord
from .kakao_room_intake_models import KakaoManualChannelPinRecord
from .kakao_roster_run_models import KakaoRosterRunRecord
from .kakao_source_pointers import (
    resolve_pinned_kakao_json_member,
    validate_source_pointer_metadata,
)

ROSTER_APPROVAL_MEMBER = "approval.json"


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


def authorize_kakao_roster_preparation(
    session: Session,
    row: KakaoRosterRunRecord,
    *,
    adapter_release_sha256: str,
) -> ArtifactMemberPointer:
    for permission in (PermissionKey.KAKAO_ARCHIVE_READ, PermissionKey.KAKAO_ARCHIVE_COLLECT):
        authorize_kakao_current_operator(
            session,
            operator_id=row.owner_operator_id,
            permission=permission,
            admin_only=True,
        )
    binding = session.get(KakaoChannelBindingRecord, row.source_binding_id, populate_existing=True)
    policy = session.get(KakaoCollectionPolicyRevisionRecord, row.policy_revision_id)
    channel = session.get(KakaoManualChannelPinRecord, row.source_binding_id)
    if (
        binding is None
        or binding.owner_operator_id != row.owner_operator_id
        or binding.state == "RETIRED"
        or row.state != "QUEUED"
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
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_PIN_STALE")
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
    return pointer
