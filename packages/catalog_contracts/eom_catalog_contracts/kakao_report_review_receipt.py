"""Immutable, content-free evidence of the operator's report selection."""

from datetime import date
from typing import Literal, Self

from eom_kakao_archive_contracts.report_coupling import (
    MAX_REPORT_MESSAGES,
    MAX_REPORT_PHOTOS,
    MessageKey,
    TimeBasis,
)
from eom_protocol.artifact_members import ArtifactMemberPointer
from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import Field, model_validator

from .kakao_question import OperatorId
from .kakao_report_evidence import ReportMessageReference, ReportPhotoReference
from .kakao_report_requests import KakaoReportSourcePin
from .kakao_report_review import KakaoReportGroupReview
from .kakao_students import KakaoStudentId, KakaoStudentRevisionId
from .models import FrozenModel, UtcDatetime
from .validation import validate_contract

REPORT_REVIEW_RECEIPT_REF = "eom://schemas/kakao-archive/report-review-receipt-v1/1.0"
REPORT_REVIEW_RECEIPT_MEMBER = "report-review.json"
REPORT_REVIEW_LINKS_REF = "eom://schemas/kakao-archive/report-review-links-v1/1.0"
REPORT_REVIEW_LINKS_MEMBER = "report-review-links.json"
_INVALID = "KAKAO_REPORT_REVIEW_RECEIPT_INVALID"


class KakaoReportReviewLinks(FrozenModel):
    schema_version: Literal["kakao-report-review-links/1.0"] = "kakao-report-review-links/1.0"
    receipts: tuple[ArtifactMemberPointer, ...] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def exact_unique_revisions(self) -> Self:
        try:
            validate_contract("kakao-report-review-links-v1", self.model_dump(mode="json"))
        except SchemaValidationError:
            raise ValueError(_INVALID) from None
        if len({(pin.artifact_id, pin.artifact_revision_id) for pin in self.receipts}) != len(
            self.receipts
        ):
            raise ValueError(_INVALID)
        return self


class KakaoReportReviewedMessage(FrozenModel):
    reference: ReportMessageReference
    role: Literal["student", "staff"]


class KakaoReportReviewedPhoto(FrozenModel):
    """Only an unresolved source photo needs a human proof; direct originals stay direct."""

    reference: ReportPhotoReference
    message_key: MessageKey


class KakaoReportReviewReceipt(FrozenModel):
    schema_version: Literal["kakao-report-review-receipt/1.0"] = "kakao-report-review-receipt/1.0"
    review: KakaoReportGroupReview
    source: KakaoReportSourcePin
    student_id: KakaoStudentId
    student_display_revision_id: KakaoStudentRevisionId
    reviewed_by: OperatorId
    reviewed_at: UtcDatetime
    first_local_date: date
    time_basis: TimeBasis
    input_index: ArtifactMemberPointer
    result: ArtifactMemberPointer
    messages: tuple[KakaoReportReviewedMessage, ...] = Field(
        min_length=1, max_length=MAX_REPORT_MESSAGES
    )
    manual_photos: tuple[KakaoReportReviewedPhoto, ...] = Field(max_length=MAX_REPORT_PHOTOS)

    @model_validator(mode="after")
    def exact_evidence(self) -> Self:
        try:
            validate_contract("kakao-report-review-receipt-v1", self.model_dump(mode="json"))
        except SchemaValidationError:
            raise ValueError(_INVALID) from None
        expected_messages = (
            *((key, "student") for key in self.review.student_message_keys),
            *((key, "staff") for key in self.review.reply_message_keys),
        )
        actual_messages = tuple((item.reference.key, item.role) for item in self.messages)
        expected_links = {
            entry.photo_key: entry.message_key for entry in self.review.confirmed_photos
        }
        actual_links = {entry.reference.key: entry.message_key for entry in self.manual_photos}
        revision = self.source.source_revision_id
        if (
            self.result.sha256 != self.review.expected_result_sha256
            or actual_messages != expected_messages
            or any(item.reference.source_revision_id != revision for item in self.messages)
            or len({item.reference.row_ordinal for item in self.messages}) != len(self.messages)
            or len({item.reference.occurrence_id for item in self.messages}) != len(self.messages)
            or actual_links != expected_links
            or len(actual_links) != len(self.manual_photos)
            or any(
                item.reference.source_revision_id != revision
                or item.reference.review_evidence is None
                or item.reference.attachment_revision_id is not None
                for item in self.manual_photos
            )
        ):
            raise ValueError(_INVALID)
        return self

    def references(self) -> tuple[ArtifactMemberPointer, ...]:
        return tuple(
            dict.fromkeys(
                (
                    self.source.resolution,
                    self.input_index,
                    self.result,
                    *(
                        pointer
                        for item in self.manual_photos
                        for pointer in (
                            item.reference.original,
                            item.reference.media_receipt,
                            item.reference.review_evidence,
                        )
                        if pointer is not None
                    ),
                )
            )
        )
