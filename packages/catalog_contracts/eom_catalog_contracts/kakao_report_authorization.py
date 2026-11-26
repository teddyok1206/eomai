"""Runner peer may ask if its exact persisted report work is still authorized."""

from typing import Final, Literal, Self

from eom_identifiers import content_sha256
from pydantic import Field, model_validator

from .models import FrozenModel, Sha256
from .validation import validate_contract

REPORT_AUTHORIZATION_MAX_BYTES = 16_384
REPORT_AUTHORIZATION_OPERATION: Final = "AUTHORIZE_KAKAO_REPORT_INPUT"


class KakaoReportAuthorizationRequest(FrozenModel):
    schema_version: Literal["kakao-report-authorization-request/1.0"] = (
        "kakao-report-authorization-request/1.0"
    )
    operation: Literal["AUTHORIZE_KAKAO_REPORT_INPUT"] = REPORT_AUTHORIZATION_OPERATION
    workflow_id: str = Field(pattern=r"^workflow_[0-9a-f]{32}$")
    step_run_id: str = Field(pattern=r"^steprun_[0-9a-f]{32}$")
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    plan_sha256: Sha256
    work_sha256: Sha256

    @model_validator(mode="after")
    def installed_contract(self) -> Self:
        validate_contract("kakao-report-authorization-v1", self.model_dump(mode="json"))
        return self


class KakaoReportAuthorizationReply(FrozenModel):
    schema_version: Literal["kakao-report-authorization-reply/1.0"] = (
        "kakao-report-authorization-reply/1.0"
    )
    operation: Literal["AUTHORIZE_KAKAO_REPORT_INPUT"] = REPORT_AUTHORIZATION_OPERATION
    status: Literal["SUCCESS", "FAILED"]
    request_sha256: Sha256
    work_sha256: Sha256 | None
    error_code: (
        Literal["KAKAO_REPORT_AUTHORIZATION_FAILED", "KAKAO_REPORT_AUTHORIZATION_UNAVAILABLE"]
        | None
    )

    @model_validator(mode="after")
    def installed_contract(self) -> Self:
        validate_contract("kakao-report-authorization-v1", self.model_dump(mode="json"))
        return self

    def validate_for(self, request: KakaoReportAuthorizationRequest) -> None:
        if self.request_sha256 != content_sha256(request) or (
            self.status == "SUCCESS" and self.work_sha256 != request.work_sha256
        ):
            raise ValueError("KAKAO_REPORT_AUTHORIZATION_REPLY_MISMATCH")
