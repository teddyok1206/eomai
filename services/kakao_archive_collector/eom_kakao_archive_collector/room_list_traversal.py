"""Bounded read-only traversal; only an installed, verified scope adapter may report an end."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from eom_kakao_archive_contracts.auto_inventory_command import AutoInventoryCommand
from eom_kakao_archive_contracts.auto_room_command import AutoRosterRoomCommand
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.room_inventory_observation import (
    MAX_ROSTER_OBSERVATION_BYTES,
    ROSTER_OBSERVATION_FILE,
    ObservedRosterPage,
    ObservedRosterPass,
    RoomInventoryObservation,
)

from .manual_capture_files import write_capture_receipt
from .profile import BrowserRuntimeError
from .room_list_observation import (
    RoomListPage,
    RoomListWindow,
    observe_room_list,
    scroll_room_list,
)

_MAX_PAGES = 1_000
_MAX_OBSERVATIONS = 50_000
_MAX_ROOMS = 10_000
_MAX_POLLS = 20
_POLL_SECONDS = 0.2
_ROOM_LOOKUP_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class RosterViewport:
    """Active scope and explicit provider end must be independently read from the list."""

    scope_id: str
    window: RoomListWindow
    provider_end: bool


class VerifiedRosterList(Protocol):
    """Installation-owned methods only; no provider controls supplied by the command."""

    @property
    def channel_path(self) -> str: ...

    @property
    def adapter_release_sha256(self) -> str: ...

    @property
    def scope_ids(self) -> tuple[str, ...]: ...

    async def start_scope(self, scope_id: str) -> None: ...

    async def viewport(self) -> RosterViewport: ...

    async def scroll_forward(self, before: RoomListWindow, top: int) -> None: ...


def _bottom(window: RoomListWindow) -> int:
    metrics = window.scroll
    return max(0, metrics.content_height - metrics.viewport_height)


def _changed_position(before: RoomListWindow, frame: RosterViewport) -> bool:
    return frame.window.scroll.top != before.scroll.top


def _extended_or_ended(before: RoomListWindow, frame: RosterViewport) -> bool:
    return (
        frame.provider_end
        or frame.window.scroll.content_height > before.scroll.content_height
        or _changed_position(before, frame)
    )


def _require_progress(before: RoomListWindow, after: RoomListWindow) -> None:
    old, new = before.scroll, after.scroll
    if (
        old.viewport_height != new.viewport_height
        or old.content_height > new.content_height
        or not 0 <= new.top - old.top <= max(1, old.viewport_height // 2)
    ):
        raise BrowserRuntimeError("KAKAO_ROSTER_SCROLL_GAP")
    # A shift with no corroborating row risks skipping a virtual list window.
    if new.top > old.top and not set(before.room_keys).intersection(after.room_keys):
        raise BrowserRuntimeError("KAKAO_ROSTER_SCROLL_GAP")
    if new.top == old.top and not set(before.room_keys).issubset(after.room_keys):
        raise BrowserRuntimeError("KAKAO_ROSTER_WINDOW_CHANGED")


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def locate_roster_room(
    page: RoomListPage, *, channel_path: str, room_key: str, seconds: float = 60.0
) -> bool:
    """Leave a corroborated target in the current list; never open it or assert coverage."""
    try:
        async with asyncio.timeout(seconds):
            before = None
            observations = 0
            for _ in range(_MAX_PAGES):
                for poll in range(_MAX_POLLS):
                    window = await observe_room_list(page, channel_path=channel_path)
                    if not window.loading_marked and (
                        before is None or before.scroll.top != window.scroll.top
                    ):
                        break
                    if poll + 1 < _MAX_POLLS:
                        await asyncio.sleep(_POLL_SECONDS)
                else:
                    return False
                if window.scroll.top > _bottom(window):
                    raise BrowserRuntimeError("KAKAO_ROSTER_SCROLL_GAP")
                if before is not None:
                    _require_progress(before, window)
                observations += len(window.room_keys)
                if observations > _MAX_OBSERVATIONS:
                    return False
                if room_key in window.room_keys:
                    return True
                if not window.room_keys or window.scroll.top >= _bottom(window):
                    return False
                top = window.scroll.top
                await scroll_room_list(
                    page,
                    channel_path=channel_path,
                    before=window,
                    top=min(_bottom(window), top + max(1, window.scroll.viewport_height // 2)),
                )
                before = window
    except TimeoutError:
        return False
    return False


@dataclass(frozen=True, slots=True)
class _ScopedListReader:
    driver: VerifiedRosterList
    stopping: asyncio.Event
    require_current: Callable[[], None]

    async def _pause(self) -> None:
        with suppress(TimeoutError):
            await asyncio.wait_for(self.stopping.wait(), timeout=_POLL_SECONDS)
        self.require_current()

    async def _settled(
        self, scope: str, *, accept: Callable[[RosterViewport], bool], failure: str
    ) -> RosterViewport:
        for ordinal in range(_MAX_POLLS):
            self.require_current()
            frame = await self.driver.viewport()
            self.require_current()
            if frame.scope_id != scope:
                raise BrowserRuntimeError("KAKAO_ROSTER_SCOPE_CHANGED")
            if frame.window.scroll.top > _bottom(frame.window):
                raise BrowserRuntimeError("KAKAO_ROSTER_SCROLL_GAP")
            if not frame.window.loading_marked and accept(frame):
                return frame
            if ordinal + 1 < _MAX_POLLS:
                await self._pause()
        raise BrowserRuntimeError(failure)

    async def windows(self, scope: str) -> AsyncGenerator[tuple[RoomListWindow, bool]]:
        self.require_current()
        await self.driver.start_scope(scope)
        entry = await self._settled(
            scope,
            accept=lambda frame: frame.window.scroll.top == 0,
            failure="KAKAO_ROSTER_LIST_START_UNCONFIRMED",
        )
        while True:
            window = entry.window
            bottom = _bottom(window)
            if entry.provider_end and window.scroll.top == bottom:
                await self._pause()
                checked = await self._settled(
                    scope, accept=lambda _: True, failure="KAKAO_ROSTER_TERMINAL_UNCONFIRMED"
                )
                if checked != entry:
                    raise BrowserRuntimeError("KAKAO_ROSTER_TERMINAL_CHANGED")
                yield window, True
                return
            if not window.room_keys:
                raise BrowserRuntimeError("KAKAO_ROSTER_EMPTY_UNCONFIRMED")
            yield window, False
            self.require_current()
            if window.scroll.top < bottom:
                step = max(1, window.scroll.viewport_height // 2)
                destination = min(bottom, window.scroll.top + step)
                await self.driver.scroll_forward(window, destination)
                entry = await self._settled(
                    scope,
                    accept=partial(_changed_position, window),
                    failure="KAKAO_ROSTER_SCROLL_STALLED",
                )
            else:
                # Lazy loading may extend the list; physical bottom is not an observation of EOF.
                entry = await self._settled(
                    scope,
                    accept=partial(_extended_or_ended, window),
                    failure="KAKAO_ROSTER_TERMINAL_UNCONFIRMED",
                )
            _require_progress(window, entry.window)


@dataclass(frozen=True, slots=True)
class ScopedRosterRoomLookup:
    """Repeat the accepted room's scope selection without granting full inventory or capture."""

    request: AutoRosterRoomCommand
    driver: VerifiedRosterList
    stopping: asyncio.Event
    require_live_scope: Callable[[], None]

    def _require_current(self) -> None:
        if self.stopping.is_set():
            raise BrowserRuntimeError("KAKAO_ROSTER_STOPPED")
        if (
            self.driver.channel_path != self.request.channel_path
            or self.driver.adapter_release_sha256 != self.request.command.adapter_release_sha256
            or not set(self.request.scope_ids) <= set(self.driver.scope_ids)
        ):
            raise BrowserRuntimeError("KAKAO_ROSTER_DRIVER_UNVERIFIED")
        self.require_live_scope()

    async def find(self) -> str:
        scanned = views = 0
        reader = _ScopedListReader(self.driver, self.stopping, self._require_current)
        try:
            async with asyncio.timeout(_ROOM_LOOKUP_SECONDS):
                for scope in self.request.scope_ids:
                    async with aclosing(reader.windows(scope)) as windows:
                        async for window, _ in windows:
                            scanned += len(window.room_keys)
                            views += 1
                            if views > _MAX_PAGES or scanned > _MAX_OBSERVATIONS:
                                raise BrowserRuntimeError("KAKAO_ROSTER_LIMIT")
                            if self.request.room_key in window.room_keys:
                                return scope
        except TimeoutError:
            raise BrowserRuntimeError("KAKAO_ROSTER_TIME_LIMIT") from None
        raise BrowserRuntimeError("KAKAO_AUTO_ROSTER_ROOM_NOT_FOUND")

    async def require_present(self, scope: str) -> None:
        self._require_current()
        if scope not in self.request.scope_ids:
            raise BrowserRuntimeError("KAKAO_ROSTER_SCOPE_CHANGED")
        frame = await self.driver.viewport()
        self._require_current()
        if (
            frame.scope_id != scope
            or frame.window.loading_marked
            or self.request.room_key not in frame.window.room_keys
        ):
            raise BrowserRuntimeError("KAKAO_AUTO_ROSTER_ROOM_NOT_CONFIRMED")


@dataclass(slots=True)
class _Traversal:
    request: AutoInventoryCommand
    fence: ProfileFence
    driver: VerifiedRosterList
    stopping: asyncio.Event
    clock: Callable[[], datetime]
    require_live_scope: Callable[[], None]

    def require_current(self) -> None:
        if self.stopping.is_set():
            raise BrowserRuntimeError("KAKAO_ROSTER_STOPPED")
        try:
            self.request.require_current(self.fence, self.clock())
        except ValueError as error:
            raise BrowserRuntimeError(str(error)) from None
        if (
            self.driver.channel_path != self.request.channel_path
            or self.driver.scope_ids != self.request.command.requested_scope_ids
            or self.driver.adapter_release_sha256 != self.request.command.adapter_release_sha256
        ):
            raise BrowserRuntimeError("KAKAO_ROSTER_DRIVER_UNVERIFIED")
        self.require_live_scope()

    async def _one_pass(self) -> ObservedRosterPass:
        self.require_current()
        started = self.clock()
        pages: list[ObservedRosterPage] = []
        observations = 0
        keys: set[str] = set()
        reader = _ScopedListReader(self.driver, self.stopping, self.require_current)
        for scope in self.request.command.requested_scope_ids:
            cursor = None
            async for window, exhausted in reader.windows(scope):
                observations += len(window.room_keys)
                keys.update(window.room_keys)
                if (
                    len(pages) >= _MAX_PAGES
                    or observations > _MAX_OBSERVATIONS
                    or len(keys) > _MAX_ROOMS
                ):
                    raise BrowserRuntimeError("KAKAO_ROSTER_LIMIT")
                next_cursor = None if exhausted else f"view-{len(pages) + 1}"
                pages.append(
                    ObservedRosterPage(
                        filter_id=scope,
                        cursor=cursor,
                        next_cursor=next_cursor,
                        exhausted=exhausted,
                        room_keys=window.room_keys,
                    )
                )
                cursor = next_cursor
        self.require_current()
        return ObservedRosterPass(
            snapshot=uuid4().hex, started_at=started, finished_at=self.clock(), pages=tuple(pages)
        )

    async def run(self) -> RoomInventoryObservation:
        self.require_current()
        try:
            async with asyncio.timeout((self.request.expires_at - self.clock()).total_seconds()):
                first = await self._one_pass()
                confirmation = await self._one_pass()
        except TimeoutError:
            raise BrowserRuntimeError("KAKAO_ROSTER_TIME_LIMIT") from None
        self.require_current()
        return RoomInventoryObservation(
            command_sha256=sha256(canonical_bytes(self.request.command.model_dump(mode="json"))),
            space_key=self.request.space_key,
            channel_key=self.request.channel_key,
            first=first,
            confirmation=confirmation,
        )


async def collect_roster_observation(
    request: AutoInventoryCommand,
    *,
    fence: ProfileFence,
    driver: VerifiedRosterList,
    stopping: asyncio.Event,
    outputs: Path,
    require_live_scope: Callable[[], None],
    clock: Callable[[], datetime] = _utcnow,
) -> RoomInventoryObservation:
    """Publish only a complete traversal to the fixed local workspace, never a NAS/DB write."""
    traversal = _Traversal(request, fence, driver, stopping, clock, require_live_scope)
    traversal.require_current()
    path = outputs / Path(ROSTER_OBSERVATION_FILE).name
    try:
        path.lstat()
    except FileNotFoundError:
        pass
    else:
        raise BrowserRuntimeError("KAKAO_ROSTER_ALREADY_OBSERVED")
    observed = await traversal.run()
    raw = observed.encoded()
    if len(raw) > MAX_ROSTER_OBSERVATION_BYTES:
        raise BrowserRuntimeError("KAKAO_ROSTER_LIMIT")
    traversal.require_current()
    try:
        write_capture_receipt(path, raw)
    except FileExistsError:
        raise BrowserRuntimeError("KAKAO_ROSTER_ALREADY_OBSERVED") from None
    return observed
