"""Advance the next report child through the existing Workflow submission boundary."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.report_coupling import (
    MAX_REPORT_RESULT_BYTES,
    KakaoReportCouplingResult,
    KakaoReportDraftEvidence,
    validate_coupling_result,
)
from eom_operator_identity import ActorContext
from eom_protocol.artifact_members import ArtifactMemberPointer
from eom_workflow.kakao_report_request import REPORT_RESULT_MEMBER, REPORT_RESULT_REF
from sqlalchemy.orm import Session

from .artifacts import CatalogArtifactService
from .kakao_archive_authorization import KakaoArchiveError
from .kakao_report_batch_service import (
    KakaoReportBatchService,
    ReportChildPin,
    ReportWorkflowLink,
)
from .kakao_report_input_store import KakaoReportInputStore, StoredKakaoReportInput

type Progress = Literal[
    "IDLE", "PREPARED", "SUBMITTED", "DRAFT_READY", "FAILED", "DEFERRED", "STALE"
]
_POLL_SECONDS = 5
_RETRY_SECONDS = 20
_INVALID = "KAKAO_REPORT_RESULT_EVIDENCE_INVALID"
_REJECTED = {
    "KAKAO_REPORT_INPUT_LIMIT": "KAKAO_REPORT_INPUT_LIMIT",
    "KAKAO_REPORT_PERIOD_NO_EVIDENCE": "KAKAO_REPORT_PERIOD_NO_EVIDENCE",
    "KAKAO_REPORT_STUDENT_SOURCE_NOT_READY": "KAKAO_REPORT_STUDENT_SOURCE_NOT_READY",
    "KAKAO_REPORT_SOURCE_SCOPE_CHANGED": "KAKAO_REPORT_SOURCE_SCOPE_CHANGED",
    "KAKAO_REPORT_SOURCE_EVIDENCE_INVALID": "KAKAO_REPORT_SOURCE_EVIDENCE_INVALID",
    "KAKAO_ARCHIVE_PERMISSION_DENIED": "KAKAO_REPORT_SOURCE_ACCESS_REVOKED",
    "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND": "KAKAO_REPORT_SOURCE_ACCESS_REVOKED",
    "KAKAO_ARCHIVE_ROOM_RETIRED": "KAKAO_REPORT_SOURCE_ACCESS_REVOKED",
    "KAKAO_ARCHIVE_BINDING_RETIRED": "KAKAO_REPORT_SOURCE_ACCESS_REVOKED",
    "KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID": "KAKAO_REPORT_SOURCE_EVIDENCE_INVALID",
    _INVALID: _INVALID,
}


class ReportWorkflowUnavailable(ValueError):
    """Preset/definition not ready, or a transient inability to observe that same Workflow."""


@dataclass(frozen=True, slots=True)
class ReportWorkflowPending:
    pass


@dataclass(frozen=True, slots=True)
class ReportWorkflowFailed:
    status: Literal["FAILED", "CANCELLED"]


@dataclass(frozen=True, slots=True)
class ReportWorkflowCompleted:
    result: ArtifactMemberPointer


type ReportWorkflowObservation = (
    ReportWorkflowPending | ReportWorkflowFailed | ReportWorkflowCompleted
)


class KakaoReportWorkflow(Protocol):
    """Workflow Runner owns deduplicated command creation and same-run observation."""

    def submit(
        self, session: Session, child: ReportChildPin, prepared: StoredKakaoReportInput
    ) -> ReportWorkflowLink: ...

    def observe(self, child: ReportChildPin) -> ReportWorkflowObservation: ...


@dataclass(frozen=True, slots=True)
class OpenedKakaoReportDraft:
    prepared: StoredKakaoReportInput
    result: ArtifactMemberPointer
    draft: KakaoReportDraftEvidence
    student_name: str


class KakaoReportBatchExecution:
    """No browser actions, slot selection, private queue, or question mutation."""

    def __init__(
        self,
        batches: KakaoReportBatchService,
        inputs: KakaoReportInputStore,
        artifacts: CatalogArtifactService,
        workflow: KakaoReportWorkflow,
    ) -> None:
        self._batches, self._inputs = batches, inputs
        self._artifacts, self._workflow = artifacts, workflow

    def advance_once(self, *, now: datetime | None = None) -> Progress:
        seen_at = now or datetime.now(UTC)
        child = self._batches.due(seen_at)
        if child is None:
            return "IDLE"
        try:
            return self._advance(child, seen_at)
        except KakaoArchiveError as error:
            code = _REJECTED.get(error.code)
            if code is not None:
                return "FAILED" if self._batches.failed(child, code, seen_at) else "STALE"
            self._batches.postpone(child, seen_at + timedelta(seconds=_RETRY_SECONDS))
            return "DEFERRED"
        except (OSError, ReportWorkflowUnavailable):
            self._batches.postpone(child, seen_at + timedelta(seconds=_RETRY_SECONDS))
            return "DEFERRED"

    def _advance(self, child: ReportChildPin, now: datetime) -> Progress:
        access = child.access
        if child.status.state == "WAITING":
            prepared = self._inputs.publish_one(access, access.child_id, access.selection)
            return (
                "PREPARED"
                if self._batches.prepared(child, prepared.index_pointer, now)
                else "STALE"
            )
        if child.input is None:
            raise KakaoArchiveError("KAKAO_REPORT_STORED_STATE_INVALID")
        if child.status.state == "PREPARED":
            prepared = self._inputs.open_exact(
                access, access.child_id, access.selection, child.input
            )
            won = self._batches.submitted(
                child,
                now=now,
                submit=lambda session: self._workflow.submit(session, child, prepared),
            )
            return "SUBMITTED" if won else "STALE"
        if child.status.state != "SUBMITTED" or child.workflow is None:
            raise KakaoArchiveError("KAKAO_REPORT_STORED_STATE_INVALID")
        # Wait for the real workflow to be terminal even when the current user
        # session or role changed; do not let the next child overlap an active slot.
        observed = self._workflow.observe(child)
        if isinstance(observed, ReportWorkflowPending):
            self._batches.postpone(child, now + timedelta(seconds=_POLL_SECONDS))
            return "DEFERRED"
        if isinstance(observed, ReportWorkflowFailed):
            code = "KAKAO_REPORT_WORKFLOW_" + observed.status
            return "FAILED" if self._batches.failed(child, code, now) else "STALE"
        prepared = self._inputs.open_exact(access, access.child_id, access.selection, child.input)
        self._draft(prepared, observed.result)
        self._inputs.reauthorize_opened(access, prepared, (observed.result,))
        return "DRAFT_READY" if self._batches.finished(child, observed.result, now) else "STALE"

    def reopen_draft(
        self, actor: ActorContext, binding_id: str, batch_id: str, child_id: str
    ) -> OpenedKakaoReportDraft:
        child = self._batches.owned_child(actor, binding_id, batch_id, child_id)
        if child.status.state != "DRAFT_READY" or child.input is None or child.result is None:
            raise KakaoArchiveError("KAKAO_REPORT_DRAFT_NOT_READY")
        prepared = self._inputs.open_exact(actor, child_id, child.access.selection, child.input)
        draft = self._draft(prepared, child.result)
        student_name = self._inputs.reauthorize_opened(actor, prepared, (child.result,))
        return OpenedKakaoReportDraft(prepared, child.result, draft, student_name)

    def reauthorize_draft(self, actor: ActorContext, opened: OpenedKakaoReportDraft) -> None:
        self._inputs.reauthorize_opened(actor, opened.prepared, (opened.result,))

    def _draft(
        self, prepared: StoredKakaoReportInput, pointer: ArtifactMemberPointer
    ) -> KakaoReportDraftEvidence:
        if (pointer.schema_ref, pointer.member_path, pointer.media_type) != (
            REPORT_RESULT_REF,
            REPORT_RESULT_MEMBER,
            "application/json",
        ):
            raise KakaoArchiveError(_INVALID)
        try:
            opened = self._artifacts.open_verified_member(
                artifact_id=pointer.artifact_id,
                revision_id=pointer.artifact_revision_id,
                member_path=pointer.member_path,
                schema_ref=pointer.schema_ref,
                media_type=pointer.media_type,
                sha256=pointer.sha256,
                max_bytes=MAX_REPORT_RESULT_BYTES,
            )
            with opened.stream as stream:
                payload = stream.read(MAX_REPORT_RESULT_BYTES + 1)
        except (ValueError, OSError):
            raise KakaoArchiveError("KAKAO_REPORT_RESULT_ARTIFACT_UNAVAILABLE") from None
        try:
            if len(payload) != opened.content_length or sha256(payload) != pointer.sha256:
                raise ValueError(_INVALID)
            result = KakaoReportCouplingResult.model_validate_json(payload)
            if canonical_bytes(result.model_dump(mode="json")) != payload:
                raise ValueError(_INVALID)
            return validate_coupling_result(prepared.work, result)
        except ValueError:
            raise KakaoArchiveError(_INVALID) from None
