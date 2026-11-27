"""Pin the published report preset or recover its same immutable execution plan."""

from datetime import UTC, datetime

from eom_identifiers import content_sha256, new_execution_plan_id
from eom_workflow.control_schemas import validate_control_contract
from eom_workflow.kakao_report_plan import KakaoReportExecutionPlan
from eom_workflow.kakao_report_request import (
    REPORT_DEFINITION_KEY,
    REPORT_ROLE_PROTOCOL,
    KakaoReportWork,
)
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


def validate_kakao_report_execution_plan(
    record: ResolvedExecutionPlanRecord | None, *, workflow_id: str
) -> KakaoReportExecutionPlan:
    try:
        if record is None:
            raise ValueError("report plan missing")
        plan = KakaoReportExecutionPlan.model_validate(record.canonical_document)
        if plan.workflow_id != workflow_id or not source_only_plan_row_matches(record, plan):
            raise ValueError("report plan row differs")
    except ValueError as error:
        raise ControlPlaneError(
            "CONTROL_KAKAO_REPORT_PLAN_UNAVAILABLE", "the exact report execution plan is required"
        ) from error
    return plan


def resolve_kakao_report_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    work: KakaoReportWork,
    resolved_at: datetime | None = None,
) -> KakaoReportExecutionPlan:
    if workflow_role_schema_version != REPORT_ROLE_PROTOCOL:
        raise ControlPlaneError("CONTROL_KAKAO_REPORT_PROTOCOL_INVALID", "report protocol differs")
    record = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if record is not None:
        plan = validate_kakao_report_execution_plan(record, workflow_id=workflow_id)
        if plan.workflow_definition_sha256 != workflow_definition_sha256 or plan.work_input != work:
            raise ControlPlaneError("CONTROL_PLAN_CONFLICT", "report plan pins a different input")
        return plan
    # The Workflow lock serializes this plan. Catalog may observe a released
    # preset but must not lock the Control-owned publication pointer.
    preset = read_current_execution_preset(
        session,
        preset_key=REPORT_DEFINITION_KEY,
        workflow_role_schema_version=REPORT_ROLE_PROTOCOL,
    )
    step = source_only_support_step(session, preset, step_key="report")
    body = dict(
        schema_version="resolved-execution-plan/44.0",
        plan_id=new_execution_plan_id(),
        workflow_id=workflow_id,
        workload_class="KNOWLEDGE_ANALYSIS",
        preset_id=preset.preset_id,
        preset_revision_id=preset.preset_revision_id,
        preset_sha256=preset.content_sha256,
        workflow_definition_key=REPORT_DEFINITION_KEY,
        workflow_definition_version="1.0.0",
        workflow_definition_sha256=workflow_definition_sha256,
        work_input=work.model_dump(mode="json"),
        capacity_policy_revision_id=preset.capacity_policy_revision_id,
        steps=[step.model_dump(mode="json")],
        resolver_version="44.0.0",
        resolved_at=(resolved_at or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
    )
    document = body | {"plan_sha256": content_sha256(body)}
    validate_control_contract("resolved-execution-plan-v44", document)
    plan = KakaoReportExecutionPlan.model_validate(document)
    persist_source_only_support_plan(session, plan)
    return plan
