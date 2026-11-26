"""Install the private archive only on the existing Catalog/Orchestrator owner."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from eom_orchestrator.kakao_student_archive import KakaoStudentArchivePublisher
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import Engine

from .kakao_source_access import KakaoSourceAuthorization
from .kakao_student_archive_projection import KakaoStudentArchiveProjection
from .kakao_student_archive_updates import (
    KakaoStudentArchiveUpdate,
    KakaoStudentArchiveUpdateStore,
    record_student_archive_update,
)
from .kakao_supervised_archive_access import AcceptedSupervisedArchiveRead

if TYPE_CHECKING:
    from .kakao_collection_attempt_service import KakaoCollectionAttemptService
    from .kakao_source_service import StudentArchiveUpdateRecorder

_PRIVATE_ROOT = Path("/mnt/nas/eom/kakao-student-archives")


def student_archive_recorder(environment: Mapping[str, str]) -> StudentArchiveUpdateRecorder | None:
    mode = environment.get("EOM_KAKAO_STUDENT_ARCHIVE_MODE", "DISABLED")
    if mode == "DISABLED":
        return None
    if mode != "PRIVATE_NAS":
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CONFIGURATION_INVALID")
    return record_student_archive_update


def build_student_archive_projection(
    engine: Engine, attempts: KakaoCollectionAttemptService | None
) -> KakaoStudentArchiveProjection:
    if attempts is None:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CONFIGURATION_INVALID")

    @contextmanager
    def open_photo(pointer: ArtifactMemberPointer, size: int) -> Iterator[BinaryIO]:
        verified = attempts.artifacts.open_verified_member(
            artifact_id=pointer.artifact_id,
            revision_id=pointer.artifact_revision_id,
            member_path=pointer.member_path,
            sha256=pointer.sha256,
            media_type=pointer.media_type,
            schema_ref=pointer.schema_ref,
            max_bytes=size,
        )
        with verified.stream as stream:
            if verified.content_length != size:
                raise ValueError("KAKAO_STUDENT_ARCHIVE_PHOTO_HASH_MISMATCH")
            yield stream

    def access_for_capture(update: KakaoStudentArchiveUpdate) -> KakaoSourceAuthorization:
        if update.capture_attempt_id.startswith("kakaosupervised_"):
            return AcceptedSupervisedArchiveRead(update)
        return attempts.accepted_source_access(update.capture_attempt_id)

    return KakaoStudentArchiveProjection(
        KakaoStudentArchiveUpdateStore(engine),
        attempts.sources,
        access_for_capture,
        KakaoStudentArchivePublisher(_PRIVATE_ROOT, open_photo),
    )
