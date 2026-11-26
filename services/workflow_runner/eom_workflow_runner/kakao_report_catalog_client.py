"""Read one Report's exact current source authority over the existing Catalog socket."""

import grp
import pwd
from pathlib import Path

from eom_catalog_contracts import CATALOG_APPLICATION_SOCKET_PATH
from eom_catalog_contracts.kakao_report_authorization import (
    REPORT_AUTHORIZATION_MAX_BYTES,
    KakaoReportAuthorizationReply,
    KakaoReportAuthorizationRequest,
)
from eom_identifiers import content_sha256
from eom_orchestrator.control_artifact_resolution import (
    ControlArtifactResolutionError,
    resolve_control_artifact_member,
)
from eom_orchestrator.control_models import ResolvedExecutionPlanRecord
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.general_chat_socket import (
    ChatSocketEndpoint,
    ChatTransportError,
    exchange_chat_frame,
)
from eom_orchestrator.kakao_report_execution import KakaoReportExecutionContext
from eom_orchestrator.kakao_report_plan_resolution import validate_kakao_report_execution_plan
from eom_workflow.kakao_report_request import KakaoReportWork, KakaoReportWorkerRequest
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import WorkflowInstanceRecord, WorkflowStepRunRecord


class CatalogKakaoReportSourceReader:
    def __init__(
        self, selection: KakaoReportAuthorizationRequest, *, endpoint: ChatSocketEndpoint | None
    ) -> None:
        self._selection, self._endpoint = selection, endpoint

    def __call__(self, work: KakaoReportWork) -> None:
        try:
            if content_sha256(work) != self._selection.work_sha256:
                raise ValueError("report work differs")
            endpoint = self._endpoint or ChatSocketEndpoint(
                Path(CATALOG_APPLICATION_SOCKET_PATH),
                pwd.getpwnam("eom-catalog-manager").pw_uid,
                grp.getgrnam("eom-api").gr_gid,
            )
            raw = exchange_chat_frame(
                endpoint,
                self._selection.model_dump(mode="json"),
                request_limit=REPORT_AUTHORIZATION_MAX_BYTES,
                reply_limit=REPORT_AUTHORIZATION_MAX_BYTES,
                timeout=30,
            )
            reply = KakaoReportAuthorizationReply.model_validate(raw)
            reply.validate_for(self._selection)
        except (OSError, KeyError, ChatTransportError) as error:
            raise ControlPlaneError(
                "CONTROL_KAKAO_REPORT_SOURCE_UNAVAILABLE", "Catalog report source owner unavailable"
            ) from error
        except (ValueError, TypeError, RecursionError) as error:
            raise ControlPlaneError(
                "CONTROL_KAKAO_REPORT_SOURCE_REJECTED", "Catalog report source reply differs"
            ) from error
        if reply.status != "SUCCESS":
            raise ControlPlaneError(
                "CONTROL_KAKAO_REPORT_SOURCE_REJECTED",
                "Catalog did not authorize this report input",
            )


def prepare_kakao_report_execution_context(
    session: Session,
    *,
    workflow: WorkflowInstanceRecord,
    step: WorkflowStepRunRecord,
    request: KakaoReportWorkerRequest,
    publisher: ControlFileSetPublisher,
    endpoint: ChatSocketEndpoint | None = None,
) -> KakaoReportExecutionContext:
    if (step.workflow_id, step.step_key, step.attempt) != (workflow.workflow_id, "report", 1):
        raise ControlPlaneError("CONTROL_KAKAO_REPORT_INPUT_CHANGED", "report step differs")
    plan = validate_kakao_report_execution_plan(
        session.scalar(
            select(ResolvedExecutionPlanRecord).where(
                ResolvedExecutionPlanRecord.workflow_id == workflow.workflow_id
            )
        ),
        workflow_id=workflow.workflow_id,
    )
    work = plan.work_input
    if (
        work.worker_request() != request
        or plan.workflow_definition_sha256 != workflow.definition_hash
    ):
        raise ControlPlaneError("CONTROL_KAKAO_REPORT_INPUT_CHANGED", "report plan differs")
    reader = CatalogKakaoReportSourceReader(
        KakaoReportAuthorizationRequest(
            workflow_id=workflow.workflow_id,
            step_run_id=step.step_run_id,
            plan_id=plan.plan_id,
            plan_sha256=plan.plan_sha256,
            work_sha256=content_sha256(work),
        ),
        endpoint=endpoint,
    )
    reader(work)
    try:
        payload = resolve_control_artifact_member(
            publisher.engine, work.input_member, maximum_bytes=work.input_bytes
        )
        context = KakaoReportExecutionContext(work, reader, payload)
    except (ControlArtifactResolutionError, ValueError) as error:
        raise ControlPlaneError(
            "CONTROL_KAKAO_REPORT_INPUT_UNAVAILABLE", "the exact report input is required"
        ) from error
    context.reauthorize(request)
    return context
