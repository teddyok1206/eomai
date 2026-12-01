"""Borrow the existing headed browser for fixed reads without replacing its profile."""

from __future__ import annotations

import asyncio
import os
import pwd
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, cast

from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.render import sha256
from eom_kakao_archive_contracts.supervised_room import (
    SUPERVISED_MAX_BYTES,
    SUPERVISED_SEQUENCE_MAX,
    SupervisedReason,
    SupervisedRoomResult,
    SupervisedRoomStart,
    SupervisedRoomStop,
    SupervisedState,
    SupervisedStopReason,
    supervised_file_key,
)
from eom_kakao_archive_contracts.supervised_source_evidence import (
    SOURCE_EVIDENCE_SUFFIX,
    SupervisedRetainedDownload,
    SupervisedRetainedPhoto,
    SupervisedSourceEvidence,
)

from .manual_capture_files import write_capture_receipt
from .manual_download import ManualDownloads, Page
from .manual_observation import download_page_path
from .open_room_capture import visible_photo_plan
from .photo_control_probe import PhotoControlProbe, PhotoProbeArm, ProbeStage, read_photo_probe_arm
from .photo_query_comparison import PhotoQueryComparison, read_query_trial_arm
from .profile import BrowserRuntimeError, read_protected
from .remote_input import InputSnapshot, XvncInputControl
from .room_read_actions import (
    PhotoQueryVariant,
    RoomReadAction,
    RoomReadActionRefused,
    activate_room_read_action,
    trigger_room_read_action,
)
from .room_read_transfer import RefusedPhotoAction, RoomTransferPage, observe_room_document
from .supervisor import REQUEST

_MENU_OBSCURED_WAIT_SECONDS = 7.0
_MENU_RECHECK_SECONDS = 0.25
_PHOTO_HOVER_SETTLE_SECONDS = 0.2
_UNCERTAIN = frozenset({"KAKAO_ROOM_READ_ACTION_UNCERTAIN", "KAKAO_ROOM_TRANSFER_UNCERTAIN"})
_DIAGNOSTIC_CODES = _UNCERTAIN | {
    "ROOM_NOT_OPEN",
    "CAPTURE_LIMIT",
    "MANUAL_TRANSFER_BUSY",
    "KAKAO_SUPERVISED_INPUT_UNAVAILABLE",
    "KAKAO_EXPORT_MENU_NOT_CLOSED",
    "KAKAO_ROOM_READ_ACTION_INVALID",
    "KAKAO_ROOM_READ_ACTION_UNAVAILABLE",
    "KAKAO_ROOM_TRANSFER_UNASSOCIATED",
    "KAKAO_ROOM_TRANSFER_FAILED",
    "KAKAO_ROOM_TRANSFER_ALREADY_STARTED",
    "DOWNLOAD_FILE_INVALID",
    "DOWNLOAD_EMPTY",
    "DOWNLOAD_LIMIT",
    "KAKAO_CSV_RECEIPT_MISSING",
    "KAKAO_PHOTO_PROBE_ARM_INVALID",
    "KAKAO_QUERY_TRIAL_ARM_CONFLICT",
}
type _Phase = Literal[
    "INPUT_CONTROL",
    "ROOM_CHECK",
    "CSV_MENU",
    "CSV_DOWNLOAD",
    "PHOTO_MENU",
    "PHOTO_DOWNLOAD",
    "INPUT_RESTORE",
]


class _Mouse(Protocol):
    async def move(self, x: float, y: float) -> None: ...


class _Page(RoomTransferPage, Protocol):
    @property
    def mouse(self) -> _Mouse: ...

    async def bring_to_front(self) -> None: ...


class BrowserPages(Protocol):
    @property
    def pages(self) -> Sequence[Page]: ...


class _Stopped(Exception):
    def __init__(self, reason: SupervisedStopReason) -> None:
        self.reason = reason


@dataclass(slots=True)
class _Receipts:
    phase: _Phase = "INPUT_CONTROL"
    targets: int = 0
    unresolved: int = 0
    photo_refusals: Counter[str] = field(default_factory=Counter)
    unassigned_photo: bool = False
    photos: list[str] = field(default_factory=list)
    csv: str | None = None
    csv_evidence: SupervisedRetainedDownload | None = field(default=None, repr=False)
    photos_evidence: list[SupervisedRetainedPhoto] = field(default_factory=list, repr=False)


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


async def _prepare_photo(
    page: _Page,
    start: SupervisedRoomStart,
    path: str,
    target: str,
    check: Callable[[], None],
    photo_probe: PhotoControlProbe | None,
    *,
    query_trial: PhotoQueryVariant | None = None,
) -> None:
    async def prepare(stage: ProbeStage) -> tuple[float, float] | None:
        check()
        activation = await activate_room_read_action(
            page,
            RoomReadAction.PREPARE_IMAGE,
            channel_key=start.channel_key,
            room_key=start.room_key,
            image_path=target,
            expected_path=path,
            photo_observer=photo_probe.enter(stage) if photo_probe is not None else None,
            query_trial=query_trial,
        )
        return activation.photo_hover

    point = await prepare("after_menu_close")
    if point is None:
        return
    check()
    if download_page_path(page) != path:
        raise RoomReadActionRefused("KAKAO_ROOM_READ_ACTION_UNAVAILABLE", guard="ROOM_CONTEXT")
    try:
        # This is a pointer move on a verified thumbnail, never a coordinate click.
        await asyncio.wait_for(page.mouse.move(*point), timeout=1)
    except Exception:
        raise RoomReadActionRefused(
            "KAKAO_ROOM_READ_ACTION_UNAVAILABLE", guard="PHOTO_PREVIEW_UNAVAILABLE"
        ) from None
    await asyncio.sleep(_PHOTO_HOVER_SETTLE_SECONDS)
    if await prepare("after_hover") is not None:
        raise RoomReadActionRefused(
            "KAKAO_ROOM_READ_ACTION_UNAVAILABLE", guard="PHOTO_CONTROL_STILL_HIDDEN"
        )


async def _read(
    browser: BrowserPages,
    downloads: ManualDownloads,
    start: SupervisedRoomStart,
    check: Callable[[], None],
    receipts: _Receipts,
    photo_probe: PhotoControlProbe | None,
    query_comparison: PhotoQueryComparison | None,
) -> None:
    receipts.phase = "ROOM_CHECK"
    page, path, targets, receipts.unresolved = await _open_room(browser, start)
    receipts.targets = len(targets)
    if photo_probe is not None:
        photo_probe.initial_candidates = len(targets)
        targets = targets[:1]  # Non-selected candidates remain in the unresolved count.
        photo_probe.selected_count = len(targets)
    check()
    downloads.reserve_page(page)
    await asyncio.wait_for(page.bring_to_front(), timeout=2)

    async def observe_only(stage: ProbeStage) -> None:
        if photo_probe is None or not targets:
            return
        check()
        # This fixed action does not scroll, move, click or start a download. If its
        # transport fails, leave a missing sample rather than pretending it refused.
        with suppress(BrowserRuntimeError):
            await activate_room_read_action(
                page,
                RoomReadAction.OBSERVE_IMAGE,
                channel_key=start.channel_key,
                room_key=start.room_key,
                image_path=targets[0],
                expected_path=path,
                photo_observer=photo_probe.enter(stage),
            )

    async def menu(action: RoomReadAction) -> bool:
        check()
        return await trigger_room_read_action(
            page, action, channel_key=start.channel_key, room_key=start.room_key, expected_path=path
        )

    async def close_menu() -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _MENU_OBSCURED_WAIT_SECONDS
        while True:
            try:
                await menu(RoomReadAction.CLOSE_EXPORT_MENU)
                return
            except RoomReadActionRefused as error:
                if error.guard_code != "KAKAO_GUARD_CONTROL_OBSCURED":
                    raise
            # An explicitly obscured control was not clicked. Wait for transient UI
            # after download without retrying any action with an uncertain outcome.
            remaining = deadline - loop.time()
            if remaining <= 0:
                await menu(RoomReadAction.CLOSE_EXPORT_BACKDROP)
                return
            await asyncio.sleep(min(_MENU_RECHECK_SECONDS, remaining))

    if query_comparison is not None:
        if not targets:
            return
        if not downloads.has_capacity(files=2):
            raise BrowserRuntimeError("CAPTURE_LIMIT")
        target = targets[0]
        receipts.phase = "PHOTO_MENU"
        await close_menu()
        receipts.phase = "PHOTO_DOWNLOAD"

        async def prepare_trial(variant: PhotoQueryVariant) -> None:
            await _prepare_photo(page, start, path, target, check, None, query_trial=variant)

        await query_comparison.run(
            page,
            channel=start.channel_key,
            room=start.room_key,
            page_path=path,
            image_path=target,
            run_dir=downloads.run,
            incoming=downloads.incoming,
            prepare=prepare_trial,
            check=check,
        )
        return

    # Never export from a pre-existing menu. Normalize it once under the exact same
    # room/action guard, then export from the menu opened by this operation.
    await observe_only("before_csv")
    receipts.phase = "CSV_MENU"
    if not await menu(RoomReadAction.OPEN_EXPORT_MENU):
        await close_menu()
        if not await menu(RoomReadAction.OPEN_EXPORT_MENU):
            raise BrowserRuntimeError("KAKAO_EXPORT_MENU_NOT_CLOSED")
    check()
    receipts.phase = "CSV_DOWNLOAD"
    csv = await downloads.capture_from_reserved_page(
        RoomReadAction.EXPORT_CSV,
        channel_key=start.channel_key,
        room_key=start.room_key,
        expected_path=path,
    )
    if not csv.target_verified:
        raise BrowserRuntimeError("KAKAO_CSV_RECEIPT_MISSING")
    receipts.csv, receipts.csv_evidence = csv.capture_id, csv.evidence
    check()
    if not targets or not downloads.has_capacity():
        return

    # Photos cannot invalidate a completed CSV. Do not probe a photo through a sidebar.
    receipts.phase = "PHOTO_MENU"
    await observe_only("before_menu_close")
    await close_menu()
    receipts.phase = "PHOTO_DOWNLOAD"
    for target in targets:
        check()
        if not downloads.has_capacity():
            break
        try:
            await _prepare_photo(page, start, path, target, check, photo_probe)
        except RoomReadActionRefused as error:
            receipts.photo_refusals[_diagnostic_code(error)] += 1
            if photo_probe is not None:
                photo_probe.transfer = "GUARD_REFUSED"
            continue
        check()
        if photo_probe is not None:
            photo_probe.transfer = "ENTERED_UNCONFIRMED"
        try:
            receipt = await downloads.capture_from_reserved_page(
                RoomReadAction.DOWNLOAD_IMAGE,
                channel_key=start.channel_key,
                room_key=start.room_key,
                expected_path=path,
                image_path=target,
                photo_observer=photo_probe.enter("before_click")
                if photo_probe is not None
                else None,
            )
        except RefusedPhotoAction as error:
            receipts.photo_refusals[_diagnostic_code(error)] += 1
            if photo_probe is not None:
                photo_probe.transfer = "GUARD_REFUSED"
            continue
        if receipt.evidence is not None:
            receipts.photos_evidence.append(
                SupervisedRetainedPhoto(
                    transfer=receipt.evidence,
                    scope="PHOTO_TARGET_VERIFIED" if receipt.target_verified else "ROOM_ONLY",
                )
            )
        if not receipt.target_verified:
            receipts.unassigned_photo = True
            if photo_probe is not None:
                photo_probe.transfer = "RECEIVED_UNASSIGNED"
            # Only a completed download with the same independently observed room
            # permits the next distinct target. This never promotes a photo location.
            if receipt.evidence is None or receipts.csv_evidence is None:
                break
            continue
        receipts.photos.append(receipt.capture_id)
        if photo_probe is not None:
            photo_probe.transfer = "RECEIVED_VERIFIED"
    check()


def _diagnostic_code(error: Exception) -> str:
    # Do not serialize exceptions, URLs, paths or SDK arguments to the receipt directory.
    if isinstance(error, RoomReadActionRefused) and error.guard_code is not None:
        return error.guard_code
    if isinstance(error, BrowserRuntimeError):
        return error.code if error.code in _DIAGNOSTIC_CODES else "BROWSER_OPERATION_FAILED"
    if isinstance(error, TimeoutError):
        return "LOCAL_TIMEOUT"
    return "LOCAL_IO_FAILED" if isinstance(error, OSError) else "INVALID_LOCAL_RESULT"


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
        photo_probe_arm: Callable[[], PhotoProbeArm | None] = read_photo_probe_arm,
        query_trial_arm: Callable[[], PhotoProbeArm | None] = read_query_trial_arm,
    ) -> None:
        self.fence, self.browser, self.downloads = fence, browser, downloads
        self.input_control, self.stopping = input_control, stopping
        self.control_dir = control_dir
        self.control_uid = (
            pwd.getpwnam("eom-catalog-manager").pw_uid if control_uid is None else control_uid
        )
        self._slot = 1
        self._task: asyncio.Task[None] | None = None
        self._photo_probe_arm = photo_probe_arm
        self._query_trial_arm = query_trial_arm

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
        photo_probe: PhotoControlProbe | None = None
        query_comparison: PhotoQueryComparison | None = None
        snapshot: InputSnapshot | None = None
        state: SupervisedState = "FAILED"
        reason: SupervisedReason | None = "TRANSFER_FAILED"
        diagnostic: str | None = None
        handback = True
        try:
            # No replay after an interrupted write/click, even if the controller lost its reply.
            write_capture_receipt(self.downloads.run / claim_name, start.digest.encode("ascii"))
            self._check(start)
            arm = self._photo_probe_arm()
            query_arm = self._query_trial_arm()
            if arm is not None and query_arm is not None:
                raise BrowserRuntimeError("KAKAO_QUERY_TRIAL_ARM_CONFLICT")
            if arm is not None and arm.select(start):
                photo_probe = PhotoControlProbe()
            if query_arm is not None and query_arm.select(start):
                query_comparison = PhotoQueryComparison()
            snapshot = await self.input_control.snapshot()
            await self.input_control.block()
            await _read(
                self.browser,
                self.downloads,
                start,
                lambda: self._check(start),
                receipts,
                photo_probe,
                query_comparison,
            )
            if query_comparison is None:
                state, reason = "FILES_RECEIVED", None
            # The ordinary result only represents retained user files. A compare-only
            # operation has no CSV or photo receipt even when its private proof passes.
        except _Stopped as stop:
            state, reason = "STOPPED", stop.reason
            diagnostic = stop.reason
        except asyncio.CancelledError:
            # The owner is about to close the same context. Don't resume control while
            # a previously sent browser command could still be in flight.
            state, reason, handback = "STOPPED", "SESSION_ENDING", False
            diagnostic = "SESSION_ENDING"
        except (OSError, ValueError, TimeoutError) as error:
            diagnostic = _diagnostic_code(error)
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
            handback, diagnostic = False, "UNEXPECTED_FAILURE"
        finally:
            if snapshot is not None and handback:
                try:
                    await self.input_control.restore(snapshot)
                except (BrowserRuntimeError, asyncio.CancelledError):
                    state, reason, handback = "FAILED", "INPUT_UNAVAILABLE", False
                    receipts.phase, diagnostic = (
                        "INPUT_RESTORE",
                        "KAKAO_SUPERVISED_INPUT_UNAVAILABLE",
                    )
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
        result_bytes = result.encoded()
        if receipts.csv_evidence is not None:
            try:
                evidence = SupervisedSourceEvidence(
                    operation_id=start.operation_id,
                    command_sha256=start.digest,
                    result_sha256=sha256(result_bytes),
                    csv=receipts.csv_evidence,
                    photos=tuple(receipts.photos_evidence),
                ).verify_transfer_group(start, result)
                self._write(start.file_key + SOURCE_EVIDENCE_SUFFIX, evidence.encoded())
            except (OSError, ValueError):
                # The original terminal transfer record survives optional evidence failure.
                diagnostic = diagnostic or "SOURCE_EVIDENCE_UNAVAILABLE"
        self._write(result_name, result_bytes)
        if photo_probe is not None:
            with suppress(OSError, ValueError):
                self._write(start.file_key + ".photo-probe.json", photo_probe.encoded(result))
        if query_comparison is not None:
            with suppress(OSError, ValueError):
                self._write(
                    start.file_key + ".photo-query-trial.json", query_comparison.encoded(result)
                )
        if diagnostic or receipts.photo_refusals or receipts.unassigned_photo:
            # Operational detail only; never needed for authorization or receipt recovery.
            guards = ",".join(
                f"{code}:{count}" for code, count in sorted(receipts.photo_refusals.items())
            )
            detail = f" photo_guards={guards}" if guards else ""
            with suppress(OSError):
                write_capture_receipt(
                    self.downloads.run / (start.file_key + ".diagnostic.txt"),
                    f"phase={receipts.phase} code={diagnostic or 'NONE'} "
                    f"refused_photos={sum(receipts.photo_refusals.values())} "
                    f"unassigned_photo={int(receipts.unassigned_photo)}{detail}\n".encode("ascii"),
                )
        if not handback and not self.stopping.is_set():
            raise BrowserRuntimeError("KAKAO_SUPERVISED_HAND_BACK_UNCONFIRMED")

    @property
    def busy(self) -> bool:
        # A finished task is still held until advance checks its input handback.
        return self._task is not None

    def advance(self) -> None:
        if self._task is not None:
            if not self._task.done():
                return
            task, self._task = self._task, None
            task.result()  # An uncertain handback ends this exact browser, not a new run.
            self._slot += 1
        if self.stopping.is_set() or self._slot > SUPERVISED_SEQUENCE_MAX:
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
