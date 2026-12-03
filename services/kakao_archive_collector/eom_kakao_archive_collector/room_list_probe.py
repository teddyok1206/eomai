"""Optional on-host live roster diagnostics, not a collection or admission path."""

import asyncio
import json
import os
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Literal, Protocol, Self

from eom_kakao_archive_contracts.auto_room_command import ProviderKey
from eom_kakao_archive_contracts.kakao_remote import ProfileFence, ProfileId, UtcDatetime
from eom_kakao_archive_contracts.render import FrozenModel, canonical_bytes, sha256
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import Field, model_validator

from .manual_capture_files import write_capture_receipt
from .manual_observation import download_page_path
from .profile import BrowserRuntimeError, read_protected
from .room_list_observation import (
    RoomListLayoutIssue,
    RoomListPage,
    RoomListProbeStructure,
    RoomListProbeView,
    observe_room_list_for_probe,
)
from .room_list_scroll import (
    SCROLL_ARM_VERSION,
    ListScrollRefusal,
    RoomListProbeId,
    RoomListScrollArm,
    RoomListScrollReceipt,
    scroll_receipt,
    viewport_step,
)
from .supervisor import PRIVATE

ARM_PATH = Path("/etc/eom/kakao-room-list-probe.json")
MAX_PROBE_AGE = timedelta(minutes=5)
MAX_PROBE_SAMPLES = 24
_MAX_TABS = 16
_SAMPLE_SECONDS = 3.0
_ARM_POLL_SECONDS = 3.0
_SCHEMAS = {
    "arm": (
        "room-list-probe-v1.schema.json",
        "sha256:c46ddcd6d9e27dcba95ea6c5277b72f3d13f0d94a12359bc4e9198df5a8c7353",
    ),
    "sample": (
        "room-list-probe-sample-v5.schema.json",
        "sha256:aa02c3b2ca1c14a791f02118c68b5177f7fd199f07b1e1a44521cb9521b1a05b",
    ),
}
type _ProbeStatus = (
    Literal["VIEW", "MULTIPLE_TABS", "NOT_READY", "IDENTITY", "LIMIT", "LIST_MARKER_MISSING"]
    | RoomListLayoutIssue
)
type _ProbeObservation = RoomListProbeView | RoomListProbeStructure | None
type ScrollGuard = Callable[[], AbstractAsyncContextManager[bool]]
_OUTCOMES: dict[str, _ProbeStatus] = {
    **{f"KAKAO_ROSTER_WINDOW_{issue}": issue for issue in RoomListLayoutIssue},
    "KAKAO_ROSTER_WINDOW_IDENTITY": "IDENTITY",
    "KAKAO_ROSTER_WINDOW_DOM_LIMIT": "LIMIT",
}


@lru_cache(maxsize=2)
def _validator(kind: Literal["arm", "sample"]) -> Draft202012Validator:
    filename, expected_hash = _SCHEMAS[kind]
    raw = files(__package__).joinpath("schemas", filename).read_bytes()
    if sha256(raw) != expected_hash:
        raise ValueError("KAKAO_ROSTER_PROBE_SCHEMA_MISMATCH")
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


class RoomListProbeArm(FrozenModel):
    schema_version: Literal["kakao-room-list-probe-arm/1.0"]
    probe_id: RoomListProbeId
    profile_id: ProfileId
    space_key: ProviderKey = Field(repr=False)
    channel_key: ProviderKey = Field(repr=False)
    created_at: UtcDatetime
    expires_at: UtcDatetime

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if not timedelta(0) < self.expires_at - self.created_at <= MAX_PROBE_AGE:
            raise ValueError("KAKAO_ROSTER_PROBE_INVALID")
        return self

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        return cls._from_document(raw, json.loads(raw))

    @classmethod
    def _from_document(cls, raw: bytes, document: object) -> Self:
        _validator("arm").validate(document)
        if canonical_bytes(document) != raw:
            raise ValueError("KAKAO_ROSTER_PROBE_INVALID")
        return cls.model_validate(document)

    def allows(self, fence: ProfileFence, now: datetime) -> bool:
        return (
            fence.mode == "MANUAL"
            and fence.profile_id == self.profile_id
            and self.created_at <= now < self.expires_at
        )

    @property
    def path(self) -> str:
        return f"/space/{self.space_key}/channel/{self.channel_key}/chats"


def _read_arm(path: Path) -> RoomListProbeArm | RoomListScrollArm | None:
    try:
        raw = read_protected(
            path, uid=0, limit=2048, allowed_uids=frozenset({0}), required_mode=0o640
        )
        document = json.loads(raw)
        if isinstance(document, dict) and document.get("schema_version") == SCROLL_ARM_VERSION:
            if canonical_bytes(document) != raw:
                return None
            return RoomListScrollArm.model_validate(document)
        return RoomListProbeArm._from_document(raw, document)
    except (OSError, BrowserRuntimeError, ValueError, ValidationError):
        return None


class RoomListTabs(Protocol):
    @property
    def pages(self) -> Sequence[RoomListPage]: ...


async def _observe(tabs: RoomListTabs, path: str) -> tuple[_ProbeStatus, _ProbeObservation]:
    pages = tabs.pages
    if len(pages) > _MAX_TABS:
        return "LIMIT", None
    candidates = [page for page in pages if download_page_path(page) == path]
    if len(candidates) != 1:
        return ("MULTIPLE_TABS" if candidates else "NOT_READY"), None
    try:
        observation = await observe_room_list_for_probe(candidates[0], channel_path=path)
    except BrowserRuntimeError as error:
        return _OUTCOMES.get(error.code, "NOT_READY"), None
    if isinstance(observation, RoomListProbeStructure):
        return "LIST_MARKER_MISSING", observation
    return "VIEW", observation


def _sample(
    arm: RoomListProbeArm,
    ordinal: int,
    at: datetime,
    status: _ProbeStatus,
    observation: _ProbeObservation,
    previous: _ProbeObservation,
) -> bytes:
    view = None
    if isinstance(observation, RoomListProbeView):
        window = observation.window
        overlap = (
            0
            if not isinstance(previous, RoomListProbeView)
            else len(set(previous.window.room_keys).intersection(window.room_keys))
        )
        view = dict(
            **window.scroll.model_dump(),
            layout=observation.layout,
            loaded=len(window.room_keys),
            previous_overlap=overlap,
            loading_marked=window.loading_marked,
            clues=observation.clues.model_dump(mode="json"),
        )
    document = dict(
        schema_version="kakao-room-list-probe-sample/5.0",
        probe_id=arm.probe_id,
        ordinal=ordinal,
        observed_at=at.isoformat().replace("+00:00", "Z"),
        status=status,
        view=view,
        structure=observation.model_dump(mode="json")
        if isinstance(observation, RoomListProbeStructure)
        else None,
    )
    _validator("sample").validate(document)
    return canonical_bytes(document)


async def _sample_armed_list(
    arm: RoomListProbeArm,
    fence: ProfileFence,
    tabs: RoomListTabs,
    stopping: asyncio.Event,
    *,
    arm_path: Path,
    output: Path,
) -> None:
    ordinal = 0
    latest: tuple[_ProbeStatus, _ProbeObservation] | None = None
    loop = asyncio.get_running_loop()
    deadline = loop.time() + MAX_PROBE_AGE.total_seconds()
    while (
        not stopping.is_set()
        and loop.time() < deadline
        and arm.allows(fence, datetime.now(UTC))
        and ordinal < MAX_PROBE_SAMPLES
        and _read_arm(arm_path) == arm
    ):
        fresh = await _observe(tabs, arm.path)
        now = datetime.now(UTC)
        if stopping.is_set() or not arm.allows(fence, now) or _read_arm(arm_path) != arm:
            return
        if fresh != latest:
            ordinal += 1
            try:
                write_capture_receipt(
                    output / f"{arm.probe_id}-{ordinal:02d}.json",
                    _sample(arm, ordinal, now, *fresh, previous=latest[1] if latest else None),
                )
            except (OSError, BrowserRuntimeError, ValueError, ValidationError):
                return
            latest = fresh
        try:
            await asyncio.wait_for(stopping.wait(), _SAMPLE_SECONDS)
        except TimeoutError:
            continue


def _one_tab(tabs: RoomListTabs, channel_path: str) -> RoomListPage | None:
    pages = tabs.pages
    # A separate window can cover the roster without changing its document visibility.
    if len(pages) != 1:
        return None
    (page,) = pages
    return page if download_page_path(page) == channel_path else None


async def _scroll_once(
    arm: RoomListScrollArm,
    fence: ProfileFence,
    tabs: RoomListTabs,
    stopping: asyncio.Event,
    arm_path: Path,
) -> RoomListScrollReceipt:
    def armed() -> bool:
        return (
            not stopping.is_set()
            and arm.allows(fence, datetime.now(UTC))
            and _read_arm(arm_path) == arm
        )

    if not armed():
        return scroll_receipt(arm, "REFUSED", reason="WITHDRAWN")
    page = _one_tab(tabs, arm.path)
    if page is None:
        return scroll_receipt(arm, "REFUSED", reason="TAB_UNAVAILABLE")
    url = page.url
    try:
        before = await viewport_step(page, channel_path=arm.path, expected_url=url)
    except ListScrollRefusal as error:
        return scroll_receipt(arm, "REFUSED", reason=error.reason)
    if not armed():
        return scroll_receipt(arm, "REFUSED", reason="WITHDRAWN", before=before)
    if _one_tab(tabs, arm.path) is not page or page.url != url:
        return scroll_receipt(arm, "REFUSED", reason="CONTEXT", before=before)
    if before.next_top == before.top:
        return scroll_receipt(arm, "AT_VIEWPORT_BOUNDARY", before=before)
    try:
        after = await viewport_step(page, channel_path=arm.path, expected_url=url, before=before)
    except ListScrollRefusal as error:
        # Playwright may not have delivered a reply even if the synchronous scroll ran.
        return scroll_receipt(arm, "NOT_CONFIRMED", reason=error.reason, before=before)
    if not armed():
        return scroll_receipt(arm, "NOT_CONFIRMED", reason="WITHDRAWN", before=before, after=after)
    if _one_tab(tabs, arm.path) is not page or page.url != url:
        return scroll_receipt(arm, "NOT_CONFIRMED", reason="CONTEXT", before=before, after=after)
    if not before.top < after.top <= before.next_top:
        return scroll_receipt(
            arm, "NOT_CONFIRMED", reason="NO_MOVEMENT", before=before, after=after
        )
    return scroll_receipt(arm, "SCROLLED", before=before, after=after)


async def _claimed_scroll(
    arm: RoomListScrollArm,
    fence: ProfileFence,
    tabs: RoomListTabs,
    stopping: asyncio.Event,
    arm_path: Path,
    output: Path,
    guard: ScrollGuard | None,
) -> None:
    """Never retry an ID after the durable claim, even if no final result was written."""
    name = f"{arm.probe_id}.scroll"
    final = output / f"{name}.json"
    try:
        if final.exists() or final.is_symlink():
            return
        write_capture_receipt(
            output / f"{name}.claim.json", scroll_receipt(arm, "CLAIMED").encoded()
        )
    except (OSError, BrowserRuntimeError, ValueError, ValidationError):
        return
    if guard is None:
        receipt = scroll_receipt(arm, "REFUSED", reason="UNAVAILABLE")
    else:
        async with guard() as permitted:
            if permitted:
                receipt = await _scroll_once(arm, fence, tabs, stopping, arm_path)
            else:
                receipt = scroll_receipt(arm, "REFUSED", reason="BUSY")
    try:
        pending = output / f"{name}.next"
        write_capture_receipt(pending, receipt.encoded())
        os.link(pending, final, follow_symlinks=False)
        pending.unlink()
        directory = os.open(output, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except (OSError, BrowserRuntimeError, ValueError, ValidationError):
        return


async def probe_room_list(
    fence: ProfileFence,
    tabs: RoomListTabs,
    stopping: asyncio.Event,
    *,
    arm_path: Path = ARM_PATH,
    output: Path = PRIVATE,
    scroll_guard: ScrollGuard | None = None,
) -> None:
    """Wait for a protected arm, independently of the lifetime of a Studio viewer."""
    if fence.mode != "MANUAL":
        return
    last_armed_at: datetime | None = None
    while not stopping.is_set():
        arm = _read_arm(arm_path)
        if (
            arm is not None
            and arm.allows(fence, datetime.now(UTC))
            and (last_armed_at is None or arm.created_at > last_armed_at)
        ):
            # A removed, used or exhausted arm cannot restart this scan after reconnect.
            last_armed_at = arm.created_at
            if isinstance(arm, RoomListScrollArm):
                await _claimed_scroll(arm, fence, tabs, stopping, arm_path, output, scroll_guard)
            else:
                await _sample_armed_list(
                    arm, fence, tabs, stopping, arm_path=arm_path, output=output
                )
        if not stopping.is_set():
            try:
                await asyncio.wait_for(stopping.wait(), _ARM_POLL_SECONDS)
            except TimeoutError:
                continue
