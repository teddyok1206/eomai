"""Keep report source authority in Catalog and delegate queue/result work to Workflow."""

from dataclasses import dataclass

from eom_orchestrator.control_service import ControlPlaneError
from eom_workflow.kakao_report_request import (
    REPORT_DEFINITION_KEY,
    KakaoReportWork,
    KakaoReportWorkPhoto,
)
from eom_workflow_runner.errors import WorkflowError
from eom_workflow_runner.kakao_report_observation import (
    KakaoReportWorkflowReadError,
    ReportRunCompleted,
    ReportRunFailed,
    read_kakao_report_workflow,
)
from eom_workflow_runner.kakao_report_start import submit_kakao_report_workflow
from eom_workflow_runner.repository import admitted_workflow_definition
from sqlalchemy.orm import Session

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_report_batch_execution import (
    ReportWorkflowCompleted,
    ReportWorkflowFailed,
    ReportWorkflowObservation,
    ReportWorkflowPending,
    ReportWorkflowUnavailable,
)
from .kakao_report_batch_service import ReportChildPin, ReportWorkflowLink
from .kakao_report_input_store import StoredKakaoReportInput
from .kakao_report_sources import KakaoReportSources


def report_work(prepared: StoredKakaoReportInput) -> KakaoReportWork:
    photos: list[KakaoReportWorkPhoto] = []
    for photo in prepared.index.photos:
        if photo.key is None:
            raise KakaoArchiveError("KAKAO_REPORT_SOURCE_EVIDENCE_INVALID")
        photos.append(
            KakaoReportWorkPhoto(key=photo.key, source=photo.original, byte_count=photo.byte_count)
        )
    return KakaoReportWork(
        child_id=prepared.index.child_id,
        evidence_member=prepared.index_pointer,
        input_member=prepared.input_pointer,
        input_bytes=prepared.input_bytes,
        photos=tuple(photos),
    )


@dataclass(frozen=True, slots=True)
class _AcceptedReportWorkflowAuthority:
    scopes: KakaoReportSources
    child: ReportChildPin
    prepared: StoredKakaoReportInput
    expected: KakaoReportWork

    def reauthorize(self, session: Session, *, operator_id: str, work: KakaoReportWork) -> None:
        access, prepared = self.child.access, self.prepared
        if (
            operator_id != access.owner_operator_id
            or work != self.expected
            or self.child.status.state != "PREPARED"
            or self.child.input != prepared.index_pointer
            or (prepared.index.child_id, prepared.index.selection)
            != (access.child_id, access.selection)
        ):
            raise KakaoArchiveError("KAKAO_REPORT_SOURCE_SCOPE_CHANGED")
        self.scopes.reauthorize(
            access,
            access.selection,
            artifact_references=(
                prepared.index_pointer,
                prepared.input_pointer,
                *prepared.index.references(),
            ),
            in_transaction=session,
        )


class KakaoReportWorkflowAdapter:
    """No serializing student material into DB or choosing a slot."""

    def __init__(self, scopes: KakaoReportSources) -> None:
        self._scopes = scopes

    def submit(
        self, session: Session, child: ReportChildPin, prepared: StoredKakaoReportInput
    ) -> ReportWorkflowLink:
        try:
            work = report_work(prepared)
        except ValueError:
            raise KakaoArchiveError("KAKAO_REPORT_SOURCE_EVIDENCE_INVALID") from None
        authority = _AcceptedReportWorkflowAuthority(self._scopes, child, prepared, work)
        try:
            definition = admitted_workflow_definition(
                session, definition_key=REPORT_DEFINITION_KEY, definition_version="1.0.0"
            )
            if definition is None:
                raise ReportWorkflowUnavailable("KAKAO_REPORT_DEFINITION_NOT_PUBLISHED")
            request = submit_kakao_report_workflow(
                session,
                definition=definition,
                work=work,
                operator_id=child.access.owner_operator_id,
                source_authorizer=authority,
            )
        except (WorkflowError, ControlPlaneError) as error:
            if isinstance(error.__cause__, KakaoArchiveError):
                raise error.__cause__ from None
            raise ReportWorkflowUnavailable("KAKAO_REPORT_WORKFLOW_NOT_READY") from error
        return ReportWorkflowLink(request.workflow_id, request.command_id)

    def observe(self, child: ReportChildPin) -> ReportWorkflowObservation:
        if child.input is None or child.workflow is None:
            raise ReportWorkflowUnavailable("KAKAO_REPORT_WORKFLOW_PIN_MISSING")
        try:
            with self._scopes.sessions() as session:
                snapshot = read_kakao_report_workflow(
                    session,
                    workflow_id=child.workflow.workflow_id,
                    start_command_id=child.workflow.start_command_id,
                    owner_operator_id=child.access.owner_operator_id,
                    child_id=child.access.child_id,
                    evidence=child.input,
                )
        except KakaoReportWorkflowReadError as error:
            raise ReportWorkflowUnavailable("KAKAO_REPORT_WORKFLOW_PIN_UNAVAILABLE") from error
        if isinstance(snapshot, ReportRunCompleted):
            return ReportWorkflowCompleted(snapshot.result)
        if isinstance(snapshot, ReportRunFailed):
            return ReportWorkflowFailed(snapshot.status)
        return ReportWorkflowPending()
