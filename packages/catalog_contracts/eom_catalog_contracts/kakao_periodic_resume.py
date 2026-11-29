"""An administrator's explicit recovery request, never a provider-login assertion."""

from typing import Literal, Self

from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId
from .kakao_collection import KakaoRunId
from .models import FrozenModel, Sha256, UtcDatetime
from .validation import validate_contract


class KakaoPeriodicResume(FrozenModel):
    schema_version: Literal["kakao-periodic-resume/1.0"] = "kakao-periodic-resume/1.0"
    source_binding_id: KakaoBindingId
    window_key: Sha256
    expected_window_version: int = Field(strict=True, ge=1, le=2147483646)
    confirmation_idempotency_key: str = Field(pattern=r"^[!-~]{16,128}$", repr=False)

    @model_validator(mode="after")
    def closed_request(self) -> Self:
        validate_contract("kakao-periodic-resume-v1", self.model_dump(mode="json"))
        return self


class KakaoPeriodicCheckpoint(FrozenModel):
    window_key: Sha256
    state: Literal["OPEN", "AUTH_REQUIRED"]
    next_ordinal: int = Field(strict=True, ge=0)
    room_count: int = Field(strict=True, ge=1, le=10000)
    unresolved_rooms: int = Field(strict=True, ge=0)
    resource_version: int = Field(strict=True, ge=1, le=2147483647)

    @model_validator(mode="after")
    def valid_cursor(self) -> Self:
        if not self.unresolved_rooms <= self.next_ordinal < self.room_count:
            raise ValueError("invalid periodic progress")
        return self


class KakaoPeriodicWindowView(FrozenModel):
    schema_version: Literal["kakao-periodic-window-view/1.0"] = "kakao-periodic-window-view/1.0"
    source_binding_id: KakaoBindingId
    window: KakaoPeriodicCheckpoint | None


class KakaoRosterScheduleResume(FrozenModel):
    schema_version: Literal["kakao-roster-schedule-resume/1.0"] = "kakao-roster-schedule-resume/1.0"
    source_binding_id: KakaoBindingId
    failed_roster_run_id: KakaoRunId
    confirmation_idempotency_key: str = Field(pattern=r"^[!-~]{16,128}$", repr=False)

    @model_validator(mode="after")
    def closed_request(self) -> Self:
        validate_contract("kakao-roster-schedule-resume-v1", self.model_dump(mode="json"))
        return self


class KakaoRosterAuthHoldView(FrozenModel):
    schema_version: Literal["kakao-roster-auth-hold-view/1.0"] = "kakao-roster-auth-hold-view/1.0"
    source_binding_id: KakaoBindingId
    failed_roster_run_id: KakaoRunId | None
    accepted_at: UtcDatetime | None

    @model_validator(mode="after")
    def valid_receipt(self) -> Self:
        if self.accepted_at is not None and self.failed_roster_run_id is None:
            raise ValueError("missing failed roster identity")
        return self
