"""Protected records between Catalog and one existing MANUAL browser driver."""

from __future__ import annotations

import os
import pwd
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.supervised_room import (
    SUPERVISED_MAX_BYTES,
    SUPERVISED_SLOT_LIMIT,
    SupervisedRoomResult,
    SupervisedRoomStart,
    SupervisedRoomStop,
    supervised_file_key,
)

from . import kakao_runtime_os as runtime_os
from .kakao_browser_runtime import REQUEST, FixedKakaoBrowserRuntime

DOWNLOADS = Path("/var/lib/eom-kakao/downloads")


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

    def observations(self, fence: ProfileFence) -> tuple[SupervisedObservation, ...]:
        attempts = []
        for slot in range(1, SUPERVISED_SLOT_LIMIT + 1):
            raw = self._read(
                self.control / (supervised_file_key(fence, slot) + ".start.json"), self.owner
            )
            if raw is None:
                break
            start = SupervisedRoomStart.decode(raw).verify_fence(fence, slot)
            attempts.append(self._observe(start))
        return tuple(attempts)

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
            attempts = self.observations(requested.fence)
            for row in attempts:
                prior = row.start
                if prior.operation_id != requested.operation_id:
                    continue
                if (prior.source_binding_id, prior.binding_version, prior.room_id) != (
                    requested.source_binding_id,
                    requested.binding_version,
                    requested.room_id,
                ):
                    raise SupervisedControlError("IDEMPOTENCY_CONFLICT")
                return row
            if any(row.result is None or not row.result.control_restored for row in attempts):
                raise SupervisedControlError("SUPERVISED_BUSY")
            if len(attempts) == SUPERVISED_SLOT_LIMIT:
                raise SupervisedControlError("SUPERVISED_LIMIT")
            start = SupervisedRoomStart.model_validate(
                requested.model_dump() | {"slot": len(attempts) + 1}
            )
            if datetime.now(UTC) >= start.expires_at:
                raise SupervisedControlError("REMOTE_LEASE_EXPIRED")
            self._publish(start.file_key + ".start.json", start.encoded())
            return SupervisedObservation(start, None, False)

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
