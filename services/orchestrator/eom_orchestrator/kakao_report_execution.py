"""Reauthorize pinned report work and validate its exact, suggestion-only model result."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from eom_workflow.kakao_report_request import (
    REPORT_RESULT_MEMBER,
    REPORT_RESULT_REF,
    KakaoReportWork,
    KakaoReportWorkerRequest,
    validate_report_worker_bytes,
)
from eom_workflow.models import KakaoReportRoleResultHeader

from .artifacts import StagedFileSet, stage_file_set_artifact
from .control_service import ControlPlaneError

if TYPE_CHECKING:
    from eom_kakao_archive_contracts.report_coupling import KakaoReportCouplingInput
    from eom_workflow.kakao_report_result import KakaoReportRoleResult


@dataclass(frozen=True, slots=True)
class PreparedKakaoReportResult:
    result: KakaoReportRoleResult
    candidate_sha256: str
    withheld_messages: int
    withheld_groups: int
    withheld_photos: int

    def event_data(self) -> dict[str, object]:
        return {
            "kakao_report_candidate_sha256": self.candidate_sha256,
            "kakao_report_withheld_messages": self.withheld_messages,
            "kakao_report_withheld_groups": self.withheld_groups,
            "kakao_report_withheld_photos": self.withheld_photos,
        }


@dataclass(frozen=True, slots=True)
class KakaoReportExecutionContext:
    work: KakaoReportWork
    source_authorizer: Callable[[KakaoReportWork], None]
    payload: bytes = field(repr=False)
    body: KakaoReportCouplingInput = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if len(self.payload) != self.work.input_bytes:
            raise ValueError("KAKAO_REPORT_INPUT_SIZE_MISMATCH")
        object.__setattr__(
            self, "body", validate_report_worker_bytes(self.work.worker_request(), self.payload)
        )

    def authorize_work(self, work: KakaoReportWork) -> None:
        if work != self.work:
            raise ControlPlaneError("CONTROL_KAKAO_REPORT_INPUT_CHANGED", "report source differs")
        self.source_authorizer(work)

    def reauthorize(self, request: KakaoReportWorkerRequest) -> None:
        if request != self.work.worker_request():
            raise ControlPlaneError("CONTROL_KAKAO_REPORT_INPUT_CHANGED", "report request differs")
        self.authorize_work(self.work)

    def prepare_result(
        self, request: KakaoReportWorkerRequest, result: KakaoReportRoleResultHeader
    ) -> PreparedKakaoReportResult:
        from eom_kakao_archive_contracts.render import canonical_bytes, sha256
        from eom_kakao_archive_contracts.report_coupling import prepare_reviewable_coupling
        from eom_workflow.kakao_report_result import KakaoReportRoleResult

        if request != self.work.worker_request() or not isinstance(result, KakaoReportRoleResult):
            raise ValueError("KAKAO_REPORT_RESULT_CONTEXT_MISMATCH")
        reviewable = prepare_reviewable_coupling(self.body, result.output)
        return PreparedKakaoReportResult(
            result.model_copy(update={"output": reviewable.proposed}),
            sha256(canonical_bytes(result.output.model_dump(mode="json"))),
            reviewable.withheld_message_count,
            reviewable.withheld_group_count,
            reviewable.withheld_photo_count,
        )


def stage_kakao_report_result(*, result: KakaoReportRoleResult, staging: Path) -> StagedFileSet:
    """Persist only the validated candidate keys and let the existing Artifact owner commit."""
    from eom_kakao_archive_contracts.render import canonical_bytes

    with TemporaryDirectory(prefix="kakao-report-result.", dir=staging) as temporary:
        local = Path(temporary) / REPORT_RESULT_MEMBER
        local.write_bytes(canonical_bytes(result.output.model_dump(mode="json")))
        return stage_file_set_artifact(
            files={REPORT_RESULT_MEMBER: local},
            primary_file=REPORT_RESULT_MEMBER,
            job_id=result.job_id,
            logical_artifact_id=result.artifact.logical_artifact_id,
            revision_id=result.artifact.revision_id,
            artifact_type="workflow_support",
            staging=staging,
            created_at=result.completed_at,
            manifest_version="catalog-file-set/1.0",
            file_metadata={
                REPORT_RESULT_MEMBER: {
                    "schema_ref": REPORT_RESULT_REF,
                    "media_type": "application/json",
                }
            },
        )
