"""Protected proof of what the same-window capture actually retained, not source authority."""

import json
from functools import lru_cache
from importlib.resources import files
from typing import Final, Literal, Self

from jsonschema import Draft202012Validator, ValidationError
from pydantic import Field, model_validator

from .render import FrozenModel, canonical_bytes, sha256
from .supervised_room import (
    SUPERVISED_MAX_BYTES,
    SupervisedDigest,
    SupervisedDownloadId,
    SupervisedOperationId,
    SupervisedRoomResult,
    SupervisedRoomStart,
)

SOURCE_EVIDENCE_SUFFIX: Final = ".source-evidence.json"
SOURCE_EVIDENCE_REF: Final = "eom://schemas/kakao-archive/supervised-source-evidence-v1/1.0"
_SCHEMA_SHA256 = "sha256:b926d48853c50dc136d9f6cb687919f126fcc939b387a6dfb9d5622599f89859"
_INVALID = "KAKAO_SUPERVISED_SOURCE_EVIDENCE_INVALID"


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    raw = (
        files("eom_kakao_archive_contracts")
        .joinpath("schemas", "supervised-source-evidence-v1.schema.json")
        .read_bytes()
    )
    if sha256(raw) != _SCHEMA_SHA256:
        raise ValueError("KAKAO_SUPERVISED_SOURCE_EVIDENCE_SCHEMA_MISMATCH")
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


class SupervisedRetainedDownload(FrozenModel):
    capture_id: SupervisedDownloadId
    receipt_sha256: SupervisedDigest
    observation_sha256: SupervisedDigest


class SupervisedRetainedPhoto(FrozenModel):
    transfer: SupervisedRetainedDownload
    scope: Literal["PHOTO_TARGET_VERIFIED", "ROOM_ONLY"]


class SupervisedSourceEvidence(FrozenModel):
    schema_version: Literal["kakao-supervised-source-evidence/1.0"] = (
        "kakao-supervised-source-evidence/1.0"
    )
    operation_id: SupervisedOperationId
    command_sha256: SupervisedDigest
    result_sha256: SupervisedDigest
    csv: SupervisedRetainedDownload
    photos: tuple[SupervisedRetainedPhoto, ...] = Field(max_length=6)

    @model_validator(mode="after")
    def validate_contract(self) -> Self:
        ids = {photo.transfer.capture_id for photo in self.photos}
        if len(ids) != len(self.photos) or self.csv.capture_id in ids:
            raise ValueError(_INVALID)
        try:
            _validator().validate(self.model_dump(mode="json"))
        except ValidationError:
            raise ValueError(_INVALID) from None
        return self

    def encoded(self) -> bytes:
        return canonical_bytes(self.model_dump(mode="json"))

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        if not 0 < len(raw) <= SUPERVISED_MAX_BYTES:
            raise ValueError(_INVALID)
        value = cls.model_validate_json(raw)
        if value.encoded() != raw:
            raise ValueError(_INVALID)
        return value

    def verify_transfer_group(
        self, start: SupervisedRoomStart, result: SupervisedRoomResult
    ) -> Self:
        result.verify_command(start)
        linked = set(result.photo_capture_ids)
        if (
            self.operation_id != start.operation_id
            or self.command_sha256 != start.digest
            or self.result_sha256 != sha256(result.encoded())
            or self.csv.capture_id != result.csv_capture_id
            or any(
                (photo.transfer.capture_id in linked) != (photo.scope == "PHOTO_TARGET_VERIFIED")
                for photo in self.photos
            )
            or sum(photo.scope == "ROOM_ONLY" for photo in self.photos)
            > result.unresolved_photo_count
        ):
            raise ValueError(_INVALID)
        return self
