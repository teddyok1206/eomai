"""Protected records between Catalog and one existing MANUAL browser driver."""

from __future__ import annotations

import os
import pwd
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.open_room_download import observes_only_room
from eom_kakao_archive_contracts.render import sha256
from eom_kakao_archive_contracts.supervised_room import (
    LAST_LEGACY_SUPERVISED_SLOT,
    SUPERVISED_MAX_BYTES,
    SUPERVISED_SEQUENCE_MAX,
    SupervisedRoomIndex,
    SupervisedRoomResult,
    SupervisedRoomStart,
    SupervisedRoomStop,
    supervised_file_key,
)
from eom_kakao_archive_contracts.supervised_source_evidence import (
    SOURCE_EVIDENCE_SUFFIX,
    SupervisedRetainedDownload,
    SupervisedSourceEvidence,
)

from . import kakao_runtime_os as runtime_os
from .kakao_browser_runtime import REQUEST, FixedKakaoBrowserRuntime
from .kakao_download_inputs import KakaoDownloadMetadata

DOWNLOADS = Path("/var/lib/eom-kakao/downloads")
_OPERATION = re.compile(r"kakaosupervised_[0-9a-f]{32}")


class SupervisedControlError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SupervisedObservation:
    start: SupervisedRoomStart
    result: SupervisedRoomResult | None
    stopping: bool


class FixedKakaoSupervisedControl:
    def __init__(self, browser: FixedKakaoBrowserRuntime) -> None:
        self.browser = browser
        self.control = REQUEST.parent
        self.downloads = DOWNLOADS
        self.owner = pwd.getpwnam("eom-catalog-manager").pw_uid
        self.worker = pwd.getpwnam("eom-kakao").pw_uid

    @staticmethod
    def _read(path: Path, uid: int) -> bytes | None:
        try:
            return runtime_os.read_protected(
                path,
                uid=uid,
                mode=0o640,
                maximum=SUPERVISED_MAX_BYTES,
                owners=frozenset({0, uid}),
            )
        except FileNotFoundError:
            return None

    def _observe(self, start: SupervisedRoomStart) -> SupervisedObservation:
        result = self._read(
            self.downloads / start.fence.browser_run_id / (start.file_key + ".result.json"),
            self.worker,
        )
        stopped = self._read(self.control / (start.file_key + ".stop.json"), self.owner)
        if stopped is not None:
            SupervisedRoomStop.decode(stopped).verify_command(start)
        return SupervisedObservation(
            start,
            SupervisedRoomResult.decode(result).verify_command(start) if result else None,
            stopped is not None,
        )

    def _read_start(self, fence: ProfileFence, slot: int) -> SupervisedRoomStart | None:
        raw = self._read(
            self.control / (supervised_file_key(fence, slot) + ".start.json"), self.owner
        )
        return None if raw is None else SupervisedRoomStart.decode(raw).verify_fence(fence, slot)

    def _tail(self, fence: ProfileFence) -> SupervisedRoomStart | None:
        # Published sequence numbers are contiguous and immutable under the browser lock.
        tail = self._read_start(fence, 1)
        if tail is None:
            return None
        upper = min(tail.slot * 2, SUPERVISED_SEQUENCE_MAX)
        while tail.slot < upper:
            following = self._read_start(fence, upper)
            if following is None:
                break
            tail = following
            upper = min(tail.slot * 2, SUPERVISED_SEQUENCE_MAX)
        while upper - tail.slot > 1:
            middle = (upper + tail.slot) // 2
            following = self._read_start(fence, middle)
            if following is None:
                upper = middle
            else:
                tail = following
        return tail

    def _index_path(self, fence: ProfileFence, operation_id: str) -> Path:
        if fence.mode != "MANUAL" or not _OPERATION.fullmatch(operation_id):
            raise SupervisedControlError("REMOTE_RUNTIME_UNAVAILABLE")
        return self.control / f"{fence.browser_run_id}.{operation_id}.index.json"

    def _find_indexed(
        self, path: Path, fence: ProfileFence, operation_id: str
    ) -> SupervisedRoomStart | None:
        raw = self._read(path, self.owner)
        if raw is None:
            return None
        index = SupervisedRoomIndex.decode(raw)
        start = self._read_start(fence, index.slot)
        if index.operation_id != operation_id or start is None:
            raise SupervisedControlError("REMOTE_RUNTIME_UNAVAILABLE")
        index.verify_command(start)
        return start

    def find_operation(
        self, fence: ProfileFence, operation_id: str
    ) -> SupervisedObservation | None:
        path = self._index_path(fence, operation_id)
        indexed = self._find_indexed(path, fence, operation_id)
        if indexed is not None:
            return self._observe(indexed)
        for slot in range(1, LAST_LEGACY_SUPERVISED_SLOT + 1):
            prior = self._read_start(fence, slot)
            if prior is None:
                return None
            if prior.operation_id == operation_id:
                return self._observe(prior)
        # An interrupted append can leave only the latest start without an index.
        tail = self._tail(fence)
        if tail is not None and tail.operation_id == operation_id:
            return self._observe(tail)
        indexed = self._find_indexed(path, fence, operation_id)
        return None if indexed is None else self._observe(indexed)

    def latest_for_room(
        self, fence: ProfileFence, *, lease: str, binding: str, room: str
    ) -> SupervisedObservation | None:
        start = self._tail(fence)
        while start is not None:
            if (start.lease_id, start.source_binding_id, start.room_id) == (lease, binding, room):
                return self._observe(start)
            if start.slot == 1:
                break
            start = self._read_start(fence, start.slot - 1)
            if start is None:
                raise SupervisedControlError("REMOTE_RUNTIME_UNAVAILABLE")
        return None

    def observations(self, fence: ProfileFence) -> tuple[SupervisedObservation, ...]:
        attempts = []
        for slot in range(1, SUPERVISED_SEQUENCE_MAX + 1):
            start = self._read_start(fence, slot)
            if start is None:
                break
            attempts.append(self._observe(start))
        return tuple(attempts)

    def read_retained_evidence(
        self,
        observation: SupervisedObservation,
        *,
        read_metadata: Callable[[ProfileFence, str], KakaoDownloadMetadata],
    ) -> SupervisedSourceEvidence | None:
        """Check one observed terminal slot; this neither authorizes nor reads source payloads."""
        start, result = observation.start, observation.result
        if result is None:
            return None  # Never consume a prepublished bundle while the operation is active.
        raw = self._read(
            self.downloads / start.fence.browser_run_id / (start.file_key + SOURCE_EVIDENCE_SUFFIX),
            self.worker,
        )
        if raw is None:
            return None  # Older attempts have no authoritative transfer group.
        evidence = SupervisedSourceEvidence.decode(raw).verify_transfer_group(start, result)
        _verify_retained_downloads(start, result, evidence, read_metadata)
        return evidence

    def _publish(self, name: str, raw: bytes) -> None:
        with runtime_os.protected_directory(
            self.control, owners=frozenset({0, self.owner})
        ) as directory:
            pending = name + ".next"
            # Publication starts at rename. An interrupted temporary write cannot
            # block the next authorized request or count as an accepted attempt.
            try:
                previous = os.stat(pending, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                if (
                    not stat.S_ISREG(previous.st_mode)
                    or previous.st_uid != self.owner
                    or previous.st_nlink != 1
                    or previous.st_mode & 0o022
                ):
                    raise SupervisedControlError("REMOTE_RUNTIME_UNAVAILABLE")
                os.unlink(pending, dir_fd=directory)
            fd = os.open(
                pending,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o640,
                dir_fd=directory,
            )
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o640)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # The same owner holds the browser lock. The driver never sees a partial write.
            os.rename(pending, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)

    def start(
        self, requested: SupervisedRoomStart, *, assert_current: Callable[[], None]
    ) -> SupervisedObservation:
        with self.browser.manual_control(requested.fence, assert_current=assert_current):
            row = self.find_operation(requested.fence, requested.operation_id)
            if row is not None:
                prior = row.start
                if (
                    prior.lease_id,
                    prior.source_binding_id,
                    prior.binding_version,
                    prior.room_id,
                ) != (
                    requested.lease_id,
                    requested.source_binding_id,
                    requested.binding_version,
                    requested.room_id,
                ):
                    raise SupervisedControlError("IDEMPOTENCY_CONFLICT")
                return row
            tail = self._tail(requested.fence)
            if tail is not None:
                terminal = self._observe(tail).result
                if terminal is None or not terminal.control_restored:
                    raise SupervisedControlError("SUPERVISED_BUSY")
                self._ensure_index(tail)
            start = requested.at_slot(1 if tail is None else tail.slot + 1)
            if datetime.now(UTC) >= start.expires_at:
                raise SupervisedControlError("REMOTE_LEASE_EXPIRED")
            self._publish(start.file_key + ".start.json", start.encoded())
            self._ensure_index(start)
            return SupervisedObservation(start, None, False)

    def _ensure_index(self, start: SupervisedRoomStart) -> None:
        if start.slot <= LAST_LEGACY_SUPERVISED_SLOT:
            return
        path = self._index_path(start.fence, start.operation_id)
        indexed = self._find_indexed(path, start.fence, start.operation_id)
        if indexed is None:
            index = SupervisedRoomIndex(
                operation_id=start.operation_id, slot=start.slot, command_sha256=start.digest
            )
            self._publish(path.name, index.encoded())
        elif indexed != start:
            raise SupervisedControlError("REMOTE_RUNTIME_UNAVAILABLE")

    def stop(
        self, start: SupervisedRoomStart, *, assert_current: Callable[[], None]
    ) -> SupervisedObservation:
        with self.browser.manual_control(start.fence, assert_current=assert_current):
            observed = self._observe(start)
            if observed.stopping or observed.result is not None:
                return observed
            stop = SupervisedRoomStop(operation_id=start.operation_id, command_sha256=start.digest)
            self._publish(start.file_key + ".stop.json", stop.encoded())
            return self._observe(start)


def _verify_retained_downloads(
    start: SupervisedRoomStart,
    result: SupervisedRoomResult,
    evidence: SupervisedSourceEvidence,
    read_metadata: Callable[[ProfileFence, str], KakaoDownloadMetadata],
) -> None:
    page_scope: tuple[str, str] | None = None
    not_before = start.created_at

    def verify(
        pin: SupervisedRetainedDownload, kind: Literal["BLOB", "SAME_ORIGIN_PATH", "UNAVAILABLE"]
    ) -> None:
        nonlocal page_scope, not_before
        data = read_metadata(start.fence, pin.capture_id)
        receipt, seen = data.receipt, data.observation
        invalid = "KAKAO_SUPERVISED_SOURCE_EVIDENCE_INVALID"
        if (
            receipt is None
            or seen is None
            or receipt.phase != "RECEIVED"
            or receipt.member is None
            or seen.status != "OBSERVED"
            or seen.document is None
            or seen.target.kind != kind
            or (kind == "SAME_ORIGIN_PATH" and seen.target.path is None)
            or receipt.capture_id != pin.capture_id
            or seen.capture_id != pin.capture_id
            or receipt.page_instance_id != seen.page_instance_id
            or (receipt.profile_id, receipt.browser_run_id, receipt.fence_epoch)
            != (start.fence.profile_id, start.fence.browser_run_id, start.fence.fence_epoch)
            or data.receipt_bytes is None
            or sha256(data.receipt_bytes) != pin.receipt_sha256
            or data.observation_bytes is None
            or sha256(data.observation_bytes) != pin.observation_sha256
            or not (not_before <= receipt.started_at < start.expires_at)
            or not (receipt.started_at <= receipt.completed_at <= result.finished_at)
            or seen.document.path not in {start.channel_path, start.room_path}
            or not observes_only_room(
                seen.document,
                (start.channel_key, start.room_key),
                photo_target=seen.target.path if kind == "SAME_ORIGIN_PATH" else None,
            )
        ):
            raise SupervisedControlError(invalid)
        page = receipt.page_instance_id, seen.document.path
        if page_scope is not None and page_scope != page:
            raise SupervisedControlError(invalid)
        page_scope, not_before = page, receipt.completed_at

    verify(evidence.csv, "BLOB")
    for photo in evidence.photos:
        verify(
            photo.transfer,
            "SAME_ORIGIN_PATH" if photo.scope == "PHOTO_TARGET_VERIFIED" else "UNAVAILABLE",
        )
