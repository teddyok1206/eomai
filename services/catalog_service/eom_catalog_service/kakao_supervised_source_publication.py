"""Admit only retained downloads of an actual, owner-authorized supervised operation."""

import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid5

from eom_catalog_contracts.kakao_capture_review_photos import KakaoCaptureReviewPhoto
from eom_catalog_contracts.kakao_snapshot import KakaoRoomSnapshot
from eom_catalog_contracts.kakao_source import (
    KakaoAdmittedSourceInput,
    KakaoSupervisedCaptureAuthority,
    KakaoSupervisedSourceAdmission,
)
from eom_catalog_contracts.kakao_supervised_source import (
    MAX_SUPERVISED_PROOF_BYTES,
    SUPERVISED_PROOF_MEMBER,
    SUPERVISED_PROOF_REF,
    KakaoSupervisedSourceProof,
    SupervisedSourceOperationId,
)
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.supervised_room import SupervisedLeaseId
from eom_operator_identity import ActorContext, PermissionKey
from eom_orchestrator.database import build_session_factory
from eom_orchestrator.kakao_supervised_control import FixedKakaoSupervisedControl
from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import TypeAdapter
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from .artifacts import CatalogArtifactService
from .kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_actor,
    read_owned_kakao_room_scope,
)
from .kakao_archive_intake import publish_kakao_capture
from .kakao_capability_service import KakaoCapabilityService
from .kakao_capture_intake_service import KakaoCaptureIntakeService, ScopedSupervisedTransfers
from .kakao_csv_parser import parse_kakao_csv
from .kakao_manual_capture_access import authorize_owned_manual_capture_run
from .kakao_media_publication import InvalidKakaoMedia, publish_kakao_media
from .kakao_room_models import KakaoRoomMappingRevisionRecord, KakaoRoomRecord
from .kakao_source_service import AcceptedKakaoSource, KakaoSourceService

_STALE = "KAKAO_ARCHIVE_PRECONDITION_FAILED"
_DENIED = "KAKAO_ARCHIVE_PERMISSION_DENIED"


def _reauthorize_transfers(
    session: Session,
    actor: ActorContext,
    transfers: ScopedSupervisedTransfers,
    capabilities: KakaoCapabilityService,
) -> None:
    start = transfers.start
    scope = capabilities.validate_supervised_scope(
        session,
        actor,
        start.source_binding_id,
        start.room_id,
        mutate=True,
        selection=transfers.selection,
    )
    run = authorize_owned_manual_capture_run(
        session, actor, source_binding_id=start.source_binding_id, manual_lease_id=start.lease_id
    )
    if (
        (run.owner, run.fence, run.binding_version)
        != (scope.owner, start.fence, start.binding_version)
        or not run.capture_not_before <= start.created_at < run.absolute_expires_at
        or (not transfers.result.control_restored and run.closed_at is None)
    ):
        raise KakaoArchiveError(_STALE)
    # A completed capture of a room cannot silently move to a student linked
    # after the operator started it. The existing room lock protects adoption.
    room = session.get(KakaoRoomRecord, start.room_id, populate_existing=True)
    mapping = (
        None
        if room is None
        else session.get(
            KakaoRoomMappingRevisionRecord,
            room.current_mapping_revision_id,
        )
    )
    if mapping is None or mapping.room_id != start.room_id or mapping.created_at > start.created_at:
        raise KakaoArchiveError(_STALE)


@dataclass(frozen=True, slots=True)
class _AdmissionAccess:
    actor: ActorContext = field(repr=False)
    transfers: ScopedSupervisedTransfers = field(repr=False)
    capabilities: KakaoCapabilityService = field(repr=False)
    admission: KakaoSupervisedSourceAdmission

    def authorize_operator(self, session: Session, permission: PermissionKey) -> str:
        if permission not in (
            PermissionKey.KAKAO_ARCHIVE_READ,
            PermissionKey.KAKAO_ARCHIVE_COLLECT,
        ):
            raise KakaoArchiveError(_DENIED)
        return authorize_kakao_actor(
            session, self.actor, permission, now=datetime.now(UTC), admin_only=True
        )

    def authorize_room(
        self,
        session: Session,
        binding: str,
        room: str,
        permission: PermissionKey,
        *,
        lock: bool,
    ) -> tuple[str, KakaoRoomRecord]:
        if (binding, room) != (self.admission.source_binding_id, self.admission.room_id):
            raise KakaoArchiveError(_DENIED)
        owner = self.authorize_operator(session, permission)
        return owner, read_owned_kakao_room_scope(session, owner, binding, room, lock=lock)

    def authorize_capture(self, session: Session, admission: KakaoAdmittedSourceInput) -> None:
        if admission != self.admission:
            raise KakaoArchiveError(_DENIED)
        _reauthorize_transfers(session, self.actor, self.transfers, self.capabilities)


class KakaoSupervisedSourcePublication:
    def __init__(
        self,
        engine: Engine,
        *,
        intake: KakaoCaptureIntakeService,
        sources: KakaoSourceService,
        capabilities: KakaoCapabilityService,
        control: FixedKakaoSupervisedControl,
    ) -> None:
        self._sessions = build_session_factory(engine)
        self._intake, self._sources, self._capabilities, self._control = (
            intake,
            sources,
            capabilities,
            control,
        )
        self._artifacts = capabilities.artifacts

    def adopt(
        self,
        actor: ActorContext,
        *,
        binding: str,
        room: str,
        lease: str,
        operation: str,
        expected_source_revision_id: str | None,
        expected_resource_version: int,
    ) -> AcceptedKakaoSource:
        try:
            TypeAdapter(SupervisedSourceOperationId).validate_python(operation)
            TypeAdapter(SupervisedLeaseId).validate_python(lease)
            return self._adopt(
                actor,
                binding=binding,
                room=room,
                lease=lease,
                operation=operation,
                expected_source_revision_id=expected_source_revision_id,
                expected_resource_version=expected_resource_version,
            )
        except KakaoArchiveError:
            raise
        except (ValueError, OSError):
            raise KakaoArchiveError("KAKAO_ARCHIVE_SUPERVISED_SOURCE_INVALID") from None

    def _adopt(
        self,
        actor: ActorContext,
        *,
        binding: str,
        room: str,
        lease: str,
        operation: str,
        expected_source_revision_id: str | None,
        expected_resource_version: int,
    ) -> AcceptedKakaoSource:
        key = f"kakao:supervised-source:{operation}"

        def completed_source() -> AcceptedKakaoSource | None:
            return self._sources.completed_supervised_source(
                actor,
                binding,
                room,
                lease=lease,
                operation=operation,
                idempotency_key=key,
                expected_source_revision_id=expected_source_revision_id,
                expected_resource_version=expected_resource_version,
            )

        completed = completed_source()
        if completed is not None:
            return completed
        if self._sources.current_source_revision(
            actor, binding, room
        ) != expected_source_revision_id or (
            (expected_source_revision_id is None) != (expected_resource_version == 0)
        ):
            # A concurrent caller of this same operation may have just advanced the head.
            completed = completed_source()
            if completed is not None:
                return completed
            raise KakaoArchiveError(_STALE)

        transfers = self._intake.resolve_supervised_transfers(
            actor,
            binding=binding,
            room=room,
            lease=lease,
            operation=operation,
            control=self._control,
            capabilities=self._capabilities,
        )

        def authorize() -> None:
            with self._sessions.begin() as session:
                _reauthorize_transfers(session, actor, transfers, self._capabilities)

        authorize()
        evidence, start, result = transfers.evidence, transfers.start, transfers.result
        source = self._intake.read_supervised_payload(actor, transfers, evidence.csv)
        namespace = UUID(operation.removeprefix("kakaosupervised_"))
        normalized = parse_kakao_csv(
            source,
            source_binding_id=binding,
            room_id=room,
            snapshot_revision_id="kakaosnapshotrev_" + uuid5(namespace, "snapshot").hex,
            normalization_revision_id="kakaonormalizationrev_"
            + uuid5(namespace, "normalization").hex,
            observed_at_utc=result.finished_at,
        )
        snapshot = KakaoRoomSnapshot(
            source_binding_id=binding,
            room_id=room,
            snapshot_revision_id=normalized.snapshot_revision_id,
            source_sha256=normalized.source_sha256,
            source_bytes=normalized.source_bytes,
            observed_at_utc=result.finished_at,
            csv_scope="unknown",
        )
        captured = publish_kakao_capture(
            self._artifacts,
            snapshot=snapshot,
            source=source,
            normalization=normalized,
            authorize=authorize,
        )
        photos, rejected = self._publish_photos(actor, transfers, authorize)
        proof = KakaoSupervisedSourceProof(
            source_binding_id=binding,
            room_id=room,
            owner_operator_id=transfers.selection.scope.owner,
            operation_id=operation,
            manual_lease_id=lease,
            browser_run_id=start.fence.browser_run_id,
            fence_epoch=start.fence.fence_epoch,
            binding_resource_version=start.binding_version,
            room_observation=transfers.room_observation,
            command_sha256=evidence.command_sha256,
            result_sha256=evidence.result_sha256,
            handoff_sha256=sha256_bytes(evidence.encoded()),
            terminal_state=result.state,
            observed_at=result.finished_at,
            csv_sha256=snapshot.source_sha256,
            csv_bytes=snapshot.source_bytes,
            photos=photos,
            rejected_count=rejected,
            media_incomplete=True,
        )
        admission = KakaoSupervisedSourceAdmission(
            source_binding_id=binding,
            room_id=room,
            snapshot_revision_id=snapshot.snapshot_revision_id,
            normalization_revision_id=normalized.normalization_revision_id,
            expected_source_revision_id=expected_source_revision_id,
            expected_resource_version=expected_resource_version,
            source=captured.source,
            snapshot=captured.snapshot,
            normalization=captured.normalization,
            attachments=(),
            authority=KakaoSupervisedCaptureAuthority(
                operation_id=operation,
                room_observation=transfers.room_observation,
                proof=_publish_proof(self._artifacts, proof, authorize),
            ),
        )
        access = _AdmissionAccess(actor, transfers, self._capabilities, admission)
        return self._sources.admit_source(access, admission, idempotency_key=key)

    def _publish_photos(
        self,
        actor: ActorContext,
        transfers: ScopedSupervisedTransfers,
        authorize: Callable[[], None],
    ) -> tuple[tuple[KakaoCaptureReviewPhoto, ...], int]:
        photos = []
        rejected = 0
        for ordinal, retained in enumerate(transfers.evidence.photos, start=1):
            image = self._intake.read_supervised_payload(actor, transfers, retained.transfer)
            try:
                published = publish_kakao_media(
                    self._artifacts,
                    source_binding_id=transfers.start.source_binding_id,
                    source=image,
                    authorize=authorize,
                )
            except InvalidKakaoMedia:
                # An invalid image stays in protected receipts. ACL, read, and
                # publication errors are not classified as unsupported images.
                rejected += 1
                continue
            photos.append(
                KakaoCaptureReviewPhoto(
                    ordinal=ordinal,
                    reason=(
                        "DIRECT_SAME_ROOM" if retained.scope == "ROOM_ONLY" else "ROW_NOT_UNIQUE"
                    ),
                    original=published.original,
                    media_receipt=published.manifest,
                    byte_count=published.receipt.source_bytes,
                )
            )
        return tuple(photos), rejected


def _publish_proof(
    artifacts: CatalogArtifactService,
    proof: KakaoSupervisedSourceProof,
    authorize: Callable[[], None],
) -> ArtifactMemberPointer:
    payload = canonical_json_bytes(proof.model_dump(mode="json"))
    if len(payload) > MAX_SUPERVISED_PROOF_BYTES:
        raise ValueError("KAKAO_ARCHIVE_SUPERVISED_PROOF_INVALID")
    digest = sha256_bytes(payload)
    with tempfile.TemporaryDirectory(
        prefix="kakao-supervised.", dir=artifacts.settings.staging_root
    ) as folder:
        path = Path(folder) / SUPERVISED_PROOF_MEMBER
        path.write_bytes(payload)
        authorize()
        published = artifacts.commit_file_set(
            files={SUPERVISED_PROOF_MEMBER: path},
            primary_file=SUPERVISED_PROOF_MEMBER,
            artifact_type="kakao-supervised-source-proof",
            idempotency_key=f"kakao:supervised-proof:{proof.source_binding_id}:{proof.operation_id}",
            request={
                "source_binding_id": proof.source_binding_id,
                "operation_id": proof.operation_id,
                "sha256": digest,
            },
            result={"proof_sha256": digest},
            file_metadata={
                SUPERVISED_PROOF_MEMBER: {
                    "schema_ref": SUPERVISED_PROOF_REF,
                    "media_type": "application/json",
                }
            },
            expected_file_sha256={SUPERVISED_PROOF_MEMBER: digest},
        )
    if (published.content_hash, published.content_bytes) != (digest, len(payload)):
        raise ValueError("KAKAO_ARCHIVE_PUBLICATION_MISMATCH")
    return ArtifactMemberPointer(
        artifact_id=published.artifact_id,
        artifact_revision_id=published.revision_id,
        member_path=SUPERVISED_PROOF_MEMBER,
        schema_ref=SUPERVISED_PROOF_REF,
        media_type="application/json",
        sha256=digest,
    )
