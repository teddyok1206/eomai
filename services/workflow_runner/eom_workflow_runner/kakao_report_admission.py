"""Check the exact report purpose and reauthorize the accepted child at Workflow admission."""

from typing import Protocol

from eom_identifiers import content_sha256
from eom_workflow.compiler import compile_definition_data
from eom_workflow.kakao_report_request import (
    REPORT_DEFINITION_KEY,
    REPORT_ROLE_RESULT_SCHEMA,
    KakaoReportWork,
    KakaoReportWorkflowRequest,
)
from eom_workflow.models import AgentStep, TerminalStep
from sqlalchemy.orm import Session

from .actor_authorization import OPERATOR_ACTOR_PATTERN
from .errors import WorkflowError, WorkflowErrorCode
from .models import WorkflowDefinitionRecord


class KakaoReportSourceAuthorizer(Protocol):
    def reauthorize(self, session: Session, *, operator_id: str, work: KakaoReportWork) -> None:
        """Reject any work not equal to the current accepted child's exact pinned evidence."""
        ...


def validate_kakao_report_definition(definition: WorkflowDefinitionRecord) -> None:
    try:
        compiled = compile_definition_data(
            definition.canonical_definition, definition.source_path, {"support"}
        )
        step = compiled.steps_by_key.get("report")
        terminal = compiled.steps_by_key.get("complete")
        model = compiled.definition
        if (
            not definition.active
            or definition.definition_key != REPORT_DEFINITION_KEY
            or definition.definition_version != "1.0.0"
            or compiled.sha256 != definition.definition_hash
            or (model.definition_key, model.definition_version, model.schema_version)
            != (definition.definition_key, definition.definition_version, definition.schema_version)
            or model.start_step != "report"
            or model.limits.max_step_attempts != 1
            or model.limits.max_rework_cycles != 0
            or len(model.steps) != 2
            or not isinstance(step, AgentStep)
            or step.worker_role != "support"
            or step.result_schema != REPORT_ROLE_RESULT_SCHEMA
            or step.on_success != "complete"
            or not isinstance(terminal, TerminalStep)
            or terminal.terminal_status != "COMPLETED"
        ):
            raise ValueError("report definition differs")
    except ValueError as error:
        raise WorkflowError(
            WorkflowErrorCode.WORKFLOW_REQUEST_INVALID,
            "Kakao report requires its exact admitted one-step definition",
        ) from error


def reauthorize_kakao_report_submission(
    session: Session,
    *,
    operator_id: str,
    work: KakaoReportWork,
    source_authorizer: KakaoReportSourceAuthorizer,
) -> None:
    try:
        if OPERATOR_ACTOR_PATTERN.fullmatch(operator_id) is None:
            raise ValueError("Kakao report requires its actual Operator")
        source_authorizer.reauthorize(session, operator_id=operator_id, work=work)
    except ValueError as error:
        raise WorkflowError(
            WorkflowErrorCode.ACTOR_AUTHORIZATION_UNAVAILABLE, "Kakao report authority changed"
        ) from error


def kakao_report_fingerprint(
    definition: WorkflowDefinitionRecord, request: KakaoReportWorkflowRequest, *, operator_id: str
) -> str:
    return content_sha256(
        {
            "definition_key": definition.definition_key,
            "definition_version": definition.definition_version,
            "definition_sha256": definition.definition_hash,
            "operator_id": operator_id,
            "request": request.model_dump(mode="json"),
        }
    )
