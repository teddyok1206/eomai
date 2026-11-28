"""Compose the report continuation with the same accepted-source owner as collection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import Engine

if TYPE_CHECKING:
    from .kakao_collection_attempt_service import KakaoCollectionAttemptService
    from .kakao_question_service import KakaoQuestionService
    from .kakao_report_authorization import CatalogKakaoReportAuthorizationService
    from .kakao_report_batch_execution import KakaoReportBatchExecution
    from .kakao_report_workspace import KakaoReportWorkspace


@dataclass(frozen=True, slots=True)
class KakaoReportApplication:
    workspace: KakaoReportWorkspace
    execution: KakaoReportBatchExecution
    authorization: CatalogKakaoReportAuthorizationService


def build_configured_kakao_reports(
    engine: Engine,
    *,
    mode: str,
    source_commit: str | None,
    collection_attempts: KakaoCollectionAttemptService | None,
    questions: KakaoQuestionService | None = None,
) -> KakaoReportApplication | None:
    if mode == "DISABLED":
        return None
    if (
        mode != "SHARED"
        or source_commit is None
        or re.fullmatch(r"[0-9a-f]{40}", source_commit) is None
        or collection_attempts is None
    ):
        raise ValueError("KAKAO_REPORT_CONFIGURATION_INVALID")
    from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
    from eom_orchestrator.settings import Settings

    from .kakao_report_authorization import CatalogKakaoReportAuthorizationService
    from .kakao_report_batch_execution import KakaoReportBatchExecution
    from .kakao_report_batch_service import KakaoReportBatchService
    from .kakao_report_input_store import KakaoReportInputStore
    from .kakao_report_sources import KakaoReportSources
    from .kakao_report_workflow import KakaoReportWorkflowAdapter
    from .kakao_report_workspace import KakaoReportWorkspace

    artifacts = collection_attempts.artifacts
    scopes = KakaoReportSources(engine)
    batches = KakaoReportBatchService(scopes)
    publisher = ControlFileSetPublisher(
        engine,
        Settings(
            staging_root=artifacts.settings.staging_root,
            nas_artifact_root=artifacts.settings.nas_artifact_root,
        ),
    )
    inputs = KakaoReportInputStore(
        scopes, collection_attempts.sources, artifacts, publisher, source_commit=source_commit
    )
    execution = KakaoReportBatchExecution(
        batches, inputs, artifacts, KakaoReportWorkflowAdapter(scopes)
    )
    return KakaoReportApplication(
        KakaoReportWorkspace(batches, execution, artifacts, questions=questions),
        execution,
        CatalogKakaoReportAuthorizationService(scopes),
    )
