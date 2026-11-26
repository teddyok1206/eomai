"""Common policy and storage boundary for Kakao source-only shared support steps."""

from eom_workflow.control_plane import ExecutionPresetRevision, ResolvedStepExecution
from eom_workflow.kakao_concept_plan import KakaoConceptExecutionPlan
from eom_workflow.kakao_report_plan import KakaoReportExecutionPlan
from sqlalchemy.orm import Session

from .control_models import (
    ResolvedExecutionPlanRecord,
    ResolvedExecutionPlanStepRecord,
    WorkerCapacityPolicyRevisionRecord,
)
from .control_service import ControlPlaneError, capacity_worker_role_clause

type SourceOnlySupportPlan = KakaoConceptExecutionPlan | KakaoReportExecutionPlan


def source_only_support_step(
    session: Session, preset: ExecutionPresetRevision, *, step_key: str
) -> ResolvedStepExecution:
    if len(preset.role_policies) != 1 or preset.general_knowledge_policy != "DENY":
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "one source-only support role required"
        )
    policy = preset.role_policies[0]
    if (
        policy.role != "support"
        or policy.worker_pool_key != "support"
        or policy.reference_bundle is not None
        or policy.sandbox != "read-only"
        or policy.network != "disabled"
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "shared support must use source-only read access"
        )
    capacity = session.get(WorkerCapacityPolicyRevisionRecord, preset.capacity_policy_revision_id)
    if capacity is None or capacity.schema_version != "worker-capacity-policy/1.7":
        raise ControlPlaneError(
            "CONTROL_CAPACITY_ROLE_MISMATCH", "source-only support requires ordinary shared slots"
        )
    # This capacity owner also applies reserved06; the workflow must not designate a slot.
    capacity_worker_role_clause(capacity, pool_key="support", execution_role="support")
    candidate = policy.model_candidates[0]
    return ResolvedStepExecution(
        step_key=step_key,
        role=policy.role,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=policy.reference_bundle,
        worker_pool_key=policy.worker_pool_key,
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="DENIED",
    )


def source_only_plan_row_matches(
    record: ResolvedExecutionPlanRecord, plan: SourceOnlySupportPlan
) -> bool:
    return (
        all(
            getattr(record, field) == getattr(plan, field)
            for field in (
                "plan_id",
                "workflow_id",
                "preset_id",
                "preset_revision_id",
                "capacity_policy_revision_id",
                "plan_sha256",
                "resolver_version",
                "resolved_at",
            )
        )
        and record.graph_snapshot_revision_id is None
        and record.evidence_bundle_revision_id is None
    )


def persist_source_only_support_plan(session: Session, plan: SourceOnlySupportPlan) -> None:
    step = plan.steps[0]
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=plan.plan_id,
            workflow_id=plan.workflow_id,
            preset_id=plan.preset_id,
            preset_revision_id=plan.preset_revision_id,
            capacity_policy_revision_id=plan.capacity_policy_revision_id,
            graph_snapshot_revision_id=None,
            evidence_bundle_revision_id=None,
            plan_sha256=plan.plan_sha256,
            resolver_version=plan.resolver_version,
            canonical_document=plan.model_dump(mode="json"),
            resolved_at=plan.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=plan.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
