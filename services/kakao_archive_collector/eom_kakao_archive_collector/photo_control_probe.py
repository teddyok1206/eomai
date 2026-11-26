"""Bounded private evidence for one explicitly armed supervised photo check."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal, Self

from eom_kakao_archive_contracts.kakao_remote import BrowserRunId
from eom_kakao_archive_contracts.render import FrozenModel, canonical_bytes, sha256
from eom_kakao_archive_contracts.supervised_room import (
    SupervisedRoomId,
    SupervisedRoomResult,
    SupervisedRoomStart,
)
from jsonschema import Draft202012Validator, ValidationError
from pydantic import Field, model_validator

from .profile import BrowserRuntimeError, read_protected

ARM_PATH = Path("/etc/eom/kakao-photo-control-probe.json")
_SCHEMA_SHA256 = "sha256:7d6ebf92dd97859ca63c29a1234b98f12812bee7b88de4abdee16e1c48b1f952"
type _Count = Annotated[int, Field(strict=True, ge=0, le=8192)]
type ProbeStage = Literal[
    "before_csv", "before_menu_close", "after_menu_close", "after_hover", "before_click"
]
type ProbeTransfer = Literal[
    "NOT_ENTERED",
    "GUARD_REFUSED",
    "ENTERED_UNCONFIRMED",
    "RECEIVED_UNASSIGNED",
    "RECEIVED_VERIFIED",
]


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    raw = files(__package__).joinpath("schemas", "photo-control-probe-v1.schema.json").read_bytes()
    if sha256(raw) != _SCHEMA_SHA256:
        raise ValueError("KAKAO_PHOTO_PROBE_SCHEMA_MISMATCH")
    document = json.loads(raw)
    Draft202012Validator.check_schema(document)
    return Draft202012Validator(document)


class PhotoControlSample(FrozenModel):
    decision: Literal[
        "PAGE_CONTEXT",
        "ROOM_CONTEXT",
        "ROOM_EVIDENCE",
        "DOM_LIMIT",
        "MENU_STATE",
        "CONTROL_NOT_FOUND",
        "CONTROL_DISABLED",
        "CONTROL_OBSCURED",
        "PHOTO_PREVIEW_UNAVAILABLE",
        "PHOTO_READY",
        "PHOTO_HOVER",
        "PHOTO_HIDDEN",
        "TRIGGERED",
    ]
    exact_path: _Count
    rendered: _Count
    query: _Count
    fragment: _Count
    plain_rendered: _Count
    qualified: _Count
    visible: _Count
    open_menus: _Count | None
    thumbnail_hit: Annotated[bool, Field(strict=True)] | None

    @model_validator(mode="after")
    def bounded_subset_counts(self) -> Self:
        if (
            not self.visible
            <= self.qualified
            <= self.plain_rendered
            <= self.rendered
            <= self.exact_path
            or self.query > self.exact_path
            or self.fragment > self.exact_path
        ):
            raise ValueError("KAKAO_PHOTO_PROBE_COUNTS_INVALID")
        return self


type PhotoObserver = Callable[[PhotoControlSample], None]


class PhotoProbeArm(FrozenModel):
    schema_version: Literal["kakao-photo-control-probe-arm/1.0"]
    browser_run_id: BrowserRunId
    room_id: SupervisedRoomId

    def select(self, start: SupervisedRoomStart) -> bool:
        if start.fence.browser_run_id != self.browser_run_id:
            return False
        if start.room_id != self.room_id:
            raise BrowserRuntimeError("ROOM_NOT_OPEN")
        if start.slot != 1:
            raise BrowserRuntimeError("CAPTURE_LIMIT")
        return True


def read_photo_probe_arm(path: Path = ARM_PATH) -> PhotoProbeArm | None:
    try:
        raw = read_protected(
            path, uid=0, limit=1024, allowed_uids=frozenset({0}), required_mode=0o644
        )
    except FileNotFoundError:
        return None
    try:
        value = json.loads(raw)
        _validator().validate(value)
        if canonical_bytes(value) != raw.removesuffix(b"\n"):
            raise ValueError("KAKAO_PHOTO_PROBE_ARM_NOT_CANONICAL")
        return PhotoProbeArm.model_validate(value)
    except (ValueError, ValidationError):
        raise BrowserRuntimeError("KAKAO_PHOTO_PROBE_ARM_INVALID") from None


@dataclass(slots=True)
class PhotoControlProbe:
    """One local diagnostic for the existing exact operation, never a source receipt."""

    initial_candidates: int = 0
    selected_count: int = 0
    transfer: ProbeTransfer = "NOT_ENTERED"
    checks: dict[ProbeStage, PhotoControlSample | None] = field(default_factory=dict)

    def enter(self, stage: ProbeStage) -> PhotoObserver:
        self.checks[stage] = None

        def record(sample: PhotoControlSample) -> None:
            self.checks[stage] = sample

        return record

    def encoded(self, result: SupervisedRoomResult) -> bytes:
        value = {
            "schema_version": "kakao-photo-control-probe-report/1.0",
            "operation_id": result.operation_id,
            "command_sha256": result.command_sha256,
            "initial_candidates": self.initial_candidates,
            "selected_count": self.selected_count,
            "csv_received": result.csv_capture_id is not None,
            "control_restored": result.control_restored,
            "transfer": self.transfer,
            "checks": {
                stage: sample.model_dump(mode="json") if sample is not None else None
                for stage, sample in self.checks.items()
            },
        }
        try:
            _validator().validate(value)
        except ValidationError:
            raise ValueError("KAKAO_PHOTO_PROBE_REPORT_INVALID") from None
        return canonical_bytes(value)
