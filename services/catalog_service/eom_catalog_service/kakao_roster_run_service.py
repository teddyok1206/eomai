"""Own the approved, durable inventory operation before and after the browser lifetime."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, cast
from uuid import UUID, uuid4, uuid5

from eom_catalog_contracts.kakao_archive_binding import KakaoCollectionPolicyRevision
from eom_catalog_contracts.kakao_room_intake import manual_channel_identity_sha256
from eom_catalog_contracts.kakao_roster_coverage import KakaoRosterCoverageApproval
from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.auto_inventory_command import (
    MAX_INVENTORY_COMMAND_AGE,
    AutoInventoryCommand,
)
from eom_kakao_archive_contracts.capture import (
    ROSTER_SELECTED_SCOPE,
    CaptureCapability,
    CaptureCommand,
    CaptureInventory,
    CaptureResult,
    validate_capture_contract,
    validate_capture_result,
)
from eom_kakao_archive_contracts.execution import WorkerExecution
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.render import LocalMember
from eom_kakao_archive_contracts.room_inventory_observation import (
    MAX_ROSTER_OBSERVATION_BYTES,
    ROSTER_OBSERVATION_FILE,
    ROSTER_OBSERVATION_REF,
)
from eom_operator_identity import ActorContext, PermissionKey
from eom_orchestrator.database import build_session_factory
from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import BaseModel
from sqlalchemy import Engine, literal_column, select
from sqlalchemy.orm import Session

from .artifacts import CatalogArtifactService
from .kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_actor,
    authorize_kakao_binding_scope,
)
from .kakao_archive_commands import validate_kakao_idempotency_key
from .kakao_archive_models import KakaoChannelBindingRecord, KakaoCollectionPolicyRevisionRecord
from .kakao_archive_service import kakao_policy_revision_view
from .kakao_collection_browser_models import KakaoCollectionBrowserRecord as Browser
from .kakao_manual_models import KakaoProfileRuntimeRecord as Profile
from .kakao_periodic_models import KakaoPeriodicWindowRecord as Window
from .kakao_periodic_plan import ROSTER_DUE_KEY_PREFIX, RosterDueWindow, roster_due_window
from .kakao_roster_inventory import (
    ROSTER_INVENTORY_ARTIFACT_TYPE,
    ROSTER_INVENTORY_MEMBER,
    ReconciledRoster,
    reconcile_roster_observation,
)
from .kakao_roster_inventory_publication import PublishedRosterInventory
from .kakao_roster_run_authorization import (
    CompletedRosterPin,
    RosterExecutionPrincipal,
    ScheduledRosterActivation,
    ScheduledRosterExecution,
    authorize_installed_roster_activation,
    authorize_kakao_roster_preparation,
    authorize_scheduled_roster_execution,
    completed_roster_pin,
    matches_scheduled_roster,
    pinned_roster_due_window,
    require_current_completed_roster,
    roster_approval_pointer,
    roster_inventory_pointer,
    validate_roster_approval_metadata,
)
from .kakao_roster_run_models import KakaoRosterRunRecord as Run
from .kakao_source_pointers import (
    resolve_optional_kakao_json_sibling,
    validate_source_pointer_metadata,
)

type RosterRunState = Literal["QUEUED", "COMPLETED", "AUTH_REQUIRED", "FAILED"]
_INVALID = "KAKAO_ARCHIVE_ROSTER_APPROVAL_INVALID"
_REPLAY = "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT"
_FENCE = "KAKAO_ARCHIVE_COLLECTION_FENCE_STALE"
_RESULT_INVALID = "KAKAO_ARCHIVE_ROSTER_RESULT_INVALID"
_NAMESPACE = UUID("af937a4d-04ba-4199-8dd8-668c2a35f854")


@dataclass(frozen=True, slots=True)
class RosterRunStatus:
    run_id: str
    state: RosterRunState
    inventory: ArtifactMemberPointer | None


@dataclass(frozen=True, slots=True)
class ScheduledRosterCheckpoint:
    run_id: str
    browser_id: str | None
    deadline: datetime
    matches_activation: bool


@dataclass(frozen=True, slots=True)
class PreparedRosterRun:
    request: AutoInventoryCommand = field(repr=False)
    fence: ProfileFence
    coverage: CaptureCapability = field(repr=False)
    approval: ArtifactMemberPointer
    binding_version: int


@dataclass(frozen=True, slots=True)
class CompletedRosterRun:
    pin: CompletedRosterPin
    policy: KakaoCollectionPolicyRevision
    coverage: CaptureCapability = field(repr=False)
    roster: ReconciledRoster = field(repr=False)
    published: PublishedRosterInventory = field(repr=False)


def _id(prefix: str, run_id: str) -> str:
    return f"{prefix}_{uuid5(_NAMESPACE, prefix + ':' + run_id).hex}"


def _status(row: Run) -> RosterRunStatus:
    inventory = roster_inventory_pointer(row) if row.state == "COMPLETED" else None
    return RosterRunStatus(row.run_id, cast(RosterRunState, row.state), inventory)


def _outcome(
    prepared: PreparedRosterRun,
    result: PublishedRosterInventory | CaptureResult | Literal["FAILED"],
) -> tuple[Literal["COMPLETED", "AUTH_REQUIRED", "FAILED"], ArtifactMemberPointer | None]:
    command = prepared.request.command
    try:
        if isinstance(result, PublishedRosterInventory):
            inventory = result.inventory
            body = inventory.model_dump(mode="json")
            validate_capture_contract("inventory", body)
            if (
                not inventory.inventory_complete
                or (
                    inventory.execution,
                    inventory.run_id,
                    inventory.source_binding_id,
                    inventory.inventory_revision_id,
                )
                != (
                    command.execution,
                    command.run_id,
                    command.source_binding_id,
                    command.inventory_revision_id,
                )
                or {scope.scope_id for scope in inventory.scopes}
                != set(command.requested_scope_ids)
                or inventory.reconciliation_pass_at is None
                or not command.issued_at
                <= inventory.inventory_started_at
                <= inventory.reconciliation_pass_at
                < prepared.request.expires_at
                or result.pointer.sha256 != sha256_bytes(canonical_json_bytes(body))
            ):
                raise ValueError
            return "COMPLETED", result.pointer
        if isinstance(result, CaptureResult):
            validate_capture_result(
                command,
                result,
                None,
                capability=prepared.coverage,
                current_fence=prepared.fence.fence_epoch,
            )
            if (result.status, result.error_code, result.report) != (
                "FAILED",
                "AUTH_REQUIRED",
                None,
            ):
                raise ValueError
            return "AUTH_REQUIRED", None
        if result == "FAILED":
            return "FAILED", None
    except ValueError:
        raise KakaoArchiveError(_RESULT_INVALID) from None
    raise KakaoArchiveError(_RESULT_INVALID)


class KakaoRosterRunService:
    def __init__(
        self,
        engine: Engine,
        *,
        artifacts: CatalogArtifactService,
        profile_id: str,
        adapter_release_sha256: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = build_session_factory(engine)
        self._artifacts = artifacts
        self.profile_id, self.adapter_sha256, self._clock = (
            profile_id,
            adapter_release_sha256,
            clock,
        )

    def _read[T: BaseModel](self, pointer: ArtifactMemberPointer, model: type[T]) -> tuple[T, int]:
        try:
            data = self._artifacts.read_member(
                artifact_id=pointer.artifact_id,
                revision_id=pointer.artifact_revision_id,
                member_path=pointer.member_path,
                sha256=pointer.sha256,
                schema_ref=pointer.schema_ref,
                media_type="application/json",
                max_bytes=32 * 1024,
            )
            value = model.model_validate_json(data)
            if canonical_json_bytes(value.model_dump(mode="json")) != data:
                raise ValueError
            return value, len(data)
        except (OSError, ValueError):
            raise KakaoArchiveError(_INVALID) from None

    def _coverage(
        self, pointer: ArtifactMemberPointer, *, owner: str, binding: str
    ) -> tuple[KakaoRosterCoverageApproval, CaptureCapability, int]:
        approval, _ = self._read(pointer, KakaoRosterCoverageApproval)
        body = ArtifactMemberPointer(
            artifact_id=pointer.artifact_id,
            artifact_revision_id=pointer.artifact_revision_id,
            member_path="capability.json",
            schema_ref=CAPTURE_REF,
            media_type="application/json",
            sha256=approval.capability_sha256,
        )
        capability, length = self._read(body, CaptureCapability)
        validate_capture_contract("capability", capability.model_dump(mode="json"))
        if (
            (
                approval.approved_by,
                approval.source_binding_id,
                approval.profile_id,
                approval.adapter_release_sha256,
            )
            != (owner, binding, self.profile_id, self.adapter_sha256)
            or (
                capability.source_binding_id,
                capability.capability_revision_id,
                capability.adapter_release_sha256,
            )
            != (
                binding,
                approval.capability_revision_id,
                self.adapter_sha256,
            )
            or not capability.channel_verified
            or capability.room_identity != "stable_source_id"
            or not capability.visible_scope_ids
            or {"MANUAL_SELECTED_ROOM", ROSTER_SELECTED_SCOPE}.intersection(
                capability.visible_scope_ids
            )
            or not capability.observed_at <= approval.approved_at <= self._clock()
        ):
            raise KakaoArchiveError(_INVALID)
        return approval, capability, length

    @staticmethod
    def _actor(session: Session, actor: ActorContext) -> str:
        return authorize_kakao_actor(
            session,
            actor,
            PermissionKey.KAKAO_ARCHIVE_COLLECT,
            now=datetime.now(UTC),
            admin_only=True,
        )

    def accept(
        self,
        actor: ActorContext,
        *,
        binding_id: str,
        expected_binding_version: int,
        approval: ArtifactMemberPointer,
        idempotency_key: str,
    ) -> RosterRunStatus:
        """Trusted Catalog ingress only; an arbitrary capability cannot authorize a scan."""
        key = validate_kakao_idempotency_key(idempotency_key)
        if key.startswith(ROSTER_DUE_KEY_PREFIX):
            raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
        with self._sessions.begin() as session:
            owner = self._actor(session, actor)
            authorize_kakao_binding_scope(
                session,
                actor,
                binding_id,
                PermissionKey.KAKAO_ARCHIVE_READ,
                lock=False,
            )
            validate_roster_approval_metadata(session, approval)
        verified, _, _ = self._coverage(approval, owner=owner, binding=binding_id)
        channel = manual_channel_identity_sha256(verified.channel_key)
        with self._sessions.begin() as session:
            self._actor(session, actor)
            current, binding = authorize_kakao_binding_scope(
                session,
                actor,
                binding_id,
                PermissionKey.KAKAO_ARCHIVE_READ,
                lock=True,
            )
            if current != owner:
                raise KakaoArchiveError(_INVALID)
            replay = session.scalar(
                select(Run).where(
                    Run.source_binding_id == binding_id,
                    Run.request_key == key,
                )
            )
            if replay is not None:
                if (replay.binding_version, roster_approval_pointer(replay)) != (
                    expected_binding_version,
                    approval,
                ):
                    raise KakaoArchiveError(_REPLAY)
                return _status(replay)
            if binding.resource_version != expected_binding_version:
                raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
            if (
                session.scalar(
                    select(Run.run_id).where(
                        Run.source_binding_id == binding_id,
                        Run.state == "QUEUED",
                    )
                )
                is not None
            ):
                raise KakaoArchiveError("KAKAO_ARCHIVE_ROSTER_ALREADY_PENDING")
            policy = session.get(
                KakaoCollectionPolicyRevisionRecord, binding.current_policy_revision_id
            )
            if policy is None:
                raise KakaoArchiveError(_INVALID)
            return self._insert_roster(
                session,
                binding,
                policy,
                approval,
                key=key,
                channel=channel,
                at=self._clock(),
            )

    def _insert_roster(
        self,
        session: Session,
        binding: KakaoChannelBindingRecord,
        policy: KakaoCollectionPolicyRevisionRecord,
        approval: ArtifactMemberPointer,
        *,
        key: str,
        channel: str,
        at: datetime,
        slot: RosterDueWindow | None = None,
    ) -> RosterRunStatus:
        row = Run(
            run_id="kakaorun_" + uuid4().hex,
            owner_operator_id=binding.owner_operator_id,
            source_binding_id=binding.source_binding_id,
            request_key=key,
            binding_version=binding.resource_version,
            policy_revision_id=policy.policy_revision_id,
            policy_sha256=policy.sha256,
            adapter_release_sha256=self.adapter_sha256,
            channel_sha256=channel,
            approval_artifact_id=approval.artifact_id,
            approval_artifact_revision_id=approval.artifact_revision_id,
            approval_sha256=approval.sha256,
            state="QUEUED",
            created_at=at,
            due_window_started_at=slot.starts_at if slot is not None else None,
        )
        authorize_kakao_roster_preparation(session, row, adapter_release_sha256=self.adapter_sha256)
        session.add(row)
        session.flush()
        return _status(row)

    def _is_installed_run(self, row: Run, activation: ScheduledRosterActivation) -> bool:
        return matches_scheduled_roster(
            row,
            ScheduledRosterExecution(activation, row.run_id, self.adapter_sha256),
        )

    def _due_selection(
        self,
        session: Session,
        activation: ScheduledRosterActivation,
        binding: KakaoChannelBindingRecord,
        policy: KakaoCollectionPolicyRevisionRecord,
        now: datetime,
    ) -> RosterDueWindow | RosterRunStatus | None:
        pending = session.scalar(
            select(Run).where(
                Run.source_binding_id == binding.source_binding_id,
                Run.state == literal_column("'QUEUED'"),
            )
        )
        if pending is not None:
            return _status(pending) if self._is_installed_run(pending, activation) else None
        slot = roster_due_window(
            binding.source_binding_id,
            policy.policy_revision_id,
            policy.interval_minutes,
            now,
        )
        prior = session.scalar(
            select(Run).where(
                Run.source_binding_id == binding.source_binding_id,
                Run.request_key == slot.key,
            )
        )
        if prior is not None:
            return _status(prior) if self._is_installed_run(prior, activation) else None
        # An explicit new, verified approval is needed after provider login refusal.
        auth_required = session.scalar(
            select(Run)
            .where(
                Run.source_binding_id == binding.source_binding_id,
                Run.state == literal_column("'AUTH_REQUIRED'"),
                Run.due_window_started_at.is_not(None),
                Run.approval_artifact_id == activation.approval.artifact_id,
                Run.approval_artifact_revision_id == activation.approval.artifact_revision_id,
                Run.approval_sha256 == activation.approval.sha256,
            )
            .order_by(Run.finished_at.desc())
            .limit(1)
        )
        if auth_required is not None:
            return _status(auth_required)
        if now + MAX_INVENTORY_COMMAND_AGE >= slot.ends_at or now < policy.created_at:
            return None
        profile = session.get(Profile, "primary", populate_existing=True)
        if profile is None or (
            profile.mode,
            profile.profile_id,
            profile.source_binding_id,
            profile.owner_operator_id,
        ) != ("STOPPED", self.profile_id, binding.source_binding_id, binding.owner_operator_id):
            return None
        active_window = (
            select(Window.window_key)
            .where(
                Window.source_binding_id == binding.source_binding_id,
                Window.state.in_(("OPEN", "AUTH_REQUIRED")),
            )
            .exists()
        )
        unpromoted = (
            select(Run.run_id)
            .where(
                Run.source_binding_id == binding.source_binding_id,
                Run.state == "COMPLETED",
                Run.policy_revision_id == policy.policy_revision_id,
                Run.adapter_release_sha256 == self.adapter_sha256,
                ~select(Window.window_key).where(Window.roster_run_id == Run.run_id).exists(),
            )
            .exists()
        )
        if session.scalar(select(active_window | unpromoted)):
            return None
        return slot

    def accept_due(self, activation: ScheduledRosterActivation) -> RosterRunStatus | None:
        """Installed entry: reserve at most once, with no site or HTTP session."""
        with self._sessions.begin() as session:
            binding, policy = authorize_installed_roster_activation(session, activation, lock=False)
            candidate = self._due_selection(session, activation, binding, policy, self._clock())
            owner = binding.owner_operator_id
        if not isinstance(candidate, RosterDueWindow):
            return candidate
        verified, _, _ = self._coverage(
            activation.approval,
            owner=owner,
            binding=activation.source_binding_id,
        )
        channel = manual_channel_identity_sha256(verified.channel_key)
        with self._sessions.begin() as session:
            binding, policy = authorize_installed_roster_activation(session, activation, lock=True)
            if binding.owner_operator_id != owner:
                raise KakaoArchiveError(_INVALID)
            now = self._clock()
            selected = self._due_selection(session, activation, binding, policy, now)
            if not isinstance(selected, RosterDueWindow):
                return selected
            if selected != candidate:
                return None  # Another tick must observe the new UTC slot.
            return self._insert_roster(
                session,
                binding,
                policy,
                activation.approval,
                key=selected.key,
                channel=channel,
                at=now,
                slot=selected,
            )

    def expire_unstarted_due(
        self,
        activation: ScheduledRosterActivation,
        run_id: str,
    ) -> RosterRunStatus | None:
        """No capture authority: a timed-out reservation only if no browser was ever assigned."""
        with self._sessions.begin() as session:
            binding = session.scalar(
                select(KakaoChannelBindingRecord)
                .where(
                    KakaoChannelBindingRecord.source_binding_id == activation.source_binding_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            row = session.get(Run, run_id, with_for_update=True, populate_existing=True)
            if binding is None or row is None or not self._is_installed_run(row, activation):
                raise KakaoArchiveError(_FENCE)
            if row.state != "QUEUED":
                return _status(row)
            slot = pinned_roster_due_window(session, row)
            assert slot is not None
            now = self._clock()
            if (
                now < slot.ends_at
                or session.scalar(
                    select(Browser.browser_run_id).where(
                        Browser.roster_run_id == run_id,
                    )
                )
                is not None
            ):
                return None
            row.state, row.finished_at = "FAILED", now
            session.flush()
            return _status(row)

    def pending_scheduled(
        self,
        activation: ScheduledRosterActivation,
    ) -> ScheduledRosterCheckpoint | None:
        """Exact cleanup/recovery identity; no ability to start a browser or read source."""
        with self._sessions.begin() as session:
            row = session.scalar(
                select(Run).where(
                    Run.source_binding_id == activation.source_binding_id,
                    Run.state == literal_column("'QUEUED'"),
                    Run.due_window_started_at.is_not(None),
                )
            )
            if row is None:
                return None
            slot = pinned_roster_due_window(session, row)
            assert slot is not None
            browser = session.scalar(select(Browser).where(Browser.roster_run_id == row.run_id))
            if browser is not None and browser.profile_id != self.profile_id:
                raise KakaoArchiveError(_FENCE)
            deadline = (
                slot.ends_at
                if browser is None
                else min(
                    slot.ends_at,
                    browser.created_at + MAX_INVENTORY_COMMAND_AGE,
                )
            )
            return ScheduledRosterCheckpoint(
                row.run_id,
                None if browser is None else browser.browser_run_id,
                deadline,
                self._is_installed_run(row, activation),
            )

    def finish_unavailable_due(
        self,
        activation: ScheduledRosterActivation,
        run_id: str,
    ) -> RosterRunStatus | None:
        """Release a stale reservation without claiming a successful capture or closure."""
        with self._sessions.begin() as session:
            binding = session.scalar(
                select(KakaoChannelBindingRecord)
                .where(
                    KakaoChannelBindingRecord.source_binding_id == activation.source_binding_id,
                )
                .with_for_update()
            )
            row = session.get(Run, run_id, with_for_update=True, populate_existing=True)
            if (
                binding is None
                or row is None
                or row.due_window_started_at is None
                or (row.source_binding_id, row.owner_operator_id)
                != (binding.source_binding_id, binding.owner_operator_id)
            ):
                raise KakaoArchiveError(_FENCE)
            if row.state != "QUEUED":
                return _status(row)
            if self._is_installed_run(row, activation):
                try:
                    authorize_scheduled_roster_execution(
                        session,
                        ScheduledRosterExecution(activation, run_id, self.adapter_sha256),
                        lock=False,
                        require_queued=True,
                    )
                except KakaoArchiveError:
                    pass
                else:
                    return None  # A still-authorized owner must decide from original output.
            browser = session.scalar(select(Browser).where(Browser.roster_run_id == run_id))
            if browser is not None and (
                browser.profile_id != self.profile_id or browser.phase != "CLOSED"
            ):
                return None
            row.state, row.finished_at = "FAILED", self._clock()
            session.flush()
            return _status(row)

    def status(self, actor: RosterExecutionPrincipal, run_id: str) -> RosterRunStatus:
        with self._sessions.begin() as session:
            if isinstance(actor, ScheduledRosterExecution):
                if (actor.run_id, actor.adapter_release_sha256) != (run_id, self.adapter_sha256):
                    raise KakaoArchiveError(_FENCE)
                row, _ = authorize_scheduled_roster_execution(
                    session,
                    actor,
                    lock=False,
                    require_queued=False,
                )
            else:
                owner = self._actor(session, actor)
                selected = session.get(Run, run_id)
                if selected is None or selected.owner_operator_id != owner:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
                row = selected
                authorize_kakao_binding_scope(
                    session,
                    actor,
                    row.source_binding_id,
                    PermissionKey.KAKAO_ARCHIVE_READ,
                    lock=False,
                )
            result = _status(row)
            if result.inventory is not None:
                validate_source_pointer_metadata(session, result.inventory)
            return result

    def next_completed_promotion(self) -> str | None:
        """Discover existing work only; this query never grants authority or starts a scan."""
        with self._sessions.begin() as session:
            return session.scalar(
                select(Run.run_id)
                .join(Profile, Profile.source_binding_id == Run.source_binding_id)
                .join(
                    KakaoChannelBindingRecord,
                    KakaoChannelBindingRecord.source_binding_id == Run.source_binding_id,
                )
                .where(
                    Profile.slot_key == "primary",
                    Profile.profile_id == self.profile_id,
                    Profile.mode == "STOPPED",
                    Profile.owner_operator_id == Run.owner_operator_id,
                    KakaoChannelBindingRecord.state != "RETIRED",
                    KakaoChannelBindingRecord.current_policy_revision_id == Run.policy_revision_id,
                    KakaoChannelBindingRecord.resource_version == Run.binding_version,
                    Run.adapter_release_sha256 == self.adapter_sha256,
                    Run.state == "COMPLETED",
                    ~select(Window.window_key).where(Window.roster_run_id == Run.run_id).exists(),
                    ~select(Window.window_key)
                    .where(
                        Window.source_binding_id == Run.source_binding_id,
                        Window.state.in_(("OPEN", "AUTH_REQUIRED")),
                    )
                    .exists(),
                )
                .order_by(Run.created_at, Run.run_id)
                .limit(1)
            )

    def _proof(
        self,
        session: Session,
        run_id: str,
        browser_id: str,
        phase: Literal["RUNNING", "CLOSED"],
    ) -> tuple[Run, Browser, ArtifactMemberPointer]:
        row, browser = session.get(Run, run_id), session.get(Browser, browser_id)
        if row is None or browser is None or browser.roster_run_id != run_id:
            raise KakaoArchiveError(_FENCE)
        pointer = authorize_kakao_roster_preparation(
            session,
            row,
            adapter_release_sha256=self.adapter_sha256,
        )
        if browser.phase != phase or browser.profile_id != self.profile_id:
            raise KakaoArchiveError(_FENCE)
        if phase == "RUNNING":
            profile = session.get(Profile, "primary")
            if profile is None or (
                profile.mode,
                profile.profile_id,
                profile.source_binding_id,
                profile.owner_operator_id,
                profile.current_collection_browser_run_id,
                profile.fence_epoch,
            ) != (
                "AUTO",
                browser.profile_id,
                row.source_binding_id,
                row.owner_operator_id,
                browser_id,
                browser.fence_epoch,
            ):
                raise KakaoArchiveError(_FENCE)
        return row, browser, pointer

    def prepare(
        self,
        run_id: str,
        browser_id: str,
        *,
        phase: Literal["RUNNING", "CLOSED"],
    ) -> PreparedRosterRun:
        """Rebuild identical command bytes from the stored parent and exact browser epoch."""
        with self._sessions.begin() as session:
            row, browser, pointer = self._proof(session, run_id, browser_id, phase)
            slot = pinned_roster_due_window(session, row)
        return self._rebuild(row, browser, pointer, slot)

    def _rebuild(
        self,
        row: Run,
        browser: Browser,
        pointer: ArtifactMemberPointer,
        slot: RosterDueWindow | None,
    ) -> PreparedRosterRun:
        run_id = row.run_id
        approval, coverage, size = self._coverage(
            pointer,
            owner=row.owner_operator_id,
            binding=row.source_binding_id,
        )
        if manual_channel_identity_sha256(approval.channel_key) != row.channel_sha256:
            raise KakaoArchiveError(_INVALID)
        expires_at = browser.created_at + MAX_INVENTORY_COMMAND_AGE
        if slot is not None:
            if not slot.starts_at <= browser.created_at < slot.ends_at:
                raise KakaoArchiveError(_FENCE)
            expires_at = min(expires_at, slot.ends_at)
        fence = ProfileFence(
            schema_version="kakao-profile-fence/1.0",
            mode="AUTO",
            profile_id=browser.profile_id,
            fence_epoch=browser.fence_epoch,
            browser_run_id=browser.browser_run_id,
        )
        command = CaptureCommand(
            execution=WorkerExecution(
                command_id=_id("kakaocommand", run_id),
                task_id=_id("kakaotask", run_id),
                attempt_id=_id("kakaoattempt", run_id),
                attempt_number=1,
                fence=browser.fence_epoch,
            ),
            run_id=run_id,
            source_binding_id=row.source_binding_id,
            profile_id=browser.profile_id,
            browser_run_id=browser.browser_run_id,
            issued_at=browser.created_at,
            adapter_release_sha256=self.adapter_sha256,
            operation="INVENTORY",
            capability_revision_id=coverage.capability_revision_id,
            capability=LocalMember(
                relative_path="inputs/capability.json",
                media_type="application/json",
                sha256=approval.capability_sha256,
                size_bytes=size,
            ),
            requested_scope_ids=coverage.visible_scope_ids,
            inventory_revision_id=_id("kakaoinventoryrev", run_id),
            inventory=None,
            room_id=None,
            snapshot_revision_id=None,
            normalization_revision_id=None,
        )
        return PreparedRosterRun(
            AutoInventoryCommand(
                command=command,
                space_key=approval.space_key,
                channel_key=approval.channel_key,
                expires_at=expires_at,
            ),
            fence,
            coverage,
            pointer,
            row.binding_version,
        )

    def load_completed(self, run_id: str) -> CompletedRosterRun:
        """Recover the original approved source for trusted Catalog promotion."""
        with self._sessions.begin() as session:
            row = session.get(Run, run_id)
            if row is None or row.state != "COMPLETED" or row.finished_at is None:
                raise KakaoArchiveError(_RESULT_INVALID)
            pin, _, policy, approval = completed_roster_pin(
                session,
                row,
                adapter_release_sha256=self.adapter_sha256,
            )
            browser = session.scalar(select(Browser).where(Browser.roster_run_id == run_id))
            if (
                browser is None
                or browser.profile_id != self.profile_id
                or browser.phase != "CLOSED"
                or browser.close_kind != "STOPPED"
                or browser.closed_at is None
                or browser.closed_at > row.finished_at
            ):
                raise KakaoArchiveError(_FENCE)
            observation = resolve_optional_kakao_json_sibling(
                session,
                pin.inventory,
                member_path=ROSTER_OBSERVATION_FILE,
                schema_ref=ROSTER_OBSERVATION_REF,
            )
            if observation is None:
                raise KakaoArchiveError(_RESULT_INVALID)
            policy_view = kakao_policy_revision_view(policy)
            slot = pinned_roster_due_window(session, row)
        original = self._rebuild(row, browser, approval, slot)
        request = original.request
        try:
            inv_raw = self._read_roster_member(pin.inventory, 8 * 1024 * 1024)
            inventory = CaptureInventory.model_validate_json(inv_raw)
            published = PublishedRosterInventory(inventory, pin.inventory)
            _outcome(original, published)
            roster = reconcile_roster_observation(
                self._read_roster_member(observation, MAX_ROSTER_OBSERVATION_BYTES),
                command=request.command,
                capability=original.coverage,
                fence=original.fence,
                channel_key=request.channel_key,
                space_key=request.space_key,
                now=self._clock(),
            )
            if roster.confirmed_at >= request.expires_at:
                raise ValueError
        except (OSError, ValueError):
            raise KakaoArchiveError(_RESULT_INVALID) from None
        self.assert_completed(pin)
        return CompletedRosterRun(pin, policy_view, original.coverage, roster, published)

    def _read_roster_member(self, pointer: ArtifactMemberPointer, maximum: int) -> bytes:
        return self._artifacts.read_member(
            artifact_id=pointer.artifact_id,
            revision_id=pointer.artifact_revision_id,
            member_path=pointer.member_path,
            sha256=pointer.sha256,
            schema_ref=pointer.schema_ref,
            media_type=pointer.media_type,
            max_bytes=maximum,
        )

    def assert_completed(self, pin: CompletedRosterPin) -> None:
        with self._sessions.begin() as session:
            require_current_completed_roster(
                session, pin, adapter_release_sha256=self.adapter_sha256
            )

    def _recheck(
        self,
        session: Session,
        prepared: PreparedRosterRun,
        phase: Literal["RUNNING", "CLOSED"],
    ) -> Browser:
        command = prepared.request.command
        row, browser, pointer = self._proof(session, command.run_id, command.browser_run_id, phase)
        if (
            browser.fence_epoch,
            browser.created_at,
            pointer,
            row.binding_version,
            row.source_binding_id,
            row.channel_sha256,
        ) != (
            prepared.fence.fence_epoch,
            command.issued_at,
            prepared.approval,
            prepared.binding_version,
            command.source_binding_id,
            manual_channel_identity_sha256(prepared.request.channel_key),
        ):
            raise KakaoArchiveError(_FENCE)
        return browser

    def assert_current(
        self,
        prepared: PreparedRosterRun,
        *,
        phase: Literal["RUNNING", "CLOSED"],
    ) -> None:
        with self._sessions.begin() as session:
            self._recheck(session, prepared, phase)

    def finish(
        self,
        actor: RosterExecutionPrincipal,
        prepared: PreparedRosterRun,
        result: PublishedRosterInventory | CaptureResult | Literal["FAILED"],
    ) -> RosterRunStatus:
        command = prepared.request.command
        outcome, inventory = _outcome(prepared, result)
        with self._sessions.begin() as session:
            if isinstance(actor, ScheduledRosterExecution):
                if (actor.run_id, actor.adapter_release_sha256) != (
                    command.run_id,
                    self.adapter_sha256,
                ):
                    raise KakaoArchiveError(_FENCE)
                scheduled, _ = authorize_scheduled_roster_execution(
                    session,
                    actor,
                    lock=True,
                    require_queued=False,
                )
                owner = scheduled.owner_operator_id
            else:
                owner = self._actor(session, actor)
                authorize_kakao_binding_scope(
                    session,
                    actor,
                    command.source_binding_id,
                    PermissionKey.KAKAO_ARCHIVE_READ,
                    lock=True,
                )
            row = session.scalar(
                select(Run)
                .where(
                    Run.run_id == command.run_id,
                    Run.owner_operator_id == owner,
                    Run.source_binding_id == command.source_binding_id,
                )
                .with_for_update()
            )
            if row is None:
                raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
            if row.state != "QUEUED":
                status = _status(row)
                if (status.inventory, status.state) != (inventory, outcome):
                    raise KakaoArchiveError(_REPLAY)
                return status
            stopped = self._recheck(session, prepared, "CLOSED")
            if outcome != "FAILED" and stopped.close_kind != "STOPPED":
                raise KakaoArchiveError(_RESULT_INVALID)
            if inventory is not None:
                logical, _ = validate_source_pointer_metadata(session, inventory)
                if logical.artifact_type != ROSTER_INVENTORY_ARTIFACT_TYPE or (
                    inventory.member_path,
                    inventory.schema_ref,
                    inventory.media_type,
                ) != (ROSTER_INVENTORY_MEMBER, CAPTURE_REF, "application/json"):
                    raise KakaoArchiveError(_RESULT_INVALID)
                row.result_artifact_id = inventory.artifact_id
                row.result_artifact_revision_id = inventory.artifact_revision_id
                row.result_sha256 = inventory.sha256
            row.state, row.finished_at = outcome, self._clock()
            session.flush()
            return _status(row)
