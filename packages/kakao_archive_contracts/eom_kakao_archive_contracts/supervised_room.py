"""A bounded read-only operation inside one existing MANUAL browser fence."""

import json
from datetime import timedelta
from functools import lru_cache
from importlib.resources import files
from typing import Annotated, Literal, Self

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import Field, model_validator

from .auto_room_command import ProviderKey
from .kakao_remote import ProfileFence, UtcDatetime
from .render import FrozenModel, canonical_bytes, sha256

SUPERVISED_SLOT_LIMIT = 4
SUPERVISED_COMMAND_TTL = timedelta(seconds=90)
SUPERVISED_MAX_BYTES = 8192
SUPERVISED_SCHEMA_SHA256 = "sha256:2b5d9207b932d27655fa9dbd4f3528741f746a86ef7c3881a562cd2540eabecd"
SupervisedOperationId = Annotated[str, Field(pattern=r"^kakaosupervised_[0-9a-f]{32}$")]
SupervisedLeaseId = Annotated[str, Field(pattern=r"^kakaoremotelease_[0-9a-f]{32}$")]
SupervisedBindingId = Annotated[str, Field(pattern=r"^kakaobinding_[0-9a-f]{32}$")]
SupervisedRoomId = Annotated[str, Field(pattern=r"^kakaoroom_[0-9a-f]{32}$")]
SupervisedDownloadId = Annotated[str, Field(pattern=r"^kakaodownload_[0-9a-f]{32}$")]
SupervisedDigest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
SupervisedState = Literal["FILES_RECEIVED", "STOPPED", "FAILED"]
SupervisedReason = Literal[
    "ROOM_NOT_OPEN",
    "INPUT_UNAVAILABLE",
    "TRANSFER_FAILED",
    "DEADLINE",
    "STOP_REQUESTED",
    "SESSION_ENDING",
    "MANUAL_TRANSFER_BUSY",
    "CAPTURE_LIMIT",
]
SupervisedStopReason = Literal["DEADLINE", "STOP_REQUESTED", "SESSION_ENDING"]


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    raw = (
        files("eom_kakao_archive_contracts")
        .joinpath("schemas", "supervised-room-v1.schema.json")
        .read_bytes()
    )
    if sha256(raw) != SUPERVISED_SCHEMA_SHA256:
        raise ValueError("KAKAO_SUPERVISED_SCHEMA_MISMATCH")
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


class _SupervisedWire(FrozenModel):
    operation_id: SupervisedOperationId

    @model_validator(mode="after")
    def validate_schema(self) -> Self:
        try:
            _validator().validate(self.model_dump(mode="json"))
        except ValidationError:
            raise ValueError("KAKAO_SUPERVISED_ROOM_CONTRACT_INVALID") from None
        return self

    def encoded(self) -> bytes:
        return canonical_bytes(self.model_dump(mode="json"))

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        if not 0 < len(raw) <= SUPERVISED_MAX_BYTES:
            raise ValueError("KAKAO_SUPERVISED_ROOM_CONTRACT_INVALID")
        value = cls.model_validate_json(raw)
        if value.encoded() != raw:
            raise ValueError("KAKAO_SUPERVISED_ROOM_CONTRACT_INVALID")
        return value


class SupervisedRoomStart(_SupervisedWire):
    schema_version: Literal["kakao-supervised-room-start/1.0"] = "kakao-supervised-room-start/1.0"
    lease_id: SupervisedLeaseId
    slot: int = Field(strict=True, ge=1, le=SUPERVISED_SLOT_LIMIT)
    fence: ProfileFence
    source_binding_id: SupervisedBindingId
    room_id: SupervisedRoomId
    binding_version: int = Field(strict=True, ge=1, le=2**31 - 1)
    space_key: ProviderKey = Field(repr=False)
    channel_key: ProviderKey = Field(repr=False)
    room_key: ProviderKey = Field(repr=False)
    created_at: UtcDatetime
    expires_at: UtcDatetime

    @model_validator(mode="after")
    def bounded_in_one_manual_browser(self) -> Self:
        if self.fence.mode != "MANUAL" or not (
            timedelta(0) < self.expires_at - self.created_at <= SUPERVISED_COMMAND_TTL
        ):
            raise ValueError("KAKAO_SUPERVISED_ROOM_COMMAND_INVALID")
        return self

    @property
    def digest(self) -> str:
        return sha256(self.encoded())

    @property
    def room_path(self) -> str:
        return f"{self.channel_path}/{self.room_key}"

    @property
    def channel_path(self) -> str:
        return f"/space/{self.space_key}/channel/{self.channel_key}/chats"

    @property
    def file_key(self) -> str:
        return supervised_file_key(self.fence, self.slot)

    def verify_fence(self, fence: ProfileFence, slot: int) -> Self:
        if (self.fence, self.slot) != (fence, slot):
            raise ValueError("KAKAO_SUPERVISED_ROOM_FENCE_MISMATCH")
        return self


def supervised_file_key(fence: ProfileFence, slot: int) -> str:
    if fence.mode != "MANUAL" or not 1 <= slot <= SUPERVISED_SLOT_LIMIT:
        raise ValueError("KAKAO_SUPERVISED_ROOM_FENCE_MISMATCH")
    return f"{fence.browser_run_id}.supervised-{slot}"


class _SupervisedLinked(_SupervisedWire):
    command_sha256: SupervisedDigest

    def verify_command(self, start: SupervisedRoomStart) -> Self:
        if (self.operation_id, self.command_sha256) != (start.operation_id, start.digest):
            raise ValueError("KAKAO_SUPERVISED_ROOM_COMMAND_MISMATCH")
        return self


class SupervisedRoomStop(_SupervisedLinked):
    schema_version: Literal["kakao-supervised-room-stop/1.0"] = "kakao-supervised-room-stop/1.0"


class SupervisedRoomResult(_SupervisedLinked):
    schema_version: Literal["kakao-supervised-room-result/1.0"] = "kakao-supervised-room-result/1.0"
    state: SupervisedState
    finished_at: UtcDatetime
    control_restored: bool = Field(strict=True)
    csv_capture_id: SupervisedDownloadId | None
    photo_capture_ids: tuple[SupervisedDownloadId, ...] = Field(max_length=6, repr=False)
    unresolved_photo_count: int = Field(strict=True, ge=0, le=2048)
    reason: SupervisedReason | None

    @model_validator(mode="after")
    def separate_download_identities(self) -> Self:
        if self.csv_capture_id in self.photo_capture_ids:
            raise ValueError("KAKAO_SUPERVISED_ROOM_RESULT_INVALID")
        return self

    def verify_command(self, start: SupervisedRoomStart) -> Self:
        super().verify_command(start)
        if self.finished_at < start.created_at:
            raise ValueError("KAKAO_SUPERVISED_ROOM_RESULT_INVALID")
        return self
