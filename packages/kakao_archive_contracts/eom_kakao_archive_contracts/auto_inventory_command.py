"""Private, expiring INVENTORY request for one exact AUTO browser epoch."""

import json
from datetime import datetime, timedelta
from functools import lru_cache
from importlib.resources import files
from typing import Literal, Self

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import Field, model_validator
from referencing import Registry, Resource

from .auto_room_command import ProviderKey
from .capture import SCHEMA_SHA256, CaptureCommand
from .execution import FrozenModel
from .kakao_remote import ProfileFence, UtcDatetime
from .render import canonical_bytes, sha256

MAX_INVENTORY_COMMAND_BYTES = 16384
MAX_INVENTORY_COMMAND_AGE = timedelta(minutes=5)
_SCHEMA_SHA256 = "sha256:26349dbf6c2fc7fef245ada1850216b240d2c709dfa482c2efd2cc3017590774"
_INVALID = "KAKAO_AUTO_INVENTORY_COMMAND_INVALID"


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    directory = files("eom_kakao_archive_contracts").joinpath("schemas")
    raw = directory.joinpath("auto-room-inventory-command-v1.schema.json").read_bytes()
    capture = directory.joinpath("worker-collection-v1.schema.json").read_bytes()
    if sha256(raw) != _SCHEMA_SHA256 or sha256(capture) != SCHEMA_SHA256:
        raise ValueError("KAKAO_AUTO_INVENTORY_SCHEMA_MISMATCH")
    schema, predecessor = json.loads(raw), json.loads(capture)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(
        schema,
        registry=Registry().with_resource(predecessor["$id"], Resource.from_contents(predecessor)),
        format_checker=FormatChecker(),
    )


class AutoInventoryCommand(FrozenModel):
    schema_version: Literal["kakao-auto-room-inventory-command/1.0"] = (
        "kakao-auto-room-inventory-command/1.0"
    )
    command: CaptureCommand
    space_key: ProviderKey = Field(repr=False)
    channel_key: ProviderKey = Field(repr=False)
    expires_at: UtcDatetime

    @model_validator(mode="after")
    def closed(self) -> Self:
        try:
            _validator().validate(self.model_dump(mode="json"))
        except ValidationError:
            raise ValueError(_INVALID) from None
        if not timedelta(0) < self.expires_at - self.command.issued_at <= MAX_INVENTORY_COMMAND_AGE:
            raise ValueError(_INVALID)
        return self

    @property
    def channel_path(self) -> str:
        return f"/space/{self.space_key}/channel/{self.channel_key}/chats"

    def encoded(self) -> bytes:
        return canonical_bytes(self.model_dump(mode="json"))

    def require_current(self, fence: ProfileFence, now: datetime) -> None:
        command = self.command
        if (fence.mode, fence.profile_id, fence.browser_run_id, fence.fence_epoch) != (
            "AUTO",
            command.profile_id,
            command.browser_run_id,
            command.execution.fence,
        ):
            raise ValueError("KAKAO_AUTO_INVENTORY_FENCE_MISMATCH")
        if now.utcoffset() != timedelta(0) or not command.issued_at <= now < self.expires_at:
            raise ValueError("KAKAO_AUTO_INVENTORY_EXPIRED")

    @classmethod
    def decode(cls, raw: bytes, fence: ProfileFence, now: datetime) -> Self:
        if not 0 < len(raw) <= MAX_INVENTORY_COMMAND_BYTES:
            raise ValueError(_INVALID)
        try:
            value = cls.model_validate_json(raw)
        except ValueError:
            raise ValueError(_INVALID) from None
        if value.encoded() != raw:
            raise ValueError(_INVALID)
        value.require_current(fence, now)
        return value
