"""Resolve a source-only concept phase once; no model, new queue or dedicated slot."""

from datetime import UTC, datetime

from eom_identifiers import content_sha256, new_execution_plan_id
from eom_workflow.control_plane import ExecutionPresetRevision
from eom_workflow.control_schemas import validate_control_contract
from eom_workflow.kakao_concept_plan import KakaoConceptExecutionPlan
from eom_workflow.kakao_concept_request import CONCEPT_ROLE_PROTOCOL, KakaoConceptWork
from sqlalchemy import select
from sqlalchemy.orm import Session

from .control_models import ResolvedExecutionPlanRecord
from .control_service import ControlPlaneError
from .execution_resolver import read_current_execution_preset
from .shared_support_plan import (
    persist_source_only_support_plan,
    source_only_plan_row_matches,
    source_only_support_step,
)


def validate_kakao_concept_execution_plan(
    record: ResolvedExecutionPlanRecord | None,
    *,
    workflow_id: str,
    step_key: str,
    work: KakaoConceptWork,
) -> KakaoConceptExecutionPlan:
    try:
        if record is None:
            raise ValueError("concept plan missing")
        plan = KakaoConceptExecutionPlan.model_validate(record.canonical_document)
        if (
            plan.workflow_id != workflow_id
            or step_key != "assist"
            or plan.work_input != work
            or not source_only_plan_row_matches(record, plan)
        ):
            raise ValueError("concept plan row differs")
    except ValueError as error:
        raise ControlPlaneError(
            "CONTROL_KAKAO_CONCEPT_PLAN_UNAVAILABLE", "the exact concept execution plan is required"
        ) from error
    return plan


def resolve_kakao_concept_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    work: KakaoConceptWork,
    expected_preset: ExecutionPresetRevision,
    resolved_at: datetime | None = None,
) -> KakaoConceptExecutionPlan:
    if workflow_role_schema_version != CONCEPT_ROLE_PROTOCOL:
        raise ControlPlaneError(
            "CONTROL_KAKAO_CONCEPT_PROTOCOL_INVALID", "concept protocol differs"
        )
    record = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if record is not None:
        plan = validate_kakao_concept_execution_plan(
            record, workflow_id=workflow_id, step_key="assist", work=work
        )
        if plan.workflow_definition_sha256 != workflow_definition_sha256 or (
            plan.preset_id,
            plan.preset_revision_id,
            plan.preset_sha256,
        ) != (
            expected_preset.preset_id,
            expected_preset.preset_revision_id,
            expected_preset.content_sha256,
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_CONFLICT", "concept plan already pins other input"
            )
        return plan
    preset = read_current_execution_preset(
        session,
        preset_key="kakao-concepts",
        workflow_role_schema_version=workflow_role_schema_version,
    )
    if preset != expected_preset:
        raise ControlPlaneError("CONTROL_PRESET_POINTER_STALE", "concept preset changed before pin")
    step = source_only_support_step(session, preset, step_key="assist")
    body = dict(
        schema_version="resolved-execution-plan/42.0",
        plan_id=new_execution_plan_id(),
        workflow_id=workflow_id,
        workload_class="KNOWLEDGE_ANALYSIS",
        preset_id=preset.preset_id,
        preset_revision_id=preset.preset_revision_id,
        preset_sha256=preset.content_sha256,
        workflow_definition_key="kakao-concepts",
        workflow_definition_version="1.0.0",
        workflow_definition_sha256=workflow_definition_sha256,
        work_input=work.model_dump(mode="json"),
        capacity_policy_revision_id=preset.capacity_policy_revision_id,
        steps=[step.model_dump(mode="json")],
        resolver_version="42.0.0",
        resolved_at=(resolved_at or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
    )
    document = body | dict(plan_sha256=content_sha256(body))
    validate_control_contract("resolved-execution-plan-v42", document)
    plan = KakaoConceptExecutionPlan.model_validate(document)
    persist_source_only_support_plan(session, plan)
    return plan
