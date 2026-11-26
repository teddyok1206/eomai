"""Ordered report request state; execution/Artifact pins remain private to the owner."""

from typing import Annotated, Literal, Self

from eom_kakao_archive_contracts.report_coupling import KakaoReportPeriod
from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId
from .kakao_report_evidence import ReportChildId
from .kakao_report_requests import MAX_REPORT_STUDENTS
from .kakao_students import KakaoStudentId
from .models import FrozenModel, UtcDatetime
from .validation import validate_contract

type ReportBatchId = Annotated[str, Field(pattern=r"^kakaoreportbatch_[0-9a-f]{32}$")]
type ReportChildState = Literal["WAITING", "PREPARED", "SUBMITTED", "DRAFT_READY", "FAILED"]
TERMINAL_REPORT_STATES = frozenset({"DRAFT_READY", "FAILED"})
REPORT_ERROR_PATTERN = r"^KAKAO_REPORT_[A-Z0-9_]{2,80}$"


class KakaoReportChildStatus(FrozenModel):
    child_id: ReportChildId
    student_id: KakaoStudentId
    ordinal: int = Field(strict=True, ge=1, le=MAX_REPORT_STUDENTS)
    state: ReportChildState
    error_code: str | None = Field(pattern=REPORT_ERROR_PATTERN)

    @model_validator(mode="after")
    def content_free_terminal_error(self) -> Self:
        if (self.state == "FAILED") != (self.error_code is not None):
            raise ValueError("KAKAO_REPORT_STORED_STATE_INVALID")
        return self


class KakaoReportBatchStatus(FrozenModel):
    schema_version: Literal["kakao-report-batch-state/1.0"] = "kakao-report-batch-state/1.0"
    batch_id: ReportBatchId
    source_binding_id: KakaoBindingId
    period: KakaoReportPeriod
    created_at: UtcDatetime
    children: tuple[KakaoReportChildStatus, ...] = Field(
        min_length=1, max_length=MAX_REPORT_STUDENTS
    )

    @model_validator(mode="after")
    def ordered_children(self) -> Self:
        if (
            tuple(child.ordinal for child in self.children)
            != tuple(range(1, len(self.children) + 1))
            or len({child.child_id for child in self.children}) != len(self.children)
            or len({child.student_id for child in self.children}) != len(self.children)
        ):
            raise ValueError("KAKAO_REPORT_STORED_STATE_INVALID")
        found_pending = False
        for child in self.children:
            if found_pending and child.state != "WAITING":
                raise ValueError("KAKAO_REPORT_STORED_STATE_INVALID")
            if child.state not in TERMINAL_REPORT_STATES:
                found_pending = True
        validate_contract("kakao-report-batch-state-v1", self.model_dump(mode="json"))
        return self
