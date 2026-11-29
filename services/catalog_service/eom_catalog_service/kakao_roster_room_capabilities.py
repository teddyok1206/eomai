"""Catalog-owned selection proof for an exact room in an accepted roster."""

import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Final, Literal
from uuid import UUID, uuid5

from eom_catalog_contracts.kakao_collection import KakaoRoomCollectionCreate
from eom_catalog_contracts.kakao_room_intake import (
    MANUAL_ROOM_EVIDENCE_REFS,
    manual_channel_identity_sha256,
    manual_room_identity_sha256,
)
from eom_catalog_contracts.kakao_roster_room_capability import (
    ROSTER_ROOM_CAPABILITY_REFS,
    SCOPED_ROSTER_ROOM_CAPABILITY_REF,
    KakaoScopedRosterRoomCapabilityVerification,
    RosterRoomVerification,
    roster_verification_type,
)
from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.capture import (
    ROSTER_SELECTED_SCOPE,
    CaptureCapability,
    validate_capture_contract,
)
from eom_kakao_archive_contracts.render import LocalMember
from eom_operator_identity import ActorContext, PermissionKey
from eom_orchestrator.database import build_session_factory
from eom_orchestrator.file_set_control_artifacts import (
    ControlFileSetMember,
    ControlFileSetPublisher,
)
from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import BaseModel
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from .artifacts import CatalogArtifactService
from .kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_actor,
    authorize_kakao_binding_scope,
    read_owned_kakao_room_scope,
)
from .kakao_archive_commands import lock_kakao_intent
from .kakao_capability_models import KakaoCapabilityAcceptanceRecord as Receipt
from .kakao_room_intake_models import KakaoManualChannelPinRecord
from .kakao_roster_inventory import ROSTER_INVENTORY_ARTIFACT_TYPE, ReconciledRoster
from .kakao_roster_inventory_publication import PublishedRosterInventory
from .kakao_roster_run_authorization import CompletedRosterPin, require_current_completed_roster
from .kakao_source_pointers import (
    resolve_pinned_kakao_json_member,
    validate_source_pointer_metadata,
)

_INVALID = "KAKAO_ARCHIVE_ROSTER_CAPABILITY_INVALID"
_MEDIA: Final = "application/json"
_NAMESPACE = UUID("cf78f1a5-af66-4ab3-8e7b-be872a992d4c")
type RoomAuthority = Callable[[Session, bool], None]


@dataclass(frozen=True, slots=True)
class _RosterRoomSelection:
    binding_id: str
    room_id: str
    inventory_revision_id: str
    inventory: ArtifactMemberPointer
    observed_at: datetime
    space_key: str = field(repr=False)
    room: tuple[str, str] = field(repr=False)
    scope_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RosterRoomSelections:
    _rooms: Mapping[str, _RosterRoomSelection] = field(repr=False)

    def select(self, room_id: str) -> _RosterRoomSelection:
        if (value := self._rooms.get(room_id)) is None:
            raise KakaoArchiveError(_INVALID)
        return value


def _reservation(owner: str, selection: _RosterRoomSelection, adapter: str) -> tuple[str, str]:
    request = canonical_json_bytes(
        [
            owner,
            selection.binding_id,
            selection.room_id,
            adapter,
            selection.inventory_revision_id,
            selection.inventory.sha256,
            SCOPED_ROSTER_ROOM_CAPABILITY_REF,
        ]
    )
    key = "kakao:roster-cap:" + sha256_bytes(request)[7:]
    return key, "kakaocapabilityrev_" + uuid5(_NAMESPACE, key).hex


def _require_selection(pin: CompletedRosterPin, selection: _RosterRoomSelection) -> None:
    if (selection.binding_id, selection.inventory) != (pin.source_binding_id, pin.inventory):
        raise KakaoArchiveError(_INVALID)


def roster_room_selections(
    roster: ReconciledRoster, published: PublishedRosterInventory
) -> RosterRoomSelections:
    """Join in one pass; later issuance rechecks each exact directory digest."""
    doc = published.inventory
    if len(roster.rooms) != len(doc.rooms):
        raise KakaoArchiveError(_INVALID)
    pairs = tuple(zip(roster.rooms, doc.rooms, strict=True))
    if doc != roster.inventory(
        {seen.identity_sha256: room.room_id for seen, room in pairs}
    ) or published.pointer.sha256 != sha256_bytes(
        canonical_json_bytes(doc.model_dump(mode="json"))
    ):
        raise KakaoArchiveError(_INVALID)
    return RosterRoomSelections(
        MappingProxyType(
            {
                room.room_id: _RosterRoomSelection(
                    doc.source_binding_id,
                    room.room_id,
                    doc.inventory_revision_id,
                    published.pointer,
                    roster.confirmed_at,
                    roster.space_key,
                    (roster.channel_key, seen.provider_key),
                    room.scope_ids,
                )
                for seen, room in pairs
            }
        )
    )


@dataclass(frozen=True, slots=True)
class PinnedRosterRoomInput:
    capability: CaptureCapability
    verification: RosterRoomVerification = field(repr=False)

    @property
    def owner_operator_id(self) -> str:
        return self.verification.owner_operator_id

    @property
    def observed_at(self) -> datetime:
        return self.verification.observed_at

    @property
    def space_key(self) -> str:
        return self.verification.space_key

    @property
    def room(self) -> tuple[str, str]:
        return self.verification.channel_key, self.verification.room_key

    @property
    def navigation(self) -> Literal["LIST"]:
        return "LIST"


def _project(
    binding: str,
    revision: str,
    adapter: str,
    observed_at: datetime,
    inventory: ArtifactMemberPointer,
) -> CaptureCapability:
    source = canonical_json_bytes(inventory.model_dump(mode="json"))
    value = CaptureCapability(
        source_binding_id=binding,
        capability_revision_id=revision,
        adapter_release_sha256=adapter,
        observed_at=observed_at,
        channel_verified=True,
        room_identity="stable_source_id",
        message_identity="unknown",
        csv_scope="unknown",
        csv_order="unknown",
        source_timezone="unknown",
        direction_evidence="unknown",
        album_enumeration="unknown",
        original_download="unknown",
        opening_marks_read="unknown",
        visible_scope_ids=(ROSTER_SELECTED_SCOPE,),
        evidence=(
            LocalMember(
                relative_path="inputs/roster-inventory-ref.json",
                sha256=sha256_bytes(source),
                size_bytes=len(source),
                media_type=_MEDIA,
            ),
        ),
    )
    validate_capture_contract("capability", value.model_dump(mode="json"))
    return value


def _scope(session: Session, verification: RosterRoomVerification) -> None:
    owner, binding = verification.owner_operator_id, verification.source_binding_id
    room = read_owned_kakao_room_scope(session, owner, binding, verification.room_id, lock=False)
    pin = session.get(KakaoManualChannelPinRecord, binding)
    if (
        pin is None
        or pin.owner_operator_id != owner
        or pin.channel_key_sha256 != manual_channel_identity_sha256(verification.channel_key)
        or room.source_identity_sha256
        != manual_room_identity_sha256(verification.channel_key, verification.room_key)
    ):
        raise KakaoArchiveError(_INVALID)
    resolve_pinned_kakao_json_member(
        session,
        artifact_id=pin.evidence_artifact_id,
        revision_id=pin.evidence_artifact_revision_id,
        member_path="proof.json",
        sha256=pin.evidence_sha256,
        permitted_schemas=MANUAL_ROOM_EVIDENCE_REFS,
    )
    artifact, _ = validate_source_pointer_metadata(session, verification.inventory)
    if artifact.artifact_type != ROSTER_INVENTORY_ARTIFACT_TYPE:
        raise KakaoArchiveError(_INVALID)


class KakaoRosterRoomCapabilityService:
    def __init__(
        self, engine: Engine, *, artifacts: CatalogArtifactService, adapter_release_sha256: str
    ) -> None:
        self._sessions = build_session_factory(engine)
        self._artifacts, self._adapter = artifacts, adapter_release_sha256

    def accept(
        self,
        actor: ActorContext,
        selections: RosterRoomSelections,
        room_id: str,
        *,
        expected_binding_version: int,
        publisher: ControlFileSetPublisher,
        source_commit: str,
        authorize_roster: Callable[[], None],
    ) -> PinnedRosterRoomInput:
        """Internal only: the authoritative inventory owner rechecks the accepted selection."""
        selection = selections.select(room_id)
        owner = actor.operator_id
        if owner is None:
            raise KakaoArchiveError(_INVALID)

        def current(session: Session, lock: bool) -> None:
            authorize_kakao_actor(
                session,
                actor,
                PermissionKey.KAKAO_ARCHIVE_COLLECT,
                now=datetime.now(UTC),
                admin_only=True,
            )
            actual, binding = authorize_kakao_binding_scope(
                session,
                actor,
                selection.binding_id,
                PermissionKey.KAKAO_ARCHIVE_READ,
                lock=lock,
            )
            if (actual, binding.resource_version) != (owner, expected_binding_version):
                raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")

        return self._accept(
            owner,
            selection,
            publisher=publisher,
            source_commit=source_commit,
            current=current,
            authorize_roster=authorize_roster,
        )

    def planned_commands(
        self,
        pin: CompletedRosterPin,
        selections: RosterRoomSelections,
    ) -> tuple[KakaoRoomCollectionCreate, ...]:
        if pin.adapter_release_sha256 != self._adapter:
            raise KakaoArchiveError(_INVALID)
        commands = []
        for selection in selections._rooms.values():
            _require_selection(pin, selection)
            _, revision = _reservation(pin.owner_operator_id, selection, self._adapter)
            commands.append(
                KakaoRoomCollectionCreate(
                    source_binding_id=pin.source_binding_id,
                    room_id=selection.room_id,
                    capability_revision_id=revision,
                    expected_binding_version=pin.binding_version,
                    expected_policy_revision_id=pin.policy_revision_id,
                )
            )
        return tuple(commands)

    def accepted_revisions(
        self,
        pin: CompletedRosterPin,
        commands: tuple[KakaoRoomCollectionCreate, ...],
    ) -> frozenset[str]:
        """A batch receipt lookup, not permission to read/use any returned capability."""
        if not commands:
            return frozenset()
        expected = {cmd.capability_revision_id: cmd.room_id for cmd in commands}
        with self._sessions.begin() as session:
            require_current_completed_roster(session, pin, adapter_release_sha256=self._adapter)
            rows = session.execute(
                select(Receipt.capability_revision_id, Receipt.room_id).where(
                    Receipt.owner_operator_id == pin.owner_operator_id,
                    Receipt.source_binding_id == pin.source_binding_id,
                    Receipt.adapter_release_sha256 == self._adapter,
                    Receipt.capability_revision_id.in_(expected),
                )
            )
            accepted = set()
            for revision, room_id in rows:
                if expected[revision] != room_id:
                    raise KakaoArchiveError(_INVALID)
                accepted.add(revision)
            return frozenset(accepted)

    def accept_for_completed_roster(
        self,
        pin: CompletedRosterPin,
        selections: RosterRoomSelections,
        room_id: str,
        *,
        publisher: ControlFileSetPublisher,
        source_commit: str,
    ) -> PinnedRosterRoomInput:
        selection = selections.select(room_id)
        _require_selection(pin, selection)

        def current(session: Session, lock: bool) -> None:
            require_current_completed_roster(
                session, pin, adapter_release_sha256=self._adapter, lock=lock
            )

        def authorize() -> None:
            with self._sessions.begin() as session:
                current(session, False)

        return self._accept(
            pin.owner_operator_id,
            selection,
            publisher=publisher,
            source_commit=source_commit,
            current=current,
            authorize_roster=authorize,
        )

    def _accept(
        self,
        owner: str,
        selection: _RosterRoomSelection,
        *,
        publisher: ControlFileSetPublisher,
        source_commit: str,
        current: RoomAuthority,
        authorize_roster: Callable[[], None],
    ) -> PinnedRosterRoomInput:
        authorize_roster()
        if selection.observed_at > datetime.now(UTC):
            raise KakaoArchiveError(_INVALID)
        key, revision = _reservation(owner, selection, self._adapter)
        capability = _project(
            selection.binding_id,
            revision,
            self._adapter,
            selection.observed_at,
            selection.inventory,
        )
        cap_raw = canonical_json_bytes(capability.model_dump(mode="json"))
        proof = KakaoScopedRosterRoomCapabilityVerification(
            source_binding_id=selection.binding_id,
            room_id=selection.room_id,
            owner_operator_id=owner,
            capability_revision_id=revision,
            adapter_release_sha256=self._adapter,
            inventory_revision_id=selection.inventory_revision_id,
            inventory=selection.inventory,
            observed_at=selection.observed_at,
            space_key=selection.space_key,
            channel_key=selection.room[0],
            room_key=selection.room[1],
            capability_sha256=sha256_bytes(cap_raw),
            scope_ids=selection.scope_ids,
        )
        proof_raw = canonical_json_bytes(proof.model_dump(mode="json"))
        digest = sha256_bytes(proof_raw)

        def scope(session: Session, lock: bool) -> None:
            current(session, lock)
            _scope(session, proof)

        with self._sessions.begin() as session:
            scope(session, False)
            prior = session.get(Receipt, revision)
            if prior is not None:
                pointer = resolve_pinned_kakao_json_member(
                    session,
                    artifact_id=prior.manifest_artifact_id,
                    revision_id=prior.manifest_artifact_revision_id,
                    member_path="verification.json",
                    sha256=digest,
                    permitted_schemas=(SCOPED_ROSTER_ROOM_CAPABILITY_REF,),
                )
                self._verify_receipt(prior, pointer, proof)
                return PinnedRosterRoomInput(capability, proof)
        with tempfile.TemporaryDirectory(
            prefix="kakao-roster-room.", dir=publisher.settings.staging_root
        ) as folder:
            members = []
            for name, raw, schema, sha in (
                ("capability.json", cap_raw, CAPTURE_REF, proof.capability_sha256),
                ("verification.json", proof_raw, SCOPED_ROSTER_ROOM_CAPABILITY_REF, digest),
            ):
                path = Path(folder) / name
                path.write_bytes(raw)
                members.append(ControlFileSetMember(name, path, sha, len(raw), schema, _MEDIA))
            authorize_roster()
            stored = publisher.publish_first_observation(
                members=tuple(members),
                primary_file="verification.json",
                artifact_type="control_kakao_roster_room_capability",
                manifest_version="catalog-file-set/1.0",
                idempotency_key=key,
                source_commit=source_commit,
            )
        authorize_roster()
        if (stored.primary_file, stored.primary_sha256) != ("verification.json", digest):
            raise KakaoArchiveError(_INVALID)
        pointer = ArtifactMemberPointer(
            artifact_id=stored.artifact_id,
            artifact_revision_id=stored.artifact_revision_id,
            member_path=stored.primary_file,
            sha256=stored.primary_sha256,
            schema_ref=SCOPED_ROSTER_ROOM_CAPABILITY_REF,
            media_type=_MEDIA,
        )
        with self._sessions.begin() as session:
            lock_kakao_intent(session, owner, "capability/" + selection.binding_id, key)
            scope(session, True)
            validate_source_pointer_metadata(session, pointer)
            prior = session.get(Receipt, revision)
            if prior is None:
                session.add(
                    Receipt(
                        capability_revision_id=revision,
                        owner_operator_id=owner,
                        source_binding_id=selection.binding_id,
                        room_id=selection.room_id,
                        idempotency_key=key,
                        request_sha256=digest,
                        manifest_artifact_id=pointer.artifact_id,
                        manifest_artifact_revision_id=pointer.artifact_revision_id,
                        manifest_sha256=digest,
                        adapter_release_sha256=self._adapter,
                        accepted_at=datetime.now(UTC),
                    )
                )
            else:
                self._verify_receipt(prior, pointer, proof)
        return PinnedRosterRoomInput(capability, proof)

    @staticmethod
    def _verify_receipt(
        row: Receipt | None,
        pointer: ArtifactMemberPointer,
        proof: RosterRoomVerification,
    ) -> None:
        if row is None or (
            row.owner_operator_id,
            row.source_binding_id,
            row.room_id,
            row.adapter_release_sha256,
            row.manifest_artifact_id,
            row.manifest_artifact_revision_id,
            row.manifest_sha256,
            row.request_sha256,
        ) != (
            proof.owner_operator_id,
            proof.source_binding_id,
            proof.room_id,
            proof.adapter_release_sha256,
            pointer.artifact_id,
            pointer.artifact_revision_id,
            pointer.sha256,
            pointer.sha256,
        ):
            raise KakaoArchiveError(_INVALID)

    def _read[T: BaseModel](self, pointer: ArtifactMemberPointer, model: type[T]) -> T:
        try:
            raw = self._artifacts.read_member(
                artifact_id=pointer.artifact_id,
                revision_id=pointer.artifact_revision_id,
                member_path=pointer.member_path,
                sha256=pointer.sha256,
                schema_ref=pointer.schema_ref,
                media_type=_MEDIA,
                max_bytes=32 * 1024,
            )
            result = model.model_validate_json(raw)
            if sha256_bytes(canonical_json_bytes(result.model_dump(mode="json"))) != pointer.sha256:
                raise ValueError(_INVALID)
            return result
        except (OSError, ValueError):
            raise KakaoArchiveError(_INVALID) from None

    def read(
        self, pointer: ArtifactMemberPointer, *, owner: str, binding: str, room: str, revision: str
    ) -> PinnedRosterRoomInput:
        """For an already reauthorized periodic intent, never for a public manual request."""
        if (pointer.member_path, pointer.media_type) != (
            "verification.json",
            _MEDIA,
        ) or pointer.schema_ref not in ROSTER_ROOM_CAPABILITY_REFS:
            raise KakaoArchiveError(_INVALID)
        proof = self._read(pointer, roster_verification_type(pointer.schema_ref))
        if (
            proof.owner_operator_id,
            proof.source_binding_id,
            proof.room_id,
            proof.capability_revision_id,
            proof.adapter_release_sha256,
        ) != (owner, binding, room, revision, self._adapter):
            raise KakaoArchiveError(_INVALID)
        cap_pointer = ArtifactMemberPointer(
            artifact_id=pointer.artifact_id,
            artifact_revision_id=pointer.artifact_revision_id,
            member_path="capability.json",
            schema_ref=CAPTURE_REF,
            media_type=_MEDIA,
            sha256=proof.capability_sha256,
        )
        value = self._read(cap_pointer, CaptureCapability)
        if value != _project(binding, revision, self._adapter, proof.observed_at, proof.inventory):
            raise KakaoArchiveError(_INVALID)
        with self._sessions.begin() as session:
            self._verify_receipt(session.get(Receipt, revision), pointer, proof)
            _scope(session, proof)
        return PinnedRosterRoomInput(value, proof)
