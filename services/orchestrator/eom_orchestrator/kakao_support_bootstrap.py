"""Publish the two private Kakao support presets through the existing Control owners."""

import hashlib
import re
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from eom_identifiers import canonical_json_bytes
from eom_workflow import ExecutionPresetEvaluationReport, ExecutionPresetRevision
from eom_workflow.control_plane import (
    BundleRevisionPointer,
    ControlArtifactPointer,
    RoleExecutionPolicy,
)
from eom_workflow.kakao_concept_request import CONCEPT_ROLE_PROTOCOL
from eom_workflow.kakao_report_request import REPORT_DEFINITION_KEY, REPORT_ROLE_PROTOCOL
from eom_workflow.schemas import role_schema_bundle_hash
from eom_workflow_runner.errors import WorkflowError
from eom_workflow_runner.kakao_report_admission import validate_kakao_report_definition
from eom_workflow_runner.repository import admitted_workflow_definition
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from .artifact_publication_lock import artifact_publication_lock
from .control_artifacts import ControlArtifactPublisher
from .control_bootstrap import (
    _publish_instruction_bundle,
    _read_file,
    _safe_root,
)
from .control_models import (
    ExecutionPresetEvaluationRecord,
    ExecutionPresetRecord,
    ExecutionPresetRevisionRecord,
    WorkerCapacityPolicyRevisionRecord,
)
from .control_service import (
    LEGACY_ITEM_LEARNING_CONTROL_LOCK_ID,
    ControlPlaneError,
    capacity_worker_role_clause,
    compute_control_document_hash,
    resolve_released_instruction_bundle,
)
from .database import build_session_factory
from .preset_lifecycle import (
    create_execution_preset_draft,
    execution_preset_policy_sha256,
    record_execution_preset_evaluation,
    release_execution_preset,
)
from .preset_model_selection import Preset, validated_preset
from .repository import ensure_protocol_version
from .settings import Settings


@dataclass(frozen=True, slots=True)
class _KakaoSupportPurpose:
    definition_key: str
    preset_key: str
    role_protocol: str
    instruction_name: str
    publication_namespace: str
    role_intent_prefix: str
    display_name: str
    description: str
    instruction_sha256: str | None = None


_CONCEPT = _KakaoSupportPurpose(
    definition_key="kakao-concepts",
    preset_key="kakao-concepts",
    role_protocol=CONCEPT_ROLE_PROTOCOL,
    instruction_name="kakao-concepts.md",
    publication_namespace="kakao-concept-bootstrap",
    role_intent_prefix="kakao-concept-role",
    display_name="KakaoTalk 교과서 개념 추천",
    description="공유 슬롯에서 질문의 교과서 근거로 설명 초안을 준비합니다.",
)
_REPORT = _KakaoSupportPurpose(
    definition_key=REPORT_DEFINITION_KEY,
    preset_key=REPORT_DEFINITION_KEY,
    role_protocol=REPORT_ROLE_PROTOCOL,
    instruction_name="kakao-report-coupling.md",
    publication_namespace="kakao-report-bootstrap",
    role_intent_prefix="kakao-report-role",
    display_name="KakaoTalk 학생별 보고서 초안",
    description="공유 슬롯에서 질문·답변과 사진 연결 후보를 검토 초안으로 준비합니다.",
    instruction_sha256="5ff4e4a9c334d6a21520d361e90fa88e5d38c20cbce606841899a24182d5e815",
)


class KakaoSupportBootstrapResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    preset_id: str
    preset_revision_id: str
    preset_sha256: str
    base_preset_revision_id: str
    instruction_bundle_revision_id: str
    capacity_policy_revision_id: str
    evaluation_id: str
    source_commit: str


def _baseline(
    session: Session,
    purpose: _KakaoSupportPurpose,
    revision_id: str,
    expected_sha256: str,
) -> tuple[Preset, ControlArtifactPointer]:
    row = session.get(ExecutionPresetRevisionRecord, revision_id)
    try:
        definition = admitted_workflow_definition(
            session, definition_key=purpose.definition_key, definition_version="1.0.0"
        )
        if definition is not None and purpose.definition_key == REPORT_DEFINITION_KEY:
            validate_kakao_report_definition(definition)
    except WorkflowError as error:
        raise ControlPlaneError(
            "CONTROL_WORKFLOW_PROTOCOL_INVALID", "Kakao support definition differs"
        ) from error
    if definition is None:
        raise ControlPlaneError(
            "CONTROL_WORKFLOW_NOT_PUBLISHED", "Kakao support definition must be admitted first"
        )
    logical = session.get(ExecutionPresetRecord, row.preset_id) if row else None
    if (
        row is None
        or logical is None
        or logical.state != "ACTIVE"
        or logical.current_revision_id != revision_id
        or row.content_sha256 != expected_sha256
    ):
        raise ControlPlaneError("CONTROL_PRESET_POINTER_STALE", "support baseline changed")
    base = validated_preset(row)
    policies = [policy for policy in base.role_policies if policy.role == "support"]
    if base.state != "RELEASED" or len(policies) != 1:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "released support baseline required"
        )
    capacity = session.get(WorkerCapacityPolicyRevisionRecord, base.capacity_policy_revision_id)
    if capacity is None or capacity.schema_version != "worker-capacity-policy/1.7":
        raise ControlPlaneError(
            "CONTROL_CAPACITY_ROLE_MISMATCH", "ordinary shared capacity required"
        )
    capacity_worker_role_clause(capacity, pool_key="support", execution_role="support")
    bundle = resolve_released_instruction_bundle(session, policies[0].instruction_bundle)
    platforms = [
        component.artifact for component in bundle.components if component.layer == "PLATFORM"
    ]
    if len(platforms) != 1:
        raise ControlPlaneError(
            "CONTROL_BUNDLE_POINTER_INVALID", "one platform instruction required"
        )
    return base, platforms[0]


def _draft(
    sessions: sessionmaker[Session],
    *,
    purpose: _KakaoSupportPurpose,
    base_revision_id: str,
    base_sha256: str,
    instruction: BundleRevisionPointer,
    actor_id: str,
    created_at: datetime,
) -> ExecutionPresetRevisionRecord:
    with sessions.begin() as session:
        session.execute(select(func.pg_advisory_xact_lock(LEGACY_ITEM_LEARNING_CONTROL_LOCK_ID)))
        base, _ = _baseline(session, purpose, base_revision_id, base_sha256)
        # A first installation has no role registration yet. Draft validation
        # resolves this pointer, so register it before creating the draft.
        ensure_protocol_version(
            session, purpose.role_protocol, role_schema_bundle_hash(purpose.role_protocol)
        )
        source = next(policy for policy in base.role_policies if policy.role == "support")
        # Reuse model and timeout, not the baseline's evidence or reference access.
        policies = [
            RoleExecutionPolicy(
                role=source.role,
                model_candidates=source.model_candidates,
                instruction_bundle=instruction,
                reference_bundle=None,
                worker_pool_key="support",
                timeout_seconds=source.timeout_seconds,
            ).model_dump(mode="json")
        ]
        values = dict(
            preset_key=purpose.preset_key,
            display_name=purpose.display_name,
            description=purpose.description,
            role_policies=policies,
            capacity_policy_revision_id=base.capacity_policy_revision_id,
            general_knowledge_policy="DENY",
            compatible_workflow_protocols=[purpose.role_protocol],
        )
        logical = session.scalar(
            select(ExecutionPresetRecord)
            .where(ExecutionPresetRecord.preset_key == purpose.preset_key)
            .with_for_update()
        )
        if logical is not None:
            if logical.state != "ACTIVE":
                raise ControlPlaneError("CONTROL_PRESET_RETIRED", "Kakao support preset retired")
            query = select(ExecutionPresetRevisionRecord).where(
                ExecutionPresetRevisionRecord.preset_id == logical.preset_id
            )
            if logical.current_revision_id is not None:
                query = query.where(
                    ExecutionPresetRevisionRecord.preset_revision_id == logical.current_revision_id
                )
            else:
                query = query.order_by(ExecutionPresetRevisionRecord.revision_number.desc()).limit(
                    1
                )
            old = session.scalar(query)
            if old is not None:
                checked = validated_preset(old)
                if any(
                    checked.model_dump(mode="json")[key] != value
                    for key, value in values.items()
                    if key != "preset_key"
                ):
                    raise ControlPlaneError(
                        "CONTROL_BOOTSTRAP_CONFLICT", "Kakao support policy already differs"
                    )
                session.expunge(old)
                return old
        row = create_execution_preset_draft(
            session,
            preset_key=purpose.preset_key,
            display_name=purpose.display_name,
            description=purpose.description,
            role_policies=policies,
            capacity_policy_revision_id=base.capacity_policy_revision_id,
            general_knowledge_policy="DENY",
            compatible_workflow_protocols=[purpose.role_protocol],
            created_by=actor_id,
            created_at=created_at,
        )
        session.expunge(row)
        return row


def bootstrap_kakao_concepts(
    engine: Engine,
    *,
    instruction_path: Path,
    source_commit: str,
    actor_id: str,
    created_at: datetime,
    base_preset_revision_id: str,
    base_preset_sha256: str,
    settings: Settings | None = None,
) -> KakaoSupportBootstrapResult:
    """Publish the existing textbook-concept support purpose."""
    return _bootstrap(
        engine,
        purpose=_CONCEPT,
        instruction_path=instruction_path,
        source_commit=source_commit,
        actor_id=actor_id,
        created_at=created_at,
        base_preset_revision_id=base_preset_revision_id,
        base_preset_sha256=base_preset_sha256,
        settings=settings,
    )


def bootstrap_kakao_reports(
    engine: Engine,
    *,
    instruction_path: Path,
    source_commit: str,
    actor_id: str,
    created_at: datetime,
    base_preset_revision_id: str,
    base_preset_sha256: str,
    settings: Settings | None = None,
) -> KakaoSupportBootstrapResult:
    """Publish only the private report preset; never claim a slot or change account scope."""
    return _bootstrap(
        engine,
        purpose=_REPORT,
        instruction_path=instruction_path,
        source_commit=source_commit,
        actor_id=actor_id,
        created_at=created_at,
        base_preset_revision_id=base_preset_revision_id,
        base_preset_sha256=base_preset_sha256,
        settings=settings,
    )


def _bootstrap(
    engine: Engine,
    *,
    purpose: _KakaoSupportPurpose,
    instruction_path: Path,
    source_commit: str,
    actor_id: str,
    created_at: datetime,
    base_preset_revision_id: str,
    base_preset_sha256: str,
    settings: Settings | None,
) -> KakaoSupportBootstrapResult:
    # Reuse the existing process-safe publication adapter. This lock owns only this
    # bootstrap, not worker capacity or source reads, and takes no application row locks.
    with artifact_publication_lock(
        engine,
        namespace=purpose.publication_namespace,
        idempotency_key=purpose.preset_key,
        local_lock=nullcontext(),
    ):
        return _publish(
            engine,
            purpose=purpose,
            instruction_path=instruction_path,
            source_commit=source_commit,
            actor_id=actor_id,
            created_at=created_at,
            base_preset_revision_id=base_preset_revision_id,
            base_preset_sha256=base_preset_sha256,
            settings=settings,
        )


def _publish(
    engine: Engine,
    *,
    purpose: _KakaoSupportPurpose,
    instruction_path: Path,
    source_commit: str,
    actor_id: str,
    created_at: datetime,
    base_preset_revision_id: str,
    base_preset_sha256: str,
    settings: Settings | None,
) -> KakaoSupportBootstrapResult:
    if (
        re.fullmatch(r"[0-9a-f]{40}", source_commit) is None
        or not actor_id
        or len(actor_id) > 128
        or created_at.tzinfo is None
        or created_at.utcoffset() != timedelta(0)
    ):
        raise ControlPlaneError("CONTROL_BOOTSTRAP_INVALID", "publication identity/time invalid")
    root = _safe_root(instruction_path.parent)
    role_bytes = _read_file(instruction_path, root=root, max_bytes=64 * 1024)
    if not role_bytes or b"\0" in role_bytes:
        raise ControlPlaneError("CONTROL_BOOTSTRAP_INVALID", "instruction is invalid")
    if (
        purpose.instruction_sha256 is not None
        and hashlib.sha256(role_bytes).hexdigest() != purpose.instruction_sha256
    ):
        raise ControlPlaneError("CONTROL_BOOTSTRAP_INVALID", "reviewed report instruction differs")
    try:
        role_bytes.decode("utf-8")
    except UnicodeError as error:
        raise ControlPlaneError("CONTROL_BOOTSTRAP_INVALID", "instruction is not UTF-8") from error
    sessions = build_session_factory(engine)
    with sessions() as session:
        _, platform = _baseline(session, purpose, base_preset_revision_id, base_preset_sha256)
    publisher = ControlArtifactPublisher(engine, settings)
    identity = hashlib.sha256(
        source_commit.encode() + role_bytes + base_preset_revision_id.encode()
    ).hexdigest()
    role = publisher.publish_bytes(
        payload=role_bytes,
        logical_name=purpose.instruction_name,
        schema_ref="eom://schemas/workflow/instruction-member/1.0",
        media_type="text/markdown",
        artifact_type="control_markdown",
        idempotency_key=f"{purpose.role_intent_prefix}:{identity}",
        source_commit=source_commit,
        created_at=created_at,
    ).pointer
    instruction = _publish_instruction_bundle(
        publisher,
        sessions,
        role="support",
        platform_artifact=platform,
        role_artifact=role,
        identity_key=f"{purpose.definition_key}:{identity}",
        bundle_key=f"{purpose.preset_key}-support",
        role_relative_path=f"instructions/{purpose.instruction_name}",
        source_commit=source_commit,
        actor_id=actor_id,
        created_at=created_at,
    )
    row = _draft(
        sessions,
        purpose=purpose,
        base_revision_id=base_preset_revision_id,
        base_sha256=base_preset_sha256,
        instruction=instruction,
        actor_id=actor_id,
        created_at=created_at,
    )
    policy_hash = execution_preset_policy_sha256(row.canonical_document)
    with sessions() as session:
        evaluation = session.scalar(
            select(ExecutionPresetEvaluationRecord)
            .where(
                ExecutionPresetEvaluationRecord.preset_id == row.preset_id,
                ExecutionPresetEvaluationRecord.evaluated_policy_sha256 == policy_hash,
                ExecutionPresetEvaluationRecord.scope == "NON_LIVE",
                ExecutionPresetEvaluationRecord.outcome == "PASS",
            )
            .order_by(ExecutionPresetEvaluationRecord.completed_at.desc())
            .limit(1)
        )
    if row.state != "RELEASED":
        # This is a contract-only check, not evidence of a model run or answer quality.
        checked = ExecutionPresetRevision.model_validate(row.canonical_document)
        if checked.compatible_workflow_protocols != (purpose.role_protocol,):
            raise ControlPlaneError("CONTROL_WORKFLOW_PROTOCOL_INVALID", "Kakao protocol differs")
        report = ExecutionPresetEvaluationReport(
            schema_version="execution-preset-evaluation-report/1.0",
            evaluated_preset_revision_id=row.preset_revision_id,
            evaluated_policy_sha256=policy_hash,
            scope="NON_LIVE",
            outcome="PASS",
            summary_code="CONTRACT_VALIDATION",
            cases_total=1,
            cases_passed=1,
            quality_score_permille=None,
            completed_at=created_at,
            report_sha256="sha256:" + "0" * 64,
        ).model_dump(mode="json")
        report["report_sha256"] = compute_control_document_hash(report, "report_sha256")
        payload = canonical_json_bytes(report) + b"\n"
        published = publisher.publish_bytes(
            payload=payload,
            logical_name=f"{purpose.definition_key}-evaluation.json",
            schema_ref="eom://schemas/workflow/execution-preset-evaluation-report/1.0",
            media_type="application/json",
            artifact_type="control_preset_evaluation",
            idempotency_key=(
                f"{purpose.definition_key}-evaluation:{hashlib.sha256(payload).hexdigest()}"
            ),
            created_at=created_at,
            source_commit=source_commit,
        )
        with sessions.begin() as session:
            session.execute(
                select(func.pg_advisory_xact_lock(LEGACY_ITEM_LEARNING_CONTROL_LOCK_ID))
            )
            _baseline(session, purpose, base_preset_revision_id, base_preset_sha256)
            evaluation = record_execution_preset_evaluation(
                session, document=report, report_artifact=published.pointer, created_by=actor_id
            )
            row = release_execution_preset(
                session,
                draft_revision_id=row.preset_revision_id,
                released_by=actor_id,
                released_at=created_at,
            )
            session.expunge(row)
    if evaluation is None:
        raise ControlPlaneError("CONTROL_BOOTSTRAP_HISTORY_INVALID", "contract evaluation missing")
    return KakaoSupportBootstrapResult(
        preset_id=row.preset_id,
        preset_revision_id=row.preset_revision_id,
        preset_sha256=row.content_sha256,
        base_preset_revision_id=base_preset_revision_id,
        instruction_bundle_revision_id=instruction.bundle_revision_id,
        capacity_policy_revision_id=row.capacity_policy_revision_id,
        evaluation_id=evaluation.evaluation_id,
        source_commit=source_commit,
    )
