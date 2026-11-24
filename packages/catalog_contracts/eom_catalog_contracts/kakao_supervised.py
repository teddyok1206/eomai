"""Narrow Studio command and reply; never accept provider or browser parameters."""

from typing import Literal, Self

from eom_kakao_archive_contracts.supervised_view import KakaoSupervisedCommand, KakaoSupervisedView
from pydantic import Field, model_validator

from .kakao_archive_rpc import IdempotencyKey, RequestId
from .kakao_manual import KakaoManualLeaseId
from .models import FrozenModel, UtcDatetime
from .validation import validate_contract

OPERATION = "KAKAO_SUPERVISED_ROOM"
_SCHEMA = "catalog-kakao-supervised-v1"


class KakaoSupervisedRequest(FrozenModel):
    operation: Literal["KAKAO_SUPERVISED_ROOM"] = "KAKAO_SUPERVISED_ROOM"
    actor_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    session_id: str = Field(pattern=r"^apisession_[0-9a-f]{32}$")
    request_id: RequestId
    authentication_time: UtcDatetime
    lease_id: KakaoManualLeaseId
    command: KakaoSupervisedCommand
    idempotency_key: IdempotencyKey | None = None

    @model_validator(mode="after")
    def checked(self) -> Self:
        validate_contract(_SCHEMA, self.model_dump(mode="json"))
        return self


class KakaoSupervisedReply(FrozenModel):
    operation: Literal["KAKAO_SUPERVISED_ROOM"] = "KAKAO_SUPERVISED_ROOM"
    request_id: RequestId
    status: Literal["OK", "ERROR"]
    error_code: str | None = None
    result: KakaoSupervisedView | None = None

    @model_validator(mode="after")
    def checked(self) -> Self:
        validate_contract(_SCHEMA, self.model_dump(mode="json"))
        return self

    def verify_request(self, request: KakaoSupervisedRequest) -> Self:
        if self.request_id != request.request_id:
            raise ValueError("KAKAO_ARCHIVE_RESULT_INVALID")
        if self.result is not None:
            self.result.verify_scope(request.lease_id, request.command)
        return self
