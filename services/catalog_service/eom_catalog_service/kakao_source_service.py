"""Private source adoption: reserve identity, validate/publish outside locks, then CAS.

No public intake endpoint or collector activation exists here. The installed
capture owner must supply current admission authority; DTO validity is not a grant.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from eom_catalog_contracts.kakao_archive import KakaoMessageNormalization
from eom_catalog_contracts.kakao_capture_review_photos import (
    CAPTURE_REVIEW_PHOTOS_MEMBER,
    CAPTURE_REVIEW_PHOTOS_REF,
    MAX_CAPTURE_REVIEW_PHOTOS_BYTES,
    KakaoCaptureReviewPhotos,
)
from eom_catalog_contracts.kakao_media import KakaoMediaBlobReceipt
from eom_catalog_contracts.kakao_snapshot import KakaoRoomSnapshot
from eom_catalog_contracts.kakao_source import (
    SOURCE_RESOLUTION_REF,
    SUPERVISED_SOURCE_RESOLUTION_REF,
    KakaoAcceptedSourceResolution,
    KakaoAdmittedSourceInput,
    KakaoSourceAdmission,
    KakaoSourceResolution,
    KakaoSupervisedSourceAdmission,
    KakaoSupervisedSourceResolution,
)
from eom_catalog_contracts.kakao_student_archive import KakaoStudentArchivePhoto
from eom_catalog_contracts.kakao_supervised_intake import (
    MAX_SUPERVISED_SOURCE_HISTORY,
    SupervisedSourceHead,
    SupervisedSourceReceipt,
    SupervisedSourceScope,
)
from eom_catalog_contracts.kakao_supervised_source import (
    MAX_SUPERVISED_PROOF_BYTES,
    KakaoSupervisedSourceProof,
)
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_operator_identity.contracts import ActorContext, PermissionKey
from eom_orchestrator.database import build_session_factory
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_actor,
    authorize_kakao_room_scopes,
)
from eom_catalog_service.kakao_archive_commands import (
    kakao_command_sha256,
    lock_kakao_intent,
    validate_kakao_idempotency_key,
)
from eom_catalog_service.kakao_question_editing import (
    KakaoAttachmentSource,
    ResolvedKakaoQuestionSource,
)
from eom_catalog_service.kakao_room_models import KakaoRoomMappingRevisionRecord
from eom_catalog_service.kakao_source_access import (
    KakaoSourceAuthorization,
    KakaoSourcePrincipal,
    source_authorization,
)
from eom_catalog_service.kakao_source_access import (
    SourceAdmissionAuthorizer as SourceAdmissionAuthorizer,
)
from eom_catalog_service.kakao_source_models import (
    KakaoSourceCommandRecord,
    KakaoSourceHeadRecord,
    KakaoSourceRevisionRecord,
)
from eom_catalog_service.kakao_source_pointers import (
    resolve_optional_kakao_json_sibling,
    validate_source_pointer_metadata,
    validate_source_pointer_metadata_batch,
)
from eom_catalog_service.kakao_source_resolution import (
    build_source_resolution,
    validate_capture_source,
    validate_supervised_capture_source,
)
from eom_catalog_service.kakao_student_models import KakaoStudentRecord

MAX_RESOLUTION_BYTES = 64 * 1024 * 1024
type StudentArchiveUpdateRecorder = Callable[[Session, KakaoSourceRevisionRecord], None]


@dataclass(frozen=True, slots=True)
class AcceptedKakaoSource:
    resolution: KakaoAcceptedSourceResolution
    manifest: ArtifactMemberPointer
    publication_job_id: str
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class AcceptedKakaoQuestionSource:
    """Resolved content plus its exact accepted closure for late metadata checks."""

    accepted: AcceptedKakaoSource
    resolved: ResolvedKakaoQuestionSource
    photo_review: AcceptedKakaoCapturePhotoReview | None = None

    @property
    def normalization(self) -> KakaoMessageNormalization:
        return self.resolved.normalization


@dataclass(frozen=True, slots=True)
class AcceptedKakaoCapturePhotoReview:
    pointer: ArtifactMemberPointer
    evidence: KakaoCaptureReviewPhotos | KakaoSupervisedSourceProof

    @property
    def media_incomplete(self) -> bool:
        if isinstance(self.evidence, KakaoSupervisedSourceProof):
            return self.evidence.media_incomplete
        return self.evidence.rejected_count > 0


@dataclass(frozen=True, slots=True)
class AcceptedKakaoArchiveMaterial:
    accepted: AcceptedKakaoSource
    normalization: KakaoMessageNormalization
    snapshot: KakaoRoomSnapshot
    photos: tuple[KakaoStudentArchivePhoto, ...]
    photo_review: AcceptedKakaoCapturePhotoReview | None = None


@dataclass(frozen=True, slots=True)
class _Reservation:
    command_id: str
    source_revision_id: str
    reserved_at: datetime
    owner: str
    completed: bool


@dataclass(frozen=True, slots=True)
class KakaoSupervisedSourceHistory:
    head: SupervisedSourceHead
    head_observed_at: datetime | None
    mapped_at: datetime | None
    registered: tuple[SupervisedSourceReceipt, ...]
    truncated: bool


def source_admission_pointers(
    admission: KakaoAdmittedSourceInput,
) -> tuple[ArtifactMemberPointer, ...]:
    evidence: tuple[ArtifactMemberPointer, ...]
    if isinstance(admission, KakaoSourceAdmission):
        authority = admission.authority
        evidence = (
            authority.command,
            authority.capability,
            authority.capture_report,
            authority.capture_result,
        )
    else:
        evidence = admission.authority.room_observation, admission.authority.proof
    values = (
        admission.source,
        admission.snapshot,
        admission.normalization,
        *evidence,
        *(
            pointer
            for attachment in admission.attachments
            for pointer in (attachment.original, attachment.media_receipt)
            if pointer is not None
        ),
    )
    return tuple(
        {
            (
                p.artifact_id,
                p.artifact_revision_id,
                p.member_path,
                p.schema_ref,
                p.media_type,
                p.sha256,
            ): p
            for p in values
        }.values()
    )


class KakaoSourceService:
    def __init__(
        self,
        engine: Engine,
        *,
        artifacts: CatalogArtifactService,
        authorize_capture: SourceAdmissionAuthorizer,
        record_student_archive: StudentArchiveUpdateRecorder | None = None,
    ) -> None:
        if not callable(authorize_capture):
            raise KakaoArchiveError("KAKAO_ARCHIVE_ADMISSION_AUTHORITY_REQUIRED")
        self._sessions = build_session_factory(engine)
        self._artifacts = artifacts
        self._authorize_capture = authorize_capture
        self._record_student_archive = record_student_archive

    def authorization(self, actor: KakaoSourcePrincipal) -> KakaoSourceAuthorization:
        """Reuse current API or exact accepted-capture authorization, never mint it."""
        return source_authorization(actor, self._authorize_capture)

    def _scope(
        self,
        session: Session,
        actor: KakaoSourcePrincipal,
        binding_id: str,
        room_id: str,
        *,
        mutate: bool,
    ) -> str:
        owner, _ = self.authorization(actor).authorize_room(
            session,
            binding_id,
            room_id,
            PermissionKey.KAKAO_ARCHIVE_COLLECT if mutate else PermissionKey.KAKAO_ARCHIVE_READ,
            lock=mutate,
        )
        # DRAFT is not upgraded here. The mandatory actual capture owner alone can
        # approve the exact verified-channel/run/attempt authority below.
        return owner

    def _authority(
        self, session: Session, actor: KakaoSourcePrincipal, admission: KakaoAdmittedSourceInput
    ) -> None:
        try:
            source_authorization(actor, self._authorize_capture).authorize_capture(
                session, admission
            )
        except KakaoArchiveError:
            raise
        except (PermissionError, ValueError):
            raise KakaoArchiveError("KAKAO_ARCHIVE_ADMISSION_AUTHORITY_REQUIRED") from None
        validate_source_pointer_metadata_batch(session, source_admission_pointers(admission))

    @staticmethod
    def _precondition(head: KakaoSourceHeadRecord, admission: KakaoAdmittedSourceInput) -> None:
        if (head.current_source_revision_id, head.resource_version) != (
            admission.expected_source_revision_id,
            admission.expected_resource_version,
        ):
            raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")

    def _reserve(
        self, actor: KakaoSourcePrincipal, admission: KakaoAdmittedSourceInput, key: str
    ) -> _Reservation:
        digest = kakao_command_sha256(admission)
        with self._sessions.begin() as session:
            owner = source_authorization(actor, self._authorize_capture).authorize_operator(
                session, PermissionKey.KAKAO_ARCHIVE_COLLECT
            )
            lock_kakao_intent(session, owner, "source/" + admission.room_id, key)
            self._scope(session, actor, admission.source_binding_id, admission.room_id, mutate=True)
            self._authority(session, actor, admission)
            prior = session.scalar(
                select(KakaoSourceCommandRecord).where(
                    KakaoSourceCommandRecord.owner_operator_id == owner,
                    KakaoSourceCommandRecord.room_id == admission.room_id,
                    KakaoSourceCommandRecord.idempotency_key == key,
                )
            )
            if prior is not None:
                if prior.request_sha256 != digest:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
                return _Reservation(
                    prior.command_id,
                    prior.source_revision_id,
                    prior.reserved_at,
                    owner,
                    prior.state == "COMPLETED",
                )
            if (
                session.scalar(
                    select(KakaoSourceCommandRecord.command_id).where(
                        KakaoSourceCommandRecord.source_binding_id == admission.source_binding_id,
                        KakaoSourceCommandRecord.capture_attempt_id == admission.capture_identity,
                    )
                )
                is not None
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
            head = session.get(KakaoSourceHeadRecord, admission.room_id)
            if head is None:
                head = KakaoSourceHeadRecord(
                    room_id=admission.room_id,
                    owner_operator_id=owner,
                    source_binding_id=admission.source_binding_id,
                    current_source_revision_id=None,
                    resource_version=0,
                )
                session.add(head)
            self._precondition(head, admission)
            reserved = _Reservation(
                "kakaocommand_" + uuid4().hex,
                "kakaosourcerev_" + uuid4().hex,
                datetime.now(UTC),
                owner,
                False,
            )
            session.add(
                KakaoSourceCommandRecord(
                    command_id=reserved.command_id,
                    owner_operator_id=owner,
                    source_binding_id=admission.source_binding_id,
                    room_id=admission.room_id,
                    idempotency_key=key,
                    request_sha256=digest,
                    capture_attempt_id=admission.capture_identity,
                    source_revision_id=reserved.source_revision_id,
                    previous_revision_id=admission.expected_source_revision_id,
                    expected_resource_version=admission.expected_resource_version,
                    state="RESERVED",
                    reserved_at=reserved.reserved_at,
                    completed_at=None,
                )
            )
            return reserved

    def _check(
        self,
        actor: KakaoSourcePrincipal,
        admission: KakaoAdmittedSourceInput,
        media: tuple[ArtifactMemberPointer, ...],
    ) -> None:
        with self._sessions.begin() as session:
            self._scope(session, actor, admission.source_binding_id, admission.room_id, mutate=True)
            self._authority(session, actor, admission)
            validate_source_pointer_metadata_batch(session, media)

    def _read(self, pointer: ArtifactMemberPointer, *, limit: int) -> bytes:
        try:
            payload = self._artifacts.read_member(
                artifact_id=pointer.artifact_id,
                revision_id=pointer.artifact_revision_id,
                member_path=pointer.member_path,
                sha256=pointer.sha256,
                media_type=pointer.media_type,
                schema_ref=pointer.schema_ref,
                max_bytes=limit,
            )
            if len(payload) > limit or sha256_bytes(payload) != pointer.sha256:
                raise ValueError("source hash mismatch")
            return payload
        except (ValueError, OSError):
            raise KakaoArchiveError("KAKAO_ARCHIVE_SOURCE_ARTIFACT_UNAVAILABLE") from None

    def _supervised_proof(
        self, admission: KakaoSupervisedSourceAdmission, owner: str, *, observed_at: datetime
    ) -> KakaoSupervisedSourceProof:
        raw = self._read(admission.authority.proof, limit=MAX_SUPERVISED_PROOF_BYTES)
        proof = KakaoSupervisedSourceProof.model_validate_json(raw)
        if raw != canonical_json_bytes(proof.model_dump(mode="json")) or (
            proof.source_binding_id,
            proof.room_id,
            proof.owner_operator_id,
            proof.operation_id,
            proof.room_observation,
            proof.csv_sha256,
            proof.observed_at,
        ) != (
            admission.source_binding_id,
            admission.room_id,
            owner,
            admission.capture_identity,
            admission.authority.room_observation,
            admission.source.sha256,
            observed_at,
        ):
            raise ValueError("KAKAO_ARCHIVE_CAPTURE_SOURCE_MISMATCH")
        return proof

    def _verify_supervised_media(self, proof: KakaoSupervisedSourceProof) -> None:
        checked: dict[tuple[ArtifactMemberPointer, ArtifactMemberPointer], int] = {}
        for photo in proof.photos:
            original, manifest = photo.original, photo.media_receipt
            pair = original, manifest
            if pair not in checked:
                receipt = KakaoMediaBlobReceipt.model_validate_json(
                    self._read(manifest, limit=32_768)
                )
                if (receipt.source_binding_id, receipt.source_sha256, receipt.media_type) != (
                    proof.source_binding_id,
                    original.sha256,
                    original.media_type,
                ) or receipt.source_bytes != photo.byte_count:
                    raise ValueError("KAKAO_ARCHIVE_ATTACHMENT_MEDIA_INVALID")
                member = self._artifacts.open_verified_member(
                    artifact_id=original.artifact_id,
                    revision_id=original.artifact_revision_id,
                    member_path=original.member_path,
                    sha256=original.sha256,
                    media_type=original.media_type,
                    schema_ref=original.schema_ref,
                    max_bytes=photo.byte_count,
                )
                with member.stream:
                    checked[pair] = member.content_length
            if checked[pair] != photo.byte_count:
                raise ValueError("KAKAO_ARCHIVE_ATTACHMENT_MEDIA_INVALID")

    def _supervised_input(
        self,
        admission: KakaoSupervisedSourceAdmission,
        owner: str,
    ) -> tuple[KakaoMessageNormalization, tuple[ArtifactMemberPointer, ...]]:
        normalization = KakaoMessageNormalization.model_validate_json(
            self._read(admission.normalization, limit=128 * 1024 * 1024)
        )
        snapshot = KakaoRoomSnapshot.model_validate_json(
            self._read(admission.snapshot, limit=32768)
        )
        proof = self._supervised_proof(admission, owner, observed_at=snapshot.observed_at_utc)
        validate_supervised_capture_source(
            admission,
            proof=proof,
            snapshot=snapshot,
            normalization=normalization,
            source=self._read(admission.source, limit=32 * 1024 * 1024),
        )
        self._verify_supervised_media(proof)
        return normalization, proof.references()

    def _inputs(self, admission: KakaoSourceAdmission) -> KakaoMessageNormalization:
        normalization = KakaoMessageNormalization.model_validate_json(
            self._read(admission.normalization, limit=128 * 1024 * 1024)
        )
        snapshot = KakaoRoomSnapshot.model_validate_json(
            self._read(admission.snapshot, limit=32768)
        )
        authority = admission.authority
        receipts = {}
        receipt_cache: dict[tuple[str, ...], KakaoMediaBlobReceipt] = {}
        original_sizes: dict[tuple[str, ...], int] = {}

        def identity(pointer: ArtifactMemberPointer) -> tuple[str, ...]:
            return (
                pointer.artifact_id,
                pointer.artifact_revision_id,
                pointer.member_path,
                pointer.schema_ref,
                pointer.media_type,
                pointer.sha256,
            )

        total_bytes = 0
        for attachment in admission.attachments:
            if attachment.media_receipt is not None and attachment.original is not None:
                receipt_key = identity(attachment.media_receipt)
                if receipt_key not in receipt_cache:
                    receipt_cache[receipt_key] = KakaoMediaBlobReceipt.model_validate_json(
                        self._read(attachment.media_receipt, limit=32768)
                    )
                receipt = receipt_cache[receipt_key]
                original_key = identity(attachment.original)
                if original_key not in original_sizes:
                    total_bytes += receipt.source_bytes
                    if total_bytes > 256 * 1024 * 1024:
                        raise ValueError("KAKAO_ARCHIVE_SOURCE_BYTES_LIMIT")
                    original_sizes[original_key] = len(
                        self._read(attachment.original, limit=32 * 1024 * 1024)
                    )
                if original_sizes[original_key] != receipt.source_bytes:
                    raise ValueError("KAKAO_ARCHIVE_ATTACHMENT_MEDIA_INVALID")
                receipts[attachment.attachment_id] = receipt
        validate_capture_source(
            admission,
            snapshot=snapshot,
            normalization=normalization,
            source=self._read(admission.source, limit=32 * 1024 * 1024),
            command_bytes=self._read(authority.command, limit=32768),
            capability_bytes=self._read(authority.capability, limit=128 * 1024),
            report_bytes=self._read(authority.capture_report, limit=4 * 1024 * 1024),
            result_bytes=self._read(authority.capture_result, limit=32768),
            media_receipts=receipts,
        )
        return normalization

    def admit_source(
        self,
        actor: KakaoSourcePrincipal,
        admission: KakaoAdmittedSourceInput,
        *,
        idempotency_key: str,
    ) -> AcceptedKakaoSource:
        try:
            admission = type(admission).model_validate(admission.model_dump(mode="json"))
            key = validate_kakao_idempotency_key(idempotency_key)
            reserved = self._reserve(actor, admission, key)
            if reserved.completed:
                accepted = self.get_source(
                    actor,
                    admission.source_binding_id,
                    admission.room_id,
                    source_revision_id=reserved.source_revision_id,
                )
                return AcceptedKakaoSource(
                    accepted.resolution, accepted.manifest, accepted.publication_job_id, True
                )
            if isinstance(admission, KakaoSupervisedSourceAdmission):
                normalization, media = self._supervised_input(admission, reserved.owner)
            else:
                normalization, media = self._inputs(admission), ()
            previous = None
            previous_normalization = None
            if admission.expected_source_revision_id is not None:
                previous = self._read_accepted_source(
                    actor,
                    admission.source_binding_id,
                    admission.room_id,
                    source_revision_id=admission.expected_source_revision_id,
                    aligning_for=admission,
                ).resolution
                if isinstance(admission, KakaoSupervisedSourceAdmission) and (
                    normalization.observed_at_utc < previous.observed_at
                ):
                    raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
                previous_normalization = KakaoMessageNormalization.model_validate_json(
                    self._read(previous.admission.normalization, limit=128 * 1024 * 1024)
                )
            resolution = build_source_resolution(
                admission,
                normalization,
                source_revision_id=reserved.source_revision_id,
                command_id=reserved.command_id,
                owner=reserved.owner,
                reserved_at=reserved.reserved_at,
                previous=previous,
                previous_normalization=previous_normalization,
            )
            payload = canonical_json_bytes(resolution.model_dump(mode="json"))
            if len(payload) > MAX_RESOLUTION_BYTES:
                raise ValueError("KAKAO_ARCHIVE_SOURCE_BYTES_LIMIT")
            self._check(actor, admission, media)
            with tempfile.TemporaryDirectory(
                prefix="kakao-source.", dir=self._artifacts.settings.staging_root
            ) as directory:
                path = Path(directory) / "resolution.json"
                with path.open("xb") as stream:
                    stream.write(payload)
                artifact = self._artifacts.commit_file_set(
                    files={"resolution.json": path},
                    primary_file="resolution.json",
                    artifact_type="kakao-source-resolution",
                    idempotency_key="kakao:source:" + reserved.source_revision_id,
                    request={
                        "source_revision_id": reserved.source_revision_id,
                        "command_id": reserved.command_id,
                        "source_binding_id": admission.source_binding_id,
                        "room_id": admission.room_id,
                        "request_sha256": kakao_command_sha256(admission),
                    },
                    result={
                        "row_count": len(resolution.rows),
                        "resolution_sha256": sha256_bytes(payload),
                    },
                    file_metadata={
                        "resolution.json": {
                            "schema_ref": resolution.manifest_schema_ref,
                            "media_type": "application/json",
                        }
                    },
                    expected_file_sha256={"resolution.json": sha256_bytes(payload)},
                )
            if artifact.content_hash != sha256_bytes(payload) or artifact.content_bytes != len(
                payload
            ):
                raise ValueError("KAKAO_ARCHIVE_PUBLICATION_MISMATCH")
            pointer = ArtifactMemberPointer(
                artifact_id=artifact.artifact_id,
                artifact_revision_id=artifact.revision_id,
                member_path="resolution.json",
                schema_ref=resolution.manifest_schema_ref,
                media_type="application/json",
                sha256=artifact.content_hash,
            )
            replayed = self._adopt(actor, resolution, pointer, artifact.job_id, key, media)
            return AcceptedKakaoSource(resolution, pointer, artifact.job_id, replayed)
        except KakaoArchiveError:
            raise
        except (AttributeError, ValueError, OSError):
            raise KakaoArchiveError("KAKAO_ARCHIVE_SOURCE_INVALID") from None

    def _adopt(
        self,
        actor: KakaoSourcePrincipal,
        resolution: KakaoAcceptedSourceResolution,
        pointer: ArtifactMemberPointer,
        job_id: str,
        key: str,
        media: tuple[ArtifactMemberPointer, ...],
    ) -> bool:
        admission = resolution.admission
        with self._sessions.begin() as session:
            owner = source_authorization(actor, self._authorize_capture).authorize_operator(
                session, PermissionKey.KAKAO_ARCHIVE_COLLECT
            )
            lock_kakao_intent(session, owner, "source/" + admission.room_id, key)
            self._scope(session, actor, admission.source_binding_id, admission.room_id, mutate=True)
            self._authority(session, actor, admission)
            validate_source_pointer_metadata_batch(session, media)
            command = session.get(KakaoSourceCommandRecord, resolution.command_id)
            if (
                command is None
                or command.owner_operator_id != owner
                or command.request_sha256 != kakao_command_sha256(admission)
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
            logical, revision = validate_source_pointer_metadata(session, pointer)
            if (
                logical.artifact_type != "kakao-source-resolution"
                or pointer.schema_ref != resolution.manifest_schema_ref
                or revision.job_id != job_id
                or revision.content_hash != pointer.sha256
                or revision.manifest.get("primary_file") != "resolution.json"
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID")
            if command.state == "COMPLETED":
                stored = session.get(KakaoSourceRevisionRecord, resolution.source_revision_id)
                if (
                    stored is None
                    or stored.manifest_sha256 != pointer.sha256
                    or stored.manifest_artifact_revision_id != pointer.artifact_revision_id
                    or stored.manifest_schema_ref != pointer.schema_ref
                ):
                    raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID")
                return True
            head = session.get(KakaoSourceHeadRecord, admission.room_id)
            if head is None:
                raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID")
            self._precondition(head, admission)
            revision_row = KakaoSourceRevisionRecord(
                source_revision_id=resolution.source_revision_id,
                owner_operator_id=owner,
                source_binding_id=admission.source_binding_id,
                room_id=admission.room_id,
                command_id=resolution.command_id,
                previous_revision_id=admission.expected_source_revision_id,
                resource_version=resolution.resource_version,
                snapshot_revision_id=admission.snapshot_revision_id,
                normalization_revision_id=admission.normalization_revision_id,
                manifest_artifact_id=pointer.artifact_id,
                manifest_artifact_revision_id=pointer.artifact_revision_id,
                manifest_sha256=pointer.sha256,
                manifest_schema_ref=pointer.schema_ref,
                publication_job_id=job_id,
                row_count=len(resolution.rows),
                observed_at=resolution.observed_at,
                created_at=resolution.created_at,
            )
            session.add(revision_row)
            head.current_source_revision_id = resolution.source_revision_id
            head.resource_version = resolution.resource_version
            command.state = "COMPLETED"
            command.completed_at = datetime.now(UTC)
            if self._record_student_archive is not None:
                session.flush()
                self._record_student_archive(session, revision_row)
            return False

    def current_source_revision(
        self, actor: ActorContext, source_binding_id: str, room_id: str
    ) -> str | None:
        """Explicit mutable selection only; consumers pin the returned accepted revision."""
        return self.current_source_head(actor, source_binding_id, room_id).source_revision_id

    def current_source_head(
        self, actor: ActorContext, source_binding_id: str, room_id: str
    ) -> SupervisedSourceHead:
        with self._sessions.begin() as session:
            owner = self._scope(session, actor, source_binding_id, room_id, mutate=False)
            return self._head(session, owner, source_binding_id, room_id)

    @staticmethod
    def _head(session: Session, owner: str, binding: str, room_id: str) -> SupervisedSourceHead:
        head = session.get(KakaoSourceHeadRecord, room_id)
        if head is None:
            return SupervisedSourceHead(source_revision_id=None, resource_version=0)
        if (head.owner_operator_id, head.source_binding_id) != (owner, binding):
            raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID")
        return SupervisedSourceHead(
            source_revision_id=head.current_source_revision_id,
            resource_version=head.resource_version,
        )

    def supervised_source_history(
        self, actor: ActorContext, scope: SupervisedSourceScope
    ) -> KakaoSupervisedSourceHistory:
        """List recent registered operation IDs and small metadata, not source files."""
        binding = scope.source_binding_id
        with self._sessions.begin() as session:
            authorize_kakao_actor(
                session,
                actor,
                PermissionKey.KAKAO_ARCHIVE_COLLECT,
                now=datetime.now(UTC),
                admin_only=True,
            )
            owner, room = self.authorization(actor).authorize_room(
                session, binding, scope.room_id, PermissionKey.KAKAO_ARCHIVE_READ, lock=False
            )
            head = self._head(session, owner, binding, room.room_id)
            mapping = session.get(KakaoRoomMappingRevisionRecord, room.current_mapping_revision_id)
            if mapping is None or mapping.room_id != room.room_id:
                raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_ROOM_INVALID")
            student = (
                session.get(KakaoStudentRecord, mapping.student_id) if mapping.student_id else None
            )
            mapped_at = (
                mapping.created_at
                if (
                    mapping.state == "MAPPED"
                    and student is not None
                    and (student.owner_operator_id, student.state) == (owner, "ACTIVE")
                )
                else None
            )
            source, command = KakaoSourceRevisionRecord, KakaoSourceCommandRecord
            current = (
                session.get(source, head.source_revision_id) if head.source_revision_id else None
            )
            if head.resource_version and (
                current is None
                or (current.room_id, current.owner_operator_id, current.resource_version)
                != (room.room_id, owner, head.resource_version)
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID")
            # The pinned head bounds this page even if another source commits now.
            rows = session.execute(
                select(
                    command.capture_attempt_id,
                    source.source_revision_id,
                    source.resource_version,
                    source.observed_at,
                    source.row_count,
                )
                .join(command, command.command_id == source.command_id)
                .where(
                    source.room_id == room.room_id,
                    source.owner_operator_id == owner,
                    source.source_binding_id == binding,
                    source.resource_version <= head.resource_version,
                    source.manifest_schema_ref == SUPERVISED_SOURCE_RESOLUTION_REF,
                    command.state == "COMPLETED",
                )
                .order_by(source.resource_version.desc())
                .limit(MAX_SUPERVISED_SOURCE_HISTORY + 1)
            ).all()
            return KakaoSupervisedSourceHistory(
                head,
                None if current is None else current.observed_at,
                mapped_at,
                tuple(
                    SupervisedSourceReceipt(
                        operation_id=op,
                        source_revision_id=revision,
                        resource_version=version,
                        observed_at=observed_at,
                        row_count=row_count,
                    )
                    for op, revision, version, observed_at, row_count in rows[
                        :MAX_SUPERVISED_SOURCE_HISTORY
                    ]
                ),
                len(rows) > MAX_SUPERVISED_SOURCE_HISTORY,
            )

    def completed_capture_source(
        self,
        actor: KakaoSourcePrincipal,
        source_binding_id: str,
        room_id: str,
        *,
        capture_attempt_id: str,
        idempotency_key: str,
        expected_source_revision_id: str | None,
        expected_resource_version: int,
    ) -> AcceptedKakaoSource | None:
        """Recover only this capture's stored result, never the mutable current head."""
        key = validate_kakao_idempotency_key(idempotency_key)
        with self._sessions.begin() as session:
            owner = self._scope(session, actor, source_binding_id, room_id, mutate=True)
            command = session.scalar(
                select(KakaoSourceCommandRecord).where(
                    KakaoSourceCommandRecord.source_binding_id == source_binding_id,
                    KakaoSourceCommandRecord.capture_attempt_id == capture_attempt_id,
                )
            )
            if command is None:
                return None
            if (
                command.owner_operator_id,
                command.room_id,
                command.idempotency_key,
                command.previous_revision_id,
                command.expected_resource_version,
            ) != (owner, room_id, key, expected_source_revision_id, expected_resource_version):
                raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
            if command.state != "COMPLETED":
                return None
            revision_id = command.source_revision_id
        return self.get_source(actor, source_binding_id, room_id, source_revision_id=revision_id)

    def completed_supervised_source(
        self,
        actor: ActorContext,
        binding: str,
        room: str,
        *,
        operation: str,
        lease: str,
        expected_handoff_sha256: str,
        idempotency_key: str,
        expected_source_revision_id: str | None,
        expected_resource_version: int,
    ) -> AcceptedKakaoSource | None:
        """A completed read relies on the accepted proof, not an expired browser directory."""
        with self._sessions.begin() as session:
            authorize_kakao_actor(
                session,
                actor,
                PermissionKey.KAKAO_ARCHIVE_COLLECT,
                now=datetime.now(UTC),
                admin_only=True,
            )
        accepted = self.completed_capture_source(
            actor,
            binding,
            room,
            capture_attempt_id=operation,
            idempotency_key=idempotency_key,
            expected_source_revision_id=expected_source_revision_id,
            expected_resource_version=expected_resource_version,
        )
        if accepted is None:
            return None
        resolution = accepted.resolution
        if not isinstance(resolution, KakaoSupervisedSourceResolution):
            raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID")
        try:
            proof = self._supervised_proof(
                resolution.admission, resolution.created_by, observed_at=resolution.observed_at
            )
        except KakaoArchiveError:
            raise
        except ValueError:
            raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID") from None
        if (proof.operation_id, proof.manual_lease_id, proof.handoff_sha256) != (
            operation,
            lease,
            expected_handoff_sha256,
        ):
            raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
        with self._sessions.begin() as session:
            authorize_kakao_actor(
                session,
                actor,
                PermissionKey.KAKAO_ARCHIVE_COLLECT,
                now=datetime.now(UTC),
                admin_only=True,
            )
            self.validate_accepted_source_metadata(session, actor, (accepted,))
        return AcceptedKakaoSource(resolution, accepted.manifest, accepted.publication_job_id, True)

    def get_source(
        self,
        actor: KakaoSourcePrincipal,
        source_binding_id: str,
        room_id: str,
        *,
        source_revision_id: str,
    ) -> AcceptedKakaoSource:
        """Exact immutable revision read; no current/latest fallback and no runtime work."""
        return self._read_accepted_source(
            actor,
            source_binding_id,
            room_id,
            source_revision_id=source_revision_id,
        )

    def _read_accepted_source(
        self,
        actor: KakaoSourcePrincipal,
        source_binding_id: str,
        room_id: str,
        *,
        source_revision_id: str,
        aligning_for: KakaoAdmittedSourceInput | None = None,
    ) -> AcceptedKakaoSource:
        # Alignment is internal to a currently authorized admission. It needs the
        # exact same-room predecessor, not general authority over historical captures.
        if aligning_for is not None and (source_binding_id, room_id, source_revision_id) != (
            aligning_for.source_binding_id,
            aligning_for.room_id,
            aligning_for.expected_source_revision_id,
        ):
            raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
        with self._sessions.begin() as session:
            owner = self._scope(session, actor, source_binding_id, room_id, mutate=False)
            if aligning_for is not None:
                self._authority(session, actor, aligning_for)
            row = session.scalar(
                select(KakaoSourceRevisionRecord).where(
                    KakaoSourceRevisionRecord.source_revision_id == source_revision_id,
                    KakaoSourceRevisionRecord.owner_operator_id == owner,
                    KakaoSourceRevisionRecord.source_binding_id == source_binding_id,
                    KakaoSourceRevisionRecord.room_id == room_id,
                )
            )
            if row is None:
                raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
            pointer = ArtifactMemberPointer(
                artifact_id=row.manifest_artifact_id,
                artifact_revision_id=row.manifest_artifact_revision_id,
                member_path="resolution.json",
                schema_ref=row.manifest_schema_ref,
                media_type="application/json",
                sha256=row.manifest_sha256,
            )
            validate_source_pointer_metadata(session, pointer)
            expected = (
                row.command_id,
                row.resource_version,
                row.snapshot_revision_id,
                row.normalization_revision_id,
                row.previous_revision_id,
                row.row_count,
                row.observed_at,
                row.created_at,
            )
            job_id = row.publication_job_id
        try:
            contract: type[KakaoSourceResolution] | type[KakaoSupervisedSourceResolution]
            if pointer.schema_ref == SOURCE_RESOLUTION_REF:
                contract = KakaoSourceResolution
            elif pointer.schema_ref == SUPERVISED_SOURCE_RESOLUTION_REF:
                contract = KakaoSupervisedSourceResolution
            else:
                raise ValueError("unsupported stored source contract")
            resolution = contract.model_validate_json(
                self._read(pointer, limit=MAX_RESOLUTION_BYTES)
            )
            admission = resolution.admission
            if (
                resolution.source_revision_id,
                resolution.created_by,
                admission.source_binding_id,
                admission.room_id,
            ) != (source_revision_id, owner, source_binding_id, room_id) or (
                resolution.command_id,
                resolution.resource_version,
                admission.snapshot_revision_id,
                admission.normalization_revision_id,
                admission.expected_source_revision_id,
                len(resolution.rows),
                resolution.observed_at,
                resolution.created_at,
            ) != expected:
                raise ValueError("stored resolution mismatch")
        except (ValueError, AttributeError):
            raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID") from None
        with self._sessions.begin() as session:
            self._scope(session, actor, source_binding_id, room_id, mutate=False)
            if aligning_for is not None:
                self._authority(session, actor, aligning_for)
            elif not isinstance(actor, ActorContext):
                # Accepted-work access is narrower than an authenticated room read:
                # returning a source must also match this exact capture attempt.
                self._authority(session, actor, admission)
            _, revision = validate_source_pointer_metadata(session, pointer)
            if revision.job_id != job_id:
                raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID")
            validate_source_pointer_metadata_batch(session, source_admission_pointers(admission))
        return AcceptedKakaoSource(resolution, pointer, job_id)

    def _photo_review(
        self, accepted: AcceptedKakaoSource
    ) -> AcceptedKakaoCapturePhotoReview | None:
        resolution = accepted.resolution
        admission = resolution.admission
        if isinstance(admission, KakaoSupervisedSourceAdmission):
            return AcceptedKakaoCapturePhotoReview(
                admission.authority.proof,
                self._supervised_proof(
                    admission, resolution.created_by, observed_at=resolution.observed_at
                ),
            )
        with self._sessions.begin() as session:
            pointer = resolve_optional_kakao_json_sibling(
                session,
                admission.authority.capture_result,
                member_path=CAPTURE_REVIEW_PHOTOS_MEMBER,
                schema_ref=CAPTURE_REVIEW_PHOTOS_REF,
            )
        if pointer is None:
            return None
        raw = self._read(pointer, limit=MAX_CAPTURE_REVIEW_PHOTOS_BYTES)
        review = KakaoCaptureReviewPhotos.model_validate_json(raw)
        if raw != canonical_json_bytes(
            review.model_dump(mode="json")
        ) or not review.matches_capture(
            binding_id=admission.source_binding_id,
            room_id=admission.room_id,
            attempt_id=admission.capture_identity,
            command_sha256=admission.authority.command_sha256,
            csv_sha256=admission.source.sha256,
        ):
            raise ValueError("accepted photo review identity mismatch")
        return AcceptedKakaoCapturePhotoReview(pointer, review)

    def resolve_archive_material(
        self,
        actor: KakaoSourcePrincipal,
        source_binding_id: str,
        room_id: str,
        *,
        source_revision_id: str,
    ) -> AcceptedKakaoArchiveMaterial:
        """Exact accepted conversation and original photo pointers; no order promotion."""
        accepted = self.get_source(
            actor, source_binding_id, room_id, source_revision_id=source_revision_id
        )
        admission = accepted.resolution.admission
        try:
            photo_review = self._photo_review(accepted)
            normalization = KakaoMessageNormalization.model_validate_json(
                self._read(admission.normalization, limit=128 * 1024 * 1024)
            )
            snapshot = KakaoRoomSnapshot.model_validate_json(
                self._read(admission.snapshot, limit=32_768)
            )
            if (
                snapshot.source_binding_id,
                snapshot.room_id,
                snapshot.snapshot_revision_id,
                snapshot.source_sha256,
                snapshot.observed_at_utc,
            ) != (
                source_binding_id,
                room_id,
                admission.snapshot_revision_id,
                admission.source.sha256,
                accepted.resolution.observed_at,
            ):
                raise ValueError("accepted snapshot identity mismatch")
            photos: dict[str, KakaoStudentArchivePhoto] = {}
            receipts: dict[tuple[str, str, str], KakaoMediaBlobReceipt] = {}
            photo_pairs = (
                *(
                    (attachment.original, attachment.media_receipt, None)
                    for attachment in admission.attachments
                ),
                *(
                    (candidate.original, candidate.media_receipt, candidate.byte_count)
                    for candidate in (photo_review.evidence.photos if photo_review else ())
                ),
            )
            for original, manifest, expected_size in photo_pairs:
                if original is None or manifest is None:
                    continue
                member = manifest.artifact_revision_id, manifest.member_path, manifest.sha256
                receipt = receipts.get(member)
                if receipt is None:
                    receipt = KakaoMediaBlobReceipt.model_validate_json(
                        self._read(manifest, limit=32_768)
                    )
                    receipts[member] = receipt
                if (receipt.source_binding_id, receipt.source_sha256, receipt.media_type) != (
                    source_binding_id,
                    original.sha256,
                    original.media_type,
                ) or (expected_size is not None and receipt.source_bytes != expected_size):
                    raise ValueError("accepted photo receipt mismatch")
                prior = photos.get(original.sha256)
                if prior is None:
                    photos[original.sha256] = KakaoStudentArchivePhoto(
                        original=original, byte_count=receipt.source_bytes
                    )
                elif (prior.byte_count, prior.original.media_type) != (
                    receipt.source_bytes,
                    receipt.media_type,
                ):
                    raise ValueError("accepted photo receipt mismatch")
        except KakaoArchiveError:
            raise
        except (ValueError, AttributeError):
            raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID") from None
        material = AcceptedKakaoArchiveMaterial(
            accepted, normalization, snapshot, tuple(photos.values()), photo_review
        )
        with self._sessions.begin() as session:
            self.validate_archive_material_metadata(session, actor, material)
        return material

    def validate_archive_material_metadata(
        self, session: Session, actor: KakaoSourcePrincipal, material: AcceptedKakaoArchiveMaterial
    ) -> None:
        self.validate_accepted_source_metadata(session, actor, (material.accepted,))
        if material.photo_review is not None:
            review = material.photo_review
            validate_source_pointer_metadata_batch(
                session, (review.pointer, *review.evidence.references())
            )

    def resolve_question_source(
        self,
        actor: KakaoSourcePrincipal,
        source_binding_id: str,
        room_id: str,
        *,
        source_revision_id: str,
    ) -> ResolvedKakaoQuestionSource:
        """One exact accepted source, for reuse across all its selected questions.

        No owner handoff or latest fallback: the caller retains the same actor and
        resolves each distinct source revision once per bounded application request.
        """
        return self.resolve_question_source_context(
            actor, source_binding_id, room_id, source_revision_id=source_revision_id
        ).resolved

    def resolve_question_source_context(
        self,
        actor: KakaoSourcePrincipal,
        source_binding_id: str,
        room_id: str,
        *,
        source_revision_id: str,
    ) -> AcceptedKakaoQuestionSource:
        """Read once, retaining immutable source provenance for post-I/O adoption."""
        return self._resolve_question_source_context(
            actor,
            source_binding_id,
            room_id,
            source_revision_id,
            purpose="CANDIDATE",
        )

    def resolve_report_question_source_context(
        self, actor: ActorContext, source_binding_id: str, room_id: str, *, source_revision_id: str
    ) -> AcceptedKakaoQuestionSource:
        """Resolve an exact original for scoped review; never build a turn from unknown order."""
        return self._resolve_question_source_context(
            actor,
            source_binding_id,
            room_id,
            source_revision_id,
            purpose="REPORT_REVIEW",
        )

    def _resolve_question_source_context(
        self,
        actor: KakaoSourcePrincipal,
        source_binding_id: str,
        room_id: str,
        source_revision_id: str,
        *,
        purpose: Literal["CANDIDATE", "REPORT_REVIEW"],
    ) -> AcceptedKakaoQuestionSource:
        accepted = self.get_source(
            actor, source_binding_id, room_id, source_revision_id=source_revision_id
        )
        resolution = accepted.resolution
        admission = resolution.admission
        try:
            normalization = KakaoMessageNormalization.model_validate_json(
                self._read(admission.normalization, limit=128 * 1024 * 1024)
            )
            if (
                (
                    normalization.source_binding_id,
                    normalization.room_id,
                    normalization.snapshot_revision_id,
                    normalization.normalization_revision_id,
                )
                != (
                    source_binding_id,
                    room_id,
                    admission.snapshot_revision_id,
                    admission.normalization_revision_id,
                )
                or normalization.source_sha256 != admission.source.sha256
                or normalization.observed_at_utc != resolution.observed_at
                or tuple(message.row_ordinal for message in normalization.messages)
                != tuple(row.row_ordinal for row in resolution.rows)
            ):
                raise ValueError("accepted normalization identity mismatch")
            observations = {
                attachment.attachment_id: attachment
                for message in normalization.messages
                for attachment in message.attachments
            }
            if set(observations) != {
                attachment.attachment_id for attachment in admission.attachments
            }:
                raise ValueError("accepted attachment coverage mismatch")
            attachments = {}
            for attachment in admission.attachments:
                observation = observations[attachment.attachment_id]
                if observation.attachment_revision_id != attachment.attachment_revision_id or (
                    observation.availability == "available"
                ) != (attachment.original is not None):
                    raise ValueError("accepted attachment revision mismatch")
                if attachment.original is not None:
                    attachments[attachment.attachment_id] = KakaoAttachmentSource(
                        attachment.attachment_revision_id, attachment.original, attachment.quality
                    )
            if purpose == "CANDIDATE" and normalization.source_order == "unknown":
                raise KakaoArchiveError("KAKAO_ARCHIVE_SOURCE_ORDER_UNVERIFIED")
            resolved = ResolvedKakaoQuestionSource(
                normalization,
                admission.normalization,
                {row.row_ordinal: row.occurrence_id for row in resolution.rows},
                attachments,
            )
            photo_review = self._photo_review(accepted) if purpose == "REPORT_REVIEW" else None
        except KakaoArchiveError:
            raise
        except (ValueError, AttributeError):
            raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID") from None
        # File I/O is complete. Recheck the actual owner's mutable access and the
        # same immutable source closure before returning any original content.
        with self._sessions.begin() as session:
            self.validate_accepted_source_metadata(session, actor, (accepted,))
        return AcceptedKakaoQuestionSource(accepted, resolved, photo_review)

    def validate_question_source_metadata(
        self,
        session: Session,
        actor: KakaoSourcePrincipal,
        contexts: tuple[AcceptedKakaoQuestionSource, ...],
    ) -> None:
        """Current source ACL/lifecycle in a caller's short transaction; no file I/O.

        Only already-resolved contexts enter here. Norm/image checks alone would
        miss withdrawal of the accepted resolution, raw snapshot or capture proof.
        """
        for item in contexts:
            admission = item.accepted.resolution.admission
            if (
                item.resolved.normalization.normalization_revision_id
                != admission.normalization_revision_id
                or item.resolved.pointer != admission.normalization
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID")
        self.validate_accepted_source_metadata(
            session, actor, tuple(item.accepted for item in contexts)
        )
        proofs = tuple(
            dict.fromkeys(
                pointer
                for item in contexts
                if item.photo_review is not None
                for pointer in (item.photo_review.pointer, *item.photo_review.evidence.references())
            )
        )
        validate_source_pointer_metadata_batch(session, proofs)

    def validate_accepted_source_metadata(
        self,
        session: Session,
        actor: KakaoSourcePrincipal,
        sources: tuple[AcceptedKakaoSource, ...],
    ) -> None:
        """Authorize exact accepted pointers, including the original capture closure."""
        scopes = {
            (
                accepted.resolution.admission.source_binding_id,
                accepted.resolution.admission.room_id,
            )
            for accepted in sources
        }
        grouped: dict[str, list[str]] = {}
        for binding, room in scopes:
            grouped.setdefault(binding, []).append(room)
        if isinstance(actor, ActorContext):
            binding_owners = {
                binding: authorize_kakao_room_scopes(
                    session, actor, binding, tuple(rooms), PermissionKey.KAKAO_ARCHIVE_READ
                )
                for binding, rooms in grouped.items()
            }
        else:
            access = self.authorization(actor)
            binding_owners = {}
            for binding, room in scopes:
                owner, _ = access.authorize_room(
                    session, binding, room, PermissionKey.KAKAO_ARCHIVE_READ, lock=False
                )
                binding_owners[binding] = owner
            for accepted in sources:
                self._authority(session, actor, accepted.resolution.admission)
        expected = {accepted.resolution.source_revision_id: accepted for accepted in sources}
        if len(expected) != len(sources):
            raise KakaoArchiveError("KAKAO_ARCHIVE_SOURCE_DUPLICATED")
        rows = tuple(
            session.scalars(
                select(KakaoSourceRevisionRecord).where(
                    KakaoSourceRevisionRecord.source_revision_id.in_(tuple(expected))
                )
            )
        )
        if len(rows) != len(expected):
            raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
        pointers: list[ArtifactMemberPointer] = []
        for row in rows:
            accepted = expected[row.source_revision_id]
            admission = accepted.resolution.admission
            if row.owner_operator_id != binding_owners[admission.source_binding_id] or (
                row.source_binding_id,
                row.room_id,
                row.normalization_revision_id,
                row.manifest_artifact_id,
                row.manifest_artifact_revision_id,
                row.manifest_sha256,
                row.manifest_schema_ref,
                row.publication_job_id,
            ) != (
                admission.source_binding_id,
                admission.room_id,
                admission.normalization_revision_id,
                accepted.manifest.artifact_id,
                accepted.manifest.artifact_revision_id,
                accepted.manifest.sha256,
                accepted.manifest.schema_ref,
                accepted.publication_job_id,
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_SOURCE_INVALID")
            pointers.extend((accepted.manifest, *source_admission_pointers(admission)))
        validate_source_pointer_metadata_batch(session, tuple(pointers))
