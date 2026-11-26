"""Pointer manifest for a private, materialized student archive, not source authority."""

from dataclasses import dataclass, field
from typing import Annotated, Literal, Self

from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId, KakaoRoomId
from .kakao_media import MEDIA_FORMAT_REF
from .kakao_source import SOURCE_RESOLUTION_REFS, SourceRevisionId
from .kakao_students import KakaoStudentId, KakaoStudentRevisionId
from .models import FrozenModel, Sha256, UtcDatetime
from .validation import validate_contract

CSV_MAX_BYTES = 128 * 1024 * 1024
CSV_MAX_ROWS = 200_000
PHOTO_MAX_BYTES = 32 * 1024 * 1024
ARCHIVE_MAX_PHOTOS = 20_000
ARCHIVE_MAX_ROOMS = 64
type Version = Annotated[int, Field(strict=True, ge=1, le=2147483647)]
type ArchiveCoverage = Literal["FULL_ACCESSIBLE_HISTORY", "PARTIAL", "UNKNOWN"]


class KakaoStudentArchiveRoomPin(FrozenModel):
    source_binding_id: KakaoBindingId
    room_id: KakaoRoomId
    mapping_revision_id: str = Field(pattern=r"^kakaomappingrev_[0-9a-f]{32}$")
    source_revision_id: SourceRevisionId
    source_resource_version: Version
    source_resolution: ArtifactMemberPointer
    coverage: ArchiveCoverage

    @model_validator(mode="after")
    def correct_resolution_schema(self) -> Self:
        if self.source_resolution.schema_ref not in SOURCE_RESOLUTION_REFS or (
            self.source_resolution.media_type,
            self.source_resolution.member_path,
        ) != ("application/json", "resolution.json"):
            raise ValueError("KAKAO_STUDENT_ARCHIVE_SOURCE_POINTER_INVALID")
        return self


class KakaoStudentArchivePhoto(FrozenModel):
    original: ArtifactMemberPointer
    byte_count: int = Field(strict=True, ge=1, le=PHOTO_MAX_BYTES)

    @model_validator(mode="after")
    def correct_photo_schema(self) -> Self:
        if self.original.schema_ref != MEDIA_FORMAT_REF or self.original.media_type not in {
            "image/png",
            "image/jpeg",
            "image/webp",
        }:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_PHOTO_POINTER_INVALID")
        return self


class KakaoStudentArchiveCsv(FrozenModel):
    sha256: Sha256
    byte_count: int = Field(strict=True, ge=1, le=CSV_MAX_BYTES)
    row_count: int = Field(strict=True, ge=0, le=CSV_MAX_ROWS)


class KakaoStudentArchiveManifest(FrozenModel):
    schema_version: Literal["kakao-student-archive-manifest/1.0"] = (
        "kakao-student-archive-manifest/1.0"
    )
    student_id: KakaoStudentId
    label_revision_id: KakaoStudentRevisionId
    generation: Version
    updated_at_utc: UtcDatetime
    csv: KakaoStudentArchiveCsv
    rooms: tuple[KakaoStudentArchiveRoomPin, ...] = Field(
        min_length=1, max_length=ARCHIVE_MAX_ROOMS
    )
    photos: tuple[KakaoStudentArchivePhoto, ...] = Field(max_length=ARCHIVE_MAX_PHOTOS)

    @model_validator(mode="after")
    def exact_membership(self) -> Self:
        rooms = tuple(room.room_id for room in self.rooms)
        photos = tuple(photo.original.sha256 for photo in self.photos)
        if rooms != tuple(sorted(set(rooms))) or photos != tuple(sorted(set(photos))):
            raise ValueError("KAKAO_STUDENT_ARCHIVE_MEMBERSHIP_INVALID")
        validate_contract("kakao-student-archive-manifest-v1", self.model_dump(mode="json"))
        return self


@dataclass(frozen=True, slots=True)
class StudentArchiveView:
    """Bytes are materialized only when preparing or reading the current view."""

    manifest: KakaoStudentArchiveManifest
    csv: bytes = field(repr=False)
