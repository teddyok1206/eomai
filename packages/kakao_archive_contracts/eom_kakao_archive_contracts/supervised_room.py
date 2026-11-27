"""A bounded read-only operation inside one existing MANUAL browser fence."""

import json
from datetime import timedelta
from functools import lru_cache
from importlib.resources import files
from typing import Annotated, Final, Literal, Self

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import Field, model_validator

from .auto_room_command import ProviderKey
from .kakao_remote import ProfileFence, UtcDatetime
from .render import FrozenModel, canonical_bytes, sha256

LAST_LEGACY_SUPERVISED_SLOT = 4
# The wire integer's representation, not an admission quota.
SUPERVISED_SEQUENCE_MAX = 2**31 - 1
SUPERVISED_COMMAND_TTL = timedelta(seconds=90)
SUPERVISED_MAX_BYTES = 8192
SUPERVISED_SCHEMA_SHA256 = "sha256:2b5d9207b932d27655fa9dbd4f3528741f746a86ef7c3881a562cd2540eabecd"
SUPERVISED_V2_SCHEMA_SHA256 = (
    "sha256:50a1ce2a61e8527a56a2abf5dfa46f61f832ff998210f2094e02c49989fff97a"
)
_NEW_START: Final = "kakao-supervised-room-start/2.0"
_INDEX: Final = "kakao-supervised-room-index/1.0"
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


@lru_cache(maxsize=2)
def _validator(v2: bool) -> Draft202012Validator:
    version = 2 if v2 else 1
    digest = SUPERVISED_V2_SCHEMA_SHA256 if v2 else SUPERVISED_SCHEMA_SHA256
    raw = (
        files("eom_kakao_archive_contracts")
        .joinpath("schemas", f"supervised-room-v{version}.schema.json")
        .read_bytes()
    )
    if sha256(raw) != digest:
        raise ValueError("KAKAO_SUPERVISED_SCHEMA_MISMATCH")
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


class _SupervisedWire(FrozenModel):
    operation_id: SupervisedOperationId

    @model_validator(mode="after")
    def validate_schema(self) -> Self:
        payload = self.model_dump(mode="json")
        try:
            _validator(payload["schema_version"] in {_NEW_START, _INDEX}).validate(payload)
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
    schema_version: Literal[
        "kakao-supervised-room-start/1.0", "kakao-supervised-room-start/2.0"
    ] = "kakao-supervised-room-start/1.0"
    lease_id: SupervisedLeaseId
    slot: int = Field(strict=True, ge=1, le=SUPERVISED_SEQUENCE_MAX)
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

    def at_slot(self, slot: int) -> Self:
        version = (
            "kakao-supervised-room-start/1.0" if slot <= LAST_LEGACY_SUPERVISED_SLOT else _NEW_START
        )
        return type(self).model_validate(
            self.model_dump() | {"slot": slot, "schema_version": version}
        )


def supervised_file_key(fence: ProfileFence, slot: int) -> str:
    if fence.mode != "MANUAL" or not 1 <= slot <= SUPERVISED_SEQUENCE_MAX:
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


class SupervisedRoomIndex(_SupervisedLinked):
    """An optional operation lookup; only the protected sequence record is canonical."""

    schema_version: Literal["kakao-supervised-room-index/1.0"] = _INDEX
    slot: int = Field(strict=True, gt=LAST_LEGACY_SUPERVISED_SLOT, le=SUPERVISED_SEQUENCE_MAX)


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
