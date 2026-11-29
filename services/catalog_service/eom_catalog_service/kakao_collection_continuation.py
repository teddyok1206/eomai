"""Advance one accepted room in the existing Catalog process, never from a status request."""

from threading import Lock
from typing import Literal

from eom_kakao_archive_contracts.auto_room_command import RoomNavigation
from eom_orchestrator.kakao_collection_browser_runtime import KakaoCollectionBrowserRuntimeError

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_collection_attempt_service import UnusableKakaoOpenRoomOutput
from .kakao_collection_input_publication import read_registered_collection_room
from .kakao_one_room_collection import KakaoOneRoomCollection
from .kakao_periodic_window_service import KakaoPeriodicWindowService
from .kakao_roster_periodic_promotion import KakaoRosterPeriodicPromotion
from .kakao_scheduled_roster import KakaoScheduledRoster
from .kakao_scheduled_roster_recovery import KakaoScheduledRosterRecovery

type Progress = Literal[
    "IDLE", "WAITING", "QUEUED", "DISPATCHED", "STORED", "RECONCILED", "FAILED", "ERROR"
]


class KakaoCollectionContinuation:
    def __init__(
        self,
        collection: KakaoOneRoomCollection,
        *,
        periodic: KakaoPeriodicWindowService | None = None,
        roster_promotion: KakaoRosterPeriodicPromotion | None = None,
        scheduled_roster: KakaoScheduledRoster | None = None,
        roster_recovery: KakaoScheduledRosterRecovery | None = None,
    ) -> None:
        self.collection = collection
        self._periodic = periodic
        self._roster_promotion = roster_promotion
        self._scheduled_roster = scheduled_roster
        self.roster_recovery = roster_recovery
        self._tick = Lock()
        # A lookup hint only. After restart, the protected command writer proves
        # exact replay before it can touch the same immutable per-epoch command.
        self._scope: tuple[str, str, tuple[str, str], RoomNavigation] | None = None
        self._dispatched: str | None = None

    @property
    def periodic_windows(self) -> KakaoPeriodicWindowService | None:
        return self._periodic

    def advance_once(self) -> Progress:
        if not self._tick.acquire(blocking=False):
            return "WAITING"
        try:
            return self._advance()
        finally:
            self._tick.release()

    def _advance(self) -> Progress:
        owner = self.collection
        pending = owner.collections.next_pending_room()
        if self._scheduled_roster is not None:
            active = self._scheduled_roster.advance_active(
                ordinary_room_pending=pending is not None
            )
            if active != "IDLE":
                return active
        if pending is None:
            self._scope, self._dispatched = None, None
            return self._advance_window()
        attempt_id = pending.attempt_id
        try:
            if attempt_id is None or owner.attempts.get_attempt(attempt_id).state == "RESERVED":
                if (
                    pending.browser_run_id is not None
                    and owner.browsers.get_intent(pending.browser_run_id).phase == "CLOSED"
                ):
                    owner.browsers.record_unusable_one_room_output(pending.browser_run_id)
                    return "FAILED"
                prepared = owner.start_registered_room(pending.run_id)
                self._scope = pending.run_id, prepared.space_key, prepared.room, prepared.navigation
                self._dispatched = prepared.attempt.attempt_id
                return "DISPATCHED"
            if self._scope is None or self._scope[0] != pending.run_id:
                _, verified = read_registered_collection_room(owner.collections, pending.run_id)
                self._scope = (
                    pending.run_id,
                    verified.space_key,
                    verified.room,
                    verified.navigation,
                )
            _, space, room, navigation = self._scope
            predecessor, version = owner.attempts.source_adoption_pin(attempt_id)
            accepted = owner.finish(
                attempt_id,
                room=room,
                idempotency_key=f"kakao:room-adoption:{attempt_id}",
                expected_source_revision_id=predecessor,
                expected_resource_version=version,
            )
            if accepted is not None:
                self._scope, self._dispatched = None, None
                return "STORED"
            if self._dispatched != attempt_id:
                owner.dispatch(attempt_id, space_key=space, room=room, navigation=navigation)
                self._dispatched = attempt_id
                return "DISPATCHED"
            return "WAITING"
        except KakaoCollectionBrowserRuntimeError as error:
            if error.code == "KAKAO_COLLECTION_BROWSER_ATTEMPT_CLOSED" and pending.browser_run_id:
                # A closed browser can race with publishing a receipt. If there
                # is an attempt, let the next tick observe the exact receipt again.
                if (
                    attempt_id is not None
                    and owner.attempts.get_attempt(attempt_id).state != "RESERVED"
                ):
                    return "WAITING"
                owner.close(pending.browser_run_id)
                owner.browsers.record_unusable_one_room_output(pending.browser_run_id)
                return "FAILED"
            return "ERROR"

        except KakaoArchiveError as error:
            if error.code == "KAKAO_ARCHIVE_CAPTURE_AUTH_REQUIRED":
                self._scope, self._dispatched = None, None
                return "FAILED"
            if (
                isinstance(error, UnusableKakaoOpenRoomOutput)
                or error.code
                in {
                    "KAKAO_ARCHIVE_CAPTURE_OUTPUT_MISSING",
                    "KAKAO_ARCHIVE_CAPTURE_RECEIPT_INVALID",
                }
            ) and pending.browser_run_id:
                owner.browsers.record_unusable_one_room_output(pending.browser_run_id)
                return "FAILED"
            if error.code in {
                "KAKAO_ARCHIVE_REMOTE_PROFILE_BUSY",
                "KAKAO_ARCHIVE_REMOTE_RUNTIME_UNAVAILABLE",
            }:
                return "WAITING"
            return "ERROR"

    def _advance_window(self) -> Progress:
        if self._periodic is None:
            return "IDLE"
        window = self._periodic.pending_for_stopped_profile(self.collection.browsers.profile_id)
        if window is None:
            if self._roster_promotion is not None:
                promotion = self._roster_promotion.advance_pending()
                if promotion != "IDLE":
                    return promotion
            return (
                self._scheduled_roster.reserve_if_due()
                if self._scheduled_roster is not None
                else "IDLE"
            )
        progress = self._periodic.advance(window)
        if progress == "ROOM_QUEUED":
            return "QUEUED"
        if progress == "WAITING":
            return "WAITING"
        return "RECONCILED"
