"""A human's bounded selections from one exact private report result."""

from typing import Literal, Self

from eom_kakao_archive_contracts.report_coupling import (
    MAX_REPORT_MESSAGES,
    MAX_REPORT_PHOTOS,
    MessageKey,
    PhotoKey,
)
from eom_kakao_archive_contracts.report_workspace import ReportBatchId
from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId
from .kakao_report_evidence import ReportChildId
from .models import FrozenModel, Sha256
from .validation import validate_contract


class KakaoReportPhotoConfirmation(FrozenModel):
    photo_key: PhotoKey
    message_key: MessageKey


class KakaoReportGroupReview(FrozenModel):
    schema_version: Literal["kakao-report-group-review/1.0"] = "kakao-report-group-review/1.0"
    source_binding_id: KakaoBindingId
    batch_id: ReportBatchId
    child_id: ReportChildId
    expected_result_sha256: Sha256
    group_ordinal: int = Field(strict=True, ge=1, le=160)
    student_message_keys: tuple[MessageKey, ...] = Field(
        min_length=1, max_length=MAX_REPORT_MESSAGES
    )
    reply_message_keys: tuple[MessageKey, ...] = Field(max_length=MAX_REPORT_MESSAGES)
    confirmed_photos: tuple[KakaoReportPhotoConfirmation, ...] = Field(max_length=MAX_REPORT_PHOTOS)

    @model_validator(mode="after")
    def exact_selection(self) -> Self:
        try:
            validate_contract("kakao-report-group-review-v1", self.model_dump(mode="json"))
        except SchemaValidationError:
            raise ValueError("KAKAO_REPORT_REVIEW_SELECTION_INVALID") from None
        student, staff = set(self.student_message_keys), set(self.reply_message_keys)
        targets = student | staff
        if (
            student & staff
            or len(targets) > MAX_REPORT_MESSAGES
            or len({photo.photo_key for photo in self.confirmed_photos})
            != len(self.confirmed_photos)
            or any(photo.message_key not in targets for photo in self.confirmed_photos)
        ):
            raise ValueError("KAKAO_REPORT_REVIEW_SELECTION_INVALID")
        return self
