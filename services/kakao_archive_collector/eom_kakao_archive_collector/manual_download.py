"""Receive authorized manual browser downloads into local staging, never NAS or DB.

This adapter registers no click/keyboard code. A reserved room action may record
room evidence; only the Catalog owner decides whether to accept it as a source.
"""

from __future__ import annotations

import asyncio
import os
import stat
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from shutil import disk_usage
from typing import Protocol
from uuid import uuid4

from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.manual_download import (
    ManualDownloadMember,
    ManualDownloadResult,
    ManualDownloadStart,
)
from eom_kakao_archive_contracts.manual_observation import (
    ManualDownloadTarget,
    ManualPageObservation,
)
from eom_kakao_archive_contracts.open_room_download import observes_only_room
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.supervised_source_evidence import SupervisedRetainedDownload

from .download_origins import DownloadRequestOrigins, OriginCode
from .manual_capture_files import commit_download_payload
from .manual_capture_files import create_capture_directory as _directory
from .manual_capture_files import write_capture_receipt as _write_once
from .manual_observation import (
    download_page_path,
    download_target,
    observe_download_page,
)
from .photo_control_probe import PhotoObserver
from .photo_dom_diagnostic import PhotoDomPage, compare_displayed_photo_urls
from .profile import BrowserRuntimeError, protected_directory, read_protected
from .room_read_actions import RoomReadAction
from .room_read_transfer import RoomTransferPage, observe_room_document, receive_room_transfer

ROOT = Path("/var/lib/eom-kakao/downloads")
MAX_FILES = 16
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
DOWNLOAD_SECONDS = 60.0
STOP_SECONDS = 3.0


@dataclass(slots=True)
class _ReservedRoom:
    page: RoomTransferPage
    files: int = 0
    received_bytes: int = 0


class Download(Protocol):
    @property
    def url(self) -> str: ...
    @property
    def suggested_filename(self) -> str: ...
    async def path(self) -> Path | None: ...
    async def cancel(self) -> None: ...


class Page(PhotoDomPage, Protocol):
    def on(self, event: str, callback: Callable[..., None]) -> None: ...


@dataclass(frozen=True, slots=True)
class ReservedRoomDownload:
    capture_id: str
    target_verified: bool
    evidence: SupervisedRetainedDownload | None


def _copy_payload(source: Path, directory: Path, incoming: Path) -> ManualDownloadMember:
    member = commit_download_payload(
        source, incoming=incoming, destination=directory / "payload.bin", limit=MAX_FILE_BYTES
    )
    return ManualDownloadMember(size_bytes=member.size_bytes, sha256=member.sha256)


class ManualDownloads:
    """One actual run: bounded page subscriptions and at most16 retained event identities."""

    def __init__(self, fence: ProfileFence, *, root: Path = ROOT) -> None:
        if fence.mode != "MANUAL":
            raise BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_MODE_INVALID")
        with protected_directory(root, allowed_uids=frozenset({0, os.geteuid()})) as fd:
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o2750:
                raise BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_STAGING_UNSAFE")
        self._fence = fence
        self.run = root / fence.browser_run_id
        _directory(self.run)
        marker = self.run / "run.json"
        raw = canonical_bytes(fence.model_dump(mode="json"))
        try:
            _write_once(marker, raw)
        except FileExistsError:
            if (
                read_protected(
                    marker,
                    uid=os.geteuid(),
                    limit=4096,
                    allowed_uids=frozenset({0, os.geteuid()}),
                    required_mode=0o640,
                )
                != raw
            ):
                raise BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_FENCE_STALE") from None
        self.incoming = self.run / ".incoming"
        _directory(self.incoming, private=True)
        self._pages: dict[int, tuple[Page, str]] = {}
        self._reserved: _ReservedRoom | None = None
        self._events: dict[int, Download] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._origins = DownloadRequestOrigins()
        self._closing = False
        self.failure: BrowserRuntimeError | None = None
        self._count, self._bytes = 0, 0
        # Only manual event reception has a conservative lifetime budget on recovery.
        # A supervised operation always acquires its own bounded transfer reservation.
        for path in self.run.iterdir():
            if path.name.startswith("kakaodownload_"):
                self._count += 1
                result = path / "result.json"
                if result.is_file() and not result.is_symlink():
                    record = ManualDownloadResult.model_validate_json(
                        read_protected(
                            result,
                            uid=os.geteuid(),
                            limit=16384,
                            allowed_uids=frozenset({0, os.geteuid()}),
                            required_mode=0o640,
                        )
                    )
                    self._bytes += record.member.size_bytes if record.member else 0

    def subscribe(self, page: Page) -> None:
        if id(page) in self._pages:
            return
        if len(self._pages) >= 64:
            self.failure = BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_PAGE_LIMIT")
            return
        page_id = "kakaopage_" + uuid4().hex
        self._pages[id(page)] = (page, page_id)
        page.on(
            "request",
            lambda request: (
                None
                if self._closing
                else self._origins.observe(page_id, request, page_path=download_page_path(page))
            ),
        )
        page.on("download", lambda download: self._on_download(download, page, page_id))

    def _on_download(self, download: Download, page: Page, page_id: str) -> None:
        if self._reserved is None:
            self.receive(download, page_id, page=page)
        elif self._reserved.page is not page:
            # The human is not operating another tab during this window. An unexpected
            # browser transfer must not contend for the reserved receiver or its budget.
            self.failure = BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_UNEXPECTED")

    def reserve_page(self, page: RoomTransferPage) -> None:
        if self._closing or self._tasks or self._reserved is not None:
            raise BrowserRuntimeError("MANUAL_TRANSFER_BUSY")
        if id(page) not in self._pages:
            raise BrowserRuntimeError("ROOM_NOT_OPEN")
        # Reserve output headroom in addition to the maximum temporaries of this read.
        if disk_usage(self.run).free < 2 * MAX_TOTAL_BYTES:
            raise BrowserRuntimeError("CAPTURE_LIMIT")
        self._reserved = _ReservedRoom(page)

    def release_page(self) -> None:
        self._reserved = None

    def has_capacity(self, *, files: int = 1) -> bool:
        reservation = self._reserved
        return (
            reservation is not None
            and reservation.files + files <= MAX_FILES
            and reservation.received_bytes < MAX_TOTAL_BYTES
        )

    def _begin(self, page_id: str) -> tuple[ManualDownloadStart, Path]:
        started = ManualDownloadStart(
            capture_id="kakaodownload_" + uuid4().hex,
            page_instance_id=page_id,
            profile_id=self._fence.profile_id,
            browser_run_id=self._fence.browser_run_id,
            fence_epoch=self._fence.fence_epoch,
            started_at=datetime.now(UTC),
        )
        directory = self.run / started.capture_id
        _directory(directory)
        _write_once(directory / "started.json", canonical_bytes(started.model_dump(mode="json")))
        return started, directory

    @staticmethod
    def _finish(
        started: ManualDownloadStart,
        directory: Path,
        *,
        member: ManualDownloadMember | None,
        name: str | None = None,
        error: str | None = None,
    ) -> str:
        result = ManualDownloadResult.model_validate(
            {
                **started.model_dump(mode="json"),
                "phase": "RECEIVED" if member else "FAILED",
                "completed_at": datetime.now(UTC),
                "suggested_filename": name,
                "member": member,
                "error_code": error,
            }
        )
        raw = canonical_bytes(result.model_dump(mode="json"))
        _write_once(directory / "result.json", raw)
        return sha256(raw)

    async def capture_from_reserved_page(
        self,
        action: RoomReadAction,
        *,
        channel_key: str,
        room_key: str,
        expected_path: str,
        image_path: str | None = None,
        photo_observer: PhotoObserver | None = None,
    ) -> ReservedRoomDownload:
        """Return the exact retained transfer and its independently confirmed room, if known."""
        reservation = self._reserved
        if reservation is None or not self.has_capacity():
            raise BrowserRuntimeError("CAPTURE_LIMIT")
        page = reservation.page
        reservation.files += 1
        started, directory = self._begin(self._pages[id(page)][1])
        try:
            received = await receive_room_transfer(
                page,
                action,
                channel_key=channel_key,
                room_key=room_key,
                incoming=self.incoming,
                destination=directory / "payload.bin",
                image_path=image_path,
                expected_path=expected_path,
                limit=min(MAX_FILE_BYTES, MAX_TOTAL_BYTES - reservation.received_bytes),
                retain_unassociated_photo=True,
                photo_observer=photo_observer,
            )
            document = received.document
            if not received.photo_target_verified:
                # Direct CDN downloads may lack a target chain. Confirm the room after
                # that transfer, without inventing the missing photo target.
                document = await observe_room_document(page, expected_path=expected_path)
        except asyncio.CancelledError:
            self._finish(started, directory, member=None, error="DOWNLOAD_CANCELLED")
            raise
        except Exception:
            self._finish(started, directory, member=None, error="DOWNLOAD_FAILED")
            raise
        member = ManualDownloadMember(
            size_bytes=received.payload.size_bytes, sha256=received.payload.sha256
        )
        reservation.received_bytes += member.size_bytes
        observed = document is not None
        target = (
            ManualDownloadTarget(kind="UNAVAILABLE", path=None)
            if not received.photo_target_verified
            else ManualDownloadTarget(
                kind="SAME_ORIGIN_PATH" if image_path else "BLOB", path=image_path
            )
        )
        observation = ManualPageObservation(
            capture_id=started.capture_id,
            profile_id=started.profile_id,
            browser_run_id=started.browser_run_id,
            fence_epoch=started.fence_epoch,
            page_instance_id=started.page_instance_id,
            observed_at=datetime.now(UTC),
            status="OBSERVED" if observed else "UNAVAILABLE",
            target=target,
            document=document,
            error_code=None if observed else "OBSERVATION_FAILED",
        )
        observation_bytes = canonical_bytes(observation.model_dump(mode="json", by_alias=True))
        _write_once(directory / "page-observation.json", observation_bytes)
        # A protected receipt requires a name hint, not an identity. The guarded transfer
        # above owns identity and never exposes the provider's suggested path.
        receipt_sha256 = self._finish(
            started, directory, member=member, name="photo.bin" if image_path else "source.csv"
        )
        evidence = None
        if (
            document is not None
            and document.path == expected_path
            and observes_only_room(
                document,
                (channel_key, room_key),
                photo_target=image_path if received.photo_target_verified else None,
            )
        ):
            evidence = SupervisedRetainedDownload(
                capture_id=started.capture_id,
                receipt_sha256=receipt_sha256,
                observation_sha256=sha256(observation_bytes),
            )
        return ReservedRoomDownload(started.capture_id, received.photo_target_verified, evidence)

    def receive(self, download: Download, page_id: str, *, page: Page | None = None) -> None:
        if id(download) in self._events:
            return
        if self._closing or self._count >= MAX_FILES:
            self.failure = BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_LIMIT")
            return  # The driver closes its accepting context, cancelling any unhandled event.
        self._events[id(download)] = download
        self._count += 1
        try:
            started, directory = self._begin(page_id)
        except Exception:
            self.failure = BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_RECEIPT_FAILED")
            return
        event_path = download_page_path(page) if page is not None else None
        try:
            download_url = download.url if page is not None else ""
        except Exception:
            download_url = ""
        if not isinstance(download_url, str):
            download_url = ""
        decision = (
            self._origins.resolve(page_id, download_url, page_path=event_path)
            if page is not None
            else None
        )
        request_target = None if decision is None else decision.target
        if (
            decision is not None
            and request_target is None
            and download_target(download_url).kind == "UNAVAILABLE"
        ):
            # Driver stderr is deliberately suppressed. This local diagnostic is not an
            # accepted receipt, a change to the result schema, or required to keep payload bytes.
            with suppress(OSError):
                _write_once(
                    directory / "origin-diagnostic.txt",
                    (decision.safe_log("MANUAL") + "\n").encode("ascii"),
                )
        task = asyncio.create_task(
            self._receive(
                download,
                started,
                directory,
                page=page,
                event_path=event_path,
                request_target=request_target,
                download_url=download_url,
                probe_photo_dom=decision is not None
                and decision.code == OriginCode.INITIAL_PHOTO_REQUEST_NOT_OBSERVED,
            )
        )
        self._tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if task.cancelled() or task.exception() is not None:
            self.failure = BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_RECEIPT_FAILED")

    async def _receive(
        self,
        download: Download,
        started: ManualDownloadStart,
        directory: Path,
        *,
        page: Page | None,
        event_path: str | None,
        download_url: str,
        request_target: ManualDownloadTarget | None = None,
        probe_photo_dom: bool = False,
    ) -> None:
        member, error, name = None, None, None
        probe = None
        if page is not None and probe_photo_dom:
            probe = asyncio.create_task(
                compare_displayed_photo_urls(page, event_path=event_path, download_url=download_url)
            )
        try:
            if page is not None:
                observation = await observe_download_page(
                    page,
                    started,
                    download_url=download_url,
                    event_path=event_path,
                    request_target=request_target,
                )
                _write_once(
                    directory / "page-observation.json",
                    canonical_bytes(observation.model_dump(mode="json", by_alias=True)),
                )
            raw_name = download.suggested_filename
            if not isinstance(raw_name, str) or not 1 <= len(raw_name) <= 1024:
                raise BrowserRuntimeError("DOWNLOAD_FILE_INVALID")
            name = raw_name
            path = await asyncio.wait_for(download.path(), timeout=DOWNLOAD_SECONDS)
            if path is None:
                raise BrowserRuntimeError("DOWNLOAD_FAILED")
            size = path.lstat().st_size
            if self._bytes + size > MAX_TOTAL_BYTES:
                raise BrowserRuntimeError("DOWNLOAD_LIMIT")
            # The small bounded streaming input boundary is synchronous: accepted-byte
            # accounting cannot race another coroutine between copy and reservation.
            member = _copy_payload(path, directory, self.incoming)
            self._bytes += member.size_bytes
        except TimeoutError:
            error = "DOWNLOAD_TIMEOUT"
        except asyncio.CancelledError:
            error = "DOWNLOAD_CANCELLED"
        except BrowserRuntimeError as failure:
            error = failure.code
        except Exception:
            error = "DOWNLOAD_FAILED"
        if error is not None:
            # Context close still cancels/reaps the SDK transfer if cancel fails.
            with suppress(Exception):
                await asyncio.wait_for(download.cancel(), timeout=1.0)
        try:
            self._finish(started, directory, member=member, name=name, error=error)
        except OSError:
            if probe is not None:
                probe.cancel()
            raise
        if probe is not None:
            if member is None:
                probe.cancel()
            with suppress(asyncio.CancelledError, OSError):
                finding = await probe
                _write_once(directory / "photo-dom-diagnostic.txt", f"{finding}\n".encode("ascii"))

    def observe_incoming(self) -> None:
        size = 0
        for count, entry in enumerate(self.incoming.iterdir(), 1):
            try:
                info = entry.lstat()
            except FileNotFoundError:  # A cancelled SDK transfer can disappear during the scan.
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1:
                self.failure = BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_FILE_INVALID")
                break
            size += info.st_size
            if count > MAX_FILES * 2 or info.st_size > MAX_FILE_BYTES or size > MAX_TOTAL_BYTES:
                self.failure = BrowserRuntimeError("KAKAO_BROWSER_DOWNLOAD_LIMIT")
                break

    async def close(self) -> None:
        self._closing = True
        self._origins.clear()
        # An event can arrive immediately before shutdown. Let each reserved task
        # enter its cancellation handler so STARTED is not stranded by cancel-before-start.
        await asyncio.sleep(0)
        tasks = tuple(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait_for(asyncio.gather(*tasks), timeout=STOP_SECONDS)
