"""Catalog validation of pointer-free report request state."""

from typing import Self

from eom_kakao_archive_contracts.report_workspace import (
    REPORT_ERROR_PATTERN as REPORT_ERROR_PATTERN,
)
from eom_kakao_archive_contracts.report_workspace import (
    TERMINAL_REPORT_STATES as TERMINAL_REPORT_STATES,
)
from eom_kakao_archive_contracts.report_workspace import (
    KakaoReportChildStatus as KakaoReportChildStatus,
)
from eom_kakao_archive_contracts.report_workspace import ReportBatchId as ReportBatchId
from eom_kakao_archive_contracts.report_workspace import ReportBatchStatus
from eom_kakao_archive_contracts.report_workspace import ReportChildState as ReportChildState
from pydantic import model_validator

from .validation import validate_contract


class KakaoReportBatchStatus(ReportBatchStatus):
    @model_validator(mode="after")
    def installed_contract(self) -> Self:
        validate_contract("kakao-report-batch-state-v1", self.model_dump(mode="json"))
        return self
