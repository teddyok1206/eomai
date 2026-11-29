"""Catalog-owned room admission and immutable student mapping; no browser or NAS I/O."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from typing import Literal, cast
from uuid import UUID, uuid4, uuid5

from eom_catalog_contracts.kakao_rooms import (
    ROOM_OBSERVATION_REF,
    KakaoRoom,
    KakaoRoomCommand,
    KakaoRoomMap,
    KakaoRoomMapping,
    KakaoRoomMutation,
    KakaoRoomObservation,
    KakaoRoomPage,
    KakaoRoomUnmap,
    MappingState,
    room_mapping_sha256,
)
from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_catalog_contracts.kakao_students import student_display_sha256
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.room_inventory_observation import ROSTER_OBSERVATION_REF
from eom_operator_identity.contracts import ActorContext, PermissionKey
from eom_orchestrator.database import build_session_factory
from eom_orchestrator.models import ArtifactRecord, ArtifactRevisionRecord, JobRecord
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import Engine, and_, select
from sqlalchemy.orm import Session

from eom_catalog_service.kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_actor,
    authorize_kakao_binding_scope,
)
from eom_catalog_service.kakao_archive_commands import (
    MANUAL_ROOM_OBSERVATION_KEY_PREFIX,
    kakao_command_sha256,
    lock_kakao_intent,
    validate_kakao_idempotency_key,
)
from eom_catalog_service.kakao_archive_models import KakaoChannelBindingRecord
from eom_catalog_service.kakao_room_models import (
    KakaoRoomAdmissionRecord,
    KakaoRoomMappingRevisionRecord,
    KakaoRoomRecord,
)
from eom_catalog_service.kakao_roster_inventory import (
    ROSTER_INVENTORY_ARTIFACT_TYPE,
    ROSTER_INVENTORY_MEMBER,
    ReconciledRoster,
)
from eom_catalog_service.kakao_roster_run_authorization import (
    RosterExecutionPrincipal,
    ScheduledRosterExecution,
    authorize_scheduled_roster_execution,
)
from eom_catalog_service.kakao_source_pointers import (
    validate_source_pointer_metadata,
    validate_source_pointer_metadata_batch,
)
from eom_catalog_service.kakao_student_models import (
    KakaoStudentDisplayRevisionRecord,
    KakaoStudentRecord,
)

RoomObservationAuthorizer = Callable[
    [Session, ActorContext, KakaoRoomObservation, ArtifactMemberPointer], None
]
_INITIAL_REASON = "원본 대화방 확인 · 학생 연결 전"
_ROOM_ID_NAMESPACE = UUID("7999d7d0-ee7e-4b9f-a495-819c07df4476")
_INVENTORY_INVALID = "KAKAO_ARCHIVE_ROSTER_INVENTORY_INVALID"


def _new_room_id(binding_id: str, provider_digest: str) -> str:
    # A manual confirmation may commit while the roster owner publishes its
    # immutable Artifact. Both first admissions must allocate the same ID.
    return "kakaoroom_" + uuid5(_ROOM_ID_NAMESPACE, binding_id + ":" + provider_digest).hex


def _new_room_and_mapping(
    owner: str,
    binding: str,
    digest: str,
    *,
    display_name: str,
    identity_level: Literal["MANUAL_CONFIRMED", "SOURCE_VERIFIED"],
    evidence: ArtifactMemberPointer,
    observed: datetime,
    now: datetime,
) -> tuple[KakaoRoomRecord, KakaoRoomMappingRevisionRecord]:
    room = KakaoRoomRecord(
        room_id=_new_room_id(binding, digest),
        owner_operator_id=owner,
        source_binding_id=binding,
        identity_level=identity_level,
        source_identity_sha256=digest,
        display_name=display_name,
        state="ACTIVE",
        resource_version=1,
        current_mapping_revision_id="kakaomappingrev_" + uuid4().hex,
        evidence_artifact_id=evidence.artifact_id,
        evidence_artifact_revision_id=evidence.artifact_revision_id,
        evidence_sha256=evidence.sha256,
        created_at=now,
        last_observed_at=observed,
    )
    return room, KakaoRoomMappingRevisionRecord(
        mapping_revision_id=room.current_mapping_revision_id,
        room_id=room.room_id,
        owner_operator_id=owner,
        source_binding_id=binding,
        previous_revision_id=None,
        revision_number=1,
        state="UNMAPPED",
        student_id=None,
        student_display_revision_id=None,
        reason=_INITIAL_REASON,
        sha256=room_mapping_sha256(
            student_id=None,
            student_display_revision_id=None,
            reason=_INITIAL_REASON,
        ),
        idempotency_key=None,
        request_sha256=None,
        created_by=owner,
        created_at=now,
    )


def _insert_rooms(
    session: Session,
    rows: Collection[tuple[KakaoRoomRecord, KakaoRoomMappingRevisionRecord]],
) -> None:
    if rows:
        rooms, mappings = zip(*rows, strict=True)
        session.add_all(rooms)
        session.flush(rooms)
        session.add_all(mappings)
        session.flush(mappings)


def _inventory_digests(roster: ReconciledRoster) -> tuple[str, ...]:
    digests = tuple(room.identity_sha256 for room in roster.rooms)
    if (
        len(digests) > 10000
        or len(set(digests)) != len(digests)
        or any(re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None for digest in digests)
    ):
        raise KakaoArchiveError(_INVENTORY_INVALID)
    return digests


def _inventory_ids(
    binding_id: str,
    digests: tuple[str, ...],
    rooms: dict[str, KakaoRoomRecord],
) -> dict[str, str]:
    if any(room.state != "ACTIVE" for room in rooms.values()):
        raise KakaoArchiveError("KAKAO_ARCHIVE_ROOM_RETIRED")
    return {
        digest: rooms[digest].room_id if digest in rooms else _new_room_id(binding_id, digest)
        for digest in digests
    }


def first_manual_room_observation(
    session: Session,
    room: KakaoRoomRecord,
) -> ArtifactMemberPointer | None:
    """Resolve a later manual confirmation without changing the room's original proof."""
    row = session.scalar(
        select(KakaoRoomAdmissionRecord)
        .join(
            ArtifactRevisionRecord,
            and_(
                ArtifactRevisionRecord.revision_id
                == KakaoRoomAdmissionRecord.evidence_artifact_revision_id,
                ArtifactRevisionRecord.logical_artifact_id
                == KakaoRoomAdmissionRecord.evidence_artifact_id,
            ),
        )
        .join(JobRecord, JobRecord.job_id == ArtifactRevisionRecord.job_id)
        .where(
            KakaoRoomAdmissionRecord.owner_operator_id == room.owner_operator_id,
            KakaoRoomAdmissionRecord.source_binding_id == room.source_binding_id,
            KakaoRoomAdmissionRecord.room_id == room.room_id,
            JobRecord.idempotency_key.startswith(MANUAL_ROOM_OBSERVATION_KEY_PREFIX),
        )
        .order_by(KakaoRoomAdmissionRecord.completed_at, KakaoRoomAdmissionRecord.command_id)
        .limit(1)
    )
    if row is None:
        return None
    return ArtifactMemberPointer(
        artifact_id=row.evidence_artifact_id,
        artifact_revision_id=row.evidence_artifact_revision_id,
        member_path="observation.json",
        schema_ref=ROOM_OBSERVATION_REF,
        media_type="application/json",
        sha256=row.evidence_sha256,
    )


def _identity(value: str, prefix: str) -> str:
    if not isinstance(value, str) or re.fullmatch(prefix + r"_[0-9a-f]{32}", value) is None:
        raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
    return value


def _view(
    room: KakaoRoomRecord,
    mapping: KakaoRoomMappingRevisionRecord,
    display: KakaoStudentDisplayRevisionRecord | None,
) -> KakaoRoom:
    try:
        if (room.room_id, room.source_binding_id, room.owner_operator_id) != (
            mapping.room_id,
            mapping.source_binding_id,
            mapping.owner_operator_id,
        ) or (
            room.current_mapping_revision_id == mapping.mapping_revision_id
            and room.resource_version != mapping.revision_number
        ):
            raise ValueError("stored mapping identity mismatch")
        if mapping.student_id is not None and (
            display is None
            or display.student_id != mapping.student_id
            or display.display_revision_id != mapping.student_display_revision_id
            or display.state != "ACTIVE"
            or display.sha256 != student_display_sha256(display.display_name, "ACTIVE")
        ):
            raise ValueError("stored student display mismatch")
        value = KakaoRoomMapping(
            mapping_revision_id=mapping.mapping_revision_id,
            previous_revision_id=mapping.previous_revision_id,
            resource_version=mapping.revision_number,
            state=cast(MappingState, mapping.state),
            student_id=mapping.student_id,
            student_display_revision_id=mapping.student_display_revision_id,
            student_display_name=display.display_name if display is not None else None,
            reason=mapping.reason,
            sha256=mapping.sha256,
            created_at=mapping.created_at,
        )
        return KakaoRoom.model_validate(
            dict(
                source_binding_id=room.source_binding_id,
                room_id=room.room_id,
                display_name=room.display_name,
                state=room.state,
                identity_level=room.identity_level,
                resource_version=mapping.revision_number,
                created_at=room.created_at,
                last_observed_at=room.last_observed_at,
                mapping=value,
            )
        )
    except ValueError:
        raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_ROOM_INVALID") from None


class KakaoRoomService:
    def __init__(self, engine: Engine) -> None:
        self._sessions = build_session_factory(engine)

    def get_admission_evidence(
        self, actor: ActorContext, binding_id: str, *, idempotency_key: str
    ) -> ArtifactMemberPointer | None:
        """Exact completed intake replay lookup; no file access or admission side effect."""
        key = validate_kakao_idempotency_key(idempotency_key)
        with self._sessions.begin() as session:
            owner = self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_COLLECT)
            self._binding(session, owner, binding_id, mutate=True)
            prior = session.scalar(
                select(KakaoRoomAdmissionRecord).where(
                    KakaoRoomAdmissionRecord.owner_operator_id == owner,
                    KakaoRoomAdmissionRecord.source_binding_id == binding_id,
                    KakaoRoomAdmissionRecord.idempotency_key == key,
                )
            )
            if prior is None:
                return None
            return ArtifactMemberPointer(
                artifact_id=prior.evidence_artifact_id,
                artifact_revision_id=prior.evidence_artifact_revision_id,
                member_path="observation.json",
                schema_ref=ROOM_OBSERVATION_REF,
                media_type="application/json",
                sha256=prior.evidence_sha256,
            )

    @staticmethod
    def _authorize(session: Session, actor: ActorContext, permission: PermissionKey) -> str:
        return authorize_kakao_actor(
            session,
            actor,
            permission,
            now=datetime.now(UTC),
            admin_only=permission == PermissionKey.KAKAO_ARCHIVE_COLLECT,
        )

    @staticmethod
    def _binding(
        session: Session, owner: str, binding_id: str, *, mutate: bool
    ) -> KakaoChannelBindingRecord:
        statement = select(KakaoChannelBindingRecord).where(
            KakaoChannelBindingRecord.source_binding_id == binding_id,
            KakaoChannelBindingRecord.owner_operator_id == owner,
        )
        if mutate:
            statement = statement.with_for_update(read=True)
        row = session.scalar(statement.execution_options(populate_existing=True))
        if row is None:
            raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
        if mutate and row.state == "RETIRED":
            raise KakaoArchiveError("KAKAO_ARCHIVE_BINDING_RETIRED")
        return row

    @staticmethod
    def _room(
        session: Session, owner: str, binding_id: str, room_id: str, *, lock: bool = False
    ) -> KakaoRoomRecord:
        statement = select(KakaoRoomRecord).where(
            KakaoRoomRecord.owner_operator_id == owner,
            KakaoRoomRecord.source_binding_id == binding_id,
            KakaoRoomRecord.room_id == room_id,
        )
        if lock:
            statement = statement.with_for_update()
        row = session.scalar(statement.execution_options(populate_existing=True))
        if row is None:
            raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
        return row

    @staticmethod
    def _by_provider_identity(
        session: Session,
        owner: str,
        binding_id: str,
        digests: Collection[str],
        *,
        lock: bool = False,
    ) -> dict[str, KakaoRoomRecord]:
        if not digests:
            return {}
        query = select(KakaoRoomRecord).where(
            KakaoRoomRecord.owner_operator_id == owner,
            KakaoRoomRecord.source_binding_id == binding_id,
            KakaoRoomRecord.identity_level.in_(("SOURCE_VERIFIED", "MANUAL_CONFIRMED")),
            KakaoRoomRecord.source_identity_sha256.in_(digests),
        )
        if lock:
            query = query.with_for_update(read=True)
        rooms: dict[str, KakaoRoomRecord] = {}
        for room in session.scalars(query):
            if room.source_identity_sha256 in rooms:
                # Legacy aliases need an explicit decision; choosing either loses lineage.
                raise KakaoArchiveError("KAKAO_ARCHIVE_ROOM_IDENTITY_AMBIGUOUS")
            rooms[room.source_identity_sha256] = room
        return rooms

    def resolve_inventory_room_ids(
        self,
        actor: ActorContext,
        binding_id: str,
        *,
        expected_binding_version: int,
        identity_digests: Collection[str],
    ) -> dict[str, str]:
        """Resolve a roster's canonical active Room IDs, without granting collection authority."""
        if len(identity_digests) > 10000 or any(
            not isinstance(digest, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None
            for digest in identity_digests
        ):
            raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
        digests = frozenset(identity_digests)
        with self._sessions.begin() as session:
            owner = self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_COLLECT)
            binding = self._binding(session, owner, binding_id, mutate=True)
            if binding.resource_version != expected_binding_version:
                raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
            rooms = self._by_provider_identity(session, owner, binding_id, digests)
            if rooms.keys() != digests:
                raise KakaoArchiveError("KAKAO_ARCHIVE_ROOM_NOT_REGISTERED")
            if any(room.state != "ACTIVE" for room in rooms.values()):
                raise KakaoArchiveError("KAKAO_ARCHIVE_ROOM_RETIRED")
            return {digest: room.room_id for digest, room in rooms.items()}

    def _inventory_binding(
        self,
        session: Session,
        actor: RosterExecutionPrincipal,
        binding_id: str,
        *,
        expected_binding_version: int,
        lock: bool,
    ) -> tuple[str, KakaoChannelBindingRecord]:
        if isinstance(actor, ScheduledRosterExecution):
            if actor.activation.source_binding_id != binding_id:
                raise KakaoArchiveError(_INVENTORY_INVALID)
            _, binding = authorize_scheduled_roster_execution(
                session,
                actor,
                lock=lock,
                require_queued=True,
            )
            owner = binding.owner_operator_id
        else:
            owner = self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_COLLECT)
            if lock:
                owner, binding = authorize_kakao_binding_scope(
                    session,
                    actor,
                    binding_id,
                    PermissionKey.KAKAO_ARCHIVE_COLLECT,
                    lock=True,
                )
            else:
                binding = self._binding(session, owner, binding_id, mutate=True)
        if binding.resource_version != expected_binding_version:
            raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
        return owner, binding

    def plan_inventory_room_ids(
        self,
        actor: RosterExecutionPrincipal,
        roster: ReconciledRoster,
        *,
        expected_binding_version: int,
    ) -> dict[str, str]:
        """Project existing and new canonical IDs without writing ahead of Artifact validation."""
        binding_id, digests = roster.command.source_binding_id, _inventory_digests(roster)
        with self._sessions.begin() as session:
            owner, _ = self._inventory_binding(
                session,
                actor,
                binding_id,
                expected_binding_version=expected_binding_version,
                lock=False,
            )
            rooms = self._by_provider_identity(session, owner, binding_id, digests)
            return _inventory_ids(binding_id, digests, rooms)

    def accept_inventory_rooms(
        self,
        actor: RosterExecutionPrincipal,
        roster: ReconciledRoster,
        *,
        expected_binding_version: int,
        canonical_ids: dict[str, str],
        inventory: ArtifactMemberPointer,
        authorize_current: Callable[[], None],
    ) -> None:
        """Only the Catalog roster publisher calls this after exact file-set commit."""
        binding_id, digests = roster.command.source_binding_id, _inventory_digests(roster)
        if (inventory.member_path, inventory.schema_ref, inventory.media_type) != (
            ROSTER_INVENTORY_MEMBER,
            CAPTURE_REF,
            "application/json",
        ) or roster.confirmed_at > datetime.now(UTC):
            raise KakaoArchiveError(_INVENTORY_INVALID)
        observation = ArtifactMemberPointer(
            artifact_id=inventory.artifact_id,
            artifact_revision_id=inventory.artifact_revision_id,
            member_path=roster.evidence.relative_path,
            schema_ref=ROSTER_OBSERVATION_REF,
            media_type=roster.evidence.media_type,
            sha256=roster.evidence.sha256,
        )
        with self._sessions.begin() as session:
            # A binding write lock serializes the batch with manual admissions'
            # existing read lock, without taking one lock per observed room.
            owner, _ = self._inventory_binding(
                session,
                actor,
                binding_id,
                expected_binding_version=expected_binding_version,
                lock=True,
            )
            authorize_current()
            logical, revision = validate_source_pointer_metadata_batch(
                session, (inventory, observation)
            )[(inventory.artifact_id, inventory.artifact_revision_id)]
            if (
                logical.artifact_type != ROSTER_INVENTORY_ARTIFACT_TYPE
                or revision.manifest.get("primary_file") != inventory.member_path
                or revision.content_hash != inventory.sha256
            ):
                raise KakaoArchiveError(_INVENTORY_INVALID)
            rooms = self._by_provider_identity(session, owner, binding_id, digests)
            if _inventory_ids(binding_id, digests, rooms) != canonical_ids:
                raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
            now = datetime.now(UTC)
            _insert_rooms(
                session,
                [
                    _new_room_and_mapping(
                        owner,
                        binding_id,
                        digest,
                        display_name="목록에서 발견한 방 · " + canonical_ids[digest][-8:],
                        identity_level="SOURCE_VERIFIED",
                        evidence=observation,
                        observed=roster.confirmed_at,
                        now=now,
                    )
                    for digest in digests
                    if digest not in rooms
                ],
            )

    @staticmethod
    def _mapped_view(session: Session, room: KakaoRoomRecord, revision_id: str) -> KakaoRoom:
        row = session.execute(
            select(KakaoRoomMappingRevisionRecord, KakaoStudentDisplayRevisionRecord)
            .outerjoin(
                KakaoStudentDisplayRevisionRecord,
                and_(
                    KakaoStudentDisplayRevisionRecord.student_id
                    == KakaoRoomMappingRevisionRecord.student_id,
                    KakaoStudentDisplayRevisionRecord.display_revision_id
                    == KakaoRoomMappingRevisionRecord.student_display_revision_id,
                ),
            )
            .where(
                KakaoRoomMappingRevisionRecord.room_id == room.room_id,
                KakaoRoomMappingRevisionRecord.mapping_revision_id == revision_id,
            )
        ).one_or_none()
        if row is None:
            raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
        return _view(room, row[0], row[1])

    @staticmethod
    def _evidence_metadata(
        session: Session, evidence: ArtifactMemberPointer
    ) -> tuple[ArtifactRecord, ArtifactRevisionRecord]:
        return validate_source_pointer_metadata(session, evidence)

    @classmethod
    def _observation_metadata(
        cls, session: Session, observation: KakaoRoomObservation, evidence: ArtifactMemberPointer
    ) -> None:
        raw = canonical_json_bytes(observation.model_dump(mode="json"))
        if (
            evidence.schema_ref != ROOM_OBSERVATION_REF
            or evidence.media_type != "application/json"
            or evidence.member_path != "observation.json"
            or evidence.sha256 != sha256_bytes(raw)
            or observation.observed_at > datetime.now(UTC)
        ):
            raise KakaoArchiveError("KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID")
        cls._evidence_metadata(session, observation.source_evidence)
        logical, revision = cls._evidence_metadata(session, evidence)
        manifest = revision.manifest
        files = manifest["files"]
        if (
            logical.artifact_type != "kakao-room-identity"
            or revision.content_hash != evidence.sha256
            or revision.content_bytes != len(raw)
            or manifest.get("primary_file") != evidence.member_path
            or len(files) != 1
            or any(
                files[0].get(key) != expected
                for key, expected in {
                    "file_name": evidence.member_path,
                    "sha256": evidence.sha256,
                    "bytes": len(raw),
                    "schema_ref": evidence.schema_ref,
                    "media_type": evidence.media_type,
                }.items()
            )
        ):
            raise KakaoArchiveError("KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID")

    def admit_room(
        self,
        actor: ActorContext,
        observation: KakaoRoomObservation,
        *,
        evidence: ArtifactMemberPointer,
        idempotency_key: str,
        authorize_observation: RoomObservationAuthorizer,
    ) -> KakaoRoomMutation:
        """Internal only. Callback verifies already-read source bytes/current accepted authority.

        It is mandatory even on replay and must not do long I/O in this transaction.
        A public/worker-supplied callable or claimed ADMIN is never a supported input.
        """
        if not callable(authorize_observation):
            raise KakaoArchiveError("KAKAO_ARCHIVE_ADMISSION_AUTHORITY_REQUIRED")
        try:
            observation = KakaoRoomObservation.model_validate(observation.model_dump(mode="json"))
            evidence = ArtifactMemberPointer.model_validate(evidence.model_dump(mode="json"))
        except (AttributeError, ValueError):
            raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID") from None
        key = validate_kakao_idempotency_key(idempotency_key)
        digest = sha256_bytes(
            canonical_json_bytes(
                {
                    "observation": observation.model_dump(mode="json"),
                    "evidence": evidence.model_dump(mode="json"),
                }
            )
        )
        with self._sessions.begin() as session:
            owner = self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_COLLECT)
            scope = "room-admission/" + observation.source_binding_id
            lock_kakao_intent(session, owner, scope, key)
            self._binding(session, owner, observation.source_binding_id, mutate=True)
            self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_COLLECT)
            try:
                authorize_observation(session, actor, observation, evidence)
            except KakaoArchiveError:
                raise
            except (PermissionError, ValueError):
                raise KakaoArchiveError("KAKAO_ARCHIVE_ADMISSION_AUTHORITY_REQUIRED") from None
            self._observation_metadata(session, observation, evidence)
            prior = session.scalar(
                select(KakaoRoomAdmissionRecord).where(
                    KakaoRoomAdmissionRecord.owner_operator_id == owner,
                    KakaoRoomAdmissionRecord.source_binding_id == observation.source_binding_id,
                    KakaoRoomAdmissionRecord.idempotency_key == key,
                )
            )
            if prior is not None:
                if prior.request_sha256 != digest:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
                prior_room = self._room(
                    session, owner, observation.source_binding_id, prior.room_id
                )
                return KakaoRoomMutation(
                    room=self._mapped_view(session, prior_room, prior.result_mapping_revision_id),
                    replayed=True,
                )
            lock_kakao_intent(
                session,
                owner,
                "room-identity/" + observation.source_binding_id,
                observation.source_identity_sha256,
            )
            room = self._by_provider_identity(
                session,
                owner,
                observation.source_binding_id,
                (observation.source_identity_sha256,),
                lock=True,
            ).get(observation.source_identity_sha256)
            now = datetime.now(UTC)
            if room is None:
                room, mapping = _new_room_and_mapping(
                    owner,
                    observation.source_binding_id,
                    observation.source_identity_sha256,
                    identity_level=observation.identity_level,
                    display_name=observation.display_name,
                    evidence=evidence,
                    observed=observation.observed_at,
                    now=now,
                )
                _insert_rooms(session, [(room, mapping)])
            if room.state != "ACTIVE":
                raise KakaoArchiveError("KAKAO_ARCHIVE_ROOM_RETIRED")
            session.add(
                KakaoRoomAdmissionRecord(
                    command_id="kakaocommand_" + uuid4().hex,
                    owner_operator_id=owner,
                    source_binding_id=room.source_binding_id,
                    room_id=room.room_id,
                    idempotency_key=key,
                    request_sha256=digest,
                    evidence_artifact_id=evidence.artifact_id,
                    evidence_artifact_revision_id=evidence.artifact_revision_id,
                    evidence_sha256=evidence.sha256,
                    result_mapping_revision_id=room.current_mapping_revision_id,
                    completed_at=now,
                )
            )
            return KakaoRoomMutation(
                room=self._mapped_view(session, room, room.current_mapping_revision_id),
                replayed=False,
            )

    def command_room(
        self,
        actor: ActorContext,
        source_binding_id: str,
        room_id: str,
        command: KakaoRoomCommand,
        *,
        idempotency_key: str,
    ) -> KakaoRoomMutation:
        _identity(source_binding_id, "kakaobinding")
        _identity(room_id, "kakaoroom")
        try:
            if isinstance(command, KakaoRoomMap):
                command = KakaoRoomMap.model_validate(command.model_dump(mode="json"))
            elif isinstance(command, KakaoRoomUnmap):
                command = KakaoRoomUnmap.model_validate(command.model_dump(mode="json"))
            else:
                raise ValueError("unsupported command")
        except ValueError:
            raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID") from None
        key, digest = validate_kakao_idempotency_key(idempotency_key), kakao_command_sha256(command)
        with self._sessions.begin() as session:
            owner = self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_EDIT)
            lock_kakao_intent(session, owner, "room-mapping/" + room_id, key)
            self._binding(session, owner, source_binding_id, mutate=True)
            room = self._room(session, owner, source_binding_id, room_id, lock=True)
            self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_EDIT)
            replay = session.scalar(
                select(KakaoRoomMappingRevisionRecord).where(
                    KakaoRoomMappingRevisionRecord.owner_operator_id == owner,
                    KakaoRoomMappingRevisionRecord.room_id == room_id,
                    KakaoRoomMappingRevisionRecord.idempotency_key == key,
                )
            )
            if replay is not None:
                if replay.request_sha256 != digest:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
                return KakaoRoomMutation(
                    room=self._mapped_view(session, room, replay.mapping_revision_id), replayed=True
                )
            if room.state != "ACTIVE":
                raise KakaoArchiveError("KAKAO_ARCHIVE_ROOM_RETIRED")
            if (
                command.parent_revision_id != room.current_mapping_revision_id
                or command.expected_resource_version != room.resource_version
                or room.resource_version == 2147483647
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
            self._mapped_view(session, room, room.current_mapping_revision_id)
            student_id = display_id = None
            if isinstance(command, KakaoRoomMap):
                student = session.scalar(
                    select(KakaoStudentRecord)
                    .where(
                        KakaoStudentRecord.student_id == command.student_id,
                        KakaoStudentRecord.owner_operator_id == owner,
                    )
                    .with_for_update(read=True)
                    .execution_options(populate_existing=True)
                )
                if student is None:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
                if student.state != "ACTIVE":
                    raise KakaoArchiveError("KAKAO_ARCHIVE_STUDENT_RETIRED")
                if student.current_display_revision_id != command.student_display_revision_id:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_STUDENT_STALE")
                display = session.get(
                    KakaoStudentDisplayRevisionRecord, command.student_display_revision_id
                )
                if (
                    display is None
                    or display.student_id != student.student_id
                    or display.state != "ACTIVE"
                    or display.revision_number != student.resource_version
                    or display.sha256 != student_display_sha256(display.display_name, "ACTIVE")
                ):
                    raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_STUDENT_INVALID")
                student_id, display_id = student.student_id, display.display_revision_id
            revision = KakaoRoomMappingRevisionRecord(
                mapping_revision_id="kakaomappingrev_" + uuid4().hex,
                room_id=room_id,
                owner_operator_id=owner,
                source_binding_id=source_binding_id,
                previous_revision_id=room.current_mapping_revision_id,
                revision_number=room.resource_version + 1,
                state="MAPPED" if student_id else "UNMAPPED",
                student_id=student_id,
                student_display_revision_id=display_id,
                reason=command.reason,
                sha256=room_mapping_sha256(
                    student_id=student_id,
                    student_display_revision_id=display_id,
                    reason=command.reason,
                ),
                idempotency_key=key,
                request_sha256=digest,
                created_by=owner,
                created_at=datetime.now(UTC),
            )
            session.add(revision)
            session.flush([revision])
            room.current_mapping_revision_id = revision.mapping_revision_id
            room.resource_version = revision.revision_number
            return KakaoRoomMutation(
                room=self._mapped_view(session, room, revision.mapping_revision_id), replayed=False
            )

    def get_room(
        self,
        actor: ActorContext,
        source_binding_id: str,
        room_id: str,
        *,
        mapping_revision_id: str | None = None,
    ) -> KakaoRoom:
        _identity(source_binding_id, "kakaobinding")
        _identity(room_id, "kakaoroom")
        if mapping_revision_id is not None:
            _identity(mapping_revision_id, "kakaomappingrev")
        with self._sessions.begin() as session:
            owner = self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_READ)
            self._binding(session, owner, source_binding_id, mutate=False)
            room = self._room(session, owner, source_binding_id, room_id)
            return self._mapped_view(
                session, room, mapping_revision_id or room.current_mapping_revision_id
            )

    def list_rooms(
        self,
        actor: ActorContext,
        source_binding_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
    ) -> KakaoRoomPage:
        _identity(source_binding_id, "kakaobinding")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
        if cursor is not None:
            _identity(cursor, "kakaoroom")
        with self._sessions.begin() as session:
            owner = self._authorize(session, actor, PermissionKey.KAKAO_ARCHIVE_READ)
            self._binding(session, owner, source_binding_id, mutate=False)
            statement = (
                select(
                    KakaoRoomRecord,
                    KakaoRoomMappingRevisionRecord,
                    KakaoStudentDisplayRevisionRecord,
                )
                .join(
                    KakaoRoomMappingRevisionRecord,
                    and_(
                        KakaoRoomMappingRevisionRecord.room_id == KakaoRoomRecord.room_id,
                        KakaoRoomMappingRevisionRecord.mapping_revision_id
                        == KakaoRoomRecord.current_mapping_revision_id,
                    ),
                )
                .outerjoin(
                    KakaoStudentDisplayRevisionRecord,
                    and_(
                        KakaoStudentDisplayRevisionRecord.student_id
                        == KakaoRoomMappingRevisionRecord.student_id,
                        KakaoStudentDisplayRevisionRecord.display_revision_id
                        == KakaoRoomMappingRevisionRecord.student_display_revision_id,
                    ),
                )
                .where(
                    KakaoRoomRecord.owner_operator_id == owner,
                    KakaoRoomRecord.source_binding_id == source_binding_id,
                )
            )
            if cursor is not None:
                statement = statement.where(KakaoRoomRecord.room_id > cursor)
            rows = session.execute(
                statement.order_by(KakaoRoomRecord.room_id).limit(limit + 1)
            ).all()
            items = tuple(_view(row[0], row[1], row[2]) for row in rows[:limit])
            return KakaoRoomPage(
                items=items, next_cursor=items[-1].room_id if len(rows) > limit else None
            )
