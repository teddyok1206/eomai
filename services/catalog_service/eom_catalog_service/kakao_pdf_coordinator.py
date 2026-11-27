"""Bounded wake-ups recover the same accepted operation; Export owns its state/claims."""

import threading
from collections import deque
from time import monotonic
from typing import Literal

from eom_operator_identity import ActorContext

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_pdf_delivery import KakaoPdfDelivery
from .kakao_pdf_wakeup import KakaoPdfWakeup, KakaoPdfWakeupStore

_REFUSED = frozenset(
    {
        "KAKAO_ARCHIVE_PERMISSION_DENIED",
        "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND",
        "KAKAO_ARCHIVE_BINDING_RETIRED",
        "KAKAO_ARCHIVE_ROOM_RETIRED",
        "KAKAO_ARCHIVE_EXPORT_RUNTIME_MISMATCH",
    }
)
_RETRY_SECONDS = 30


class KakaoPdfCoordinator:
    def __init__(self, delivery: KakaoPdfDelivery, *, capacity: int = 200) -> None:
        if type(capacity) is not int or not 1 <= capacity <= 200:
            raise ValueError("KAKAO_ARCHIVE_REQUEST_INVALID")
        self._delivery, self._capacity = delivery, capacity
        self._store = KakaoPdfWakeupStore(delivery.input_root)
        self._items = {entry.export_id: entry for entry in self._store.load()}
        self._queue = deque(self._items)
        self._deferred: dict[str, float] = {}
        self._running: str | None = None
        self._lock, self._tick = threading.Lock(), threading.Lock()

    def submit(self, actor: ActorContext, binding: str, export_id: str) -> None:
        value = KakaoPdfWakeup.accepted(actor, binding, export_id)
        with self._lock:
            previous = self._items.get(export_id)
            if previous is not None:
                if (previous.operator_id, previous.source_binding_id) != (
                    value.operator_id,
                    binding,
                ):
                    raise KakaoArchiveError("KAKAO_ARCHIVE_PERMISSION_DENIED")
                if self._running == export_id:
                    return
                if previous.session_id == value.session_id:
                    self._deferred.pop(export_id, None)
                    return
                value = value.model_copy(update={"accepted_at": previous.accepted_at})
            elif len(self._items) >= self._capacity:
                raise KakaoArchiveError("KAKAO_ARCHIVE_PDF_CAPACITY_BUSY")
            try:
                self._store.save(value)  # Acknowledgement follows the durable wakeup.
            except OSError:
                raise KakaoArchiveError("KAKAO_ARCHIVE_PDF_RUNTIME_UNAVAILABLE") from None
            self._items[export_id] = value
            if previous is None:
                self._queue.append(export_id)
            self._deferred.pop(export_id, None)

    def _take(self) -> KakaoPdfWakeup | None:
        now = monotonic()
        with self._lock:
            for _ in range(len(self._queue)):
                key = self._queue.popleft()
                if self._deferred.get(key, 0) <= now:
                    self._running = key
                    return self._items[key]
                self._queue.append(key)
        return None

    def _settle(self, wakeup: KakaoPdfWakeup, *, finished: bool) -> None:
        with self._lock:
            key = wakeup.export_id
            self._running = None
            if finished:
                try:
                    self._store.remove(wakeup)
                except (OSError, ValueError):
                    pass  # The next claim only re-reads the terminal Export.
                else:
                    self._items.pop(key)
                    self._deferred.pop(key, None)
                    return
            self._deferred[key] = monotonic() + _RETRY_SECONDS
            self._queue.append(key)

    def advance_once(self) -> Literal["IDLE", "WAITING", "COMPLETED", "REVIEW", "ERROR"]:
        if not self._tick.acquire(blocking=False):
            return "WAITING"
        wakeup = None
        finished = False
        try:
            wakeup = self._take()
            if wakeup is None:
                return "IDLE"
            result = self._delivery.run(
                wakeup.originating_context(), wakeup.source_binding_id, wakeup.export_id
            )
            finished = result.state in {"COMPLETED", "NEEDS_LAYOUT_REVIEW", "FAILED"}
            return (
                "COMPLETED"
                if result.state == "COMPLETED"
                else "REVIEW"
                if result.state == "NEEDS_LAYOUT_REVIEW"
                else "ERROR"
            )
        except KakaoArchiveError as error:
            finished = error.code in _REFUSED
            return "ERROR"
        except Exception:
            # Exact RUNNING command/output remain recoverable after uncertain I/O;
            # neither this dispatcher nor logs claim a failure became success.
            return "ERROR"
        finally:
            try:
                if wakeup is not None:
                    self._settle(wakeup, finished=finished)
            finally:
                self._tick.release()
