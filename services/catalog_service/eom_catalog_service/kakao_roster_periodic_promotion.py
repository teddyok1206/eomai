"""Recover one accepted roster into its existing periodic window, in bounded steps."""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Literal

from eom_catalog_contracts.kakao_collection import KakaoRoomCollectionCreate
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_periodic_plan import periodic_window_key, plan_periodic_collection
from .kakao_periodic_publication import publish_periodic_plan
from .kakao_periodic_window_service import KakaoPeriodicWindowService, PeriodicWindowStatus
from .kakao_roster_room_capabilities import (
    KakaoRosterRoomCapabilityService,
    RosterRoomSelections,
    roster_room_selections,
)
from .kakao_roster_run_service import CompletedRosterRun, KakaoRosterRunService

type PromotionTick = Literal["IDLE", "WAITING", "RECONCILED", "ERROR"]


@dataclass(slots=True)
class _PreparedWindow:
    source: CompletedRosterRun
    window_key: str
    selections: RosterRoomSelections
    commands: tuple[KakaoRoomCollectionCreate, ...]
    remaining: deque[KakaoRoomCollectionCreate]


class KakaoRosterPeriodicPromotion:
    """One Catalog owner; the deque is a hint, never a second queue or authority."""

    def __init__(
        self,
        runs: KakaoRosterRunService,
        capabilities: KakaoRosterRoomCapabilityService,
        windows: KakaoPeriodicWindowService,
        *,
        publisher: ControlFileSetPublisher,
        source_commit: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        rooms_per_step: int = 4,
    ) -> None:
        if type(rooms_per_step) is not int or not 1 <= rooms_per_step <= 8:
            raise ValueError("KAKAO_ARCHIVE_PERIODIC_PREPARATION_INVALID")
        self._runs, self._capabilities, self._windows = runs, capabilities, windows
        self._publisher, self._source_commit, self._clock = publisher, source_commit, clock
        self._rooms_per_step = rooms_per_step
        self._prepared: _PreparedWindow | None = None
        self._step = Lock()

    def advance(self, run_id: str) -> PeriodicWindowStatus | None:
        """Return an accepted window, or None when another bounded preparation step remains."""
        if not self._step.acquire(blocking=False):
            return None
        try:
            return self._advance(run_id)
        finally:
            self._step.release()

    def advance_pending(self) -> PromotionTick:
        """Existing Catalog loop: at most one step for an already accepted roster."""
        if not self._step.acquire(blocking=False):
            return "WAITING"
        try:
            run_id = self._runs.next_completed_promotion()
            if run_id is None:
                self._prepared = None
                return "IDLE"
            return "WAITING" if self._advance(run_id) is None else "RECONCILED"
        except KakaoArchiveError as error:
            if error.code == "KAKAO_ARCHIVE_PERIODIC_WINDOW_ALREADY_OPEN":
                return "WAITING"
            return "ERROR"
        finally:
            self._step.release()

    def _advance(self, run_id: str) -> PeriodicWindowStatus | None:
        state = self._prepared
        if state is None or state.source.pin.run_id != run_id:
            source = self._runs.load_completed(run_id)
            pin = source.pin
            key = periodic_window_key(
                pin.source_binding_id,
                pin.policy_revision_id,
                source.policy.policy.interval_minutes,
                source.published.inventory.inventory_started_at,
            )
            existing = self._windows.find_completed_roster_window(pin, key)
            if existing is not None:
                self._prepared = None
                return existing
            selections = roster_room_selections(source.roster, source.published)
            commands = self._capabilities.planned_commands(pin, selections)
            already = self._capabilities.accepted_revisions(pin, commands)
            state = self._prepared = _PreparedWindow(
                source,
                key,
                selections,
                commands,
                deque(cmd for cmd in commands if cmd.capability_revision_id not in already),
            )
        pin = state.source.pin
        self._runs.assert_completed(pin)

        for _ in range(min(self._rooms_per_step, len(state.remaining))):
            command = state.remaining[0]
            result = self._capabilities.accept_for_completed_roster(
                pin,
                state.selections,
                command.room_id,
                publisher=self._publisher,
                source_commit=self._source_commit,
            )
            if result.capability.capability_revision_id != command.capability_revision_id:
                raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_CAPABILITY_INVALID")
            state.remaining.popleft()
        if state.remaining:
            return None

        plan = plan_periodic_collection(
            inventory=state.source.published.inventory,
            inventory_pointer=pin.inventory,
            coverage=state.source.coverage,
            policy=state.source.policy,
            now=self._clock(),
            room_commands={cmd.room_id: cmd for cmd in state.commands},
        )
        if plan.window_key != state.window_key:
            raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_PLAN_INVALID")
        pointer = publish_periodic_plan(
            plan,
            publisher=self._publisher,
            source_commit=self._source_commit,
            authorize=lambda: self._runs.assert_completed(pin),
        )
        accepted = self._windows.accept_completed_roster_plan(
            pin, window_key=state.window_key, pointer=pointer
        )
        self._prepared = None
        return accepted
