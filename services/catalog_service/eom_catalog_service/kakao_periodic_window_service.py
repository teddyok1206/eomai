"""Catalog owner of a periodic cursor over ordinary, independently fenced room runs."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, cast

from eom_catalog_contracts.kakao_collection import KakaoRoomCollectionCreate
from eom_catalog_contracts.kakao_periodic import PERIODIC_PLAN_REF
from eom_catalog_contracts.kakao_periodic_resume import KakaoPeriodicResume
from eom_catalog_contracts.kakao_room_intake import (
    MANUAL_ROOM_EVIDENCE_REFS,
    manual_channel_identity_sha256,
)
from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.capture import (
    ROSTER_SELECTED_SCOPE,
    CaptureInventory,
    validate_capture_contract,
)
from eom_operator_identity import ActorContext, PermissionKey
from eom_orchestrator.database import build_session_factory
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import Engine, literal_column, select
from sqlalchemy.orm import Session

from .kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_actor,
    authorize_kakao_current_operator,
    read_owned_kakao_room_scope,
)
from .kakao_archive_commands import kakao_command_sha256
from .kakao_archive_models import KakaoChannelBindingRecord as Binding
from .kakao_archive_models import KakaoCollectionPolicyRevisionRecord as Policy
from .kakao_collection_authorization import (
    collection_auth_refusal_browser,
    collection_login_required,
    read_kakao_collection_capability_pin,
)
from .kakao_collection_browser_models import KakaoCollectionBrowserRecord as Browser
from .kakao_collection_models import KakaoCollectionRunRecord as Run
from .kakao_collection_service import KakaoCollectionService
from .kakao_manual_capture_access import authorize_owned_manual_capture
from .kakao_manual_models import KakaoManualSessionRecord as Manual
from .kakao_manual_models import KakaoProfileRuntimeRecord as Profile
from .kakao_periodic_models import KakaoPeriodicResumeRecord as Resume
from .kakao_periodic_models import KakaoPeriodicRoomRunRecord as Link
from .kakao_periodic_models import KakaoPeriodicWindowRecord as Window
from .kakao_periodic_plan import PeriodicCheckpoint, PeriodicCollectionPlan, periodic_window_key
from .kakao_periodic_publication import (
    PERIODIC_PLAN_ARTIFACT_TYPE,
    PERIODIC_PLAN_MEMBER_NAME,
    read_periodic_plan,
)
from .kakao_room_intake import AcceptedKakaoRoomConfirmation, KakaoRoomIntakeService
from .kakao_room_intake_models import KakaoManualChannelPinRecord as ChannelPin
from .kakao_roster_room_capabilities import PinnedRosterRoomInput
from .kakao_roster_run_authorization import (
    CompletedRosterPin,
    read_current_completed_roster,
    require_current_completed_roster,
)
from .kakao_source_pointers import (
    resolve_pinned_kakao_json_member,
    validate_source_pointer_metadata_batch,
)

type WindowState = Literal["OPEN", "AUTH_REQUIRED", "COMPLETED", "PARTIAL"]
type WindowProgress = Literal[
    "ROOM_QUEUED", "ADVANCED", "WAITING", "AUTH_REQUIRED", "COMPLETED", "PARTIAL"
]
type WindowAuthority = Callable[[Session, bool], Binding]
_ACTIVE = ("OPEN", "AUTH_REQUIRED")
_INVALID = "KAKAO_ARCHIVE_PERIODIC_WINDOW_INVALID"
_PENDING_ROOM = "KAKAO_ARCHIVE_COLLECTION_ALREADY_PENDING"
_RESUME_UNVERIFIED = "KAKAO_ARCHIVE_PERIODIC_REAUTH_UNVERIFIED"
_RESUME_AGE = timedelta(minutes=20)


@dataclass(frozen=True, slots=True)
class PeriodicWindowStatus:
    window_key: str
    state: WindowState
    next_ordinal: int
    room_count: int
    unresolved_rooms: int
    resource_version: int


def _status(row: Window) -> PeriodicWindowStatus:
    return PeriodicWindowStatus(
        row.window_key,
        cast(WindowState, row.state),
        row.next_ordinal,
        row.room_count,
        row.unresolved_rooms,
        row.resource_version,
    )


def _pointer(row: Window) -> ArtifactMemberPointer:
    return ArtifactMemberPointer(
        artifact_id=row.plan_artifact_id,
        artifact_revision_id=row.plan_artifact_revision_id,
        member_path=PERIODIC_PLAN_MEMBER_NAME,
        schema_ref=PERIODIC_PLAN_REF,
        media_type="application/json",
        sha256=row.plan_sha256,
    )


def _binding(session: Session, owner: str, binding_id: str, *, lock: bool) -> Binding:
    query = select(Binding).where(
        Binding.source_binding_id == binding_id, Binding.owner_operator_id == owner
    )
    binding = session.scalar(query.with_for_update() if lock else query)
    if binding is None:
        raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
    if binding.state == "RETIRED":
        raise KakaoArchiveError("KAKAO_ARCHIVE_BINDING_RETIRED")
    return binding


def _validate_pins(
    session: Session,
    binding: Binding,
    plan: PeriodicCollectionPlan,
    pointer: ArtifactMemberPointer,
) -> Policy:
    policy = session.get(Policy, plan.spec.policy_revision_id)
    if (
        (binding.source_binding_id, binding.current_policy_revision_id)
        != (plan.spec.source_binding_id, plan.spec.policy_revision_id)
        or policy is None
        or (policy.source_binding_id, policy.sha256)
        != (binding.source_binding_id, plan.spec.policy_sha256)
        or (plan.rooms and plan.rooms[0].expected_binding_version != binding.resource_version)
        or pointer.sha256 != plan.plan_sha256
    ):
        raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_PLAN_STALE")
    channel = session.get(ChannelPin, binding.source_binding_id)
    if channel is None or channel.owner_operator_id != binding.owner_operator_id:
        raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_CHANNEL_UNVERIFIED")
    resolve_pinned_kakao_json_member(
        session,
        artifact_id=channel.evidence_artifact_id,
        revision_id=channel.evidence_artifact_revision_id,
        member_path="proof.json",
        sha256=channel.evidence_sha256,
        permitted_schemas=MANUAL_ROOM_EVIDENCE_REFS,
    )
    verified = validate_source_pointer_metadata_batch(session, (pointer, plan.spec.inventory))
    logical, _ = verified[(pointer.artifact_id, pointer.artifact_revision_id)]
    if logical.artifact_type != PERIODIC_PLAN_ARTIFACT_TYPE:
        raise KakaoArchiveError(_INVALID)
    return policy


def _current_run(session: Session, row: Window) -> Run | None:
    return session.scalar(
        select(Run)
        .join(Link, Link.run_id == Run.run_id)
        .where(
            Link.window_key == row.window_key,
            Link.ordinal == row.next_ordinal,
            Link.recovery_number == row.recovery_number,
        )
    )


def _resume_window(
    session: Session, binding: Binding, command: KakaoPeriodicResume, *, lock: bool
) -> Window:
    row = session.get(Window, command.window_key, with_for_update=lock, populate_existing=lock)
    if row is None or (row.source_binding_id, row.owner_operator_id) != (
        binding.source_binding_id,
        binding.owner_operator_id,
    ):
        raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
    return row


def _resume_receipt(
    session: Session, row: Window, command: KakaoPeriodicResume, digest: str
) -> PeriodicWindowStatus | None:
    receipt = session.get(Resume, (row.window_key, command.expected_window_version))
    if receipt is None:
        return None
    if receipt.request_sha256 != digest:
        raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
    return PeriodicWindowStatus(
        row.window_key,
        "OPEN",
        receipt.ordinal,
        row.room_count,
        receipt.unresolved_rooms,
        receipt.expected_window_version + 1,
    )


def _require_paused(row: Window, command: KakaoPeriodicResume) -> None:
    if (row.state, row.resource_version) != (
        "AUTH_REQUIRED",
        command.expected_window_version,
    ) or row.recovery_number >= 2147483646:
        raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")


def _require_resume_proof(
    session: Session,
    actor: ActorContext,
    row: Window,
    plan: PeriodicCollectionPlan,
    profile: Profile | None,
    evidence: AcceptedKakaoRoomConfirmation,
    *,
    now: datetime,
) -> tuple[str, str]:
    proof = evidence.proof
    if (
        profile is None
        or profile.mode != "STOPPED"
        or profile.fence_epoch != proof.fence_epoch
        or profile.current_lease_id is not None
        or profile.current_collection_browser_run_id is not None
    ):
        raise KakaoArchiveError(_RESUME_UNVERIFIED)
    grant = authorize_owned_manual_capture(session, actor, proof.confirmation)
    grant.validate_evidence(proof)
    lease = session.get(Manual, grant.lease_id, populate_existing=True)
    failed = _current_run(session, row)
    if failed is None:
        raise KakaoArchiveError(_RESUME_UNVERIFIED)
    browser_id = collection_auth_refusal_browser(session, failed)
    stopped = None if browser_id is None else session.get(Browser, browser_id)
    channel = session.get(ChannelPin, row.source_binding_id)
    if (
        stopped is None
        or stopped.run_id != failed.run_id
        or stopped.phase != "CLOSED"
        or stopped.close_kind != "STOPPED"
        or stopped.closed_at is None
        or stopped.profile_id != proof.profile_id
        or stopped.fence_epoch >= proof.fence_epoch
        or lease is None
        or lease.phase != "ENDED"
        or lease.ended_reason != "USER_ENDED"
        or lease.last_error is not None
        or lease.closed_at is None
        or lease.grant_revision == 0
        or not max(row.updated_at, stopped.closed_at)
        <= lease.created_at
        <= proof.capture_started_at
        <= proof.capture_completed_at
        <= lease.closed_at
        <= now
        or now - proof.capture_completed_at > _RESUME_AGE
        or proof.confirmation.expected_binding_version != grant.binding_version
        or channel is None
        or channel.channel_key_sha256
        != manual_channel_identity_sha256(proof.confirmation.expected_channel_key)
        or (failed.idempotency_key, failed.request_sha256, failed.adapter_release_sha256)
        != (
            plan.room_key(row.next_ordinal, recovery_number=row.recovery_number),
            kakao_command_sha256(plan.rooms[row.next_ordinal]),
            row.adapter_release_sha256,
        )
        or session.scalar(
            select(Resume.manual_lease_id).where(Resume.manual_lease_id == grant.lease_id)
        )
        is not None
    ):
        raise KakaoArchiveError(_RESUME_UNVERIFIED)
    validate_source_pointer_metadata_batch(
        session, (evidence.evidence, evidence.observation.source_evidence)
    )
    return failed.run_id, grant.lease_id


class KakaoPeriodicWindowService:
    def __init__(self, engine: Engine, *, collections: KakaoCollectionService) -> None:
        self._sessions = build_session_factory(engine)
        self._collections = collections
        self._adapter = collections.capabilities.adapter_sha256
        self._artifacts = collections.capabilities.artifacts
        # Cache the one immutable decoded plan. Reauthorize its exact pins before every effect.
        self._loaded: tuple[ArtifactMemberPointer, PeriodicCollectionPlan] | None = None

    @staticmethod
    def _operator(session: Session, actor: ActorContext, binding_id: str, *, lock: bool) -> Binding:
        now = datetime.now(UTC)
        owner = authorize_kakao_actor(
            session, actor, PermissionKey.KAKAO_ARCHIVE_COLLECT, now=now, admin_only=True
        )
        authorize_kakao_actor(session, actor, PermissionKey.KAKAO_ARCHIVE_READ, now=now)
        return _binding(session, owner, binding_id, lock=lock)

    def _owner(self, session: Session, row: Window, *, lock: bool) -> Binding:
        if row.roster_run_id is not None:
            pin, binding = read_current_completed_roster(
                session,
                row.roster_run_id,
                adapter_release_sha256=self._adapter,
                lock=lock,
            )
            if (
                pin.owner_operator_id,
                pin.source_binding_id,
                pin.policy_revision_id,
                pin.adapter_release_sha256,
            ) != (
                row.owner_operator_id,
                row.source_binding_id,
                row.policy_revision_id,
                row.adapter_release_sha256,
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_PLAN_STALE")
            return binding
        for permission in (PermissionKey.KAKAO_ARCHIVE_COLLECT, PermissionKey.KAKAO_ARCHIVE_READ):
            authorize_kakao_current_operator(
                session, operator_id=row.owner_operator_id, permission=permission, admin_only=True
            )
        binding = _binding(session, row.owner_operator_id, row.source_binding_id, lock=lock)
        if (binding.current_policy_revision_id, self._adapter) != (
            row.policy_revision_id,
            row.adapter_release_sha256,
        ):
            raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_PLAN_STALE")
        return binding

    def accept_published_plan(
        self,
        actor: ActorContext,
        *,
        binding_id: str,
        window_key: str,
        pointer: ArtifactMemberPointer,
    ) -> PeriodicWindowStatus:
        """Internal only: take a verified inventory owner's published plan, without dispatching."""

        def current(session: Session, lock: bool) -> Binding:
            return self._operator(session, actor, binding_id, lock=lock)

        return self._accept_plan(binding_id, window_key, pointer, current=current)

    def accept_completed_roster_plan(
        self,
        pin: CompletedRosterPin,
        *,
        window_key: str,
        pointer: ArtifactMemberPointer,
    ) -> PeriodicWindowStatus:
        """Use the current owner of the persisted roster, not a synthetic actor."""

        def current(session: Session, lock: bool) -> Binding:
            return require_current_completed_roster(
                session,
                pin,
                adapter_release_sha256=self._adapter,
                lock=lock,
            )

        return self._accept_plan(
            pin.source_binding_id,
            window_key,
            pointer,
            current=current,
            roster=pin,
        )

    def _accept_plan(
        self,
        binding_id: str,
        window_key: str,
        pointer: ArtifactMemberPointer,
        *,
        current: WindowAuthority,
        roster: CompletedRosterPin | None = None,
    ) -> PeriodicWindowStatus:
        def authorize() -> None:
            with self._sessions.begin() as session:
                current(session, False)

        plan = read_periodic_plan(
            pointer,
            expected_binding_id=binding_id,
            expected_window_key=window_key,
            artifacts=self._artifacts,
            authorize=authorize,
        )
        if roster is not None and plan.spec.inventory != roster.inventory:
            raise KakaoArchiveError(_INVALID)
        roster_run_id = None if roster is None else roster.run_id
        inventory_started = self._validate_membership(plan)
        with self._sessions.begin() as session:
            binding = current(session, True)
            existing = session.get(Window, window_key)
            if existing is not None:
                if (
                    existing.source_binding_id,
                    existing.owner_operator_id,
                    _pointer(existing),
                    existing.roster_run_id,
                ) != (
                    binding_id,
                    binding.owner_operator_id,
                    pointer,
                    roster_run_id,
                ):
                    raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
                return _status(existing)
            policy = _validate_pins(session, binding, plan, pointer)
            if (
                inventory_started < policy.created_at
                or periodic_window_key(
                    binding_id,
                    policy.policy_revision_id,
                    policy.interval_minutes,
                    inventory_started,
                )
                != plan.window_key
            ):
                raise KakaoArchiveError(_INVALID)
            if (
                session.scalar(
                    select(Window.window_key)
                    .where(Window.source_binding_id == binding_id, Window.state.in_(_ACTIVE))
                    .limit(1)
                )
                is not None
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_WINDOW_ALREADY_OPEN")
            now = datetime.now(UTC)
            row = Window(
                window_key=window_key,
                owner_operator_id=binding.owner_operator_id,
                source_binding_id=binding_id,
                roster_run_id=roster_run_id,
                policy_revision_id=plan.spec.policy_revision_id,
                policy_sha256=plan.spec.policy_sha256,
                adapter_release_sha256=self._adapter,
                plan_artifact_id=pointer.artifact_id,
                plan_artifact_revision_id=pointer.artifact_revision_id,
                plan_sha256=pointer.sha256,
                room_count=len(plan.rooms),
                next_ordinal=0,
                unresolved_rooms=0,
                recovery_number=0,
                state="OPEN" if plan.rooms else "COMPLETED",
                resource_version=1,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            session.flush()
            return _status(row)

    def find_completed_roster_window(
        self,
        pin: CompletedRosterPin,
        window_key: str,
    ) -> PeriodicWindowStatus | None:
        """Recover an already accepted exact plan without issuing room capabilities again."""
        with self._sessions.begin() as session:
            require_current_completed_roster(session, pin, adapter_release_sha256=self._adapter)
            row = session.get(Window, window_key)
            if row is None:
                if (
                    session.scalar(
                        select(Window.window_key)
                        .where(
                            Window.source_binding_id == pin.source_binding_id,
                            Window.state.in_(_ACTIVE),
                        )
                        .limit(1)
                    )
                    is not None
                ):
                    raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_WINDOW_ALREADY_OPEN")
                return None
            if (
                row.owner_operator_id,
                row.source_binding_id,
                row.policy_revision_id,
                row.roster_run_id,
            ) != (
                pin.owner_operator_id,
                pin.source_binding_id,
                pin.policy_revision_id,
                pin.run_id,
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
        if self._plan(row).spec.inventory != pin.inventory:
            raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
        with self._sessions.begin() as session:
            require_current_completed_roster(session, pin, adapter_release_sha256=self._adapter)
            row = session.get(Window, window_key)
            if row is None:
                raise KakaoArchiveError(_INVALID)
            return _status(row)

    def _validate_membership(self, plan: PeriodicCollectionPlan) -> datetime:
        # Validate once at admission/replay, not once per room in the loop.
        pointer = plan.spec.inventory
        if (pointer.member_path, pointer.schema_ref, pointer.media_type) != (
            "inventory.json",
            CAPTURE_REF,
            "application/json",
        ):
            raise KakaoArchiveError(_INVALID)
        try:
            raw = self._artifacts.read_member(
                artifact_id=pointer.artifact_id,
                revision_id=pointer.artifact_revision_id,
                member_path=pointer.member_path,
                sha256=pointer.sha256,
                schema_ref=pointer.schema_ref,
                media_type=pointer.media_type,
                max_bytes=8 * 1024 * 1024,
            )
            doc = CaptureInventory.model_validate_json(raw)
            payload = doc.model_dump(mode="json")
            validate_capture_contract("inventory", payload)
            if (
                sha256_bytes(canonical_json_bytes(payload)) != pointer.sha256
                or not doc.inventory_complete
                or (doc.source_binding_id, doc.inventory_revision_id)
                != (plan.spec.source_binding_id, plan.spec.inventory_revision_id)
                or any(
                    scope.scope_id in {"MANUAL_SELECTED_ROOM", ROSTER_SELECTED_SCOPE}
                    for scope in doc.scopes
                )
                or any(room.identity_level != "stable_source_id" for room in doc.rooms)
                or tuple(room.room_id for room in doc.rooms)
                != tuple(cmd.room_id for cmd in plan.rooms)
            ):
                raise ValueError(_INVALID)
        except (OSError, ValueError):
            raise KakaoArchiveError(_INVALID) from None
        return doc.inventory_started_at

    def get_status(
        self, actor: ActorContext, *, binding_id: str, window_key: str
    ) -> PeriodicWindowStatus:
        with self._sessions.begin() as session:
            binding = self._operator(session, actor, binding_id, lock=False)
            row = session.get(Window, window_key)
            if row is None or (row.source_binding_id, row.owner_operator_id) != (
                binding_id,
                binding.owner_operator_id,
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
            return _status(row)

    def get_active_window(
        self, actor: ActorContext, binding_id: str
    ) -> PeriodicWindowStatus | None:
        """Owned active cursor only; no artifact materialization or scheduler side effects."""
        with self._sessions.begin() as session:
            binding = self._operator(session, actor, binding_id, lock=False)
            row = session.scalar(
                select(Window).where(
                    Window.source_binding_id == binding.source_binding_id,
                    Window.owner_operator_id == binding.owner_operator_id,
                    Window.state.in_((literal_column("'OPEN'"), literal_column("'AUTH_REQUIRED'"))),
                )
            )
            if row is None:
                return None
            self._owner(session, row, lock=False)
            return _status(row)

    def pending_for_stopped_profile(self, profile_id: str) -> str | None:
        """One indexed active window for the installed profile, never a browser claim."""
        with self._sessions.begin() as session:
            return session.scalar(
                select(Window.window_key)
                .join(Profile, Profile.source_binding_id == Window.source_binding_id)
                .join(Binding, Binding.source_binding_id == Window.source_binding_id)
                .where(
                    Profile.profile_id == profile_id,
                    Profile.mode == "STOPPED",
                    Profile.owner_operator_id == Window.owner_operator_id,
                    Binding.state != "RETIRED",
                    Binding.current_policy_revision_id == Window.policy_revision_id,
                    Window.adapter_release_sha256 == self._adapter,
                    # Keep the predicate visible to PostgreSQL's generic prepared plan.
                    Window.state == literal_column("'OPEN'"),
                )
                .limit(1)
            )

    def resume_after_manual_confirmation(
        self, actor: ActorContext, command: KakaoPeriodicResume, *, intake: KakaoRoomIntakeService
    ) -> PeriodicWindowStatus:
        """Use a newly accepted MANUAL capture; never log in, launch or replay old work."""
        command = KakaoPeriodicResume.model_validate(command.model_dump(mode="json"))
        digest = kakao_command_sha256(command)
        with self._sessions.begin() as session:
            binding = self._operator(session, actor, command.source_binding_id, lock=False)
            seed = _resume_window(session, binding, command, lock=False)
            if (prior := _resume_receipt(session, seed, command, digest)) is not None:
                return prior
            _require_paused(seed, command)
            self._owner(session, seed, lock=False)
        plan = self._plan(seed)
        evidence = intake.get_confirmation(
            actor, command.source_binding_id, idempotency_key=command.confirmation_idempotency_key
        )
        if (
            evidence is None
            or evidence.proof.confirmation.source_binding_id != command.source_binding_id
        ):
            raise KakaoArchiveError(_RESUME_UNVERIFIED)
        with self._sessions.begin() as session:
            binding = self._operator(session, actor, command.source_binding_id, lock=True)
            profile = session.scalar(
                select(Profile)
                .where(
                    Profile.profile_id == evidence.proof.profile_id,
                    Profile.source_binding_id == binding.source_binding_id,
                    Profile.owner_operator_id == binding.owner_operator_id,
                )
                .with_for_update()
            )
            row = _resume_window(session, binding, command, lock=True)
            if (prior := _resume_receipt(session, row, command, digest)) is not None:
                return prior
            _require_paused(row, command)
            self._owner(session, row, lock=False)
            _validate_pins(session, binding, plan, _pointer(row))
            now = datetime.now(UTC)
            failed_id, lease_id = _require_resume_proof(
                session, actor, row, plan, profile, evidence, now=now
            )
            pointer = evidence.evidence
            session.add(
                Resume(
                    window_key=row.window_key,
                    expected_window_version=row.resource_version,
                    owner_operator_id=row.owner_operator_id,
                    source_binding_id=row.source_binding_id,
                    failed_run_id=failed_id,
                    manual_lease_id=lease_id,
                    observation_artifact_id=pointer.artifact_id,
                    observation_artifact_revision_id=pointer.artifact_revision_id,
                    observation_sha256=pointer.sha256,
                    request_sha256=digest,
                    ordinal=row.next_ordinal,
                    recovery_number=row.recovery_number + 1,
                    unresolved_rooms=row.unresolved_rooms,
                    accepted_at=now,
                )
            )
            # A receipt must exist before the DB permits the cursor update.
            session.flush()
            row.state, row.updated_at = "OPEN", now
            row.recovery_number += 1
            row.resource_version += 1
            session.flush()
            return _status(row)

    def _plan(self, row: Window) -> PeriodicCollectionPlan:
        pointer = _pointer(row)
        cached = self._loaded
        if cached is not None and cached[0] == pointer:
            plan = cached[1]
        else:

            def authorize() -> None:
                with self._sessions.begin() as session:
                    self._owner(session, row, lock=False)

            plan = read_periodic_plan(
                pointer,
                expected_binding_id=row.source_binding_id,
                expected_window_key=row.window_key,
                artifacts=self._artifacts,
                authorize=authorize,
            )
            self._loaded = pointer, plan
        if (
            plan.window_key,
            plan.spec.source_binding_id,
            plan.spec.policy_revision_id,
            plan.spec.policy_sha256,
            len(plan.rooms),
        ) != (
            row.window_key,
            row.source_binding_id,
            row.policy_revision_id,
            row.policy_sha256,
            row.room_count,
        ):
            raise KakaoArchiveError(_INVALID)
        return plan

    def _capability_pin(
        self, session: Session, row: Window, command: KakaoRoomCollectionCreate
    ) -> ArtifactMemberPointer:
        read_owned_kakao_room_scope(
            session, row.owner_operator_id, row.source_binding_id, command.room_id, lock=False
        )
        return read_kakao_collection_capability_pin(
            session,
            owner=row.owner_operator_id,
            binding_id=row.source_binding_id,
            room_id=command.room_id,
            capability_revision_id=command.capability_revision_id,
            adapter_sha256=self._adapter,
            origin="PERIODIC",
        )

    def advance(self, window_key: str) -> WindowProgress:
        """Perform at most one durable change, with no browser or storage effect in the lock."""
        with self._sessions.begin() as session:
            seed = session.get(Window, window_key)
            if seed is None:
                raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
            self._owner(session, seed, lock=False)
            if seed.state != "OPEN":
                return cast(WindowProgress, seed.state)
            child = _current_run(session, seed)
            if child is not None and (child.state not in _FINISHED or child.current_browser_run_id):
                return "WAITING"

        plan = self._plan(seed)
        command = plan.rooms[seed.next_ordinal]
        pin = None
        if child is None:
            with self._sessions.begin() as session:
                self._owner(session, seed, lock=False)
                pin = self._capability_pin(session, seed, command)
            resolved = self._collections.capabilities.read_pinned_collection_room(
                pin,
                owner=seed.owner_operator_id,
                binding=seed.source_binding_id,
                room=command.room_id,
                revision=command.capability_revision_id,
            )
            if isinstance(resolved, PinnedRosterRoomInput) and (
                resolved.verification.inventory,
                resolved.verification.inventory_revision_id,
            ) != (plan.spec.inventory, plan.spec.inventory_revision_id):
                raise KakaoArchiveError(_INVALID)

        with self._sessions.begin() as session:
            binding = self._owner(session, seed, lock=True)
            row = session.scalar(
                select(Window).where(Window.window_key == window_key).with_for_update()
            )
            assert row is not None  # Accepted rows cannot be deleted.
            if (row.resource_version, row.state) != (seed.resource_version, "OPEN"):
                return "WAITING"
            _validate_pins(session, binding, plan, _pointer(row))
            key = plan.room_key(row.next_ordinal, recovery_number=row.recovery_number)
            run = _current_run(session, row)
            if run is not None:
                return self._observe(session, row, plan, command, key, run)
            if pin is None or self._capability_pin(session, row, command) != pin:
                raise KakaoArchiveError(_INVALID)
            try:
                receipt = self._collections.enqueue_authorized_room(
                    session, binding, command, idempotency_key=key
                )
            except KakaoArchiveError as error:
                if error.code == _PENDING_ROOM:
                    return "WAITING"
                raise
            if receipt.replayed:
                # The link and the actual intent always commit together.
                raise KakaoArchiveError(_INVALID)
            session.add(
                Link(
                    window_key=window_key,
                    ordinal=row.next_ordinal,
                    recovery_number=row.recovery_number,
                    owner_operator_id=row.owner_operator_id,
                    source_binding_id=row.source_binding_id,
                    run_id=receipt.run_id,
                )
            )
            session.flush()
            return "ROOM_QUEUED"

    @staticmethod
    def _observe(
        session: Session,
        row: Window,
        plan: PeriodicCollectionPlan,
        command: KakaoRoomCollectionCreate,
        key: str,
        run: Run,
    ) -> WindowProgress:
        if (run.idempotency_key, run.request_sha256, run.adapter_release_sha256) != (
            key,
            kakao_command_sha256(command),
            row.adapter_release_sha256,
        ):
            raise KakaoArchiveError(_INVALID)
        if run.state not in _FINISHED or run.current_browser_run_id:
            return "WAITING"
        if collection_login_required(session, run):
            row.state = "AUTH_REQUIRED"
            progress: WindowProgress = "AUTH_REQUIRED"
        else:
            outcome = _FINISHED[run.state]
            checkpoint = PeriodicCheckpoint(
                plan.plan_sha256, row.next_ordinal, row.unresolved_rooms
            )
            following = checkpoint.observe(
                plan,
                ordinal=row.next_ordinal,
                key=key,
                outcome=outcome,
                recovery_number=row.recovery_number,
            )
            row.next_ordinal, row.unresolved_rooms = (
                following.next_ordinal,
                following.unresolved_rooms,
            )
            if row.next_ordinal < row.room_count:
                progress = "ADVANCED"
            else:
                row.state = progress = "PARTIAL" if row.unresolved_rooms else "COMPLETED"
        row.resource_version += 1
        row.updated_at = datetime.now(UTC)
        session.flush()
        return progress


_FINISHED: dict[str, Literal["COMPLETED", "PARTIAL", "FAILED"]] = {
    "COMPLETED": "COMPLETED",
    "PARTIAL": "PARTIAL",
    "FAILED": "FAILED",
    "CANCELLED": "FAILED",
}
