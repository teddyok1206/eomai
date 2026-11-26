"""Use the existing Workflow command ledger to submit one report child exactly once."""

from dataclasses import dataclass

from eom_orchestrator.kakao_report_plan_resolution import resolve_kakao_report_plan
from eom_workflow.kakao_report_request import KakaoReportWork, KakaoReportWorkflowRequest
from sqlalchemy import select
from sqlalchemy.orm import Session

from .kakao_report_admission import (
    KakaoReportSourceAuthorizer,
    reauthorize_kakao_report_submission,
)
from .models import WorkflowCommandRecord, WorkflowDefinitionRecord, WorkflowInstanceRecord
from .repository import CommandType, create_kakao_report_workflow_instance, enqueue_command

REPORT_START_SOURCE = "kakao_student_report"


@dataclass(frozen=True, slots=True)
class SubmittedKakaoReport:
    workflow_id: str
    command_id: str


def report_start_key(workflow_id: str) -> str:
    return "kakao-report-start:" + workflow_id


def is_report_start_command(
    command: WorkflowCommandRecord, *, workflow_id: str, operator_id: str
) -> bool:
    return (
        command.workflow_id == workflow_id
        and command.command_type == CommandType.START_WORKFLOW.value
        and command.idempotency_key == report_start_key(workflow_id)
        and command.actor_type == "human"
        and command.actor_id == operator_id
        and command.source == REPORT_START_SOURCE
        and command.payload == {}
    )


def submit_kakao_report_workflow(
    session: Session,
    *,
    definition: WorkflowDefinitionRecord,
    work: KakaoReportWork,
    operator_id: str,
    source_authorizer: KakaoReportSourceAuthorizer,
) -> SubmittedKakaoReport:
    if not session.in_transaction():
        raise ValueError("report submission requires the accepted child's transaction")
    with session.begin_nested():
        workflow, _ = create_kakao_report_workflow_instance(
            session,
            definition=definition,
            request=KakaoReportWorkflowRequest(work_input=work),
            operator_id=operator_id,
            source_authorizer=source_authorizer,
        )
        workflow = session.scalars(
            select(WorkflowInstanceRecord)
            .where(WorkflowInstanceRecord.workflow_id == workflow.workflow_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one()
        plan = resolve_kakao_report_plan(
            session,
            workflow_id=workflow.workflow_id,
            workflow_definition_sha256=definition.definition_hash,
            workflow_role_schema_version=workflow.role_schema_version,
            work=work,
        )
        pointer = {
            "plan_id": plan.plan_id,
            "plan_sha256": plan.plan_sha256,
            "preset_id": plan.preset_id,
            "preset_revision_id": plan.preset_revision_id,
        }
        prior = workflow.runtime_context.get("execution_plan")
        if prior is not None and prior != pointer:
            raise ValueError("report execution pointer differs")
        workflow.runtime_context = workflow.runtime_context | {"execution_plan": pointer}
        starts = tuple(
            session.scalars(
                select(WorkflowCommandRecord)
                .where(
                    WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                    WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                )
                .limit(2)
            )
        )
        if starts and (
            len(starts) != 1
            or not is_report_start_command(
                starts[0], workflow_id=workflow.workflow_id, operator_id=operator_id
            )
        ):
            raise ValueError("report cannot adopt unrelated command history")
        command, created = enqueue_command(
            session,
            workflow_id=workflow.workflow_id,
            command_type=CommandType.START_WORKFLOW,
            payload={},
            actor_type="human",
            actor_id=operator_id,
            source=REPORT_START_SOURCE,
            idempotency_key=report_start_key(workflow.workflow_id),
        )
        if created and workflow.state != "REQUESTED":
            raise ValueError("report start requires its untouched Workflow")
        reauthorize_kakao_report_submission(
            session, operator_id=operator_id, work=work, source_authorizer=source_authorizer
        )
        return SubmittedKakaoReport(workflow.workflow_id, command.command_id)
