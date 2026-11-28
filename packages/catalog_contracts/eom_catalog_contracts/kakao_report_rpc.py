"""API peer frame for authorized report workspace requests."""

from typing import Literal

from eom_kakao_archive_contracts.report_workspace import ReportIntent, ReportOutcome
from pydantic import Field, TypeAdapter

from .kakao_archive_rpc import KAKAO_REPORT_WORKSPACE_OPERATION, RequestId
from .models import FrozenModel, UtcDatetime
from .validation import validate_contract

_SCHEMA = "catalog-kakao-report-workspace-v2"
REPORT_RPC_ERRORS = frozenset(
    {
        "CATALOG_APPLICATION_UNAVAILABLE",
        "CATALOG_APPLICATION_INTERNAL_ERROR",
        "KAKAO_ARCHIVE_REQUEST_INVALID",
        "KAKAO_ARCHIVE_RESULT_INVALID",
        "KAKAO_ARCHIVE_RESULT_TOO_LARGE",
        "KAKAO_ARCHIVE_PERMISSION_DENIED",
        "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND",
        "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT",
        "KAKAO_ARCHIVE_BINDING_RETIRED",
        "KAKAO_ARCHIVE_ROOM_RETIRED",
        "KAKAO_REPORT_DRAFT_NOT_READY",
        "KAKAO_REPORT_SOURCE_SCOPE_CHANGED",
        "KAKAO_REPORT_PHOTO_UNAVAILABLE",
        "KAKAO_ARCHIVE_CANDIDATE_ALREADY_REGISTERED",
        "KAKAO_ARCHIVE_PRECONDITION_FAILED",
        "KAKAO_REPORT_REVIEW_SELECTION_INVALID",
        "KAKAO_REPORT_REVIEW_SOURCE_MISMATCH",
        "KAKAO_ARCHIVE_SOURCE_REFERENCE_INVALID",
        "KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID",
    }
)


class KakaoReportRequest(FrozenModel):
    operation: Literal["KAKAO_REPORT_WORKSPACE"] = KAKAO_REPORT_WORKSPACE_OPERATION
    actor_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    session_id: str = Field(pattern=r"^apisession_[0-9a-f]{32}$")
    request_id: RequestId
    authentication_time: UtcDatetime
    intent: ReportIntent


class KakaoReportSuccess(FrozenModel):
    operation: Literal["KAKAO_REPORT_WORKSPACE"] = KAKAO_REPORT_WORKSPACE_OPERATION
    status: Literal["OK"] = "OK"
    request_id: RequestId
    outcome: ReportOutcome


class KakaoReportFailure(FrozenModel):
    operation: Literal["KAKAO_REPORT_WORKSPACE"] = KAKAO_REPORT_WORKSPACE_OPERATION
    status: Literal["ERROR"] = "ERROR"
    request_id: RequestId
    error_code: str


type KakaoReportReply = KakaoReportSuccess | KakaoReportFailure
_REPLY: TypeAdapter[KakaoReportReply] = TypeAdapter(KakaoReportReply)


def parse_report_request(value: dict[str, object]) -> KakaoReportRequest:
    validate_contract(_SCHEMA, value)
    return KakaoReportRequest.model_validate(value)


def parse_report_reply(value: dict[str, object]) -> KakaoReportReply:
    validate_contract(_SCHEMA, value)
    return _REPLY.validate_python(value)
