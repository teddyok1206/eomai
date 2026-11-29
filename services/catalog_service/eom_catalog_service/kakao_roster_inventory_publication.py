"""Publish one complete roster, with the original private scan as a single member."""

import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.auto_inventory_command import AutoInventoryCommand
from eom_kakao_archive_contracts.capture import CaptureCapability, CaptureInventory
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.room_inventory_observation import (
    MAX_ROSTER_OBSERVATION_BYTES,
    ROSTER_OBSERVATION_FILE,
    ROSTER_OBSERVATION_REF,
)
from eom_orchestrator.file_set_control_artifacts import (
    ControlFileSetMember,
    ControlFileSetPublisher,
)
from eom_orchestrator.kakao_capture_inputs import KakaoCaptureOutputReader
from eom_protocol.artifact_members import ArtifactMemberPointer

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_room_service import KakaoRoomService
from .kakao_roster_inventory import (
    ROSTER_INVENTORY_ARTIFACT_TYPE,
    ROSTER_INVENTORY_MEMBER,
    ReconciledRoster,
    reconcile_roster_observation,
)
from .kakao_roster_run_authorization import RosterExecutionPrincipal, ScheduledRosterExecution

_MEDIA = "application/json"


@dataclass(frozen=True, slots=True)
class PublishedRosterInventory:
    inventory: CaptureInventory
    pointer: ArtifactMemberPointer


def publish_staged_roster_inventory(
    request: AutoInventoryCommand,
    *,
    coverage: CaptureCapability,
    accepted_fence: ProfileFence,
    actor: RosterExecutionPrincipal,
    expected_binding_version: int,
    directory: KakaoRoomService,
    reader: KakaoCaptureOutputReader,
    publisher: ControlFileSetPublisher,
    source_commit: str,
    authorize: Callable[[], None],
) -> PublishedRosterInventory:
    """Consume only the stopped accepted epoch the controller currently authorizes."""
    authorize()
    if reader.attempt_id != request.command.execution.attempt_id:
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_OBSERVATION_CHANGED")
    raw = reader.read_roster_observation()
    authorize()
    try:
        # An exact, completed observation can be recovered after its capture deadline.
        # Its own end time must still be inside the original authorized window.
        AutoInventoryCommand.decode(request.encoded(), accepted_fence, request.command.issued_at)
        roster = reconcile_roster_observation(
            raw,
            command=request.command,
            capability=coverage,
            fence=accepted_fence,
            channel_key=request.channel_key,
            space_key=request.space_key,
            now=datetime.now(UTC),
        )
        if roster.confirmed_at >= request.expires_at:
            raise ValueError
    except ValueError:
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_OBSERVATION_INVALID") from None
    return publish_roster_inventory(
        roster,
        raw,
        actor=actor,
        expected_binding_version=expected_binding_version,
        directory=directory,
        publisher=publisher,
        source_commit=source_commit,
        authorize=authorize,
    )


def publish_roster_inventory(
    roster: ReconciledRoster,
    observation: bytes,
    *,
    actor: RosterExecutionPrincipal,
    expected_binding_version: int,
    directory: KakaoRoomService,
    publisher: ControlFileSetPublisher,
    source_commit: str,
    authorize: Callable[[], None],
) -> PublishedRosterInventory:
    """Catalog only: authorize rechecks the accepted command, runtime and exact capability pins."""
    authorize()
    if isinstance(actor, ScheduledRosterExecution) and actor.run_id != roster.command.run_id:
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_OBSERVATION_CHANGED")
    evidence = roster.evidence
    if not 0 < len(observation) <= MAX_ROSTER_OBSERVATION_BYTES or (
        evidence.relative_path,
        evidence.media_type,
        evidence.size_bytes,
        evidence.sha256,
    ) != (ROSTER_OBSERVATION_FILE, _MEDIA, len(observation), sha256_bytes(observation)):
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_OBSERVATION_CHANGED")
    expected_rooms = directory.plan_inventory_room_ids(
        actor,
        roster,
        expected_binding_version=expected_binding_version,
    )
    inventory = roster.inventory(expected_rooms)
    raw = canonical_json_bytes(inventory.model_dump(mode="json"))
    digest = sha256_bytes(raw)
    with tempfile.TemporaryDirectory(
        prefix="kakao-roster-inventory.", dir=publisher.settings.staging_root
    ) as workspace:
        root = Path(workspace)
        inventory_path = root / ROSTER_INVENTORY_MEMBER
        observation_path = root / Path(ROSTER_OBSERVATION_FILE).name
        inventory_path.write_bytes(raw)
        observation_path.write_bytes(observation)
        authorize()
        stored = publisher.publish_first_observation(
            members=(
                ControlFileSetMember(
                    ROSTER_INVENTORY_MEMBER, inventory_path, digest, len(raw), CAPTURE_REF, _MEDIA
                ),
                ControlFileSetMember(
                    ROSTER_OBSERVATION_FILE,
                    observation_path,
                    evidence.sha256,
                    evidence.size_bytes,
                    ROSTER_OBSERVATION_REF,
                    _MEDIA,
                ),
            ),
            primary_file=ROSTER_INVENTORY_MEMBER,
            artifact_type=ROSTER_INVENTORY_ARTIFACT_TYPE,
            manifest_version="catalog-file-set/1.0",
            idempotency_key="kakao:roster-inventory:" + inventory.inventory_revision_id,
            source_commit=source_commit,
        )
    if (stored.primary_file, stored.primary_sha256) != (ROSTER_INVENTORY_MEMBER, digest):
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_INVENTORY_INVALID")
    pointer = ArtifactMemberPointer(
        artifact_id=stored.artifact_id,
        artifact_revision_id=stored.artifact_revision_id,
        member_path=stored.primary_file,
        schema_ref=CAPTURE_REF,
        media_type=_MEDIA,
        sha256=stored.primary_sha256,
    )
    directory.accept_inventory_rooms(
        actor,
        roster,
        expected_binding_version=expected_binding_version,
        canonical_ids=expected_rooms,
        inventory=pointer,
        authorize_current=authorize,
    )
    return PublishedRosterInventory(inventory, pointer)
