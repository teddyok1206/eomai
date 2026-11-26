"""Read the exact original start and terminal report result without starting another job."""

from dataclasses import dataclass
from typing import Literal

from eom_orchestrator.models import ArtifactRevisionRecord, JobRecord
from eom_protocol.artifact_members import ArtifactMemberPointer
from eom_workflow.kakao_report_request import (
    REPORT_DEFINITION_KEY,
    REPORT_RESULT_MEMBER,
    REPORT_RESULT_REF,
    REPORT_ROLE_PROTOCOL,
    REPORT_ROLE_RESULT_SCHEMA,
    KakaoReportWorkflowRequest,
)
from eom_workflow.models import RoleWorkerInput
from sqlalchemy import select
from sqlalchemy.orm import Session

from .kakao_report_start import is_report_start_command
from .models import WorkflowCommandRecord, WorkflowInstanceRecord, WorkflowStepRunRecord


class KakaoReportWorkflowReadError(ValueError):
    """An invalid/missing pinned link is never substituted with a more recent run."""


@dataclass(frozen=True, slots=True)
class ReportRunPending:
    pass


@dataclass(frozen=True, slots=True)
class ReportRunFailed:
    status: Literal["FAILED", "CANCELLED"]


@dataclass(frozen=True, slots=True)
class ReportRunCompleted:
    result: ArtifactMemberPointer


def read_kakao_report_workflow(
    session: Session,
    *,
    workflow_id: str,
    start_command_id: str,
    owner_operator_id: str,
    child_id: str,
    evidence: ArtifactMemberPointer,
) -> ReportRunPending | ReportRunFailed | ReportRunCompleted:
    try:
        return _read(session, workflow_id, start_command_id, owner_operator_id, child_id, evidence)
    except ValueError as error:
        raise KakaoReportWorkflowReadError("KAKAO_REPORT_WORKFLOW_POINTER_INVALID") from error


def _read(
    session: Session,
    workflow_id: str,
    start_command_id: str,
    owner: str,
    child_id: str,
    evidence: ArtifactMemberPointer,
) -> ReportRunPending | ReportRunFailed | ReportRunCompleted:
    workflow = session.get(WorkflowInstanceRecord, workflow_id)
    command = session.get(WorkflowCommandRecord, start_command_id)
    if (
        workflow is None
        or command is None
        or (workflow.definition_key, workflow.definition_version, workflow.role_schema_version)
        != (REPORT_DEFINITION_KEY, "1.0.0", REPORT_ROLE_PROTOCOL)
        or (workflow.created_actor_type, workflow.created_actor_id) != ("human", owner)
        or workflow.idempotency_key != "kakao-report-child:" + child_id
        or not is_report_start_command(command, workflow_id=workflow_id, operator_id=owner)
        or workflow.initial_request != workflow.request_payload
    ):
        raise ValueError("wrong submitted report")
    request = KakaoReportWorkflowRequest.model_validate(workflow.initial_request)
    if (request.work_input.child_id, request.work_input.evidence_member) != (child_id, evidence):
        raise ValueError("wrong report input")
    if workflow.state not in {"COMPLETED", "FAILED", "CANCELLED"} and command.state not in {
        "FAILED",
        "CANCELLED",
    }:
        return ReportRunPending()
    steps = tuple(
        session.scalars(
            select(WorkflowStepRunRecord)
            .where(
                WorkflowStepRunRecord.workflow_id == workflow_id,
                WorkflowStepRunRecord.step_key == "report",
            )
            .limit(2)
        )
    )
    if len(steps) > 1:
        raise ValueError("duplicate report step")
    step = steps[0] if steps else None
    job = session.get(JobRecord, step.platform_job_id) if step and step.platform_job_id else None
    if job is not None and job.status not in {"SUCCEEDED", "FAILED", "CANCELLED"}:
        return ReportRunPending()  # A failed/cancelled parent cannot advance while its slot runs.
    if workflow.state == "FAILED" or (workflow.state == "REQUESTED" and command.state == "FAILED"):
        return ReportRunFailed("FAILED")
    if workflow.state == "CANCELLED" or (
        workflow.state == "REQUESTED" and command.state == "CANCELLED"
    ):
        return ReportRunFailed("CANCELLED")
    if workflow.state != "COMPLETED":
        return ReportRunPending()
    if (
        command.state != "SUCCEEDED"
        or step is None
        or (step.state, step.attempt, step.worker_role, step.result_schema)
        != ("SUCCEEDED", 1, "support", REPORT_ROLE_RESULT_SCHEMA)
        or job is None
        or (job.status, job.task_type, job.protocol_version)
        != ("SUCCEEDED", "workflow_support", REPORT_ROLE_PROTOCOL)
    ):
        raise ValueError("report result is not completed")
    worker = RoleWorkerInput.model_validate(job.request)
    if (worker.workflow_id, worker.step_run_id, worker.job_id, worker.request) != (
        workflow_id,
        step.step_run_id,
        job.job_id,
        request.worker_request(),
    ) or (worker.artifact.logical_artifact_id, worker.artifact.revision_id) != (
        job.logical_artifact_id,
        job.revision_id,
    ):
        raise ValueError("report result does not belong to its input")
    revision = session.get(ArtifactRevisionRecord, job.revision_id)
    if (
        revision is None
        or not revision.approved
        or (revision.logical_artifact_id, revision.job_id) != (job.logical_artifact_id, job.job_id)
        or revision.manifest.get("primary_file") != REPORT_RESULT_MEMBER
    ):
        raise ValueError("report result revision missing")
    return ReportRunCompleted(
        ArtifactMemberPointer(
            artifact_id=revision.logical_artifact_id,
            artifact_revision_id=revision.revision_id,
            member_path=REPORT_RESULT_MEMBER,
            schema_ref=REPORT_RESULT_REF,
            media_type="application/json",
            sha256=revision.content_hash,
        )
    )
