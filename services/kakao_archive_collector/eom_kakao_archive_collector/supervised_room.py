"""Borrow the existing headed browser for fixed reads without replacing its profile."""

from __future__ import annotations

import asyncio
import os
import pwd
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast

from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.supervised_room import (
    SUPERVISED_MAX_BYTES,
    SUPERVISED_SLOT_LIMIT,
    SupervisedReason,
    SupervisedRoomResult,
    SupervisedRoomStart,
    SupervisedRoomStop,
    SupervisedState,
    SupervisedStopReason,
    supervised_file_key,
)

from .manual_capture_files import write_capture_receipt
from .manual_download import ManualDownloads, Page
from .manual_observation import download_page_path
from .open_room_capture import visible_photo_plan
from .profile import BrowserRuntimeError, read_protected
from .remote_input import InputSnapshot, XvncInputControl
from .room_read_actions import RoomReadAction, trigger_room_read_action
from .room_read_transfer import RefusedPhotoAction, RoomTransferPage, observe_room_document
from .supervisor import REQUEST

_UNCERTAIN = frozenset({"KAKAO_ROOM_READ_ACTION_UNCERTAIN", "KAKAO_ROOM_TRANSFER_UNCERTAIN"})


class _Page(RoomTransferPage, Protocol):
    async def bring_to_front(self) -> None: ...


class BrowserPages(Protocol):
    @property
    def pages(self) -> Sequence[Page]: ...


class _Stopped(Exception):
    def __init__(self, reason: SupervisedStopReason) -> None:
        self.reason = reason


@dataclass(slots=True)
class _Receipts:
    targets: int = 0
    unresolved: int = 0
    photos: list[str] = field(default_factory=list)
    csv: str | None = None


async def _open_room(
    browser: BrowserPages, start: SupervisedRoomStart
) -> tuple[_Page, str, tuple[str, ...], int]:
    candidates = [
        page
        for page in browser.pages
        if download_page_path(page) in {start.channel_path, start.room_path}
    ]
    if len(candidates) > 8:
        raise BrowserRuntimeError("ROOM_NOT_OPEN")
    matches = []
    for candidate in candidates:
        page = cast(_Page, candidate)
        path = download_page_path(page)
        if path not in {start.channel_path, start.room_path}:
            continue
        document = await observe_room_document(page, expected_path=path)
        if document is None:
            continue
        try:
            targets, unresolved = visible_photo_plan(
                document, channel_key=start.channel_key, room_key=start.room_key
            )
        except BrowserRuntimeError:
            continue  # A list without the one confirmed popup is not an open room.
        matches.append((page, document.path, targets, unresolved))
    if len(matches) != 1:
        raise BrowserRuntimeError("ROOM_NOT_OPEN")
    return matches[0]


async def _read(
    browser: BrowserPages,
    downloads: ManualDownloads,
    start: SupervisedRoomStart,
    check: Callable[[], None],
    receipts: _Receipts,
) -> None:
    page, path, targets, receipts.unresolved = await _open_room(browser, start)
    receipts.targets = len(targets)
    check()
    downloads.reserve_page(page)
    await asyncio.wait_for(page.bring_to_front(), timeout=2)
    for target in targets:
        check()
        if not downloads.has_capacity(files=2):  # Leave a receipt for independent CSV.
            break
        try:
            receipt = await downloads.capture_from_reserved_page(
                RoomReadAction.DOWNLOAD_IMAGE,
                channel_key=start.channel_key,
                room_key=start.room_key,
                expected_path=path,
                image_path=target,
            )
        except RefusedPhotoAction:
            continue
        if receipt is None:
            break  # Unassigned photo retained as manual evidence; the CSV is independent.
        receipts.photos.append(receipt)
    check()
    if not downloads.has_capacity():
        raise BrowserRuntimeError("CAPTURE_LIMIT")
    opened_menu = await trigger_room_read_action(
        page,
        RoomReadAction.OPEN_EXPORT_MENU,
        channel_key=start.channel_key,
        room_key=start.room_key,
        expected_path=path,
    )
    if not opened_menu:
        # A menu left open before handoff does not have this operation's room witness.
        raise BrowserRuntimeError("KAKAO_OPEN_ROOM_MENU_ALREADY_OPEN")
    check()
    receipts.csv = await downloads.capture_from_reserved_page(
        RoomReadAction.EXPORT_CSV,
        channel_key=start.channel_key,
        room_key=start.room_key,
        expected_path=path,
    )
    check()


class SupervisedRoomDriver:
    """Only one task in an exact MANUAL browser. No new browser or navigation capability."""

    def __init__(
        self,
        fence: ProfileFence,
        browser: BrowserPages,
        downloads: ManualDownloads,
        input_control: XvncInputControl,
        stopping: asyncio.Event,
        *,
        control_dir: Path = REQUEST.parent,
        control_uid: int | None = None,
    ) -> None:
        self.fence, self.browser, self.downloads = fence, browser, downloads
        self.input_control, self.stopping = input_control, stopping
        self.control_dir = control_dir
        self.control_uid = (
            pwd.getpwnam("eom-catalog-manager").pw_uid if control_uid is None else control_uid
        )
        self._slot = 1
        self._task: asyncio.Task[None] | None = None

    def _command(self, name: str) -> bytes:
        return read_protected(
            self.control_dir / name,
            uid=self.control_uid,
            limit=SUPERVISED_MAX_BYTES,
            allowed_uids=frozenset({0, self.control_uid}),
            required_mode=0o640,
        )

    def _check(self, start: SupervisedRoomStart) -> None:
        if self.stopping.is_set() or self.downloads.failure is not None:
            raise _Stopped("SESSION_ENDING")
        now = datetime.now(UTC)
        if now >= start.expires_at or now < start.created_at:
            raise _Stopped("DEADLINE")
        try:
            raw = self._command(start.file_key + ".stop.json")
        except FileNotFoundError:
            return
        SupervisedRoomStop.decode(raw).verify_command(start)
        raise _Stopped("STOP_REQUESTED")

    def _write(self, name: str, raw: bytes) -> None:
        # Same protected directory/owner. Readers see either absence or a complete record.
        final = self.downloads.run / name
        pending = final.with_suffix(".next")
        write_capture_receipt(pending, raw)
        os.rename(pending, final)
        directory = os.open(final.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    async def _run(self, start: SupervisedRoomStart) -> None:
        claim_name = start.file_key + ".claim.json"
        result_name = start.file_key + ".result.json"
        receipts = _Receipts()
        snapshot: InputSnapshot | None = None
        state: SupervisedState = "FAILED"
        reason: SupervisedReason | None = "TRANSFER_FAILED"
        handback = True
        try:
            # No replay after an interrupted write/click, even if the controller lost its reply.
            write_capture_receipt(self.downloads.run / claim_name, start.digest.encode("ascii"))
            self._check(start)
            snapshot = await self.input_control.snapshot()
            await self.input_control.block()
            await _read(self.browser, self.downloads, start, lambda: self._check(start), receipts)
            state, reason = "FILES_RECEIVED", None
        except _Stopped as stop:
            state, reason = "STOPPED", stop.reason
        except asyncio.CancelledError:
            # The owner is about to close the same context. Don't resume control while
            # a previously sent browser command could still be in flight.
            state, reason, handback = "STOPPED", "SESSION_ENDING", False
        except (OSError, ValueError, TimeoutError) as error:
            if isinstance(error, BrowserRuntimeError):
                if error.code == "KAKAO_SUPERVISED_INPUT_UNAVAILABLE":
                    reason = "INPUT_UNAVAILABLE"
                elif error.code == "ROOM_NOT_OPEN":
                    reason = "ROOM_NOT_OPEN"
                elif error.code == "MANUAL_TRANSFER_BUSY":
                    reason = "MANUAL_TRANSFER_BUSY"
                elif error.code == "CAPTURE_LIMIT":
                    reason = "CAPTURE_LIMIT"
                handback = error.code not in _UNCERTAIN
            elif isinstance(error, FileExistsError):
                state, reason, handback = "STOPPED", "SESSION_ENDING", False
        except Exception:
            # An unclassified transport/control failure has no safe handback witness.
            handback = False
        finally:
            if snapshot is not None and handback:
                try:
                    await self.input_control.restore(snapshot)
                except (BrowserRuntimeError, asyncio.CancelledError):
                    state, reason, handback = "FAILED", "INPUT_UNAVAILABLE", False
            if handback:
                self.downloads.release_page()
        result = SupervisedRoomResult(
            operation_id=start.operation_id,
            command_sha256=start.digest,
            state=state,
            reason=reason,
            finished_at=datetime.now(UTC),
            control_restored=handback,
            csv_capture_id=receipts.csv,
            photo_capture_ids=tuple(receipts.photos),
            unresolved_photo_count=receipts.unresolved + receipts.targets - len(receipts.photos),
        )
        self._write(result_name, result.encoded())
        if not handback and not self.stopping.is_set():
            raise BrowserRuntimeError("KAKAO_SUPERVISED_HAND_BACK_UNCONFIRMED")

    def advance(self) -> None:
        if self._task is not None:
            if not self._task.done():
                return
            task, self._task = self._task, None
            task.result()  # An uncertain handback ends this exact browser, not a new run.
            self._slot += 1
        if self.stopping.is_set() or self._slot > SUPERVISED_SLOT_LIMIT:
            return
        key = supervised_file_key(self.fence, self._slot)
        try:
            raw = self._command(key + ".start.json")
        except FileNotFoundError:
            return
        try:
            start = SupervisedRoomStart.decode(raw).verify_fence(self.fence, self._slot)
        except ValueError:
            raise BrowserRuntimeError("KAKAO_SUPERVISED_ROOM_COMMAND_INVALID") from None
        try:
            result = read_protected(
                self.downloads.run / (key + ".result.json"),
                uid=os.geteuid(),
                limit=SUPERVISED_MAX_BYTES,
                allowed_uids=frozenset({0, os.geteuid()}),
                required_mode=0o640,
            )
        except FileNotFoundError:
            self._task = asyncio.create_task(self._run(start))
        else:
            if not SupervisedRoomResult.decode(result).verify_command(start).control_restored:
                raise BrowserRuntimeError("KAKAO_SUPERVISED_HAND_BACK_UNCONFIRMED")
            self._slot += 1

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
