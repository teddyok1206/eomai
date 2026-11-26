"""Catalog authority for the already accepted report child, never a delegated worker identity."""

from __future__ import annotations

from typing import TYPE_CHECKING

from eom_catalog_contracts.kakao_report_authorization import (
    REPORT_AUTHORIZATION_MAX_BYTES,
    KakaoReportAuthorizationReply,
    KakaoReportAuthorizationRequest,
)
from eom_identifiers import canonical_json_bytes, content_sha256
from eom_orchestrator.control_models import ResolvedExecutionPlanRecord
from eom_orchestrator.kakao_report_plan_resolution import validate_kakao_report_execution_plan
from eom_workflow.kakao_report_request import (
    REPORT_DEFINITION_KEY,
    REPORT_ROLE_PROTOCOL,
    REPORT_ROLE_RESULT_SCHEMA,
    KakaoReportWorkflowRequest,
)
from eom_workflow_runner.kakao_report_admission import validate_kakao_report_definition
from eom_workflow_runner.kakao_report_start import is_report_start_command
from eom_workflow_runner.models import (
    WorkflowCommandRecord,
    WorkflowDefinitionRecord,
    WorkflowInstanceRecord,
    WorkflowStepRunRecord,
)

from .kakao_archive_authorization import KakaoArchiveError

if TYPE_CHECKING:
    from .kakao_report_sources import KakaoReportSources

_INVALID = "KAKAO_REPORT_AUTHORIZATION_PIN_INVALID"


class CatalogKakaoReportAuthorizationService:
    def __init__(self, sources: KakaoReportSources) -> None:
        self._sources = sources

    def authorize(self, request: KakaoReportAuthorizationRequest) -> KakaoReportAuthorizationReply:
        from .kakao_report_batch_models import KakaoReportBatchRecord, KakaoReportChildRecord
        from .kakao_report_batch_service import _child_pin

        with self._sources.sessions() as session:
            workflow = session.get(WorkflowInstanceRecord, request.workflow_id)
            step = session.get(WorkflowStepRunRecord, request.step_run_id)
            if (
                workflow is None
                or step is None
                or workflow.state not in {"REQUESTED", "RUNNING", "COMPLETED"}
                or step.state not in {"RUNNING", "SUCCEEDED"}
                or (
                    workflow.definition_key,
                    workflow.definition_version,
                    workflow.role_schema_version,
                    workflow.created_actor_type,
                )
                != (REPORT_DEFINITION_KEY, "1.0.0", REPORT_ROLE_PROTOCOL, "human")
                or (
                    step.workflow_id,
                    step.step_key,
                    step.worker_role,
                    step.step_type,
                    step.attempt,
                    step.result_schema,
                )
                != (
                    workflow.workflow_id,
                    "report",
                    "support",
                    "agent",
                    1,
                    REPORT_ROLE_RESULT_SCHEMA,
                )
                or workflow.initial_request != workflow.request_payload
            ):
                raise KakaoArchiveError(_INVALID)
            definition = session.get(WorkflowDefinitionRecord, workflow.definition_id)
            if definition is None or definition.definition_hash != workflow.definition_hash:
                raise KakaoArchiveError(_INVALID)
            validate_kakao_report_definition(definition)
            work = KakaoReportWorkflowRequest.model_validate(workflow.initial_request).work_input
            plan = validate_kakao_report_execution_plan(
                session.get(ResolvedExecutionPlanRecord, request.plan_id),
                workflow_id=workflow.workflow_id,
            )
            if (
                plan.plan_sha256 != request.plan_sha256
                or plan.workflow_definition_sha256 != workflow.definition_hash
                or plan.work_input != work
                or content_sha256(work) != request.work_sha256
                or workflow.idempotency_key != "kakao-report-child:" + work.child_id
                or workflow.runtime_context.get("execution_plan")
                != {
                    "plan_id": plan.plan_id,
                    "plan_sha256": plan.plan_sha256,
                    "preset_id": plan.preset_id,
                    "preset_revision_id": plan.preset_revision_id,
                }
            ):
                raise KakaoArchiveError(_INVALID)
            child = session.get(KakaoReportChildRecord, work.child_id)
            batch = session.get(KakaoReportBatchRecord, child.batch_id) if child else None
            if child is None or batch is None:
                raise KakaoArchiveError(_INVALID)
            pin = _child_pin(batch, child)
            if (
                pin.status.state != "SUBMITTED"
                or pin.input != work.evidence_member
                or pin.workflow is None
                or pin.workflow.workflow_id != workflow.workflow_id
                or pin.access.owner_operator_id != workflow.created_actor_id
            ):
                raise KakaoArchiveError(_INVALID)
            command = session.get(WorkflowCommandRecord, pin.workflow.start_command_id)
            if (
                command is None
                or command.state not in {"PROCESSING", "SUCCEEDED"}
                or not is_report_start_command(
                    command, workflow_id=workflow.workflow_id, operator_id=workflow.created_actor_id
                )
            ):
                raise KakaoArchiveError(_INVALID)
            # The original work was derived from the index before the Catalog link was
            # committed. Recheck its exact pins and live authority without rereading source bytes.
            self._sources.reauthorize(
                pin.access,
                pin.access.selection,
                artifact_references=(
                    work.evidence_member,
                    work.input_member,
                    *(photo.source for photo in work.photos),
                ),
                in_transaction=session,
            )
        return KakaoReportAuthorizationReply(
            status="SUCCESS",
            request_sha256=content_sha256(request),
            work_sha256=request.work_sha256,
            error_code=None,
        )


def dispatch_kakao_report_authorization(
    value: object, service: CatalogKakaoReportAuthorizationService | None
) -> bytes:
    if len(canonical_json_bytes(value)) > REPORT_AUTHORIZATION_MAX_BYTES:
        raise ValueError("KAKAO_REPORT_AUTHORIZATION_TOO_LARGE")
    request = KakaoReportAuthorizationRequest.model_validate(value)
    try:
        if service is None:
            raise RuntimeError("report authorization not enabled")
        reply = service.authorize(request)
    except Exception as error:
        reply = KakaoReportAuthorizationReply(
            status="FAILED",
            request_sha256=content_sha256(request),
            work_sha256=None,
            error_code="KAKAO_REPORT_AUTHORIZATION_FAILED"
            if isinstance(error, ValueError)
            else "KAKAO_REPORT_AUTHORIZATION_UNAVAILABLE",
        )
    return canonical_json_bytes(reply) + b"\n"
