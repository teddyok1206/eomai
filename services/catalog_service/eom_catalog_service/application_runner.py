"""Long-running orchestrator-owned Catalog application boundary."""

from __future__ import annotations

import argparse
import os
import re
import signal
import threading
from dataclasses import replace

from eom_catalog_contracts import MAX_PDF_LEARNING_ANALYSIS_RECOVERIES
from eom_identity_service.models import OperatorRecord
from eom_orchestrator.completed_public_ranking_artifact import CompletedPublicRankingArtifactStore
from eom_orchestrator.database import build_engine
from pydantic import ValidationError

from eom_catalog_service.application_server import CatalogApplicationServer
from eom_catalog_service.approved_item_graph_publication_service import (
    ApprovedItemGraphPublicationService,
)
from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.content_planning_service import ContentPlanningService
from eom_catalog_service.content_workbook_import_service import ContentWorkbookImportService
from eom_catalog_service.curated_document_assembly_service import CuratedDocumentAssemblyService
from eom_catalog_service.document_review_evidence_service import (
    DocumentReviewEvidenceService,
)
from eom_catalog_service.document_review_hwpx_correction_service import (
    DocumentReviewHwpxCorrectionService,
)
from eom_catalog_service.document_review_pdf_annotation_service import (
    DocumentReviewPdfAnnotationService,
)
from eom_catalog_service.external_item_document_media import ExternalItemDocumentMediaService
from eom_catalog_service.external_item_learning_authorization_service import (
    CatalogExternalItemLearningAuthorizationService,
)
from eom_catalog_service.external_item_preview_projection import (
    ExternalItemPreviewProjectionService,
)
from eom_catalog_service.inference_transfer_metadata_service import (
    CatalogInferenceTransferMetadataService,
)
from eom_catalog_service.inference_transfer_read_timing import configure_read_stage_logging
from eom_catalog_service.inference_transfer_snapshot_catalog_adapter import (
    CatalogInferenceTransferSnapshotSourceAdapter,
)
from eom_catalog_service.inference_transfer_snapshot_service import (
    InferenceTransferSnapshotApplicationService,
)
from eom_catalog_service.inference_transfer_workflow_read import (
    CatalogInferenceTransferWorkflowReadService,
)
from eom_catalog_service.item_content_import import StructuredItemContentImportService
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_capture_composition import (
    build_kakao_capture_intake,
    build_kakao_supervised_source_workspace,
)
from eom_catalog_service.kakao_collection_composition import build_kakao_collection_continuation
from eom_catalog_service.kakao_collection_source_composition import (
    build_configured_kakao_collection_attempts,
)
from eom_catalog_service.kakao_concept_authorization import CatalogKakaoConceptAuthorizationService
from eom_catalog_service.kakao_delivery_composition import build_kakao_delivery_application
from eom_catalog_service.kakao_manual_composition import build_kakao_manual_runtime
from eom_catalog_service.kakao_question_composition import build_kakao_question_application
from eom_catalog_service.kakao_report_composition import build_configured_kakao_reports
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_catalog_service.kakao_roster_composition import build_configured_kakao_roster
from eom_catalog_service.kakao_student_archive_composition import (
    build_student_archive_projection,
    student_archive_recorder,
)
from eom_catalog_service.kakao_student_service import KakaoStudentService
from eom_catalog_service.kakao_supervised_service import build_kakao_supervised_service
from eom_catalog_service.knowledge_analysis_batch_models import (
    KnowledgeAnalysisBatchRangeRecord,
    KnowledgeAnalysisBatchRecord,
)
from eom_catalog_service.knowledge_analysis_batch_service import KnowledgeAnalysisBatchService
from eom_catalog_service.knowledge_analysis_service import KnowledgeAnalysisApplicationService
from eom_catalog_service.knowledge_retrieval_service import KnowledgeRetrievalApplicationService
from eom_catalog_service.legacy_assessment_rights import (
    RegisteredAssessmentRightsPolicyResolver,
)
from eom_catalog_service.legacy_item_acceptance_service import (
    AutomaticLegacyItemAcceptanceService,
    LegacyItemAcceptanceService,
)
from eom_catalog_service.legacy_item_automation_service import (
    LegacyItemAutomaticLearningService,
)
from eom_catalog_service.legacy_item_extraction_batch_models import (
    LegacyItemExtractionBatchRecord,
    LegacyItemExtractionBatchWorkUnitRecord,
)
from eom_catalog_service.legacy_item_extraction_batch_service import (
    LegacyItemExtractionBatchService,
)
from eom_catalog_service.legacy_item_graph_learning_service import (
    MAX_AUTOMATIC_GRAPH_BATCH_SIZE,
    LegacyItemGraphLearningService,
)
from eom_catalog_service.legacy_item_learning_service import (
    LegacyItemLearningCoordinator,
    LegacyItemLearningPresetPin,
)
from eom_catalog_service.legacy_item_promotion_service import LegacyItemPromotionService
from eom_catalog_service.legacy_usage_models import LegacyUsageImportRecord
from eom_catalog_service.material_learning_authorization import (
    CatalogMaterialLearningAuthorizationService,
)
from eom_catalog_service.material_learning_intake import MaterialLearningIntakeService
from eom_catalog_service.material_learning_read import MaterialLearningReadService
from eom_catalog_service.material_learning_source import MaterialLearningSourceService
from eom_catalog_service.material_native_item_read import MaterialNativeItemReadService
from eom_catalog_service.material_native_preparation_runtime import (
    build_material_native_preparation,
)
from eom_catalog_service.mock_exam_assembly_service import MockExamAssemblyService
from eom_catalog_service.mock_exam_item_review_publication_service import (
    MockExamItemReviewPublicationService,
)
from eom_catalog_service.office_conversion_profiles import CHOICE_LAYOUT_OFFICE_PROFILE
from eom_catalog_service.office_document_review_intake import OfficeDocumentReviewIntakeService
from eom_catalog_service.pdf_document_review_intake import PdfDocumentReviewIntakeService
from eom_catalog_service.registry_service import RegistryService
from eom_catalog_service.runtime_privileges import catalog_runtime_privileges_ready
from eom_catalog_service.settings import CatalogSettings
from eom_catalog_service.similarity_read_runtime import (
    SimilarityReaderRuntimeError,
    build_catalog_exam_similarity_reads,
    build_catalog_item_similarity_publications,
    build_catalog_similarity_context_reads,
    build_catalog_workflow_similarity_reads,
)
from eom_catalog_service.similarity_read_service import CatalogSimilarityContextReadService

_RUNTIME_MODEL_TABLES = (
    OperatorRecord.__table__,
    LegacyUsageImportRecord.__table__,
    KnowledgeAnalysisBatchRecord.__table__,
    KnowledgeAnalysisBatchRangeRecord.__table__,
    LegacyItemExtractionBatchRecord.__table__,
    LegacyItemExtractionBatchWorkUnitRecord.__table__,
)
_LEGACY_BATCH_ID_PATTERN = re.compile(r"\Alegacybatch_[0-9a-f]{32}\Z", re.ASCII)
_ANALYSIS_RUN_ID_PATTERN = re.compile(r"\Aanalysisrun_[0-9a-f]{32}\Z", re.ASCII)


def _legacy_automation_batch_ids() -> tuple[str, ...]:
    configured = os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_BATCH_IDS")
    if configured is None:
        configured = os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_BATCH_ID", "")
    values = tuple(value.strip() for value in configured.split(",") if value.strip())
    if (
        not values
        or len(values) > 32
        or len(values) != len(set(values))
        or any(_LEGACY_BATCH_ID_PATTERN.fullmatch(value) is None for value in values)
    ):
        return ()
    return values


def _legacy_automation_retry_analysis_run_ids() -> tuple[str, ...]:
    configured = os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_RETRY_ANALYSIS_RUN_IDS", "")
    values = tuple(value.strip() for value in configured.split(",") if value.strip())
    if (
        len(values) > MAX_PDF_LEARNING_ANALYSIS_RECOVERIES
        or len(values) != len(set(values))
        or any(_ANALYSIS_RUN_ID_PATTERN.fullmatch(value) is None for value in values)
    ):
        return ()
    return values


def _legacy_automation_graph_batch_size() -> int | None:
    configured = os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_GRAPH_BATCH_SIZE", "16")
    try:
        value = int(configured)
    except ValueError:
        return None
    return value if 1 <= value <= MAX_AUTOMATIC_GRAPH_BATCH_SIZE else None


def _legacy_automation_preset_pin() -> LegacyItemLearningPresetPin | None:
    values = {
        "preset_id": os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_PRESET_ID"),
        "preset_revision_id": os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_PRESET_REVISION_ID"),
        "preset_content_sha256": os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_PRESET_SHA256"),
        "capacity_policy_id": os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_CAPACITY_POLICY_ID"),
        "capacity_policy_revision_id": os.environ.get(
            "EOM_LEGACY_ITEM_AUTOMATION_CAPACITY_POLICY_REVISION_ID"
        ),
        "capacity_policy_content_sha256": os.environ.get(
            "EOM_LEGACY_ITEM_AUTOMATION_CAPACITY_POLICY_SHA256"
        ),
        "capacity_current_revision_id": os.environ.get(
            "EOM_LEGACY_ITEM_AUTOMATION_CAPACITY_CURRENT_REVISION_ID"
        ),
        "capacity_current_content_sha256": os.environ.get(
            "EOM_LEGACY_ITEM_AUTOMATION_CAPACITY_CURRENT_SHA256"
        ),
    }
    if any(value is None for value in values.values()):
        return None
    try:
        return LegacyItemLearningPresetPin.model_validate(values)
    except ValidationError:
        return None


def serve() -> int:
    engine = build_engine()
    server: CatalogApplicationServer | None = None
    thread: threading.Thread | None = None
    manual_thread: threading.Thread | None = None
    collection_thread: threading.Thread | None = None
    student_archive_thread: threading.Thread | None = None
    pdf_thread: threading.Thread | None = None
    concept_thread: threading.Thread | None = None
    report_thread: threading.Thread | None = None
    stopping = threading.Event()

    def stop(_signum: int, _frame: object) -> None:
        stopping.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        with engine.connect() as connection:
            if not catalog_runtime_privileges_ready(connection):
                print("CATALOG_RUNTIME_DATABASE_PRIVILEGES_UNAVAILABLE", flush=True)
                return 1
        automation_mode = os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_MODE", "DISABLED")
        if automation_mode not in {"DISABLED", "AUTO_ACCEPT_AND_LEARN"}:
            print("LEGACY_ITEM_AUTOMATION_MODE_INVALID", flush=True)
            return 1
        knowledge_analysis = KnowledgeAnalysisApplicationService(engine)
        knowledge_analysis_batches = KnowledgeAnalysisBatchService(
            engine,
            analysis=knowledge_analysis,
        )
        automatic_acceptance = None
        automatic_learning = None
        if automation_mode == "AUTO_ACCEPT_AND_LEARN":
            extraction_batch_ids = _legacy_automation_batch_ids()
            retry_analysis_run_ids = _legacy_automation_retry_analysis_run_ids()
            content_pack_release_id = os.environ.get("EOM_LEGACY_ITEM_AUTOMATION_PACK_RELEASE_ID")
            risk_policy_revision_id = os.environ.get(
                "EOM_LEGACY_ITEM_AUTOMATION_RISK_POLICY_REVISION_ID"
            )
            graph_access_policy_revision_id = os.environ.get(
                "EOM_LEGACY_ITEM_AUTOMATION_GRAPH_ACCESS_POLICY_REVISION_ID"
            )
            graph_batch_size = _legacy_automation_graph_batch_size()
            preset_pin = _legacy_automation_preset_pin()
            if (
                not extraction_batch_ids
                or not content_pack_release_id
                or not risk_policy_revision_id
                or not graph_access_policy_revision_id
                or graph_batch_size is None
                or preset_pin is None
            ):
                print("LEGACY_ITEM_AUTOMATION_CONFIGURATION_INCOMPLETE", flush=True)
                return 1
            artifacts = CatalogArtifactService(engine)
            rights = RegisteredAssessmentRightsPolicyResolver(engine)
            acceptance = LegacyItemAcceptanceService(
                engine,
                rights=rights,
                artifacts=artifacts,
            )
            automatic_acceptance = AutomaticLegacyItemAcceptanceService(
                engine,
                acceptance=acceptance,
                artifacts=artifacts,
            )
            promotion = LegacyItemPromotionService(
                engine,
                rights=rights,
                artifacts=artifacts,
            )
            learning = LegacyItemLearningCoordinator(
                engine,
                promotion=promotion,
                analyses=knowledge_analysis,
            )
            learning.require_preset_pin(preset_pin)
            graph_learning = LegacyItemGraphLearningService(
                engine,
                extraction_batch_ids=extraction_batch_ids,
                access_policy_revision_id=graph_access_policy_revision_id,
            )
            automatic_learning = LegacyItemAutomaticLearningService(
                engine,
                extraction_batch_ids=extraction_batch_ids,
                retry_analysis_run_ids=retry_analysis_run_ids,
                content_pack_release_id=content_pack_release_id,
                risk_policy_revision_id=risk_policy_revision_id,
                preset_pin=preset_pin,
                graph=graph_learning,
                graph_batch_size=graph_batch_size,
                learning=learning,
                analyses=knowledge_analysis,
            )
        legacy_extraction_batches = LegacyItemExtractionBatchService(
            engine,
            automatic_acceptance=automatic_acceptance,
        )
        knowledge_retrieval = KnowledgeRetrievalApplicationService(engine)
        from eom_catalog_service.chat_knowledge_resolution import ChatKnowledgeResolutionService
        from eom_catalog_service.chat_rag_resolution import ChatRagResolutionService

        mixed_read_pin = os.environ.get("EOM_MIXED_SIMILARITY_READ_CONFIG_SHA256")
        public_read_pin = os.environ.get("EOM_PUBLIC_SIMILARITY_READ_CONFIG_SHA256")
        if mixed_read_pin is None and public_read_pin is None:
            similarity_reads = build_catalog_similarity_context_reads(
                engine,
                mode=os.environ.get("EOM_SIMILARITY_READ_MODE", "DISABLED"),
                configuration_raw_sha256=os.environ.get("EOM_SIMILARITY_READ_CONFIG_SHA256"),
            )
        else:
            similarity_reads = build_catalog_similarity_context_reads(
                engine,
                mode=os.environ.get("EOM_SIMILARITY_READ_MODE", "DISABLED"),
                configuration_raw_sha256=os.environ.get("EOM_SIMILARITY_READ_CONFIG_SHA256"),
                mixed_configuration_raw_sha256=mixed_read_pin,
                public_configuration_raw_sha256=public_read_pin,
            )
        item_similarity_publications = build_catalog_item_similarity_publications(
            mode=os.environ.get("EOM_ITEM_SIMILARITY_PUBLICATION_MODE", "DISABLED"),
            context_reads=similarity_reads,
            source_commit=os.environ.get("EOM_RUNTIME_SOURCE_COMMIT"),
        )
        if similarity_reads is not None and item_similarity_publications is not None:
            similarity_reads = CatalogSimilarityContextReadService(
                similarity_reads.owner,
                mixed_owner=similarity_reads.mixed_owner,
                public_owner=similarity_reads.public_owner,
                saved_public_rankings=CompletedPublicRankingArtifactStore(
                    item_similarity_publications.publisher,
                    source_commit=item_similarity_publications.source_commit,
                ),
            )
        external_item_documents = ExternalItemDocumentMediaService(engine)
        external_item_previews = ExternalItemPreviewProjectionService(
            engine, profile=CHOICE_LAYOUT_OFFICE_PROFILE
        )
        manual = build_kakao_manual_runtime(engine, os.environ)
        archive_recorder = student_archive_recorder(os.environ)
        collection_attempts = build_configured_kakao_collection_attempts(
            engine, os.environ, record_student_archive=archive_recorder
        )
        archive_projection = (
            build_student_archive_projection(engine, collection_attempts)
            if archive_recorder is not None
            else None
        )
        supervised = build_kakao_supervised_service(
            engine, os.environ, manual=manual, attempts=collection_attempts
        )
        captures = build_kakao_capture_intake(engine, manual)
        try:
            supervised_sources = build_kakao_supervised_source_workspace(
                engine,
                mode=os.environ.get("EOM_KAKAO_SUPERVISED_SOURCE_MODE", "DISABLED"),
                intake=captures,
                supervised=supervised,
                attempts=collection_attempts,
                archive_enabled=archive_projection is not None,
            )
        except ValueError:
            print("KAKAO_SUPERVISED_SOURCE_CONFIGURATION_INVALID", flush=True)
            supervised_sources = None
        collection = build_kakao_collection_continuation(
            engine, os.environ, manual=manual, attempts=collection_attempts
        )
        questions = build_kakao_question_application(
            engine,
            concept_mode=os.environ.get("EOM_KAKAO_CONCEPT_MODE", "DISABLED"),
            collection_attempts=collection_attempts,
        )
        try:
            reports = build_configured_kakao_reports(
                engine,
                mode=os.environ.get("EOM_KAKAO_REPORT_MODE", "DISABLED"),
                source_commit=os.environ.get("EOM_RUNTIME_SOURCE_COMMIT"),
                collection_attempts=collection_attempts,
                questions=questions.questions,
            )
        except ValueError:
            print("KAKAO_REPORT_CONFIGURATION_INVALID", flush=True)
            reports = None
        delivery = build_kakao_delivery_application(
            engine, questions.questions, os.environ, concepts=questions.concepts
        )
        try:
            roster = build_configured_kakao_roster(
                engine, credentials_directory=os.environ.get("CREDENTIALS_DIRECTORY")
            )
        except KakaoArchiveError:
            # Other Kakao or Catalog features must not depend on the optional phone vault.
            print("KAKAO_ROSTER_PHONE_PROTECTION_UNAVAILABLE", flush=True)
            roster = None
        server = CatalogApplicationServer(
            StructuredItemContentImportService(engine),
            RegistryService(engine),
            knowledge_analysis,
            knowledge_analysis_batches,
            knowledge_retrieval,
            chat_knowledge=ChatKnowledgeResolutionService(engine),
            chat_rag=ChatRagResolutionService(engine),
            inference_transfer_metadata=CatalogInferenceTransferMetadataService(engine),
            similarity_context_reads=similarity_reads,
            exam_similarity_reads=build_catalog_exam_similarity_reads(
                engine,
                mode=os.environ.get("EOM_EXAM_SIMILARITY_READ_MODE", "DISABLED"),
                configuration_raw_sha256=os.environ.get("EOM_EXAM_SIMILARITY_READ_CONFIG_SHA256"),
            ),
            item_similarity_publications=item_similarity_publications,
            workflow_similarity_reads=build_catalog_workflow_similarity_reads(
                mode=os.environ.get("EOM_WORKFLOW_SIMILARITY_READ_MODE", "DISABLED"),
                context_reads=similarity_reads,
            ),
            inference_transfer_snapshot=InferenceTransferSnapshotApplicationService(
                CatalogInferenceTransferSnapshotSourceAdapter(engine),
            ),
            inference_transfer_workflow_reads=CatalogInferenceTransferWorkflowReadService(engine),
            approved_item_graph_publication=ApprovedItemGraphPublicationService(engine),
            mock_exam_item_reviews=MockExamItemReviewPublicationService(engine),
            mock_exam_assemblies=MockExamAssemblyService(engine),
            pdf_document_review_intake=PdfDocumentReviewIntakeService(engine),
            office_document_review_intake=OfficeDocumentReviewIntakeService(engine),
            material_learning_sources=MaterialLearningSourceService(engine),
            material_learning_intake=MaterialLearningIntakeService(engine),
            material_learning_reads=MaterialLearningReadService(engine),
            material_native_preparation=build_material_native_preparation(
                engine, CatalogSettings.from_environment(), environment=os.environ
            ),
            material_native_item_reads=MaterialNativeItemReadService(engine),
            material_learning_authorizations=CatalogMaterialLearningAuthorizationService(
                engine, CatalogSettings.from_environment()
            ),
            kakao_concept_authorizations=(
                CatalogKakaoConceptAuthorizationService(questions.concepts)
                if questions.concepts is not None
                else None
            ),
            kakao_report_authorizations=reports.authorization if reports is not None else None,
            kakao_reports=reports.workspace if reports is not None else None,
            document_review_hwpx_corrections=DocumentReviewHwpxCorrectionService(engine),
            document_review_pdf_annotations=DocumentReviewPdfAnnotationService(engine),
            external_item_documents=external_item_documents,
            external_item_previews=external_item_previews,
            external_item_learning_authorization=CatalogExternalItemLearningAuthorizationService(
                # Existing creative plans pin the legacy PDF generation. Current
                # UI previews must not change their late source authorization.
                engine,
                ExternalItemPreviewProjectionService(engine),
            ),
            curated_document_assemblies=CuratedDocumentAssemblyService(
                engine, external_item_documents
            ),
            content_planning=ContentPlanningService(engine),
            content_workbook_import=ContentWorkbookImportService(engine),
            kakao_archive=KakaoArchiveService(engine),
            kakao_students=KakaoStudentService(engine),
            kakao_roster=roster,
            kakao_rooms=KakaoRoomService(engine),
            kakao_questions=questions,
            kakao_delivery=delivery.application,
            kakao_manual=(replace(manual.application, supervised=supervised) if manual else None),
            kakao_captures=captures,
            kakao_supervised_sources=supervised_sources,
            kakao_collections=collection.collection.collections if collection is not None else None,
            kakao_periodic_windows=collection.periodic_windows if collection is not None else None,
            kakao_roster_recovery=collection.roster_recovery if collection is not None else None,
            document_review_evidence=DocumentReviewEvidenceService(
                engine,
                retrieval=knowledge_retrieval,
            ),
        )
        thread = threading.Thread(
            target=server.serve_forever,
            name="eom-catalog-application",
            daemon=True,
        )
        thread.start()
        if collection is not None:
            collection_coordinator = collection

            def advance_collection() -> None:
                previous = "IDLE"
                while not stopping.wait(timeout=1):
                    try:
                        progress = collection_coordinator.advance_once()
                    except Exception:
                        progress = "ERROR"
                    if progress == "ERROR" and previous != "ERROR":
                        print("KAKAO_COLLECTION_RECONCILIATION_REQUIRED", flush=True)
                    previous = progress

            collection_thread = threading.Thread(
                target=advance_collection, name="eom-kakao-collection", daemon=True
            )
            collection_thread.start()
        if archive_projection is not None:
            student_archive = archive_projection

            def advance_student_archive() -> None:
                previous = "IDLE"
                progress: str
                while not stopping.wait(timeout=2):
                    try:
                        progress = student_archive.advance_once()
                    except Exception:
                        progress = "ERROR"
                    if progress in {"RETRY", "WITHHELD", "ERROR"} and progress != previous:
                        print("KAKAO_STUDENT_ARCHIVE_RECONCILIATION_REQUIRED", flush=True)
                    previous = progress

            student_archive_thread = threading.Thread(
                target=advance_student_archive, name="eom-kakao-student-archive", daemon=True
            )
            student_archive_thread.start()
        if questions.concept_coordinator is not None:
            concept_coordinator = questions.concept_coordinator

            def advance_concepts() -> None:
                previous_error = None
                while not stopping.wait(timeout=15):
                    progress = concept_coordinator.advance_once()
                    if progress.state == "ERROR" and progress.error_code != previous_error:
                        print("KAKAO_CONCEPT_CONTINUATION_REQUIRES_ATTENTION", flush=True)
                    previous_error = progress.error_code

            concept_thread = threading.Thread(
                target=advance_concepts, name="eom-kakao-concepts", daemon=True
            )
            concept_thread.start()
        if reports is not None:
            report_execution = reports.execution

            def advance_reports() -> None:
                error_seen = False
                while not stopping.wait(timeout=2):
                    try:
                        report_execution.advance_once()
                        error_seen = False
                    except Exception:
                        if not error_seen:
                            print("KAKAO_REPORT_CONTINUATION_REQUIRES_ATTENTION", flush=True)
                        error_seen = True

            report_thread = threading.Thread(
                target=advance_reports, name="eom-kakao-reports", daemon=True
            )
            report_thread.start()
        if delivery.coordinator is not None:
            pdf_coordinator = delivery.coordinator

            def advance_pdf() -> None:
                while not stopping.wait(timeout=0.25):
                    if pdf_coordinator.advance_once() == "ERROR":
                        print("KAKAO_PDF_RECONCILIATION_REQUIRED", flush=True)

            pdf_thread = threading.Thread(target=advance_pdf, name="eom-kakao-pdf", daemon=True)
            pdf_thread.start()
        if manual is not None:
            coordinator = manual.coordinator

            def advance_manual() -> None:
                previous = "IDLE"
                while not stopping.wait(timeout=1):
                    try:
                        status = coordinator.advance_once()
                    except Exception:
                        status = "ERROR"
                    if status == "ERROR" and previous != "ERROR":
                        print("KAKAO_MANUAL_RUNTIME_RECONCILIATION_REQUIRED", flush=True)
                    previous = status

            manual_thread = threading.Thread(
                target=advance_manual, name="eom-kakao-manual", daemon=True
            )
            manual_thread.start()
        runner_id = f"catalog-batch-runner:{os.getpid()}"
        while not stopping.wait(timeout=1):
            if not thread.is_alive():
                return 1
            try:
                knowledge_analysis_batches.advance_once(runner_id=runner_id)
            except Exception:
                # The durable claim/idempotency contract owns recovery. Do not expose source data.
                print("KNOWLEDGE_ANALYSIS_BATCH_RUNNER_ERROR", flush=True)
            if automatic_learning is not None:
                try:
                    automatic_learning.advance_once()
                except Exception:
                    # Exact Artifact and request identities make this application step replayable.
                    print("LEGACY_ITEM_AUTOMATION_RUNNER_ERROR", flush=True)
            try:
                legacy_extraction_batches.advance_once(runner_id=runner_id)
            except Exception:
                # The manifest, claim, and workflow receipts own recovery; keep logs content-free.
                print("LEGACY_ITEM_EXTRACTION_BATCH_RUNNER_ERROR", flush=True)
        return 0
    except SimilarityReaderRuntimeError:
        print("CATALOG_SIMILARITY_READ_UNAVAILABLE", flush=True)
        return 1
    except Exception:
        return 1
    finally:
        # A return/exception, not only SIGTERM, must stop resident continuations before disposal.
        stopping.set()
        if server is not None and thread is not None and thread.is_alive():
            server.shutdown()
        if server is not None:
            server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        if manual_thread is not None:
            manual_thread.join(timeout=5)
        if collection_thread is not None:
            collection_thread.join(timeout=25)  # The fixed startup adapter itself is bounded.
        if student_archive_thread is not None:
            student_archive_thread.join(timeout=5)
        if pdf_thread is not None:
            pdf_thread.join(timeout=5)
        if concept_thread is not None:
            concept_thread.join(timeout=5)
        if report_thread is not None:
            report_thread.join(timeout=5)
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="eom-catalog-application-runner")
    parser.add_argument("command", choices=("serve",))
    arguments = parser.parse_args()
    if arguments.command != "serve":  # pragma: no cover - argparse owns the invariant
        parser.error("unsupported command")
    configure_read_stage_logging()
    raise SystemExit(serve())


if __name__ == "__main__":
    main()
