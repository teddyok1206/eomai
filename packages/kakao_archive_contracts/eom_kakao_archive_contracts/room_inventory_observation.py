"""Private, bounded roster observation; not proof of current account permissions."""

import json
from functools import lru_cache
from importlib.resources import files
from typing import Literal, Self

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import Field, StrictBool, model_validator

from .auto_room_command import ProviderKey
from .capture import ScopeId
from .execution import FrozenModel
from .kakao_remote import UtcDatetime
from .render import Sha256, canonical_bytes, sha256

ROSTER_OBSERVATION_REF = "eom://schemas/kakao-archive/room-inventory-observation/1.0"
ROSTER_OBSERVATION_FILE = "outputs/roster-observation.json"
MAX_ROSTER_OBSERVATION_BYTES = 16 * 1024 * 1024
_SCHEMA_SHA256 = "sha256:cb3e0b93b8e9a7bf5ac0ecdaacde5eb24059818ac06d799b8271ca954d87f701"


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    raw = (
        files("eom_kakao_archive_contracts")
        .joinpath("schemas", "room-inventory-observation-v1.schema.json")
        .read_bytes()
    )
    if sha256(raw) != _SCHEMA_SHA256:
        raise ValueError("KAKAO_ROSTER_SCHEMA_MISMATCH")
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


class ObservedRosterPage(FrozenModel):
    filter_id: ScopeId
    cursor: ProviderKey | None = Field(repr=False)
    next_cursor: ProviderKey | None = Field(repr=False)
    exhausted: StrictBool
    room_keys: tuple[ProviderKey, ...] = Field(max_length=512, repr=False)


class ObservedRosterPass(FrozenModel):
    snapshot: ProviderKey = Field(repr=False)
    started_at: UtcDatetime
    finished_at: UtcDatetime
    pages: tuple[ObservedRosterPage, ...] = Field(min_length=1, max_length=1000, repr=False)

    @model_validator(mode="after")
    def bounded_pass(self) -> Self:
        if self.started_at > self.finished_at:
            raise ValueError("KAKAO_ROSTER_OBSERVATION_INTERVAL_INVALID")
        if sum(len(page.room_keys) for page in self.pages) > 50_000:
            raise ValueError("KAKAO_ROSTER_LIMIT")
        return self


class RoomInventoryObservation(FrozenModel):
    schema_version: Literal["kakao-room-inventory-observation/1.0"] = (
        "kakao-room-inventory-observation/1.0"
    )
    command_sha256: Sha256
    space_key: ProviderKey = Field(repr=False)
    channel_key: ProviderKey = Field(repr=False)
    first: ObservedRosterPass = Field(repr=False)
    confirmation: ObservedRosterPass = Field(repr=False)

    def encoded(self) -> bytes:
        return canonical_bytes(self.model_dump(mode="json"))

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        if not 0 < len(raw) <= MAX_ROSTER_OBSERVATION_BYTES:
            raise ValueError("KAKAO_ROSTER_OBSERVATION_INVALID")
        try:
            document = json.loads(raw)
            _validator().validate(document)
            value = cls.model_validate(document)
        except (RecursionError, ValidationError, ValueError):
            # Schema errors may otherwise include unredacted provider identifiers.
            raise ValueError("KAKAO_ROSTER_OBSERVATION_INVALID") from None
        if value.encoded() != raw:
            raise ValueError("KAKAO_ROSTER_OBSERVATION_INVALID")
        return value
