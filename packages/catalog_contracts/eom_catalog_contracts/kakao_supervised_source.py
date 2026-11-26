"""An authenticated Catalog intake record; neither a browser result nor a permission."""

from typing import Annotated, Literal, Self

from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId, KakaoRoomId
from .kakao_capture_review_photos import KakaoCaptureReviewPhoto
from .kakao_rooms import ROOM_OBSERVATION_REF
from .models import FrozenModel, Sha256, UtcDatetime
from .validation import validate_contract

SUPERVISED_PROOF_REF = "eom://schemas/kakao-archive/supervised-source-proof-v1/1.0"
SUPERVISED_PROOF_MEMBER = "supervised-proof.json"
MAX_SUPERVISED_PROOF_BYTES = 32_768
SupervisedSourceOperationId = Annotated[str, Field(pattern=r"^kakaosupervised_[0-9a-f]{32}$")]


def photo_references(
    photos: tuple[KakaoCaptureReviewPhoto, ...],
) -> tuple[ArtifactMemberPointer, ...]:
    return tuple(
        dict.fromkeys(
            pointer for photo in photos for pointer in (photo.original, photo.media_receipt)
        )
    )


class KakaoSupervisedSourceProof(FrozenModel):
    schema_version: Literal["kakao-supervised-source-proof/1.0"] = (
        "kakao-supervised-source-proof/1.0"
    )
    source_binding_id: KakaoBindingId
    room_id: KakaoRoomId
    owner_operator_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    operation_id: SupervisedSourceOperationId
    manual_lease_id: str = Field(pattern=r"^kakaoremotelease_[0-9a-f]{32}$")
    browser_run_id: str = Field(pattern=r"^kakaobrowserrun_[0-9a-f]{32}$")
    fence_epoch: int = Field(strict=True, ge=1, le=2147483647)
    binding_resource_version: int = Field(strict=True, ge=1, le=2147483647)
    room_observation: ArtifactMemberPointer
    command_sha256: Sha256
    result_sha256: Sha256
    handoff_sha256: Sha256
    terminal_state: Literal["FILES_RECEIVED", "STOPPED", "FAILED"]
    observed_at: UtcDatetime
    csv_sha256: Sha256
    csv_bytes: int = Field(strict=True, ge=1, le=32 * 1024 * 1024)
    photos: tuple[KakaoCaptureReviewPhoto, ...] = Field(max_length=6)
    rejected_count: int = Field(strict=True, ge=0, le=6)
    media_incomplete: bool = Field(strict=True)

    @model_validator(mode="after")
    def exact_members(self) -> Self:
        ordinals = tuple(photo.ordinal for photo in self.photos)
        if (
            (
                self.room_observation.schema_ref,
                self.room_observation.media_type,
                self.room_observation.member_path,
            )
            != (ROOM_OBSERVATION_REF, "application/json", "observation.json")
            or ordinals != tuple(sorted(set(ordinals)))
            or len(ordinals) + self.rejected_count > 6
            or any(ordinal > len(ordinals) + self.rejected_count for ordinal in ordinals)
            or (
                (self.rejected_count or self.terminal_state != "FILES_RECEIVED")
                and not self.media_incomplete
            )
        ):
            raise ValueError("KAKAO_ARCHIVE_SUPERVISED_PROOF_INVALID")
        validate_contract("kakao-supervised-source-proof-v1", self.model_dump(mode="json"))
        return self

    def references(self) -> tuple[ArtifactMemberPointer, ...]:
        return photo_references(self.photos)
