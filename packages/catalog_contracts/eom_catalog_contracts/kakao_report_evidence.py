"""Private immutable correspondence from a shared-slot input to one learner's originals."""

from typing import Annotated, Literal, Self

from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.report_coupling import (
    MAX_REPORT_MESSAGES,
    MAX_REPORT_PHOTOS,
    KakaoReportCouplingInput,
    MessageKey,
    PhotoKey,
)
from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import Field, StrictBool, model_validator

from .kakao_archive import RowOrdinal
from .kakao_capture_review_photos import CAPTURE_REVIEW_PHOTOS_MEMBER, CAPTURE_REVIEW_PHOTOS_REF
from .kakao_media import MAX_MEDIA_BYTES, MEDIA_BLOB_REF, MEDIA_FORMAT_REF
from .kakao_report_requests import KakaoReportStudentSources
from .kakao_source import SourceRevisionId
from .kakao_supervised_source import SUPERVISED_PROOF_MEMBER, SUPERVISED_PROOF_REF
from .models import FrozenModel, Sha256
from .validation import validate_contract

REPORT_EVIDENCE_REF = "eom://schemas/kakao-archive/report-evidence-index-v1/1.0"
REPORT_EVIDENCE_MEMBER = "report-index.json"
REPORT_INPUT_REF = "eom://schemas/kakao-archive/report-coupling-input-v1/1.0"
REPORT_INPUT_MEMBER = "report-input.json"
MAX_REPORT_INDEX_BYTES = 256 * 1024
type ReportChildId = Annotated[str, Field(pattern=r"^kakaoreportchild_[0-9a-f]{32}$")]
_ERROR = "KAKAO_REPORT_EVIDENCE_INDEX_INVALID"


class ReportMessageReference(FrozenModel):
    key: MessageKey
    source_revision_id: SourceRevisionId
    row_ordinal: RowOrdinal
    occurrence_id: str = Field(pattern=r"^kakaomessage_[0-9a-f]{32}$")


class ReportPhotoReference(FrozenModel):
    key: PhotoKey | None = None
    source_revision_id: SourceRevisionId
    original: ArtifactMemberPointer
    media_receipt: ArtifactMemberPointer
    byte_count: int = Field(strict=True, ge=1, le=MAX_MEDIA_BYTES)
    attachment_revision_id: str | None = Field(
        default=None, pattern=r"^kakaoattachmentrev_[0-9a-f]{32}$"
    )
    review_evidence: ArtifactMemberPointer | None = None
    review_ordinal: int | None = Field(default=None, strict=True, ge=1, le=6)

    @model_validator(mode="after")
    def exact_photo(self) -> Self:
        direct = self.attachment_revision_id is not None
        review = self.review_evidence
        if (
            self.original.schema_ref != MEDIA_FORMAT_REF
            or self.original.media_type not in {"image/png", "image/jpeg", "image/webp"}
            or (
                self.media_receipt.schema_ref,
                self.media_receipt.media_type,
                self.media_receipt.member_path,
            )
            != (MEDIA_BLOB_REF, "application/json", "media.json")
            or direct == (review is not None)
            or (self.review_ordinal is not None) != (review is not None)
            or (
                review is not None
                and (
                    (review.schema_ref, review.media_type, review.member_path)
                    not in {
                        (
                            CAPTURE_REVIEW_PHOTOS_REF,
                            "application/json",
                            CAPTURE_REVIEW_PHOTOS_MEMBER,
                        ),
                        (SUPERVISED_PROOF_REF, "application/json", SUPERVISED_PROOF_MEMBER),
                    }
                    or (self.original.artifact_id, self.original.artifact_revision_id)
                    != (self.media_receipt.artifact_id, self.media_receipt.artifact_revision_id)
                )
            )
        ):
            raise ValueError(_ERROR)
        return self


def report_evidence_sha256(
    selection: KakaoReportStudentSources,
    messages: tuple[ReportMessageReference, ...],
    photos: tuple[ReportPhotoReference, ...],
    unplaced_photos: tuple[ReportPhotoReference, ...],
    media_incomplete: bool,
) -> str:
    """Bind same-looking transcripts to distinct exact source and media scopes."""
    return sha256(
        canonical_bytes(
            {
                "selection": selection.model_dump(mode="json"),
                "messages": [message.model_dump(mode="json") for message in messages],
                "photos": [photo.model_dump(mode="json") for photo in photos],
                "unplaced_photos": [photo.model_dump(mode="json") for photo in unplaced_photos],
                "media_incomplete": media_incomplete,
            }
        )
    )


class KakaoReportEvidenceIndex(FrozenModel):
    schema_version: Literal["kakao-report-evidence-index/1.0"] = "kakao-report-evidence-index/1.0"
    child_id: ReportChildId
    selection: KakaoReportStudentSources
    input_sha256: Sha256
    messages: tuple[ReportMessageReference, ...] = Field(
        min_length=1, max_length=MAX_REPORT_MESSAGES
    )
    photos: tuple[ReportPhotoReference, ...] = Field(max_length=MAX_REPORT_PHOTOS)
    unplaced_photos: tuple[ReportPhotoReference, ...] = Field(max_length=72)
    media_incomplete: StrictBool

    @model_validator(mode="after")
    def exact_source_set(self) -> Self:
        revisions = {pin.source_revision_id for pin in self.selection.sources}
        if (
            tuple(message.key for message in self.messages)
            != tuple(f"M{i:04d}" for i in range(1, len(self.messages) + 1))
            or tuple(photo.key for photo in self.photos)
            != tuple(f"P{i:04d}" for i in range(1, len(self.photos) + 1))
            or any(entry.source_revision_id not in revisions for entry in self.messages)
            or any(
                entry.source_revision_id not in revisions
                for entry in (*self.photos, *self.unplaced_photos)
            )
            or any(
                photo.key is not None or photo.review_evidence is None
                for photo in self.unplaced_photos
            )
            or len({(m.source_revision_id, m.row_ordinal) for m in self.messages})
            != len(self.messages)
        ):
            raise ValueError(_ERROR)
        validate_contract("kakao-report-evidence-index-v1", self.model_dump(mode="json"))
        return self

    def references(self) -> tuple[ArtifactMemberPointer, ...]:
        return tuple(
            dict.fromkeys(
                value
                for photo in (*self.photos, *self.unplaced_photos)
                for value in (photo.original, photo.media_receipt, photo.review_evidence)
                if value is not None
            )
        )

    def verify_input(self, payload: bytes) -> KakaoReportCouplingInput:
        if sha256(payload) != self.input_sha256:
            raise ValueError(_ERROR)
        work = KakaoReportCouplingInput.model_validate_json(payload)
        if (
            work.encoded() != payload
            or work.evidence_sha256
            != report_evidence_sha256(
                self.selection,
                self.messages,
                self.photos,
                self.unplaced_photos,
                self.media_incomplete,
            )
            or work.period != self.selection.period
            or tuple(message.key for message in work.messages)
            != tuple(message.key for message in self.messages)
            or tuple(photo.key for photo in work.photos)
            != tuple(photo.key for photo in self.photos)
        ):
            raise ValueError(_ERROR)
        revisions = {message.key: message.source_revision_id for message in self.messages}
        for projected, original in zip(work.photos, self.photos, strict=True):
            source_key = projected.existing_message_key
            if (source_key is None) != (original.attachment_revision_id is None):
                raise ValueError(_ERROR)
            if source_key is not None and revisions[source_key] != original.source_revision_id:
                raise ValueError(_ERROR)
        return work
