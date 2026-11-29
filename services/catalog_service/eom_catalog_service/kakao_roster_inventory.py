"""Reconcile an exact roster observation and project the existing C1 inventory."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from eom_catalog_contracts.kakao_room_intake import manual_room_identity_sha256
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.capture import (
    ROSTER_SELECTED_SCOPE,
    CaptureCapability,
    CaptureCommand,
    CaptureInventory,
    InventoryRoom,
    InventoryScope,
    validate_capture_contract,
    validate_capture_inputs,
)
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.render import LocalMember
from eom_kakao_archive_contracts.room_inventory_observation import (
    ROSTER_OBSERVATION_FILE,
    ObservedRosterPass,
    RoomInventoryObservation,
)

from .kakao_periodic_plan import RosterPage, RosterTraversal, reconcile_room_inventory

ROSTER_INVENTORY_ARTIFACT_TYPE = "control_kakao_roster_inventory"
ROSTER_INVENTORY_MEMBER = "inventory.json"


@dataclass(frozen=True, slots=True)
class ReconciledRoom:
    identity_sha256: str
    scope_ids: tuple[str, ...]
    provider_key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ReconciledRoster:
    command: CaptureCommand
    started_at: datetime
    finished_at: datetime
    confirmed_at: datetime
    evidence: LocalMember
    rooms: tuple[ReconciledRoom, ...] = field(repr=False)
    space_key: str = field(repr=False)
    channel_key: str = field(repr=False)

    def inventory(self, canonical_room_ids: Mapping[str, str]) -> CaptureInventory:
        """Use exact authorized directory resolutions; never invent a logical Room ID."""
        if set(canonical_room_ids) != {room.identity_sha256 for room in self.rooms}:
            raise ValueError("KAKAO_ROSTER_DIRECTORY_INCOMPLETE")
        document = CaptureInventory(
            execution=self.command.execution,
            run_id=self.command.run_id,
            source_binding_id=self.command.source_binding_id,
            inventory_revision_id=self.command.inventory_revision_id,
            inventory_started_at=self.started_at,
            inventory_finished_at=self.finished_at,
            reconciliation_pass_at=self.confirmed_at,
            scopes=tuple(
                InventoryScope(
                    scope_id=scope,
                    filters_cleared=True,
                    end_reached=True,
                    pending_loading=False,
                    stabilization_completed=True,
                    new_rooms_on_stabilization=0,
                    evidence=self.evidence,
                )
                for scope in self.command.requested_scope_ids
            ),
            rooms=tuple(
                InventoryRoom(
                    room_id=canonical_room_ids[room.identity_sha256],
                    scope_ids=room.scope_ids,
                    identity_level="stable_source_id",
                    evidence=self.evidence,
                )
                for room in self.rooms
            ),
            unresolved=(),
            inventory_complete=True,
        )
        validate_capture_contract("inventory", document.model_dump(mode="json"))
        return document


def _traversal(value: ObservedRosterPass) -> RosterTraversal:
    return RosterTraversal(
        value.snapshot,
        (
            RosterPage(
                value.snapshot,
                page.filter_id,
                page.cursor,
                page.next_cursor,
                page.exhausted,
                page.room_keys,
            )
            for page in value.pages
        ),
    )


def reconcile_roster_observation(
    raw: bytes,
    *,
    command: CaptureCommand,
    capability: CaptureCapability,
    fence: ProfileFence,
    channel_key: str,
    space_key: str,
    now: datetime,
) -> ReconciledRoster:
    """Check the input against pins supplied by the owner, not the collector's claims."""
    validate_capture_inputs(command, capability)
    if (
        command.operation != "INVENTORY"
        or capability.room_identity != "stable_source_id"
        or {"MANUAL_SELECTED_ROOM", ROSTER_SELECTED_SCOPE}.intersection(command.requested_scope_ids)
    ):
        raise ValueError("KAKAO_ROSTER_CAPABILITY_UNVERIFIED")
    if (fence.mode, fence.profile_id, fence.browser_run_id, fence.fence_epoch) != (
        "AUTO",
        command.profile_id,
        command.browser_run_id,
        command.execution.fence,
    ):
        raise ValueError("KAKAO_ROSTER_FENCE_MISMATCH")
    observed = RoomInventoryObservation.decode(raw)
    if (observed.space_key, observed.channel_key) != (
        space_key,
        channel_key,
    ) or observed.command_sha256 != sha256_bytes(
        canonical_json_bytes(command.model_dump(mode="json"))
    ):
        raise ValueError("KAKAO_ROSTER_COMMAND_MISMATCH")
    first, confirmation = observed.first, observed.confirmation
    if now.utcoffset() != timedelta(0) or not (
        command.issued_at
        <= first.started_at
        <= first.finished_at
        <= confirmation.started_at
        <= confirmation.finished_at
        <= now
    ):
        raise ValueError("KAKAO_ROSTER_OBSERVATION_INTERVAL_INVALID")
    rooms = reconcile_room_inventory(
        dict.fromkeys(command.requested_scope_ids), _traversal(first), _traversal(confirmation)
    )
    return ReconciledRoster(
        command=command,
        started_at=first.started_at,
        finished_at=first.finished_at,
        confirmed_at=confirmation.finished_at,
        evidence=LocalMember(
            relative_path=ROSTER_OBSERVATION_FILE,
            sha256=sha256_bytes(raw),
            size_bytes=len(raw),
            media_type="application/json",
        ),
        rooms=tuple(
            ReconciledRoom(
                manual_room_identity_sha256(channel_key, room.room_key),
                room.scope_ids,
                room.room_key,
            )
            for room in rooms
        ),
        space_key=space_key,
        channel_key=channel_key,
    )
