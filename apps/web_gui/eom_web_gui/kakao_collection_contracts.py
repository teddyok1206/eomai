"""Studio DTOs for an existing registered room, never browser routing authority."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .contracts import UtcDatetime, WebModel
from .kakao_archive_contracts import ResourceVersion

BindingId = Annotated[str, Field(pattern=r"^kakaobinding_[0-9a-f]{32}$")]
RoomId = Annotated[str, Field(pattern=r"^kakaoroom_[0-9a-f]{32}$")]
RunId = Annotated[str, Field(pattern=r"^kakaorun_[0-9a-f]{32}$")]


class RoomCollectionSelection(WebModel):
    schema_version: Literal["kakao-capability-confirmation/1.0"]
    source_binding_id: BindingId
    room_id: RoomId
    expected_binding_version: ResourceVersion


class RoomCollectionStart(WebModel):
    selection: RoomCollectionSelection
    expected_policy_revision_id: str = Field(pattern=r"^kakaopolicyrev_[0-9a-f]{32}$")


class RoomCollectionStatus(WebModel):
    schema_version: Literal["kakao-collection-status/1.0"]
    run_id: RunId
    source_binding_id: BindingId
    state: Literal[
        "QUEUED",
        "INVENTORY",
        "COLLECTING",
        "RECONCILING",
        "PAUSING",
        "PAUSED",
        "AUTH_REQUIRED",
        "COMPLETED",
        "PARTIAL",
        "FAILED",
        "CANCELLED",
    ]
    resource_version: ResourceVersion
    created_at: UtcDatetime
    updated_at: UtcDatetime

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.updated_at < self.created_at:
            raise ValueError("invalid collection time")
        return self


class RoomCollectionStatusView(WebModel):
    schema_version: Literal["kakao-collection-status-view/1.0"]
    collection: RoomCollectionStatus
    failure_reason: Literal["KAKAO_LOGIN_REQUIRED"] | None

    @model_validator(mode="after")
    def valid_reason(self) -> Self:
        if self.failure_reason is not None and self.collection.state != "FAILED":
            raise ValueError("failure reason without a failed collection")
        return self


class PeriodicResume(WebModel):
    schema_version: Literal["kakao-periodic-resume/1.0"]
    source_binding_id: BindingId
    window_key: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    expected_window_version: int = Field(strict=True, ge=1, le=2147483646)
    confirmation_idempotency_key: str = Field(pattern=r"^[!-~]{16,128}$", repr=False)


class PeriodicWindow(WebModel):
    window_key: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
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


class PeriodicWindowView(WebModel):
    schema_version: Literal["kakao-periodic-window-view/1.0"]
    source_binding_id: BindingId
    window: PeriodicWindow | None


class RosterScheduleResume(WebModel):
    schema_version: Literal["kakao-roster-schedule-resume/1.0"]
    source_binding_id: BindingId
    failed_roster_run_id: RunId
    confirmation_idempotency_key: str = Field(pattern=r"^[!-~]{16,128}$", repr=False)


class RosterAuthHoldView(WebModel):
    schema_version: Literal["kakao-roster-auth-hold-view/1.0"]
    source_binding_id: BindingId
    failed_roster_run_id: RunId | None
    accepted_at: UtcDatetime | None
