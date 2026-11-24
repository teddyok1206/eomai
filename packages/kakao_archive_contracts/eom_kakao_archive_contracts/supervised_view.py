"""Presentation of a supervised attempt, without profile or provider details."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .kakao_remote import Epoch
from .render import FrozenModel
from .supervised_room import (
    SupervisedLeaseId,
    SupervisedOperationId,
    SupervisedReason,
    SupervisedRoomId,
)


class StartSupervisedRoom(FrozenModel):
    action: Literal["START"] = "START"
    room_id: SupervisedRoomId
    expected_binding_version: Epoch


class ReadSupervisedRoom(FrozenModel):
    action: Literal["STATUS"] = "STATUS"
    room_id: SupervisedRoomId
    operation_id: SupervisedOperationId | None = None


class StopSupervisedRoom(FrozenModel):
    action: Literal["STOP"] = "STOP"
    room_id: SupervisedRoomId
    operation_id: SupervisedOperationId


type KakaoSupervisedCommand = Annotated[
    StartSupervisedRoom | ReadSupervisedRoom | StopSupervisedRoom, Field(discriminator="action")
]


class KakaoSupervisedView(FrozenModel):
    schema_version: Literal["kakao-supervised-room-view/1.0"] = "kakao-supervised-room-view/1.0"
    lease_id: SupervisedLeaseId
    room_id: SupervisedRoomId
    operation_id: SupervisedOperationId | None
    state: Literal["IDLE", "ACTIVE", "STOPPING", "FILES_RECEIVED", "STOPPED", "FAILED"]
    reason: SupervisedReason | None = None
    control_restored: bool | None = Field(default=None, strict=True)
    csv_received: bool = Field(default=False, strict=True)
    photos_received: int = Field(default=0, strict=True, ge=0, le=6)
    unresolved_photo_count: int = Field(default=0, strict=True, ge=0, le=2048)

    @model_validator(mode="after")
    def valid_projection(self) -> Self:
        if (self.operation_id is None) != (self.state == "IDLE"):
            raise ValueError("KAKAO_SUPERVISED_ROOM_VIEW_INVALID")
        if self.state in {"IDLE", "ACTIVE", "STOPPING"}:
            valid = (
                self.control_restored is None
                and self.reason is None
                and not (self.csv_received or self.photos_received or self.unresolved_photo_count)
            )
        elif self.state == "FILES_RECEIVED":
            valid = self.control_restored is True and self.csv_received and self.reason is None
        else:
            valid = self.control_restored is not None and self.reason is not None
        if not valid:
            raise ValueError("KAKAO_SUPERVISED_ROOM_VIEW_INVALID")
        return self

    def verify_scope(self, lease_id: str, command: KakaoSupervisedCommand) -> Self:
        if (
            (self.lease_id, self.room_id) != (lease_id, command.room_id)
            or (command.action == "START" and self.operation_id is None)
            or (
                command.action != "START"
                and command.operation_id is not None
                and self.operation_id != command.operation_id
            )
        ):
            raise ValueError("KAKAO_SUPERVISED_ROOM_VIEW_INVALID")
        return self
