"""Bounded room-only photo candidates pinned to one accepted capture result."""

from typing import Literal, Self

from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId, KakaoRoomId
from .kakao_media import MAX_MEDIA_BYTES, MEDIA_BLOB_REF, MEDIA_FORMAT_REF
from .models import FrozenModel, Sha256
from .validation import validate_contract

CAPTURE_REVIEW_PHOTOS_REF = "eom://schemas/kakao-archive/capture-review-photos-v1/1.0"
CAPTURE_REVIEW_PHOTOS_MEMBER = "review-photos.json"
MAX_CAPTURE_REVIEW_PHOTOS_BYTES = 32_768
type ReviewPhotoReason = Literal["DIRECT_SAME_ROOM", "ROW_NOT_UNIQUE"]


class KakaoCaptureReviewPhoto(FrozenModel):
    ordinal: int = Field(strict=True, ge=1, le=6)
    disposition: Literal["UNASSIGNED"] = "UNASSIGNED"
    reason: ReviewPhotoReason
    original: ArtifactMemberPointer
    media_receipt: ArtifactMemberPointer
    byte_count: int = Field(strict=True, ge=1, le=MAX_MEDIA_BYTES)

    @model_validator(mode="after")
    def exact_media_pair(self) -> Self:
        original, receipt = self.original, self.media_receipt
        extensions = {"image/png": "png", "image/jpeg": "jpeg", "image/webp": "webp"}
        extension = extensions.get(original.media_type)
        if (
            extension is None
            or original.schema_ref != MEDIA_FORMAT_REF
            or original.member_path != f"original.{extension}"
            or (receipt.schema_ref, receipt.media_type, receipt.member_path)
            != (MEDIA_BLOB_REF, "application/json", "media.json")
            or (original.artifact_id, original.artifact_revision_id)
            != (receipt.artifact_id, receipt.artifact_revision_id)
        ):
            raise ValueError("KAKAO_ARCHIVE_REVIEW_PHOTO_INVALID")
        return self


class KakaoCaptureReviewPhotos(FrozenModel):
    schema_version: Literal["kakao-capture-review-photos/1.0"] = "kakao-capture-review-photos/1.0"
    source_binding_id: KakaoBindingId
    room_id: KakaoRoomId
    attempt_id: str = Field(pattern=r"^kakaoattempt_[0-9a-f]{32}$")
    command_sha256: Sha256
    csv_sha256: Sha256
    handoff_sha256: Sha256
    photos: tuple[KakaoCaptureReviewPhoto, ...] = Field(max_length=6)
    rejected_count: int = Field(strict=True, ge=0, le=6)

    @model_validator(mode="after")
    def exact_occurrences(self) -> Self:
        ordinals = tuple(photo.ordinal for photo in self.photos)
        if (
            ordinals != tuple(sorted(set(ordinals)))
            or not 1 <= len(ordinals) + self.rejected_count <= 6
        ):
            raise ValueError("KAKAO_ARCHIVE_REVIEW_PHOTO_INVALID")
        validate_contract("kakao-capture-review-photos-v1", self.model_dump(mode="json"))
        return self

    def references(self) -> tuple[ArtifactMemberPointer, ...]:
        return tuple(
            dict.fromkeys(
                pointer
                for photo in self.photos
                for pointer in (photo.original, photo.media_receipt)
            )
        )

    def matches_capture(
        self,
        *,
        binding_id: str,
        room_id: str,
        attempt_id: str,
        command_sha256: str,
        csv_sha256: str,
    ) -> bool:
        return (
            self.source_binding_id,
            self.room_id,
            self.attempt_id,
            self.command_sha256,
            self.csv_sha256,
        ) == (binding_id, room_id, attempt_id, command_sha256, csv_sha256)
