"""Pure all-room coverage and window planning; only the Catalog owner can collect."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from eom_catalog_contracts.kakao_archive_binding import KakaoCollectionPolicyRevision
from eom_catalog_contracts.kakao_collection import KakaoRoomCollectionCreate
from eom_catalog_contracts.kakao_periodic import KakaoPeriodicPlan
from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.capture import (
    ROSTER_SELECTED_SCOPE,
    CaptureCapability,
    CaptureInventory,
    validate_capture_contract,
)
from eom_protocol.artifact_members import ArtifactMemberPointer

from .kakao_archive_commands import PERIODIC_ROOM_KEY_PREFIX

_MAX_OBSERVATIONS = 50_000
_MAX_PAGES = 1_000
_MAX_ROOMS = 10_000  # C1 CaptureInventory.rooms
_MAX_SCOPES = 32  # C1 CaptureInventory.scopes
_ROOM_KEY = re.compile(r"[A-Za-z0-9_-]{1,128}")
_SCOPE_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


@dataclass(frozen=True, slots=True)
class RosterPage:
    snapshot: str
    filter_id: str
    cursor: str | None
    next_cursor: str | None
    exhausted: bool
    room_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RosterTraversal:
    snapshot: str
    pages: Iterable[RosterPage]


@dataclass(frozen=True, slots=True)
class RosterRoom:
    room_key: str
    scope_ids: tuple[str, ...]


def _scan_room_inventory(
    snapshot: str,
    filters: Mapping[str, int | None],
    pages: Iterable[RosterPage],
) -> dict[str, list[str]]:
    if (
        not snapshot
        or not filters
        or len(filters) > _MAX_SCOPES
        or any(
            not _SCOPE_ID.fullmatch(key)
            or (limit is not None and (type(limit) is not int or not 0 <= limit <= _MAX_ROOMS))
            for key, limit in filters.items()
        )
    ):
        raise ValueError("KAKAO_ROSTER_SCOPE_INVALID")
    target = iter(filters)
    current = next(target)
    expected_cursor = None
    cursors: set[str | None] = set()
    rooms: dict[str, list[str]] = {}
    filter_rooms: set[str] = set()
    observations = 0
    for count, page in enumerate(pages, 1):
        observations += len(page.room_keys)
        if count > _MAX_PAGES or observations > _MAX_OBSERVATIONS:
            raise ValueError("KAKAO_ROSTER_LIMIT")
        if (page.snapshot, page.filter_id, page.cursor) != (snapshot, current, expected_cursor):
            raise ValueError("KAKAO_ROSTER_CONTINUATION_MISMATCH")
        if page.cursor in cursors or (
            page.next_cursor is not None
            and (
                not page.next_cursor
                or page.next_cursor == page.cursor
                or page.next_cursor in cursors
            )
        ):
            raise ValueError("KAKAO_ROSTER_CURSOR_REPEATED")
        cursors.add(page.cursor)
        for room in page.room_keys:
            if not _ROOM_KEY.fullmatch(room):
                raise ValueError("KAKAO_ROSTER_ROOM_KEY_INVALID")
            if room not in filter_rooms:
                rooms.setdefault(room, []).append(current)
                if len(rooms) > _MAX_ROOMS:
                    raise ValueError("KAKAO_ROSTER_LIMIT")
                filter_rooms.add(room)
        if page.exhausted != (page.next_cursor is None):
            raise ValueError("KAKAO_ROSTER_COVERAGE_UNCONFIRMED")
        expected_cursor = page.next_cursor
        if page.exhausted:
            if filters[current] is not None and filters[current] != len(filter_rooms):
                raise ValueError("KAKAO_ROSTER_COUNT_MISMATCH")
            current = next(target, "")
            cursors.clear()
            filter_rooms.clear()
    if current:
        raise ValueError("KAKAO_ROSTER_COVERAGE_UNCONFIRMED")
    return rooms


def plan_room_inventory(
    snapshot: str, filters: Mapping[str, int | None], pages: Iterable[RosterPage]
) -> tuple[str, ...]:
    """One traversal's union. A Catalog inventory requires a separate reconciliation pass."""
    return tuple(_scan_room_inventory(snapshot, filters, pages))


def reconcile_room_inventory(
    filters: Mapping[str, int | None], first: RosterTraversal, confirmation: RosterTraversal
) -> tuple[RosterRoom, ...]:
    """Confirm per-scope membership, independently of a provider's changing display order.

    The owner supplies the exact allowed scope list and two independently observed
    traversals. This is completeness validation, not live capability or authority.
    """
    if first.snapshot == confirmation.snapshot:
        raise ValueError("KAKAO_ROSTER_RECONCILIATION_REUSED")
    found = _scan_room_inventory(first.snapshot, filters, first.pages)
    confirmed = _scan_room_inventory(confirmation.snapshot, filters, confirmation.pages)
    if found != confirmed:
        raise ValueError("KAKAO_ROSTER_RECONCILIATION_CHANGED")
    return tuple(RosterRoom(key, tuple(scopes)) for key, scopes in found.items())


@dataclass(frozen=True, slots=True)
class PeriodicCollectionPlan:
    spec: KakaoPeriodicPlan
    plan_sha256: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "plan_sha256", sha256_bytes(self.encoded()))

    def encoded(self) -> bytes:
        return canonical_json_bytes(self.spec.model_dump(mode="json"))

    @property
    def window_key(self) -> str:
        return self.spec.window_key

    @property
    def rooms(self) -> tuple[KakaoRoomCollectionCreate, ...]:
        return self.spec.rooms

    def room_key(self, ordinal: int, *, recovery_number: int = 0) -> str:
        if not 0 <= ordinal < len(self.rooms) or not 0 <= recovery_number <= 2147483646:
            raise ValueError("KAKAO_PERIODIC_ROOM_OUTSIDE_PLAN")
        key = [self.window_key, self.rooms[ordinal].room_id]
        if recovery_number:
            key.append(str(recovery_number))
        return PERIODIC_ROOM_KEY_PREFIX + sha256_bytes(canonical_json_bytes(key))[7:]


def periodic_window_key(
    binding: str, policy_revision: str, interval_minutes: int, inventory_started_at: datetime
) -> str:
    _, length, window = _utc_window(interval_minutes, inventory_started_at)
    return _window_digest(binding, policy_revision, length, window)


def _window_digest(binding: str, policy_revision: str, length: timedelta, window: int) -> str:
    return sha256_bytes(
        canonical_json_bytes([binding, policy_revision, int(length.total_seconds()), window])
    )


def _utc_window(interval_minutes: int, at: datetime) -> tuple[datetime, timedelta, int]:
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    if (
        type(interval_minutes) is not int
        or not 60 <= interval_minutes <= 10080
        or at.utcoffset() != timedelta(0)
        or at < epoch
    ):
        raise ValueError("KAKAO_PERIODIC_SCHEDULE_INVALID")
    length = timedelta(minutes=interval_minutes)
    return epoch, length, (at - epoch) // length


@dataclass(frozen=True, slots=True)
class RosterDueWindow:
    key: str
    starts_at: datetime
    ends_at: datetime


ROSTER_DUE_KEY_PREFIX = "kakao:roster-due:"


def roster_due_window(
    binding: str,
    policy_revision: str,
    interval_minutes: int,
    at: datetime,
) -> RosterDueWindow:
    epoch, length, window = _utc_window(interval_minutes, at)
    starts_at = epoch + window * length
    digest = _window_digest(binding, policy_revision, length, window)
    return RosterDueWindow(
        ROSTER_DUE_KEY_PREFIX + digest.removeprefix("sha256:"),
        starts_at,
        starts_at + length,
    )


def plan_periodic_collection(
    *,
    inventory: CaptureInventory,
    inventory_pointer: ArtifactMemberPointer,
    coverage: CaptureCapability,
    policy: KakaoCollectionPolicyRevision,
    now: datetime,
    room_commands: Mapping[str, KakaoRoomCollectionCreate],
) -> PeriodicCollectionPlan:
    """Build from the owner's accepted C1 inventory, not a UI or worker authority claim."""
    if now.utcoffset() != timedelta(0):
        raise ValueError("KAKAO_PERIODIC_SCHEDULE_INVALID")
    payload = inventory.model_dump(mode="json")
    validate_capture_contract("inventory", payload)
    inventory = CaptureInventory.model_validate(payload)
    if (
        not inventory.inventory_complete
        or inventory.reconciliation_pass_at is None
        or inventory.reconciliation_pass_at > now
        or inventory.source_binding_id != coverage.source_binding_id
        or not coverage.channel_verified
        or coverage.room_identity != "stable_source_id"
        or {"MANUAL_SELECTED_ROOM", ROSTER_SELECTED_SCOPE}.intersection(coverage.visible_scope_ids)
        or set(coverage.visible_scope_ids) != {scope.scope_id for scope in inventory.scopes}
        or any(room.identity_level != "stable_source_id" for room in inventory.rooms)
    ):
        raise ValueError("KAKAO_PERIODIC_INVENTORY_UNCONFIRMED")
    if (
        inventory_pointer.schema_ref != CAPTURE_REF
        or inventory_pointer.media_type != "application/json"
        or inventory_pointer.member_path != "inventory.json"
        or inventory_pointer.sha256 != sha256_bytes(canonical_json_bytes(payload))
    ):
        raise ValueError("KAKAO_PERIODIC_INVENTORY_PIN_INVALID")
    binding = inventory.source_binding_id
    if binding != policy.source_binding_id or policy.created_at > inventory.inventory_started_at:
        raise ValueError("KAKAO_PERIODIC_POLICY_MISMATCH")
    window_key = periodic_window_key(
        binding,
        policy.policy_revision_id,
        policy.policy.interval_minutes,
        inventory.inventory_started_at,
    )
    rooms = []
    for room in inventory.rooms:
        command = room_commands.get(room.room_id)
        if command is None:
            raise ValueError("KAKAO_PERIODIC_ROOM_NOT_REGISTERED")
        if command.room_id != room.room_id:
            raise ValueError("KAKAO_PERIODIC_ROOM_ALIAS_CONFLICT")
        rooms.append(command)
    return PeriodicCollectionPlan(
        KakaoPeriodicPlan(
            window_key=window_key,
            source_binding_id=binding,
            inventory_revision_id=inventory.inventory_revision_id,
            inventory=inventory_pointer,
            coverage_capability_revision_id=coverage.capability_revision_id,
            policy_revision_id=policy.policy_revision_id,
            policy_sha256=policy.sha256,
            rooms=tuple(rooms),
        )
    )


@dataclass(frozen=True, slots=True)
class PeriodicCheckpoint:
    plan_sha256: str
    next_ordinal: int = 0
    unresolved_rooms: int = 0

    def _verify(self, plan: PeriodicCollectionPlan) -> None:
        if (
            self.plan_sha256 != plan.plan_sha256
            or not 0 <= self.unresolved_rooms <= self.next_ordinal <= len(plan.rooms)
        ):
            raise ValueError("KAKAO_PERIODIC_CHECKPOINT_MISMATCH")

    def next(
        self, plan: PeriodicCollectionPlan, *, authorized_session: bool, recovery_number: int = 0
    ) -> Literal["COMPLETED", "PARTIAL", "AUTH_REQUIRED"] | tuple[str, KakaoRoomCollectionCreate]:
        self._verify(plan)
        if self.next_ordinal == len(plan.rooms):
            return "PARTIAL" if self.unresolved_rooms else "COMPLETED"
        if not authorized_session:
            return "AUTH_REQUIRED"
        return (
            plan.room_key(self.next_ordinal, recovery_number=recovery_number),
            plan.rooms[self.next_ordinal],
        )

    def observe(
        self,
        plan: PeriodicCollectionPlan,
        *,
        ordinal: int,
        key: str,
        outcome: Literal["COMPLETED", "PARTIAL", "AUTH_REQUIRED", "FAILED"],
        recovery_number: int = 0,
    ) -> "PeriodicCheckpoint":
        """Record a durable terminal room outcome; auth loss keeps that room pending."""
        self._verify(plan)
        if (
            key != plan.room_key(ordinal, recovery_number=recovery_number)
            or ordinal > self.next_ordinal
        ):
            raise ValueError("KAKAO_PERIODIC_CHECKPOINT_MISMATCH")
        if ordinal < self.next_ordinal or outcome == "AUTH_REQUIRED":
            return self
        return replace(
            self,
            next_ordinal=ordinal + 1,
            unresolved_rooms=self.unresolved_rooms + int(outcome != "COMPLETED"),
        )
