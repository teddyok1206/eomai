"""Application and read-model adapter for the Codex execution control plane."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Never, cast

from eom_api_contracts.control_plane import (
    BeginCodexAuthEnrollmentRequest,
    CodexAccountCommandRequest,
    CodexAccountView,
    CodexAuthEnrollmentView,
    CodexCapabilitySnapshotView,
    CodexCapabilityView,
    CodexControlCommandView,
    CodexDeviceChallengeView,
    CodexModelCatalogView,
    CodexUsageObservationView,
    CodexUsageWindowView,
    ExecutionPresetDraftRequest,
    ExecutionPresetEvaluationView,
    ExecutionPresetRevisionView,
    ExecutionPresetView,
    PresetRolePolicyInput,
)
from eom_api_contracts.feature_model_settings import FeatureModelSettingsView, FeatureModelStageView
from eom_operator_identity import ActorContext
from eom_orchestrator.auth_enrollment import (
    ACTIVE_STATES,
    build_codex_auth_enrollment_request,
    create_codex_auth_enrollment,
    enrollment_status_document,
    record_challenge_revealed,
)
from eom_orchestrator.capability_snapshot_queries import current_assignment_snapshot_clause
from eom_orchestrator.codex_auth_broker_client import (
    CodexAuthBrokerClient,
    CodexAuthBrokerError,
)
from eom_orchestrator.control_commands import (
    build_codex_control_command,
    enqueue_codex_control_command,
)
from eom_orchestrator.control_models import (
    CodexAuthBindingRecord,
    CodexAuthEnrollmentRecord,
    CodexCapabilityEntryRecord,
    CodexCapabilitySnapshotRecord,
    CodexControlCommandRecord,
    ExecutionPresetEvaluationRecord,
    ExecutionPresetRecord,
    ExecutionPresetRevisionRecord,
    WorkerLeaseRecord,
)
from eom_orchestrator.control_service import ControlPlaneError, compute_control_document_hash
from eom_orchestrator.database import build_session_factory, transaction
from eom_orchestrator.general_chat_models import GeneralChatCapacityRecord
from eom_orchestrator.general_chat_state import chat_runtime_available
from eom_orchestrator.models import JobRecord
from eom_orchestrator.preset_lifecycle import (
    create_execution_preset_draft,
    create_execution_preset_draft_v2,
    deprecate_execution_preset,
    release_execution_preset,
)
from eom_workflow import (
    CodexCapabilitySnapshot,
    CodexControlCommandResultV2,
    CodexControlCommandResultV3,
    CodexControlCommandResultV4,
    validate_control_contract,
)
from eom_workflow.feature_model_settings import (
    FEATURE_PRESET_KEYS,
    MODEL_SETTINGS_FEATURES,
    REQUIRED_FEATURE_PRESET_KEYS,
)
from sqlalchemy import Engine, and_, func, or_, select
from sqlalchemy.orm import aliased

from eom_api.errors import ApiError


@dataclass(frozen=True)
class _ChatSlotState:
    worker_slot_id: str | None
    runtime_id: str | None
    heartbeat_at: datetime | None
    active_turn_id: str | None
    expires_at: datetime | None


class ControlPlaneAdapter:
    """Keep HTTP presentation outside immutable lifecycle and queue transactions."""

    def __init__(self, engine: Engine, *, auth_broker: CodexAuthBrokerClient | None = None) -> None:
        self.sessions = build_session_factory(engine)
        self.auth_broker = auth_broker or CodexAuthBrokerClient()

    def list_accounts(self) -> tuple[CodexAccountView, ...]:
        with self.sessions() as session:
            bindings = tuple(
                session.scalars(
                    select(CodexAuthBindingRecord).order_by(
                        CodexAuthBindingRecord.worker_slot_id,
                        CodexAuthBindingRecord.binding_id,
                    )
                )
            )
            if not bindings:
                return ()
            # One indexed singleton read; chat occupation is not a fabricated Workflow lease.
            chat_row = session.execute(
                select(
                    GeneralChatCapacityRecord.worker_slot_id,
                    GeneralChatCapacityRecord.runtime_id,
                    GeneralChatCapacityRecord.heartbeat_at,
                    GeneralChatCapacityRecord.active_turn_id,
                    GeneralChatCapacityRecord.expires_at,
                ).where(GeneralChatCapacityRecord.slot_key == "chat")
            ).one_or_none()
            chat_capacity = _ChatSlotState(*chat_row) if chat_row is not None else None
            projected_at = datetime.now(UTC)
            binding_ids = [row.binding_id for row in bindings]
            slot_keys_by_binding = {row.binding_id: f"slot{row.worker_slot_id}" for row in bindings}
            ranked_snapshots = (
                select(
                    CodexCapabilitySnapshotRecord.capability_snapshot_id.label("snapshot_id"),
                    CodexCapabilitySnapshotRecord.binding_id.label("binding_id"),
                    func.row_number()
                    .over(
                        partition_by=CodexCapabilitySnapshotRecord.binding_id,
                        order_by=(
                            CodexCapabilitySnapshotRecord.observed_at.desc(),
                            CodexCapabilitySnapshotRecord.capability_snapshot_id.desc(),
                        ),
                    )
                    .label("rank"),
                )
                .join(
                    CodexAuthBindingRecord,
                    CodexAuthBindingRecord.binding_id == CodexCapabilitySnapshotRecord.binding_id,
                )
                .where(
                    CodexCapabilitySnapshotRecord.binding_id.in_(binding_ids),
                    current_assignment_snapshot_clause(),
                )
                .subquery()
            )
            latest: dict[str, str] = {
                binding_id: snapshot_id
                for binding_id, snapshot_id in session.execute(
                    select(ranked_snapshots.c.binding_id, ranked_snapshots.c.snapshot_id).where(
                        ranked_snapshots.c.rank == 1
                    )
                ).all()
            }
            snapshot_ids = tuple(latest.values())
            snapshot_views: dict[str, CodexCapabilitySnapshotView] = {}
            if snapshot_ids:
                for snapshot in session.scalars(
                    select(CodexCapabilitySnapshotRecord).where(
                        CodexCapabilitySnapshotRecord.capability_snapshot_id.in_(snapshot_ids)
                    )
                ):
                    snapshot_views[snapshot.capability_snapshot_id] = self._capability_snapshot(
                        snapshot
                    )
            capabilities: dict[str, list[CodexCapabilityView]] = defaultdict(list)
            if snapshot_ids:
                for entry in session.scalars(
                    select(CodexCapabilityEntryRecord)
                    .where(CodexCapabilityEntryRecord.capability_snapshot_id.in_(snapshot_ids))
                    .order_by(
                        CodexCapabilityEntryRecord.model,
                        CodexCapabilityEntryRecord.reasoning_effort,
                    )
                ):
                    capabilities[entry.capability_snapshot_id].append(
                        CodexCapabilityView(
                            model=entry.model,
                            reasoning_effort=entry.reasoning_effort,
                            state=entry.state,
                        )
                    )
            lease_counts: dict[str, int] = {
                binding_id: count
                for binding_id, count in session.execute(
                    select(WorkerLeaseRecord.binding_id, func.count(WorkerLeaseRecord.lease_id))
                    .where(
                        WorkerLeaseRecord.binding_id.in_(binding_ids),
                        WorkerLeaseRecord.state.in_(("ACTIVE", "RECONCILING")),
                    )
                    .group_by(WorkerLeaseRecord.binding_id)
                ).all()
            }
            active_enrollments: dict[str, tuple[str, str]] = {
                binding_id: (enrollment_id, state)
                for binding_id, enrollment_id, state in session.execute(
                    select(
                        CodexAuthEnrollmentRecord.binding_id,
                        CodexAuthEnrollmentRecord.enrollment_id,
                        CodexAuthEnrollmentRecord.state,
                    ).where(
                        CodexAuthEnrollmentRecord.binding_id.in_(binding_ids),
                        CodexAuthEnrollmentRecord.state.in_(ACTIVE_STATES),
                    )
                ).all()
            }
            ranked_usage = (
                select(
                    CodexControlCommandRecord.command_id.label("command_id"),
                    CodexControlCommandRecord.binding_id.label("binding_id"),
                    func.row_number()
                    .over(
                        partition_by=CodexControlCommandRecord.binding_id,
                        order_by=(
                            CodexControlCommandRecord.processed_at.desc(),
                            CodexControlCommandRecord.command_id.desc(),
                        ),
                    )
                    .label("rank"),
                )
                .where(
                    CodexControlCommandRecord.binding_id.in_(binding_ids),
                    CodexControlCommandRecord.command_type == "OBSERVE",
                    CodexControlCommandRecord.state == "SUCCEEDED",
                    CodexControlCommandRecord.result_document["schema_version"]
                    .as_string()
                    .in_(
                        (
                            "codex-control-command-result/1.1",
                            "codex-control-command-result/1.2",
                            "codex-control-command-result/1.3",
                        )
                    ),
                )
                .subquery()
            )
            latest_usage_ids = tuple(
                command_id
                for command_id in session.scalars(
                    select(ranked_usage.c.command_id).where(ranked_usage.c.rank == 1)
                )
            )
            usage_by_binding: dict[str, CodexUsageObservationView] = {}
            catalog_by_binding: dict[str, CodexModelCatalogView] = {}
            if latest_usage_ids:
                for usage_command in session.scalars(
                    select(CodexControlCommandRecord).where(
                        CodexControlCommandRecord.command_id.in_(latest_usage_ids)
                    )
                ):
                    usage, catalog = self._observation_views(
                        usage_command.result_document,
                        expected_command_id=usage_command.command_id,
                        expected_binding_id=usage_command.binding_id,
                        expected_slot_key=slot_keys_by_binding[usage_command.binding_id],
                    )
                    if usage is not None:
                        usage_by_binding[usage_command.binding_id] = usage
                    if catalog is not None:
                        catalog_by_binding[usage_command.binding_id] = catalog
            slot_ids = [row.worker_slot_id for row in bindings]
            ranked_jobs = (
                select(
                    JobRecord.job_id.label("job_id"),
                    JobRecord.worker_slot_id.label("slot_id"),
                    func.row_number()
                    .over(
                        partition_by=JobRecord.worker_slot_id,
                        order_by=(JobRecord.completed_at.desc(), JobRecord.job_id.desc()),
                    )
                    .label("rank"),
                )
                .where(
                    JobRecord.worker_slot_id.in_(slot_ids),
                    JobRecord.status == "SUCCEEDED",
                )
                .subquery()
            )
            last_jobs: dict[str, str] = {
                slot_id: job_id
                for slot_id, job_id in session.execute(
                    select(ranked_jobs.c.slot_id, ranked_jobs.c.job_id).where(
                        ranked_jobs.c.rank == 1
                    )
                ).all()
            }
            return tuple(
                self._account(
                    binding,
                    capabilities=tuple(capabilities.get(latest.get(binding.binding_id, ""), [])),
                    active_lease_count=int(lease_counts.get(binding.binding_id, 0)),
                    last_successful_job_id=last_jobs.get(binding.worker_slot_id),
                    active_auth_enrollment=active_enrollments.get(binding.binding_id),
                    usage_observation=usage_by_binding.get(binding.binding_id),
                    model_catalog=catalog_by_binding.get(binding.binding_id),
                    capability_snapshot=snapshot_views.get(latest.get(binding.binding_id, "")),
                    chat_capacity=chat_capacity,
                    projected_at=projected_at,
                )
                for binding in bindings
            )

    def account(self, binding_id: str) -> CodexAccountView:
        matches = [value for value in self.list_accounts() if value.binding_id == binding_id]
        if len(matches) != 1:
            self._not_found("CODEX_ACCOUNT_NOT_FOUND")
        return matches[0]

    def enqueue_account_command(
        self,
        *,
        binding_id: str,
        body: CodexAccountCommandRequest,
        actor: ActorContext,
        expected_version: int,
        idempotency_key: str,
    ) -> CodexControlCommandView:
        document = build_codex_control_command(
            command_type=body.command_type,
            binding_id=binding_id,
            expected_resource_version=expected_version,
            requested_by_operator_id=actor.actor_id,
            requested_at=datetime.now(UTC),
            reason_code=body.reason_code,
        )
        try:
            with transaction(self.sessions) as session:
                row = enqueue_codex_control_command(
                    session,
                    document=document,
                    idempotency_key=idempotency_key,
                )
                return self._command(row)
        except ControlPlaneError as exc:
            self._map_error(exc)

    def control_command(self, command_id: str) -> CodexControlCommandView:
        with self.sessions() as session:
            row = session.get(CodexControlCommandRecord, command_id)
            if row is None:
                self._not_found("CODEX_CONTROL_COMMAND_NOT_FOUND")
            return self._command(row)

    def create_auth_enrollment(
        self,
        *,
        binding_id: str,
        body: BeginCodexAuthEnrollmentRequest,
        actor: ActorContext,
        api_session_id: str,
        expected_version: int,
        idempotency_key: str,
    ) -> CodexAuthEnrollmentView:
        requested_at = datetime.now(UTC)
        try:
            with transaction(self.sessions) as session:
                binding = session.get(
                    CodexAuthBindingRecord,
                    binding_id,
                    with_for_update=True,
                )
                if binding is None:
                    self._not_found("CODEX_ACCOUNT_NOT_FOUND")
                document = build_codex_auth_enrollment_request(
                    binding_id=binding_id,
                    expected_binding_resource_version=expected_version,
                    slot_key=f"slot{binding.worker_slot_id}",
                    requested_account_label=body.requested_account_label,
                    requested_by_operator_id=actor.actor_id,
                    requested_by_api_session_id=api_session_id,
                    requested_at=requested_at,
                )
                row = create_codex_auth_enrollment(
                    session,
                    document=document,
                    idempotency_key=idempotency_key,
                )
                return self._enrollment(row, challenge_available=False)
        except ControlPlaneError as exc:
            self._map_error(exc)

    def auth_enrollment(self, enrollment_id: str) -> CodexAuthEnrollmentView:
        with self.sessions() as session:
            row = session.get(CodexAuthEnrollmentRecord, enrollment_id)
            if row is None:
                self._not_found("CODEX_AUTH_ENROLLMENT_NOT_FOUND")
            challenge_available = False
            if row.state == "WAITING_FOR_USER" and row.challenge_revealed_at is None:
                try:
                    response = self.auth_broker.request(
                        action="STATUS",
                        enrollment_id=row.enrollment_id,
                        slot_key=str(row.canonical_document["slot_key"]),
                    )
                    challenge_available = (
                        response.status is not None and response.status.state == "WAITING_FOR_USER"
                    )
                except (CodexAuthBrokerError, KeyError):
                    challenge_available = False
            return self._enrollment(row, challenge_available=challenge_available)

    def reveal_auth_challenge(
        self,
        *,
        enrollment_id: str,
        api_session_id: str,
    ) -> CodexDeviceChallengeView:
        revealed_at = datetime.now(UTC)
        try:
            with transaction(self.sessions) as session:
                row = session.get(
                    CodexAuthEnrollmentRecord,
                    enrollment_id,
                    with_for_update=True,
                )
                if row is None:
                    self._not_found("CODEX_AUTH_ENROLLMENT_NOT_FOUND")
                if row.requested_by_api_session_id != api_session_id:
                    raise ControlPlaneError(
                        "CODEX_AUTH_SESSION_MISMATCH",
                        "auth enrollment belongs to another API session",
                    )
                if row.challenge_revealed_at is not None:
                    raise ControlPlaneError(
                        "CODEX_AUTH_CHALLENGE_ALREADY_REVEALED",
                        "device challenge was already revealed",
                    )
                if row.expires_at <= revealed_at:
                    raise ControlPlaneError(
                        "CODEX_AUTH_ENROLLMENT_EXPIRED",
                        "auth enrollment has expired",
                    )
                try:
                    response = self.auth_broker.request(
                        action="REVEAL",
                        enrollment_id=row.enrollment_id,
                        slot_key=str(row.canonical_document["slot_key"]),
                    )
                except CodexAuthBrokerError as exc:
                    raise ControlPlaneError(
                        exc.code,
                        "device challenge is unavailable",
                    ) from exc
                if response.challenge is None:
                    raise ControlPlaneError(
                        "CODEX_AUTH_BROKER_RESPONSE_INVALID",
                        "device challenge is absent",
                    )
                record_challenge_revealed(
                    session,
                    enrollment_id=row.enrollment_id,
                    api_session_id=api_session_id,
                    revealed_at=revealed_at,
                )
                challenge = response.challenge
                return CodexDeviceChallengeView(
                    enrollment_id=challenge.enrollment_id,
                    slot_key=challenge.slot_key,
                    verification_uri=challenge.verification_uri,
                    user_code=challenge.user_code,
                    expires_at=challenge.expires_at,
                )
        except ControlPlaneError as exc:
            self._map_error(exc)

    def feature_model_settings(self) -> tuple[FeatureModelSettingsView, ...]:
        presets = {
            v.preset_key: v
            for v in self.list_presets(preset_keys=FEATURE_PRESET_KEYS, current_only=True)
            if v.state == "ACTIVE" and v.current_revision_id is not None
        }
        if not REQUIRED_FEATURE_PRESET_KEYS.issubset(presets):
            self._not_found("CONTROL_FEATURE_PRESET_MISSING")
        return tuple(
            FeatureModelSettingsView.model_validate(
                dict(
                    feature_key=feature.key,
                    label=feature.label,
                    kind="CHAT" if feature.key == "chat" else "WORKFLOW",
                    stages=tuple(
                        FeatureModelStageView(
                            stage_key=stage.key, label=stage.label, preset=presets[stage.preset_key]
                        )
                        for stage in feature.stages
                        if stage.preset_key in presets
                    ),
                )
            )
            for feature in MODEL_SETTINGS_FEATURES
        )

    def list_presets(
        self,
        *,
        preset_keys: frozenset[str] | None = None,
        current_only: bool = False,
        preset_id: str | None = None,
    ) -> tuple[ExecutionPresetView, ...]:
        with self.sessions() as session:
            query = select(ExecutionPresetRecord)
            if preset_keys is not None:
                query = query.where(ExecutionPresetRecord.preset_key.in_(preset_keys))
            if preset_id is not None:
                query = query.where(ExecutionPresetRecord.preset_id == preset_id)
            logicals = tuple(
                session.scalars(
                    query.order_by(
                        ExecutionPresetRecord.preset_key, ExecutionPresetRecord.preset_id
                    )
                )
            )
            preset_ids = [row.preset_id for row in logicals]
            revisions_by_preset: dict[str, list[ExecutionPresetRevisionRecord]] = defaultdict(list)
            if preset_ids:
                revision_query = select(ExecutionPresetRevisionRecord).where(
                    ExecutionPresetRevisionRecord.preset_id.in_(preset_ids)
                )
                if current_only:
                    current = aliased(ExecutionPresetRevisionRecord)
                    revision_query = revision_query.join(
                        current, current.preset_id == ExecutionPresetRevisionRecord.preset_id
                    ).where(
                        current.preset_revision_id.in_(
                            tuple(
                                row.current_revision_id
                                for row in logicals
                                if row.current_revision_id
                            )
                        ),
                        or_(
                            ExecutionPresetRevisionRecord.preset_revision_id
                            == current.preset_revision_id,
                            and_(
                                ExecutionPresetRevisionRecord.state == "DRAFT",
                                ExecutionPresetRevisionRecord.revision_number
                                > current.revision_number,
                            ),
                        ),
                    )
                for revision in session.scalars(
                    revision_query.order_by(
                        ExecutionPresetRevisionRecord.preset_id,
                        ExecutionPresetRevisionRecord.revision_number,
                    )
                ):
                    revisions_by_preset[revision.preset_id].append(revision)
            revision_ids = [
                revision.preset_revision_id
                for values in revisions_by_preset.values()
                for revision in values
            ]
            evaluations_by_revision: dict[str, list[ExecutionPresetEvaluationRecord]] = defaultdict(
                list
            )
            if revision_ids:
                for evaluation in session.scalars(
                    select(ExecutionPresetEvaluationRecord)
                    .where(
                        ExecutionPresetEvaluationRecord.evaluated_preset_revision_id.in_(
                            revision_ids
                        )
                    )
                    .order_by(
                        ExecutionPresetEvaluationRecord.completed_at,
                        ExecutionPresetEvaluationRecord.evaluation_id,
                    )
                ):
                    evaluations_by_revision[evaluation.evaluated_preset_revision_id].append(
                        evaluation
                    )
            return tuple(
                ExecutionPresetView(
                    preset_id=logical.preset_id,
                    preset_key=logical.preset_key,
                    current_revision_id=logical.current_revision_id,
                    state=logical.state,
                    created_at=logical.created_at,
                    updated_at=logical.updated_at,
                    revisions=tuple(
                        self._preset_revision(
                            revision,
                            evaluations_by_revision[revision.preset_revision_id],
                        )
                        for revision in revisions_by_preset[logical.preset_id]
                    ),
                )
                for logical in logicals
            )

    def preset(self, preset_id: str) -> ExecutionPresetView:
        matches = self.list_presets(preset_id=preset_id)
        if len(matches) != 1:
            self._not_found("EXECUTION_PRESET_NOT_FOUND")
        return matches[0]

    def create_preset_draft(
        self, *, body: ExecutionPresetDraftRequest, actor: ActorContext
    ) -> ExecutionPresetRevisionView:
        try:
            with transaction(self.sessions) as session:
                # Both revision families require an explicit null when a role
                # has no reference bundle. Only V1 omits the V2 evidence field.
                exclude = {"evidence_access"} if body.retrieval_policy is None else None
                role_policies = [
                    item.model_dump(mode="json", exclude=exclude) for item in body.role_policies
                ]
                if body.retrieval_policy is not None:
                    row = create_execution_preset_draft_v2(
                        session,
                        preset_key=body.preset_key,
                        display_name=body.display_name,
                        description=body.description,
                        role_policies=role_policies,
                        capacity_policy_revision_id=body.capacity_policy_revision_id,
                        general_knowledge_policy=body.general_knowledge_policy,
                        compatible_workflow_protocols=list(body.compatible_workflow_protocols),
                        retrieval_policy=body.retrieval_policy.model_dump(mode="json"),
                        created_by=actor.actor_id,
                        created_at=datetime.now(UTC),
                    )
                else:
                    row = create_execution_preset_draft(
                        session,
                        preset_key=body.preset_key,
                        display_name=body.display_name,
                        description=body.description,
                        role_policies=role_policies,
                        capacity_policy_revision_id=body.capacity_policy_revision_id,
                        general_knowledge_policy=body.general_knowledge_policy,
                        compatible_workflow_protocols=list(body.compatible_workflow_protocols),
                        created_by=actor.actor_id,
                        created_at=datetime.now(UTC),
                    )
                return self._preset_revision(row, ())
        except ControlPlaneError as exc:
            self._map_error(exc)

    def release_preset(
        self,
        *,
        draft_revision_id: str,
        actor: ActorContext,
        expected_version: int,
    ) -> ExecutionPresetRevisionView:
        try:
            with transaction(self.sessions) as session:
                draft = session.get(ExecutionPresetRevisionRecord, draft_revision_id)
                if draft is None:
                    self._not_found("EXECUTION_PRESET_REVISION_NOT_FOUND")
                if draft.revision_number != expected_version:
                    self._version_mismatch()
                row = release_execution_preset(
                    session,
                    draft_revision_id=draft_revision_id,
                    released_by=actor.actor_id,
                    released_at=datetime.now(UTC),
                )
                evaluations = tuple(
                    session.scalars(
                        select(ExecutionPresetEvaluationRecord).where(
                            ExecutionPresetEvaluationRecord.evaluated_policy_sha256
                            == _policy_hash(row)
                        )
                    )
                )
                return self._preset_revision(row, evaluations)
        except ControlPlaneError as exc:
            self._map_error(exc)

    def deprecate_preset(
        self, *, preset_id: str, actor: ActorContext, expected_version: int
    ) -> ExecutionPresetRevisionView:
        try:
            with transaction(self.sessions) as session:
                logical = session.get(ExecutionPresetRecord, preset_id)
                current = (
                    session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
                    if logical is not None and logical.current_revision_id is not None
                    else None
                )
                if logical is None or current is None:
                    self._not_found("EXECUTION_PRESET_NOT_FOUND")
                if current.revision_number != expected_version:
                    self._version_mismatch()
                row = deprecate_execution_preset(
                    session,
                    preset_id=preset_id,
                    deprecated_by=actor.actor_id,
                    deprecated_at=datetime.now(UTC),
                )
                return self._preset_revision(row, ())
        except ControlPlaneError as exc:
            self._map_error(exc)

    @staticmethod
    def _account(
        row: CodexAuthBindingRecord,
        *,
        capabilities: tuple[CodexCapabilityView, ...],
        active_lease_count: int,
        last_successful_job_id: str | None,
        active_auth_enrollment: tuple[str, str] | None,
        usage_observation: CodexUsageObservationView | None,
        model_catalog: CodexModelCatalogView | None = None,
        capability_snapshot: CodexCapabilitySnapshotView | None = None,
        chat_capacity: _ChatSlotState | None = None,
        projected_at: datetime | None = None,
    ) -> CodexAccountView:
        chat_reserved = (
            chat_capacity is not None and chat_capacity.worker_slot_id == row.worker_slot_id
        )
        chat_state: Literal["READY", "BUSY", "UNAVAILABLE"] | None = None
        active_chat_count = 0
        if chat_reserved:
            assert chat_capacity is not None
            now = projected_at or datetime.now(UTC)
            active_chat_count = int(chat_capacity.active_turn_id is not None)
            available = (
                chat_runtime_available(
                    runtime_id=chat_capacity.runtime_id,
                    heartbeat_at=chat_capacity.heartbeat_at,
                    expires_at=chat_capacity.expires_at,
                    now=now,
                )
                and row.state == "READY"
                and row.valid_until is not None
                and row.valid_until > now
                and active_auth_enrollment is None
            )
            chat_state = ("BUSY" if active_chat_count else "READY") if available else "UNAVAILABLE"
        return CodexAccountView(
            binding_id=row.binding_id,
            slot_key=f"slot{row.worker_slot_id}",
            account_label=row.account_label,
            state=row.state,
            reason_code=row.reason_code,
            codex_cli_version=row.codex_cli_version,
            observed_at=row.observed_at,
            valid_until=row.valid_until,
            resource_version=row.resource_version,
            capabilities=capabilities,
            active_lease_count=active_lease_count,
            assignment_purpose="GENERAL_CHAT" if chat_reserved else "GENERAL_WORK",
            active_chat_count=active_chat_count,
            chat_runtime_state=chat_state,
            last_successful_job_id=last_successful_job_id,
            active_auth_enrollment_id=(
                active_auth_enrollment[0] if active_auth_enrollment is not None else None
            ),
            active_auth_enrollment_state=(
                cast(
                    Literal[
                        "REQUESTED",
                        "DRAINING",
                        "READY_FOR_LOGIN",
                        "WAITING_FOR_USER",
                        "VERIFYING",
                    ],
                    active_auth_enrollment[1],
                )
                if active_auth_enrollment is not None
                else None
            ),
            usage_observation=usage_observation,
            model_catalog=model_catalog,
            capability_snapshot=capability_snapshot,
        )

    @staticmethod
    def _command(row: CodexControlCommandRecord) -> CodexControlCommandView:
        usage, catalog = ControlPlaneAdapter._observation_views(
            row.result_document,
            expected_command_id=row.command_id,
            expected_binding_id=row.binding_id,
        )
        return CodexControlCommandView(
            command_id=row.command_id,
            command_type=row.command_type,
            binding_id=row.binding_id,
            state=row.state,
            attempts=row.attempts,
            result_resource_version=row.result_resource_version,
            error_code=row.error_code,
            requested_at=row.requested_at,
            processed_at=row.processed_at,
            usage_observation=usage,
            model_catalog=catalog,
        )

    @staticmethod
    def _observation_views(
        document: dict[str, object] | None,
        *,
        expected_command_id: str | None = None,
        expected_binding_id: str | None = None,
        expected_slot_key: str | None = None,
    ) -> tuple[CodexUsageObservationView | None, CodexModelCatalogView | None]:
        if document is None:
            return None, None
        schema_version = document.get("schema_version")
        if schema_version == "codex-control-command-result/1.3":
            validate_control_contract("codex-control-command-result-v4", document)
            result: CodexControlCommandResultV2 = CodexControlCommandResultV4.model_validate(
                document
            )
        elif schema_version == "codex-control-command-result/1.2":
            validate_control_contract("codex-control-command-result-v3", document)
            result = CodexControlCommandResultV3.model_validate(document)
        elif schema_version == "codex-control-command-result/1.1":
            validate_control_contract("codex-control-command-result-v2", document)
            result = CodexControlCommandResultV2.model_validate(document)
        else:
            return None, None
        if result.result_sha256 != compute_control_document_hash(document, "result_sha256"):
            raise ValueError("Codex usage result hash differs")
        if (
            (expected_command_id is not None and result.command_id != expected_command_id)
            or (expected_binding_id is not None and result.binding_id != expected_binding_id)
            or (
                expected_slot_key is not None
                and result.usage_observation.slot_key != expected_slot_key
            )
        ):
            raise ValueError("Codex usage result identity differs")
        usage_document = result.usage_observation.model_dump(mode="json")
        if result.usage_observation.observation_sha256 != compute_control_document_hash(
            usage_document, "observation_sha256"
        ):
            raise ValueError("Codex usage observation hash differs")
        usage = CodexUsageObservationView(
            plan_type=result.usage_observation.plan_type,
            observed_at=result.usage_observation.observed_at,
            windows=tuple(
                CodexUsageWindowView(
                    limit_id=window.limit_id,
                    limit_name=window.limit_name,
                    window_kind=window.window_kind,
                    used_percent=window.used_percent,
                    window_duration_minutes=window.window_duration_minutes,
                    resets_at=window.resets_at,
                )
                for window in result.usage_observation.windows
            ),
        )
        catalog = (
            CodexModelCatalogView.model_validate(
                result.usage_observation.model_catalog.model_dump(mode="json")
            )
            if isinstance(result, CodexControlCommandResultV3)
            else None
        )
        return usage, catalog

    @staticmethod
    def _capability_snapshot(row: CodexCapabilitySnapshotRecord) -> CodexCapabilitySnapshotView:
        validate_control_contract("codex-capability-snapshot", row.canonical_document)
        snapshot = CodexCapabilitySnapshot.model_validate(row.canonical_document)
        if (
            snapshot.snapshot_sha256
            != compute_control_document_hash(row.canonical_document, "snapshot_sha256")
            or snapshot.capability_snapshot_id != row.capability_snapshot_id
            or snapshot.binding_id != row.binding_id
            or snapshot.codex_cli_version != row.codex_cli_version
            or snapshot.source != row.source
            or snapshot.observed_at != row.observed_at
            or snapshot.valid_until != row.valid_until
            or snapshot.snapshot_sha256 != row.snapshot_sha256
        ):
            raise ValueError("Codex capability snapshot identity differs")
        return CodexCapabilitySnapshotView(
            capability_snapshot_id=snapshot.capability_snapshot_id,
            source=snapshot.source,
            codex_cli_version=snapshot.codex_cli_version,
            observed_at=snapshot.observed_at,
            valid_until=snapshot.valid_until,
            snapshot_sha256=snapshot.snapshot_sha256,
        )

    @staticmethod
    def _enrollment(
        row: CodexAuthEnrollmentRecord, *, challenge_available: bool
    ) -> CodexAuthEnrollmentView:
        # The durable control-plane status document owns its versioned schema
        # discriminator.  The public API view is an envelope payload with a
        # deliberately smaller field set, so crossing this adapter boundary
        # must not leak the internal discriminator as an unknown API field.
        document = enrollment_status_document(row, challenge_available=challenge_available)
        schema_version = document.pop("schema_version")
        if schema_version not in {
            "codex-auth-enrollment-status/1.0",
            "codex-auth-enrollment-status/1.1",
        }:
            raise ValueError("unsupported Codex auth enrollment status schema")
        return CodexAuthEnrollmentView.model_validate(document)

    @staticmethod
    def _preset_revision(
        row: ExecutionPresetRevisionRecord,
        evaluations: tuple[ExecutionPresetEvaluationRecord, ...]
        | list[ExecutionPresetEvaluationRecord],
    ) -> ExecutionPresetRevisionView:
        return ExecutionPresetRevisionView(
            schema_version=row.schema_version,
            preset_revision_id=row.preset_revision_id,
            preset_id=row.preset_id,
            revision_number=row.revision_number,
            state=row.state,
            display_name=row.display_name,
            description=row.description,
            capacity_policy_revision_id=row.capacity_policy_revision_id,
            general_knowledge_policy=row.general_knowledge_policy,
            compatible_workflow_protocols=tuple(row.compatible_workflow_protocols),
            content_sha256=row.content_sha256,
            created_at=row.created_at,
            role_policies=tuple(
                PresetRolePolicyInput.model_validate(item)
                for item in row.canonical_document["role_policies"]
            ),
            retrieval_policy=row.canonical_document.get("retrieval_policy"),
            evaluations=tuple(
                ExecutionPresetEvaluationView(
                    evaluation_id=item.evaluation_id,
                    evaluated_preset_revision_id=item.evaluated_preset_revision_id,
                    evaluated_policy_sha256=item.evaluated_policy_sha256,
                    scope=item.scope,
                    outcome=item.outcome,
                    summary_code=item.summary_code,
                    cases_total=item.cases_total,
                    cases_passed=item.cases_passed,
                    quality_score_permille=item.quality_score_permille,
                    report_artifact_id=item.report_artifact_id,
                    report_artifact_revision_id=item.report_artifact_revision_id,
                    report_content_sha256=item.report_content_sha256,
                    completed_at=item.completed_at,
                )
                for item in evaluations
            ),
        )

    @staticmethod
    def _not_found(code: str) -> Never:
        raise ApiError(
            404, code, "Control-plane resource not found", "The resource does not exist."
        )

    @staticmethod
    def _version_mismatch() -> Never:
        raise ApiError(
            412,
            "API_RESOURCE_VERSION_MISMATCH",
            "Resource version mismatch",
            "Refresh the resource before retrying the command.",
        )

    @staticmethod
    def _map_error(exc: ControlPlaneError) -> Never:
        conflict_codes = {
            "CODEX_AUTH_CHALLENGE_ALREADY_REVEALED",
            "CODEX_AUTH_CHALLENGE_NOT_AVAILABLE",
            "CODEX_AUTH_CHALLENGE_NOT_READY",
            "CODEX_AUTH_ENROLLMENT_ALREADY_ACTIVE",
            "CODEX_AUTH_IDEMPOTENCY_CONFLICT",
            "CODEX_AUTH_SESSION_MISMATCH",
            "CODEX_AUTH_SLOT_BUSY",
            "CONTROL_IDEMPOTENCY_CONFLICT",
            "CONTROL_RESOURCE_VERSION_CONFLICT",
            "CONTROL_REVISION_CONFLICT",
            "CONTROL_PRESET_RETIRED",
            "CONTROL_PRESET_EVALUATION_REQUIRED",
            "CONTROL_PRESET_BASE_STALE",
            "CONTROL_PRESET_MODEL_CATALOG_REQUIRED",
        }
        unavailable_codes = {"CODEX_AUTH_BROKER_UNAVAILABLE"}
        status = (
            409 if exc.code in conflict_codes else 503 if exc.code in unavailable_codes else 422
        )
        raise ApiError(
            status,
            exc.code,
            "Control-plane command rejected",
            "The requested control-plane transition failed its validated contract.",
        ) from exc


def _policy_hash(row: ExecutionPresetRevisionRecord) -> str:
    from eom_orchestrator.preset_policy import execution_preset_policy_sha256

    return execution_preset_policy_sha256(row.canonical_document)
