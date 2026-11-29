"""Private Unix-socket boundary for orchestrator-owned Catalog application operations."""

from __future__ import annotations

import contextlib
import grp
import hashlib
import json
import logging
import os
import pwd
import socket
import socketserver
import stat
import struct
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO, Literal, cast

from eom_catalog_contracts import (
    CATALOG_APPLICATION_MAX_MESSAGE_BYTES,
    CATALOG_APPLICATION_RUNTIME_DIRECTORY_MODE,
    CATALOG_APPLICATION_SOCKET_MODE,
    CATALOG_APPLICATION_SOCKET_PATH,
    ApplyDocumentReviewHwpxCorrections,
    ApplyDocumentReviewHwpxCorrectionsV2,
    ApplyDocumentReviewHwpxCorrectionsV3,
    ApproveItemRevisionCommandV1,
    AssessmentPageListQuery,
    AssessmentPageMediaQuery,
    CatalogApplicationErrorCode,
    CatalogApplicationRequest,
    CatalogApplicationResponse,
    CatalogAssessmentPageListResponse,
    CatalogAssessmentPageMediaResponse,
    CatalogItemComponentMediaResponse,
    CatalogItemMediaResponse,
    CreateDocumentReviewAnnotatedPdfs,
    CreateDocumentReviewAnnotatedPdfsV2,
    CreateDocumentReviewAnnotatedPdfsV3,
    CreateDocumentReviewAnnotatedPdfsV4,
    CreateDocumentReviewAnnotatedPdfsV5,
    CreateDocumentReviewAnnotatedPdfsV6,
    CreateDocumentReviewAnnotatedPdfsV7,
    CreateDocumentReviewEvidenceCommand,
    CreateDocumentReviewTextbookEvidenceCommand,
    CreateEvidenceBundleCommand,
    CreateItemProductionEvidenceCommand,
    CreateKnowledgeAnalysisBatchCommand,
    CreateKnowledgeAnalysisCommand,
    CreateKnowledgeSolutionAnalysisCommand,
    CreateMockExamAssemblyCommand,
    CreatePlannedMockExamAssemblyCommand,
    CuratedDocumentAssemblyCreateCommandV1,
    CuratedDocumentAssemblyCreateResponseV1,
    CuratedDocumentAssemblyListQueryV1,
    CuratedDocumentAssemblyListResponseV1,
    CuratedDocumentAssemblyReadQueryV1,
    CuratedDocumentAssemblyReadResponseV1,
    DocumentReviewEvidenceResponse,
    DocumentReviewHwpxCorrectionMediaQuery,
    DocumentReviewHwpxCorrectionMediaResponse,
    DocumentReviewHwpxCorrectionResponse,
    DocumentReviewPdfAnnotationMediaQuery,
    DocumentReviewPdfAnnotationMediaResponse,
    DocumentReviewPdfAnnotationResponse,
    DocumentReviewPdfAnnotationResponseV2,
    DocumentReviewPdfAnnotationResponseV3,
    DocumentReviewTextbookEvidenceResponse,
    ExternalItemDocumentMediaQuery,
    ExternalItemDocumentMediaResponse,
    ExternalItemPreviewMediaQuery,
    ExternalItemPreviewMediaResponse,
    ExternalItemPreviewPrepareCommand,
    ExternalItemPreviewPrepareResponse,
    InspectItemRevisionHwpxEligibilityQueryV1,
    InspectMockExamAssemblyQuery,
    InspectMockExamReviewEligibilityQuery,
    ItemComponentMediaQuery,
    ItemContentQuery,
    ItemMediaQuery,
    OfficeDocumentReviewIntakeCommand,
    OfficeDocumentReviewIntakeCommandV3,
    OfficeDocumentReviewIntakeResponse,
    OfficeDocumentReviewIntakeResponseV3,
    OfficeDocumentReviewMemberPointerV2,
    OfficeDocumentReviewSourcePointer,
    OfficeDocumentReviewSourcePointerV2,
    PdfDocumentReviewIntakeCommand,
    PdfDocumentReviewIntakeResponse,
    PdfDocumentReviewPageMediaQuery,
    PdfDocumentReviewPageMediaResponse,
    PreviewMockExamAssemblyPlanCommand,
    PublishApprovedItemAnalysesCommand,
    PublishMockExamItemReviewCommand,
    ReconcileKnowledgeAnalysisCommand,
    ReviewedItemContentImportCommand,
    ReviewedItemContentImportResult,
    ReviewKnowledgeAnalysisCommand,
    catalog_application_schema_route,
    validate_contract,
)
from eom_catalog_contracts.chat_private_query_scope import (
    CHAT_PRIVATE_SCOPE_REQUEST_BYTES,
    failed_chat_private_query_scope_reply,
    parse_chat_private_query_scope_request,
    validate_chat_private_query_scope_reply,
)
from eom_catalog_contracts.chat_ranked_candidate_read import (
    CHAT_RANKED_READ_REQUEST_BYTES,
    failed_chat_ranked_candidate_read_reply,
    parse_chat_ranked_candidate_read_request,
    validate_chat_ranked_candidate_read_reply,
)
from eom_catalog_contracts.content_planning_rpc import CONTENT_PLANNING_OPERATIONS
from eom_catalog_contracts.content_workbook_import import CONTENT_WORKBOOK_OPERATIONS
from eom_catalog_contracts.curated_document_assembly_library import LIBRARY_REQUEST_TYPES
from eom_catalog_contracts.curated_document_delivery_application import (
    CuratedDeliveryQuery,
    CuratedDeliveryResponse,
    CuratedDocumentDeliveryQueryV1,
    CuratedDocumentDeliveryQueryV2,
    CuratedDocumentDeliveryResponseV1,
    CuratedDocumentDeliveryResponseV2,
    delivery_contract_version,
)
from eom_catalog_contracts.kakao_archive_rpc import (
    KAKAO_BINDING_OPERATIONS,
    KAKAO_REPORT_WORKSPACE_OPERATION,
)
from eom_catalog_contracts.kakao_capture_rpc import KAKAO_CAPTURE_OPERATIONS
from eom_catalog_contracts.kakao_collection_rpc import KAKAO_COLLECTION_OPERATIONS
from eom_catalog_contracts.kakao_concept_rpc import CONCEPT_OPERATIONS
from eom_catalog_contracts.kakao_delivery_rpc import KAKAO_DELIVERY_OPERATIONS
from eom_catalog_contracts.kakao_manual_rpc import KAKAO_MANUAL_OPERATIONS
from eom_catalog_contracts.kakao_question_candidates import LIST_KAKAO_QUESTION_CANDIDATES
from eom_catalog_contracts.kakao_question_compose_rpc import COMPOSE_KAKAO_QUESTIONS
from eom_catalog_contracts.kakao_question_edit_context import READ_KAKAO_QUESTION_EDIT_CONTEXT
from eom_catalog_contracts.kakao_question_refresh import REFRESH_KAKAO_QUESTION_SOURCE
from eom_catalog_contracts.kakao_question_rpc import KAKAO_QUESTION_OPERATIONS
from eom_catalog_contracts.kakao_report_authorization import REPORT_AUTHORIZATION_OPERATION
from eom_catalog_contracts.kakao_room_rpc import KAKAO_ROOM_OPERATIONS
from eom_catalog_contracts.kakao_roster_rpc import KAKAO_ROSTER_OPERATION
from eom_catalog_contracts.kakao_student_rpc import KAKAO_STUDENT_OPERATIONS
from eom_catalog_contracts.kakao_supervised import OPERATION as KAKAO_SUPERVISED_ROOM_OPERATION
from eom_identifiers import canonical_json_bytes
from eom_item_registry import RegistryError
from eom_operator_identity import ActorContext, ActorSource, ActorType
from eom_protocol.general_chat_grounding import (
    ChatKnowledgeCatalogReply,
    ChatKnowledgeCatalogRequest,
    read_agent,
    read_grounding,
)
from eom_protocol.general_chat_rag_knowledge import (
    ChatRagCatalogReply,
    ChatRagCatalogRequest,
    read_rag,
)
from eom_protocol.general_chat_tools import (
    ChatSearchCatalogReply,
    ChatSearchCatalogRequest,
    failed_tool,
)
from eom_workflow_runner.reference_query_source_read import CatalogReferenceQueryReadOwner
from jsonschema import ValidationError as JsonSchemaValidationError
from pydantic import ValidationError

from eom_catalog_service.approved_item_graph_publication_service import (
    ApprovedItemGraphPublicationError,
    ApprovedItemGraphPublicationService,
)
from eom_catalog_service.authoring_reference_dispatch import dispatch_authoring_reference_frame
from eom_catalog_service.authoring_reference_selection import CatalogAuthoringReferenceSelection
from eom_catalog_service.catalog_workflow_socket_access import grant_catalog_workflow_socket_access
from eom_catalog_service.chat_knowledge_resolution import (
    ChatKnowledgeResolutionError,
    ChatKnowledgeResolutionService,
)
from eom_catalog_service.chat_knowledge_search import ChatKnowledgeSearchService
from eom_catalog_service.chat_rag_resolution import ChatRagResolutionService
from eom_catalog_service.content_planning_access import ContentPlanningError
from eom_catalog_service.content_planning_dispatch import dispatch_content_planning
from eom_catalog_service.content_planning_layout import ContentPlanningConflict
from eom_catalog_service.content_planning_service import ContentPlanningService
from eom_catalog_service.content_workbook_import_dispatch import dispatch_content_workbook
from eom_catalog_service.content_workbook_import_service import ContentWorkbookImportService
from eom_catalog_service.curated_delivery_inputs import CuratedDeliveryInputError
from eom_catalog_service.curated_document_assembly_item import CuratedDocumentAssemblyItemError
from eom_catalog_service.curated_document_assembly_library_dispatch import (
    dispatch_curated_assembly_library,
)
from eom_catalog_service.curated_document_assembly_resolution import (
    CuratedDocumentAssemblyResolutionError,
)
from eom_catalog_service.curated_document_assembly_service import (
    CuratedDocumentAssemblyError,
    CuratedDocumentAssemblyService,
)
from eom_catalog_service.curated_document_assembly_source import (
    CuratedDocumentAssemblySourceError,
)
from eom_catalog_service.document_review_evidence_service import (
    DocumentReviewEvidenceService,
    DocumentReviewEvidenceServiceError,
)
from eom_catalog_service.document_review_hwpx_correction_service import (
    DocumentReviewHwpxCorrectionService,
    DocumentReviewHwpxCorrectionServiceError,
)
from eom_catalog_service.document_review_pdf_annotation_service import (
    DocumentReviewPdfAnnotationService,
    DocumentReviewPdfAnnotationServiceError,
)
from eom_catalog_service.errors import CatalogError
from eom_catalog_service.exam_similarity_read_dispatch import dispatch_exam_similarity_read_frame
from eom_catalog_service.exam_similarity_read_service import CatalogExamSimilarityReadService
from eom_catalog_service.external_item_document_media import (
    ExternalItemDocumentMediaError,
    ExternalItemDocumentMediaService,
)
from eom_catalog_service.external_item_learning_authorization_dispatch import (
    dispatch_external_item_learning_authorization_frame,
)
from eom_catalog_service.external_item_learning_authorization_service import (
    CatalogExternalItemLearningAuthorizationService,
)
from eom_catalog_service.external_item_preview_projection import (
    ExternalItemPreviewProjectionService,
    ExternalItemPreviewUnavailable,
)
from eom_catalog_service.inference_transfer_metadata_dispatch import dispatch_metadata_frame
from eom_catalog_service.inference_transfer_metadata_service import (
    CatalogInferenceTransferMetadataService,
)
from eom_catalog_service.inference_transfer_snapshot_dispatch import dispatch_snapshot_frame
from eom_catalog_service.inference_transfer_snapshot_service import (
    InferenceTransferSnapshotApplicationService,
)
from eom_catalog_service.inference_transfer_workflow_dispatch import (
    dispatch_inference_transfer_workflow_frame,
)
from eom_catalog_service.inference_transfer_workflow_read import (
    CatalogInferenceTransferWorkflowReadService,
)
from eom_catalog_service.item_content_import import StructuredItemContentImportService
from eom_catalog_service.item_db_similarity_dispatch import dispatch_item_db_similarity_selection
from eom_catalog_service.item_db_similarity_selection import CatalogItemDbSimilaritySelection
from eom_catalog_service.item_similarity_publication_dispatch import (
    dispatch_item_similarity_publication_frame,
)
from eom_catalog_service.item_similarity_publication_service import (
    CatalogItemSimilarityPublicationService,
)
from eom_catalog_service.kakao_archive_dispatch import dispatch_kakao_binding
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_capture_dispatch import dispatch_kakao_capture
from eom_catalog_service.kakao_collection_dispatch import dispatch_kakao_collection
from eom_catalog_service.kakao_concept_authorization import (
    CatalogKakaoConceptAuthorizationService,
    dispatch_kakao_concept_authorization,
)
from eom_catalog_service.kakao_concept_dispatch import dispatch_kakao_concept
from eom_catalog_service.kakao_delivery_application import KakaoDeliveryApplication
from eom_catalog_service.kakao_delivery_dispatch import dispatch_kakao_delivery
from eom_catalog_service.kakao_manual_dispatch import KakaoManualApplication, dispatch_kakao_manual
from eom_catalog_service.kakao_question_compose_dispatch import dispatch_kakao_compose
from eom_catalog_service.kakao_question_composition import KakaoQuestionApplication
from eom_catalog_service.kakao_question_dispatch import dispatch_kakao_question
from eom_catalog_service.kakao_report_authorization import (
    CatalogKakaoReportAuthorizationService,
    dispatch_kakao_report_authorization,
)
from eom_catalog_service.kakao_report_dispatch import dispatch_kakao_report
from eom_catalog_service.kakao_room_dispatch import dispatch_kakao_room
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_catalog_service.kakao_roster_dispatch import dispatch_kakao_roster
from eom_catalog_service.kakao_student_dispatch import dispatch_kakao_student
from eom_catalog_service.kakao_student_roster_service import KakaoStudentRosterService
from eom_catalog_service.kakao_student_service import KakaoStudentService
from eom_catalog_service.knowledge_analysis_batch_service import (
    KnowledgeAnalysisBatchService,
    KnowledgeAnalysisBatchServiceError,
)
from eom_catalog_service.knowledge_analysis_service import (
    KnowledgeAnalysisApplicationService,
    KnowledgeAnalysisServiceError,
)
from eom_catalog_service.knowledge_retrieval_service import (
    KnowledgeRetrievalApplicationService,
    KnowledgeRetrievalServiceError,
)
from eom_catalog_service.material_learning_authorization import (
    CatalogMaterialLearningAuthorizationService,
)
from eom_catalog_service.material_learning_dispatch import (
    MATERIAL_LEARNING_OPERATIONS,
    dispatch_material_learning,
)
from eom_catalog_service.material_learning_intake import MaterialLearningIntakeService
from eom_catalog_service.material_learning_read import MaterialLearningReadService
from eom_catalog_service.material_learning_source import MaterialLearningSourceService
from eom_catalog_service.material_native_item_read import MaterialNativeItemReadService
from eom_catalog_service.material_native_item_read_dispatch import (
    MATERIAL_NATIVE_READ_OPERATIONS,
    dispatch_native_material_item_read,
)
from eom_catalog_service.material_native_preparation import MaterialNativePreparationService
from eom_catalog_service.mock_exam_assembly_service import (
    MockExamAssemblyError,
    MockExamAssemblyService,
)
from eom_catalog_service.mock_exam_item_review_publication_service import (
    MockExamItemReviewPublicationError,
    MockExamItemReviewPublicationService,
)
from eom_catalog_service.office_document_converter import OfficeDocumentConversionError
from eom_catalog_service.office_document_review_intake import (
    OfficeDocumentReviewIntakeError,
    OfficeDocumentReviewIntakeService,
)
from eom_catalog_service.pdf_document_review_intake import (
    PdfDocumentReviewIntakeError,
    PdfDocumentReviewIntakeService,
)
from eom_catalog_service.registry_service import RegistryService
from eom_catalog_service.review_textbook_evidence_service import ReviewTextbookEvidenceError
from eom_catalog_service.similarity_read_dispatch import dispatch_similarity_read_frame
from eom_catalog_service.similarity_read_service import CatalogSimilarityContextReadService
from eom_catalog_service.workflow_similarity_read_dispatch import (
    dispatch_workflow_similarity_read_frame,
)
from eom_catalog_service.workflow_similarity_read_service import (
    CatalogWorkflowSimilarityReadService,
)

_LOGGER = logging.getLogger(__name__)
if TYPE_CHECKING:
    from eom_catalog_service.kakao_capture_intake_service import KakaoCaptureIntakeService
    from eom_catalog_service.kakao_collection_service import KakaoCollectionService
    from eom_catalog_service.kakao_periodic_window_service import KakaoPeriodicWindowService
    from eom_catalog_service.kakao_report_workspace import KakaoReportWorkspace
    from eom_catalog_service.kakao_scheduled_roster_recovery import KakaoScheduledRosterRecovery
    from eom_catalog_service.kakao_supervised_source_workspace import KakaoSupervisedSourceWorkspace
CATALOG_APPLICATION_SOCKET = Path(CATALOG_APPLICATION_SOCKET_PATH)
MAX_MESSAGE_BYTES = CATALOG_APPLICATION_MAX_MESSAGE_BYTES
SOCKET_MODE = CATALOG_APPLICATION_SOCKET_MODE
RUNTIME_DIRECTORY_MODE = CATALOG_APPLICATION_RUNTIME_DIRECTORY_MODE


class _ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    block_on_close = True


class _CatalogApplicationHandler(socketserver.StreamRequestHandler):
    server: CatalogApplicationServer

    def handle(self) -> None:
        if not self.server.peer_is_allowed(self.request):
            return
        raw = self.rfile.readline(MAX_MESSAGE_BYTES + 1)
        if not raw.endswith(b"\n") or len(raw) > MAX_MESSAGE_BYTES:
            self.server.write_error(
                self.wfile,
                "GET_ITEM_CONTENT",
                CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
            )
            return
        operation = "GET_ITEM_CONTENT"
        content_schema_version: str | None = None
        try:
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
            raw_operation = value.get("operation")
            if not self.server.peer_can_operate(self.request, raw_operation):
                return
            if isinstance(raw_operation, str) and raw_operation in KAKAO_BINDING_OPERATIONS:
                self.wfile.write(dispatch_kakao_binding(self.server.kakao_archive, value))
                self.wfile.flush()
                return
            if raw_operation == KAKAO_SUPERVISED_ROOM_OPERATION or (
                isinstance(raw_operation, str) and raw_operation in KAKAO_MANUAL_OPERATIONS
            ):
                self.wfile.write(dispatch_kakao_manual(self.server.kakao_manual, value))
                self.wfile.flush()
                return
            if isinstance(raw_operation, str) and raw_operation in KAKAO_CAPTURE_OPERATIONS:
                self.wfile.write(
                    dispatch_kakao_capture(
                        self.server.kakao_captures,
                        value,
                        sources=self.server.kakao_supervised_sources,
                    )
                )
                self.wfile.flush()
                return
            if isinstance(raw_operation, str) and raw_operation in KAKAO_COLLECTION_OPERATIONS:
                captures = self.server.kakao_captures
                self.wfile.write(
                    dispatch_kakao_collection(
                        self.server.kakao_collections,
                        value,
                        periodic=self.server.kakao_periodic_windows,
                        roster_recovery=self.server.kakao_roster_recovery,
                        intake=captures.intake if captures is not None else None,
                    )
                )
                self.wfile.flush()
                return
            if isinstance(raw_operation, str) and raw_operation in KAKAO_STUDENT_OPERATIONS:
                self.wfile.write(dispatch_kakao_student(self.server.kakao_students, value))
                self.wfile.flush()
                return
            if raw_operation == KAKAO_ROSTER_OPERATION:
                self.wfile.write(dispatch_kakao_roster(self.server.kakao_roster, value))
                self.wfile.flush()
                return
            if raw_operation == KAKAO_REPORT_WORKSPACE_OPERATION:
                dispatch_kakao_report(self.server.kakao_reports, value, cast(BinaryIO, self.wfile))
                return
            if isinstance(raw_operation, str) and raw_operation in KAKAO_ROOM_OPERATIONS:
                self.wfile.write(dispatch_kakao_room(self.server.kakao_rooms, value))
                self.wfile.flush()
                return
            if isinstance(raw_operation, str) and raw_operation in CONCEPT_OPERATIONS:
                dispatch_kakao_concept(
                    self.server.kakao_questions, value, cast(BinaryIO, self.wfile)
                )
                return
            if isinstance(raw_operation, str) and raw_operation in KAKAO_DELIVERY_OPERATIONS:
                dispatch_kakao_delivery(
                    self.server.kakao_delivery, value, cast(BinaryIO, self.wfile)
                )
                return
            if raw_operation == COMPOSE_KAKAO_QUESTIONS:
                questions = self.server.kakao_questions
                self.wfile.write(
                    dispatch_kakao_compose(None if questions is None else questions.composer, value)
                )
                self.wfile.flush()
                return
            if isinstance(raw_operation, str) and (
                raw_operation in KAKAO_QUESTION_OPERATIONS
                or raw_operation
                in (
                    READ_KAKAO_QUESTION_EDIT_CONTEXT,
                    LIST_KAKAO_QUESTION_CANDIDATES,
                    REFRESH_KAKAO_QUESTION_SOURCE,
                )
            ):
                questions = self.server.kakao_questions
                dispatch_kakao_question(
                    None if questions is None else questions.questions,
                    None if questions is None else questions.reads,
                    value,
                    cast(BinaryIO, self.wfile),
                )
                return
            if isinstance(raw_operation, str) and raw_operation in CONTENT_PLANNING_OPERATIONS:
                self.wfile.write(dispatch_content_planning(self.server.content_planning, value))
                self.wfile.flush()
                return
            if isinstance(raw_operation, str) and raw_operation in CONTENT_WORKBOOK_OPERATIONS:
                self.request.settimeout(120.0)
                dispatch_content_workbook(
                    self.server.content_workbook_import,
                    value,
                    cast(BinaryIO, self.rfile),
                    cast(BinaryIO, self.wfile),
                )
                return
            if raw_operation == "AUTHORIZE_KAKAO_CONCEPT_INPUT":
                self.wfile.write(
                    dispatch_kakao_concept_authorization(
                        value, self.server.kakao_concept_authorizations
                    )
                )
                self.wfile.flush()
                return
            if raw_operation == REPORT_AUTHORIZATION_OPERATION:
                self.wfile.write(
                    dispatch_kakao_report_authorization(
                        value, self.server.kakao_report_authorizations
                    )
                )
                self.wfile.flush()
                return
            if isinstance(raw_operation, str) and raw_operation in MATERIAL_LEARNING_OPERATIONS:
                if raw_operation == "PREPARE_NATIVE_MATERIAL_EXAM":
                    self.request.settimeout(300.0)
                dispatch_material_learning(
                    value,
                    cast(BinaryIO, self.rfile),
                    cast(BinaryIO, self.wfile),
                    sources=self.server.material_learning_sources,
                    intake=self.server.material_learning_intake,
                    reads=self.server.material_learning_reads,
                    authorizations=self.server.material_learning_authorizations,
                    native_preparation=self.server.material_native_preparation,
                )
                return
            if isinstance(raw_operation, str) and raw_operation in MATERIAL_NATIVE_READ_OPERATIONS:
                self.request.settimeout(120.0)
                dispatch_native_material_item_read(
                    value,
                    cast(BinaryIO, self.wfile),
                    service=self.server.material_native_item_reads,
                )
                self.wfile.flush()
                return
            if raw_operation == "GET_ITEM_VISUAL_PRESENTATION":
                from eom_catalog_service.item_visual_presentation_dispatch import (
                    dispatch_item_visual_presentation,
                )

                self.wfile.write(dispatch_item_visual_presentation(self.server.registry, raw))
                self.wfile.flush()
                return
            if raw_operation == "RESOLVE_REGISTERED_VARIATION_SOURCE":
                from eom_catalog_service.registered_variation_selection import (
                    dispatch_registered_variation_selection,
                )

                self.wfile.write(dispatch_registered_variation_selection(self.server.registry, raw))
                self.wfile.flush()
                return
            if raw_operation == "AUTHORIZE_EXTERNAL_ITEM_LEARNING_INPUT":
                self.wfile.write(
                    dispatch_external_item_learning_authorization_frame(
                        self.server.external_item_learning_authorization, raw
                    )
                )
                self.wfile.flush()
                return
            if raw_operation == "READ_EXAM_SIMILARITY_OBSERVATION":
                self.wfile.write(
                    dispatch_exam_similarity_read_frame(self.server.exam_similarity_reads, raw)
                )
                self.wfile.flush()
                return
            if raw_operation == "SELECT_ITEM_AUTHORING_REFERENCE":
                self.wfile.write(
                    dispatch_authoring_reference_frame(
                        self.server.authoring_reference_selection, raw
                    )
                )
                self.wfile.flush()
                return
            if raw_operation == "READ_WORKFLOW_SIMILARITY_MATERIALS":
                self.wfile.write(
                    dispatch_workflow_similarity_read_frame(
                        self.server.workflow_similarity_reads, raw
                    )
                )
                self.wfile.flush()
                return
            if raw_operation == "READ_SIMILARITY_CONTEXT":
                self.wfile.write(
                    dispatch_similarity_read_frame(self.server.similarity_context_reads, raw)
                )
                self.wfile.flush()
                return
            if raw_operation in {"RESOLVE_ITEM_DB_SIMILARITY", "RESOLVE_ITEM_DB_SIMILARITY_LIST"}:
                self.wfile.write(
                    dispatch_item_db_similarity_selection(
                        self.server.item_db_similarity_selection,
                        raw,
                    )
                )
                self.wfile.flush()
                return
            if raw_operation == "PUBLISH_ITEM_SIMILARITY_CONTEXT":
                self.wfile.write(
                    dispatch_item_similarity_publication_frame(
                        self.server.item_similarity_publications, raw
                    )
                )
                self.wfile.flush()
                return
            if raw_operation == "INFERENCE_TRANSFER_METADATA_RESOLVE":
                self.wfile.write(
                    dispatch_metadata_frame(self.server.inference_transfer_metadata, raw)
                )
                self.wfile.flush()
                return
            if raw_operation == "INFERENCE_TRANSFER_SNAPSHOT":
                self.wfile.write(
                    dispatch_snapshot_frame(self.server.inference_transfer_snapshot, raw)
                )
                self.wfile.flush()
                return
            if raw_operation == "INFERENCE_TRANSFER_WORKFLOW_READ":
                self.wfile.write(
                    dispatch_inference_transfer_workflow_frame(
                        self.server.inference_transfer_workflow_reads, raw
                    )
                )
                self.wfile.flush()
                return
            if raw_operation == "READ_CHAT_RANKED_CANDIDATES":
                ranked_request = None
                try:
                    if len(raw) > CHAT_RANKED_READ_REQUEST_BYTES:
                        return
                    ranked_request = parse_chat_ranked_candidate_read_request(value)
                    if canonical_json_bytes(ranked_request.model_dump(mode="json")) + b"\n" != raw:
                        return
                    if self.server.chat_rag is None:
                        raise ValueError("ranked read not configured")
                    ranked_reply = validate_chat_ranked_candidate_read_reply(
                        ranked_request, self.server.chat_rag.read_ranked_candidates(ranked_request)
                    )
                except Exception:
                    if ranked_request is None:
                        return
                    ranked_reply = failed_chat_ranked_candidate_read_reply(
                        ranked_request, "CHAT_KNOWLEDGE_UNAVAILABLE"
                    )
                self.wfile.write(canonical_json_bytes(ranked_reply.model_dump(mode="json")) + b"\n")
                self.wfile.flush()
                return
            if raw_operation == "RESOLVE_CHAT_PRIVATE_QUERY_SCOPE":
                scope_request = None
                try:
                    if len(raw) > CHAT_PRIVATE_SCOPE_REQUEST_BYTES:
                        return
                    scope_request = parse_chat_private_query_scope_request(value)
                    if canonical_json_bytes(scope_request.model_dump(mode="json")) + b"\n" != raw:
                        return
                    if self.server.chat_rag is None:
                        raise ValueError("private scope read not configured")
                    scope_reply = validate_chat_private_query_scope_reply(
                        scope_request,
                        self.server.chat_rag.resolve_private_query_scope(scope_request),
                    )
                except Exception:
                    if scope_request is None:
                        return
                    scope_reply = failed_chat_private_query_scope_reply(
                        scope_request, "CHAT_KNOWLEDGE_UNAVAILABLE"
                    )
                self.wfile.write(canonical_json_bytes(scope_reply.model_dump(mode="json")) + b"\n")
                self.wfile.flush()
                return
            if raw_operation == "CHAT_RAG":
                try:
                    rag_request = read_rag("CatalogRequest", value, ChatRagCatalogRequest)
                    if self.server.chat_rag is None:
                        raise ValueError("RAG read not configured")
                    rag_reply = self.server.chat_rag.resolve(rag_request)
                except Exception:
                    rag_reply = ChatRagCatalogReply(
                        status="FAILED",
                        scope=None,
                        context=None,
                        error_code="CHAT_KNOWLEDGE_UNAVAILABLE",
                    )
                document = rag_reply.model_dump(mode="json")
                read_rag("CatalogReply", document, ChatRagCatalogReply)
                self.wfile.write(
                    json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
                )
                self.wfile.flush()
                return
            if raw_operation == "SEARCH_CHAT_KNOWLEDGE":
                try:
                    search_request = read_agent("CatalogRequest", value, ChatSearchCatalogRequest)
                    if self.server.chat_search is None:
                        raise ValueError("search not configured")
                    reply = self.server.chat_search.search(search_request)
                except Exception:
                    reply = ChatSearchCatalogReply(
                        outcome=failed_tool("CHAT_KNOWLEDGE_UNAVAILABLE")
                    )
                document = reply.model_dump(mode="json")
                read_agent("CatalogReply", document, ChatSearchCatalogReply)
                self.wfile.write(
                    json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
                )
                self.wfile.flush()
                return
            if raw_operation == "RESOLVE_CHAT_KNOWLEDGE":
                try:
                    chat_request = read_grounding(
                        "CatalogRequest", value, ChatKnowledgeCatalogRequest
                    )
                    if self.server.chat_knowledge is None:
                        raise ChatKnowledgeResolutionError("CHAT_KNOWLEDGE_UNAVAILABLE")
                    chat_reply = self.server.chat_knowledge.resolve(chat_request)
                except ChatKnowledgeResolutionError as error:
                    chat_reply = ChatKnowledgeCatalogReply(
                        status="FAILED", context=None, agent_state=None, error_code=error.code
                    )
                except Exception:
                    chat_reply = ChatKnowledgeCatalogReply(
                        status="FAILED",
                        context=None,
                        agent_state=None,
                        error_code="CHAT_KNOWLEDGE_UNAVAILABLE",
                    )
                document = chat_reply.model_dump(mode="json")
                read_grounding("CatalogReply", document, ChatKnowledgeCatalogReply)
                self.wfile.write(
                    json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
                )
                self.wfile.flush()
                return
            if raw_operation == "INGEST_DOCUMENT_REVIEW_SOURCE":
                try:
                    office_intake_request: (
                        OfficeDocumentReviewIntakeCommand | OfficeDocumentReviewIntakeCommandV3
                    )
                    if value.get("schema_version") == "document-review-intake-request/3.0":
                        validate_contract("document-review-intake-request-v3", value)
                        office_intake_request = OfficeDocumentReviewIntakeCommandV3.model_validate(
                            value
                        )
                    else:
                        validate_contract("document-review-intake-request-v2", value)
                        office_intake_request = OfficeDocumentReviewIntakeCommand.model_validate(
                            value
                        )
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_office_document_review_intake_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._ingest_office_document_review_source(office_intake_request)
                return
            if raw_operation == "APPLY_DOCUMENT_REVIEW_HWPX_CORRECTIONS":
                try:
                    correction_request: (
                        ApplyDocumentReviewHwpxCorrections
                        | ApplyDocumentReviewHwpxCorrectionsV2
                        | ApplyDocumentReviewHwpxCorrectionsV3
                    )
                    if value.get("schema_version") == "document-review-hwpx-correction-request/3.0":
                        validate_contract("document-review-hwpx-correction-request-v3", value)
                        correction_request = ApplyDocumentReviewHwpxCorrectionsV3.model_validate(
                            value
                        )
                    elif value.get("schema_version") == (
                        "document-review-hwpx-correction-request/2.0"
                    ):
                        validate_contract("document-review-hwpx-correction-request-v2", value)
                        correction_request = ApplyDocumentReviewHwpxCorrectionsV2.model_validate(
                            value
                        )
                    else:
                        validate_contract("document-review-hwpx-correction-request", value)
                        correction_request = ApplyDocumentReviewHwpxCorrections.model_validate(
                            value
                        )
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_document_review_hwpx_correction_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._apply_document_review_hwpx_corrections(correction_request)
                return
            if raw_operation == "CREATE_DOCUMENT_REVIEW_ANNOTATED_PDFS":
                try:
                    validate_contract("document-review-pdf-annotation-request", value)
                    annotation_request = CreateDocumentReviewAnnotatedPdfs.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_document_review_pdf_annotation_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._create_document_review_annotated_pdfs(annotation_request)
                return
            if raw_operation == "CREATE_DOCUMENT_REVIEW_ANNOTATED_PDFS_V2":
                try:
                    annotation_request_v2: (
                        CreateDocumentReviewAnnotatedPdfsV4
                        | CreateDocumentReviewAnnotatedPdfsV5
                        | CreateDocumentReviewAnnotatedPdfsV6
                        | CreateDocumentReviewAnnotatedPdfsV7
                        | CreateDocumentReviewAnnotatedPdfsV3
                        | CreateDocumentReviewAnnotatedPdfsV2
                    )
                    if value.get("schema_version") == "document-review-pdf-annotation-request/7.0":
                        validate_contract("document-review-pdf-annotation-request-v7", value)
                        annotation_request_v2 = CreateDocumentReviewAnnotatedPdfsV7.model_validate(
                            value
                        )
                    elif (
                        value.get("schema_version") == "document-review-pdf-annotation-request/6.0"
                    ):
                        validate_contract("document-review-pdf-annotation-request-v6", value)
                        annotation_request_v2 = CreateDocumentReviewAnnotatedPdfsV6.model_validate(
                            value
                        )
                    elif value.get("schema_version") == (
                        "document-review-pdf-annotation-request/5.0"
                    ):
                        validate_contract("document-review-pdf-annotation-request-v5", value)
                        annotation_request_v2 = CreateDocumentReviewAnnotatedPdfsV5.model_validate(
                            value
                        )
                    elif value.get("schema_version") == (
                        "document-review-pdf-annotation-request/4.0"
                    ):
                        validate_contract("document-review-pdf-annotation-request-v4", value)
                        annotation_request_v2 = CreateDocumentReviewAnnotatedPdfsV4.model_validate(
                            value
                        )
                    elif value.get("schema_version") == (
                        "document-review-pdf-annotation-request/3.0"
                    ):
                        validate_contract("document-review-pdf-annotation-request-v3", value)
                        annotation_request_v2 = CreateDocumentReviewAnnotatedPdfsV3.model_validate(
                            value
                        )
                    else:
                        validate_contract("document-review-pdf-annotation-request-v2", value)
                        annotation_request_v2 = CreateDocumentReviewAnnotatedPdfsV2.model_validate(
                            value
                        )
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_document_review_pdf_annotation_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                        native_panel=True,
                        readable=value.get("schema_version")
                        in (
                            "document-review-pdf-annotation-request/5.0",
                            "document-review-pdf-annotation-request/6.0",
                            "document-review-pdf-annotation-request/7.0",
                        ),
                    )
                    return
                self._create_document_review_annotated_pdfs(annotation_request_v2)
                return
            if raw_operation == "CREATE_DOCUMENT_REVIEW_EVIDENCE":
                try:
                    validate_contract("document-review-evidence-request", value)
                    evidence_request = CreateDocumentReviewEvidenceCommand.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_document_review_evidence_response(
                        self.wfile,
                        DocumentReviewEvidenceResponse(
                            status="ERROR",
                            error_code=(
                                CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value
                            ),
                        ),
                    )
                    return
                self._create_document_review_evidence(evidence_request)
                return
            if raw_operation == "CREATE_DOCUMENT_REVIEW_TEXTBOOK_EVIDENCE":
                try:
                    validate_contract("document-review-textbook-evidence-request", value)
                    textbook_request = CreateDocumentReviewTextbookEvidenceCommand.model_validate(
                        value
                    )
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_document_review_textbook_evidence_response(
                        self.wfile,
                        DocumentReviewTextbookEvidenceResponse(
                            status="ERROR",
                            error_code=(
                                CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value
                            ),
                        ),
                    )
                    return
                self._create_document_review_textbook_evidence(textbook_request)
                return
            if raw_operation == "GET_DOCUMENT_REVIEW_ANNOTATED_PDF":
                try:
                    validate_contract("document-review-pdf-annotation-media-request", value)
                    annotation_media_request = DocumentReviewPdfAnnotationMediaQuery.model_validate(
                        value
                    )
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_document_review_pdf_annotation_media_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._stream_document_review_annotated_pdf(annotation_media_request)
                return
            if raw_operation == "GET_DOCUMENT_REVIEW_CORRECTED_HWPX":
                try:
                    validate_contract("document-review-hwpx-correction-media-request", value)
                    correction_media_request = (
                        DocumentReviewHwpxCorrectionMediaQuery.model_validate(value)
                    )
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_document_review_hwpx_media_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._stream_document_review_corrected_hwpx(correction_media_request)
                return
            if raw_operation == "INGEST_PDF_DOCUMENT_REVIEW_SOURCE":
                try:
                    validate_contract("pdf-document-review-intake-request", value)
                    intake_request = PdfDocumentReviewIntakeCommand.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_pdf_document_review_intake_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._ingest_pdf_document_review_source(intake_request)
                return
            if raw_operation == "GET_PDF_DOCUMENT_REVIEW_PAGE_IMAGE":
                try:
                    validate_contract("pdf-document-review-page-media-request", value)
                    review_page_request = PdfDocumentReviewPageMediaQuery.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_pdf_document_review_page_media_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._stream_pdf_document_review_page(review_page_request)
                return
            if raw_operation == "GET_ITEM_MEDIA":
                try:
                    validate_contract("catalog-item-media-request", value)
                    media_request = ItemMediaQuery.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_media_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._stream_item_media(media_request)
                return
            if raw_operation == "GET_EXTERNAL_ITEM_DOCUMENT_MEDIA":
                try:
                    validate_contract("catalog-external-item-document-media-request", value)
                    document_request = ExternalItemDocumentMediaQuery.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_external_item_document_media_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._stream_external_item_document(document_request)
                return
            if raw_operation == "GET_EXTERNAL_ITEM_PREVIEW_MEDIA":
                try:
                    validate_contract("catalog-external-item-preview-media-request", value)
                    preview_request = ExternalItemPreviewMediaQuery.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_external_item_preview_media_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._stream_external_item_preview(preview_request)
                return
            if raw_operation == "PREPARE_EXTERNAL_ITEM_PREVIEW":
                try:
                    validate_contract("catalog-external-item-preview-prepare-request", value)
                    preview_command = ExternalItemPreviewPrepareCommand.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_external_item_preview_prepare_response(
                        self.wfile,
                        ExternalItemPreviewPrepareResponse(
                            status="ERROR",
                            error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                        ),
                    )
                    return
                self._prepare_external_item_preview(preview_command)
                return
            if raw_operation in (
                "RESOLVE_CURATED_DOCUMENT_DELIVERY",
                "RESOLVE_CURATED_DOCUMENT_DELIVERY_V2",
            ):
                delivery_version = "v2" if raw_operation.endswith("_V2") else "v1"
                query_type = (
                    CuratedDocumentDeliveryQueryV2
                    if delivery_version == "v2"
                    else CuratedDocumentDeliveryQueryV1
                )
                response_type = (
                    CuratedDocumentDeliveryResponseV2
                    if delivery_version == "v2"
                    else CuratedDocumentDeliveryResponseV1
                )
                try:
                    validate_contract(
                        f"catalog-curated-document-delivery-request-{delivery_version}", value
                    )
                    delivery_query = query_type.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_curated_document_delivery_response(
                        self.wfile,
                        response_type(
                            status="ERROR",
                            error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                        ),
                    )
                    return
                self._resolve_curated_document_delivery(delivery_query)
                return
            if isinstance(raw_operation, str) and raw_operation in LIBRARY_REQUEST_TYPES:
                self.wfile.write(
                    dispatch_curated_assembly_library(
                        self.server.curated_document_assemblies, value
                    )
                )
                self.wfile.flush()
                return
            if raw_operation == "CREATE_CURATED_DOCUMENT_ASSEMBLY":
                try:
                    validate_contract("catalog-curated-document-assembly-create-request-v1", value)
                    assembly_command = CuratedDocumentAssemblyCreateCommandV1.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_curated_document_assembly_response(
                        self.wfile,
                        CuratedDocumentAssemblyCreateResponseV1(
                            status="ERROR",
                            error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                        ),
                    )
                    return
                self._create_curated_document_assembly(assembly_command)
                return
            if raw_operation == "READ_CURATED_DOCUMENT_ASSEMBLY":
                try:
                    validate_contract("catalog-curated-document-assembly-read-request-v1", value)
                    assembly_read_query = CuratedDocumentAssemblyReadQueryV1.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_curated_document_assembly_read_response(
                        self.wfile,
                        CuratedDocumentAssemblyReadResponseV1(
                            status="ERROR",
                            error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                        ),
                    )
                    return
                self._read_curated_document_assembly(assembly_read_query)
                return
            if raw_operation == "LIST_CURATED_DOCUMENT_ASSEMBLIES":
                try:
                    validate_contract("catalog-curated-document-assembly-list-request-v1", value)
                    assembly_list_query = CuratedDocumentAssemblyListQueryV1.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_curated_document_assembly_list_response(
                        self.wfile,
                        CuratedDocumentAssemblyListResponseV1(
                            status="ERROR",
                            values=(),
                            error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                        ),
                    )
                    return
                self._list_curated_document_assemblies(assembly_list_query)
                return
            if raw_operation == "GET_ITEM_COMPONENT_MEDIA":
                try:
                    validate_contract("catalog-item-component-media-request", value)
                    component_media_request = ItemComponentMediaQuery.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_component_media_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._stream_item_component_media(component_media_request)
                return
            if raw_operation == "GET_ASSESSMENT_PAGE_IMAGES":
                try:
                    validate_contract("catalog-assessment-page-list-request", value)
                    page_list_request = AssessmentPageListQuery.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_assessment_page_list_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._write_assessment_pages(page_list_request)
                return
            if raw_operation == "GET_ASSESSMENT_PAGE_IMAGE":
                try:
                    validate_contract("catalog-assessment-page-media-request", value)
                    page_media_request = AssessmentPageMediaQuery.model_validate(value)
                except (JsonSchemaValidationError, ValidationError, ValueError):
                    self.server.write_assessment_page_media_error(
                        self.wfile,
                        CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                    )
                    return
                self._stream_assessment_page(page_media_request)
                return
            if raw_operation in {
                "IMPORT_REVIEWED_ITEM_CONTENT",
                "GET_ITEM_CONTENT",
                "CREATE_KNOWLEDGE_ANALYSIS",
                "CREATE_KNOWLEDGE_SOLUTION_ANALYSIS",
                "CREATE_KNOWLEDGE_ANALYSIS_BATCH",
                "RECONCILE_KNOWLEDGE_ANALYSIS",
                "REVIEW_KNOWLEDGE_ANALYSIS",
                "CREATE_EVIDENCE_BUNDLE",
                "CREATE_ITEM_PRODUCTION_EVIDENCE",
                "PUBLISH_APPROVED_ITEM_ANALYSES",
                "PUBLISH_MOCK_EXAM_ITEM_REVIEW",
                "INSPECT_MOCK_EXAM_REVIEW_ELIGIBILITY",
                "PREVIEW_MOCK_EXAM_ASSEMBLY_PLAN",
                "CREATE_MOCK_EXAM_ASSEMBLY",
                "CREATE_PLANNED_MOCK_EXAM_ASSEMBLY",
                "INSPECT_MOCK_EXAM_ASSEMBLY",
                "INSPECT_ITEM_REVISION_HWPX_ELIGIBILITY",
                "APPROVE_ITEM_REVISION",
            }:
                operation = raw_operation
            if raw_operation == "IMPORT_REVIEWED_ITEM_CONTENT":
                raw_content = value.get("content")
                if isinstance(raw_content, dict):
                    raw_content_schema_version = raw_content.get("schema_version")
                    if isinstance(raw_content_schema_version, str):
                        content_schema_version = raw_content_schema_version
            schemas = catalog_application_schema_route(
                operation,
                content_schema_version=content_schema_version,
                retrieval_requirement_schema_version=(
                    value["requirement"].get("schema_version")
                    if operation == "CREATE_ITEM_PRODUCTION_EVIDENCE"
                    and isinstance(value.get("requirement"), dict)
                    else None
                ),
            )
            validate_contract(schemas.request_schema, value)
            request = CatalogApplicationRequest.model_validate(value).root
        except (
            UnicodeError,
            ValueError,
            json.JSONDecodeError,
            JsonSchemaValidationError,
            ValidationError,
        ):
            self.server.write_error(
                self.wfile,
                operation,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_REQUEST_INVALID.value,
                content_schema_version=content_schema_version,
            )
            return
        try:
            if isinstance(request, ReviewedItemContentImportCommand):
                imported = self.server.imports.import_reviewed(
                    request.base_revision_id,
                    request.content,
                    reviewed_by=request.reviewed_by,
                    review_reason=request.review_reason,
                    expected_version=request.expected_version,
                )
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    result=ReviewedItemContentImportResult(
                        item_id=imported.item_id,
                        item_revision_id=imported.item_revision_id,
                        resource_version=imported.resource_version,
                        content_artifact_id=imported.content_artifact_id,
                        content_artifact_revision_id=imported.content_artifact_revision_id,
                        content_sha256=imported.content_sha256,
                    ),
                )
            elif isinstance(request, ItemContentQuery):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    content=self.server.registry.load_item_content(request.item_revision_id),
                )
            elif isinstance(request, CreateKnowledgeAnalysisCommand):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    analysis=self.server.knowledge_analysis.create(request),
                )
            elif isinstance(request, CreateKnowledgeSolutionAnalysisCommand):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    analysis=self.server.knowledge_analysis.create_solution(request),
                )
            elif isinstance(request, ReconcileKnowledgeAnalysisCommand):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    analysis=self.server.knowledge_analysis.reconcile(request),
                )
            elif isinstance(request, ReviewKnowledgeAnalysisCommand):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    analysis=self.server.knowledge_analysis.review(request),
                )
            elif isinstance(request, CreateKnowledgeAnalysisBatchCommand):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    analysis_batch=self.server.knowledge_analysis_batches.create(request),
                )
            elif isinstance(request, CreateEvidenceBundleCommand):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    evidence=self.server.knowledge_retrieval.create(request),
                )
            elif isinstance(request, CreateItemProductionEvidenceCommand):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    item_production_evidence=(
                        self.server.knowledge_retrieval.create_item_production(request)
                    ),
                )
            elif isinstance(request, PublishApprovedItemAnalysesCommand):
                if self.server.approved_item_graph_publication is None:
                    raise RuntimeError("approved Item Graph publication is unavailable")
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    graph_publication=self.server.approved_item_graph_publication.publish(request),
                )
            elif isinstance(request, PublishMockExamItemReviewCommand):
                if self.server.mock_exam_item_reviews is None:
                    raise RuntimeError("mock-exam Item review publication is unavailable")
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    item_review=self.server.mock_exam_item_reviews.publish(request),
                )
            elif isinstance(request, InspectMockExamReviewEligibilityQuery):
                if self.server.mock_exam_item_reviews is None:
                    raise RuntimeError("mock-exam review eligibility inspection is unavailable")
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    review_eligibility=self.server.mock_exam_item_reviews.inspect_eligibility(
                        request
                    ),
                )
            elif isinstance(request, PreviewMockExamAssemblyPlanCommand):
                if self.server.mock_exam_assemblies is None:
                    raise RuntimeError("mock-exam assembly service is unavailable")
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    assembly_plan=self.server.mock_exam_assemblies.preview(request),
                )
            elif isinstance(request, CreateMockExamAssemblyCommand):
                if self.server.mock_exam_assemblies is None:
                    raise RuntimeError("mock-exam assembly service is unavailable")
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    assembly=self.server.mock_exam_assemblies.create(request),
                )
            elif isinstance(request, CreatePlannedMockExamAssemblyCommand):
                if self.server.mock_exam_assemblies is None:
                    raise RuntimeError("mock-exam assembly service is unavailable")
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    assembly=self.server.mock_exam_assemblies.create_planned(request),
                )
            elif isinstance(request, InspectMockExamAssemblyQuery):
                if self.server.mock_exam_assemblies is None:
                    raise RuntimeError("mock-exam assembly service is unavailable")
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    assembly=self.server.mock_exam_assemblies.inspect_revision(
                        request.assessment_assembly_revision_id
                    ),
                )
            elif isinstance(request, InspectItemRevisionHwpxEligibilityQueryV1):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    hwpx_review_eligibility=(
                        self.server.registry.require_hwpx_review_eligibility(
                            request.item_revision_id
                        )
                    ),
                )
            elif isinstance(request, ApproveItemRevisionCommandV1):
                response = CatalogApplicationResponse(
                    status="OK",
                    operation=request.operation,
                    item_approval=self.server.registry.approve_revision(request),
                )
            else:  # pragma: no cover - discriminated contract makes this unreachable
                raise TypeError("unsupported catalog application request")
        except (
            CatalogError,
            RegistryError,
            KnowledgeAnalysisServiceError,
            KnowledgeAnalysisBatchServiceError,
            KnowledgeRetrievalServiceError,
            ApprovedItemGraphPublicationError,
            MockExamItemReviewPublicationError,
            MockExamAssemblyError,
        ) as exc:
            code = getattr(exc.code, "value", str(exc.code))
            self.server.write_error(
                self.wfile,
                request.operation,
                code,
                content_schema_version=content_schema_version,
            )
            return
        except Exception:
            self.server.write_error(
                self.wfile,
                request.operation,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                content_schema_version=content_schema_version,
            )
            return
        self.server.write_response(
            self.wfile,
            response,
            content_schema_version=content_schema_version,
        )

    def _stream_item_media(self, request: ItemMediaQuery) -> None:
        try:
            media = self.server.registry.load_item_media(
                request.item_revision_id,
                request.block_id,
            )
        except RegistryError as exc:
            self.server.write_media_error(self.wfile, exc.code.value)
            return
        except Exception:
            self.server.write_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_media_header(
            self.wfile,
            CatalogItemMediaResponse(
                status="OK",
                media_type=media.media_type,
                content_length=media.content_length,
                sha256=media.sha256,
            ),
        )
        chunks = media.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()

    def _stream_external_item_document(self, request: ExternalItemDocumentMediaQuery) -> None:
        service = self.server.external_item_documents
        if service is None:
            self.server.write_external_item_document_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
            return
        try:
            media = service.open(request)
        except ExternalItemDocumentMediaError as exc:
            self.server.write_external_item_document_media_error(self.wfile, exc.code)
            return
        except Exception:
            self.server.write_external_item_document_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_external_item_document_media_header(
            self.wfile,
            ExternalItemDocumentMediaResponse(
                status="OK",
                media_type=media.media_type,
                content_length=media.member.content_length,
                sha256=media.member.sha256,
                filename=media.filename,
            ),
        )
        chunks = media.member.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()

    def _stream_external_item_preview(self, request: ExternalItemPreviewMediaQuery) -> None:
        service = self.server.external_item_previews
        if service is None:
            self.server.write_external_item_preview_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
            return
        try:
            preview = service.open(
                ExternalItemDocumentMediaQuery(
                    source_id=request.source_id,
                    source_revision_id=request.source_revision_id,
                    edition=request.edition,
                )
            )
        except (ExternalItemPreviewUnavailable, ExternalItemDocumentMediaError) as exc:
            self.server.write_external_item_preview_media_error(self.wfile, exc.code)
            return
        except Exception:
            self.server.write_external_item_preview_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_external_item_preview_media_header(
            self.wfile,
            ExternalItemPreviewMediaResponse(
                status="OK",
                media_type="application/pdf",
                content_length=preview.member.content_length,
                sha256=preview.member.sha256,
            ),
        )
        chunks = preview.member.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()

    def _prepare_external_item_preview(self, command: ExternalItemPreviewPrepareCommand) -> None:
        service = self.server.external_item_previews
        if service is None:
            response = ExternalItemPreviewPrepareResponse(
                status="ERROR",
                error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
        else:
            query = ExternalItemDocumentMediaQuery(
                source_id=command.source_id,
                source_revision_id=command.source_revision_id,
                edition=command.edition,
            )
            try:
                try:
                    preview = service.open(query)
                except ExternalItemPreviewUnavailable as exc:
                    if exc.code != "EXTERNAL_ITEM_PREVIEW_NOT_READY":
                        raise
                    service.build(query)
                    preview = service.open(query)
                preview.member.stream.close()
                response = ExternalItemPreviewPrepareResponse(
                    status="OK", sha256=preview.manifest.pdf_sha256
                )
            except (ExternalItemPreviewUnavailable, ExternalItemDocumentMediaError) as exc:
                response = ExternalItemPreviewPrepareResponse(status="ERROR", error_code=exc.code)
            except OfficeDocumentConversionError as exc:
                response = ExternalItemPreviewPrepareResponse(status="ERROR", error_code=exc.code)
            except Exception:
                response = ExternalItemPreviewPrepareResponse(
                    status="ERROR",
                    error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                )
        self.server.write_external_item_preview_prepare_response(self.wfile, response)

    def _resolve_curated_document_delivery(self, query: CuratedDeliveryQuery) -> None:
        response_type = (
            CuratedDocumentDeliveryResponseV2
            if isinstance(query, CuratedDocumentDeliveryQueryV2)
            else CuratedDocumentDeliveryResponseV1
        )
        service = self.server.curated_document_assemblies
        if service is None:
            response = response_type(
                status="ERROR",
                error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
        else:
            actor = ActorContext(
                actor_type=ActorType.OPERATOR,
                operator_id=query.actor_id,
                session_id=query.session_id,
                request_id=query.request_id,
                authentication_time=query.authentication_time,
                permissions=frozenset(),
                source=ActorSource.APPLICATION_API,
            )
            try:
                authorize = (
                    service.read_for_delivery
                    if query.purpose == "AUTHORIZE_READ"
                    else service.authorize_delivery_build
                )
                manifest = authorize(
                    query.assembly_id,
                    assembly_revision_id=query.assembly_revision_id,
                    manifest_sha256=query.manifest_sha256,
                    actor=actor,
                )
                inputs = None
                if query.purpose == "PIN_INPUTS":
                    assert query.handoff is not None and query.converter is not None
                    inputs = service.pin_delivery_inputs(
                        manifest, actor=actor, handoff=query.handoff, converter=query.converter
                    )
                response = response_type.model_validate(
                    {
                        "status": "OK",
                        "manifest": manifest.model_dump(mode="json"),
                        "inputs": inputs.model_dump(mode="json") if inputs is not None else None,
                    }
                )
            except (
                CuratedDocumentAssemblyError,
                CuratedDocumentAssemblyResolutionError,
                CuratedDocumentAssemblySourceError,
                CuratedDocumentAssemblyItemError,
                CuratedDeliveryInputError,
                ExternalItemDocumentMediaError,
                ContentPlanningError,
                ContentPlanningConflict,
            ) as exc:
                response = response_type(status="ERROR", error_code=exc.code)
            except Exception as exc:
                _LOGGER.error(
                    "curated delivery resolution failed request_id=%s exception=%s",
                    query.request_id,
                    type(exc).__name__,
                )
                response = response_type(
                    status="ERROR",
                    error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                )
        self.server.write_curated_document_delivery_response(self.wfile, response)

    def _create_curated_document_assembly(
        self, command: CuratedDocumentAssemblyCreateCommandV1
    ) -> None:
        service = self.server.curated_document_assemblies
        if service is None:
            response = CuratedDocumentAssemblyCreateResponseV1(
                status="ERROR",
                error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
        else:
            actor = ActorContext(
                actor_type=ActorType.OPERATOR,
                operator_id=command.actor_id,
                session_id=command.session_id,
                request_id=command.request_id,
                authentication_time=command.authentication_time,
                permissions=frozenset(),
                source=ActorSource.APPLICATION_API,
            )
            try:
                manifest = service.create(
                    command.draft,
                    actor=actor,
                    idempotency_key=command.idempotency_key,
                )
                response = CuratedDocumentAssemblyCreateResponseV1(status="OK", manifest=manifest)
            except (
                CuratedDocumentAssemblyError,
                CuratedDocumentAssemblyResolutionError,
                CuratedDocumentAssemblySourceError,
                CuratedDocumentAssemblyItemError,
                ExternalItemDocumentMediaError,
            ) as exc:
                response = CuratedDocumentAssemblyCreateResponseV1(
                    status="ERROR", error_code=exc.code
                )
            except Exception as exc:
                # The private boundary must not expose source content or SQL text,
                # but an unexpected failure still needs a safe operator breadcrumb.
                _LOGGER.error(
                    "curated assembly create failed request_id=%s exception=%s sqlstate=%s",
                    command.request_id,
                    type(exc).__name__,
                    getattr(getattr(exc, "orig", None), "sqlstate", None),
                )
                response = CuratedDocumentAssemblyCreateResponseV1(
                    status="ERROR",
                    error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                )
        self.server.write_curated_document_assembly_response(self.wfile, response)

    def _read_curated_document_assembly(self, query: CuratedDocumentAssemblyReadQueryV1) -> None:
        service = self.server.curated_document_assemblies
        if service is None:
            response = CuratedDocumentAssemblyReadResponseV1(
                status="ERROR",
                error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
        else:
            actor = ActorContext(
                actor_type=ActorType.OPERATOR,
                operator_id=query.actor_id,
                session_id=query.session_id,
                request_id=query.request_id,
                authentication_time=query.authentication_time,
                permissions=frozenset(),
                source=ActorSource.APPLICATION_API,
            )
            try:
                manifest = service.read(query.assembly_id, actor=actor)
                response = CuratedDocumentAssemblyReadResponseV1(status="OK", manifest=manifest)
            except CuratedDocumentAssemblyError as exc:
                response = CuratedDocumentAssemblyReadResponseV1(
                    status="ERROR", error_code=exc.code
                )
            except Exception:
                response = CuratedDocumentAssemblyReadResponseV1(
                    status="ERROR",
                    error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                )
        self.server.write_curated_document_assembly_read_response(self.wfile, response)

    def _list_curated_document_assemblies(self, query: CuratedDocumentAssemblyListQueryV1) -> None:
        service = self.server.curated_document_assemblies
        if service is None:
            response = CuratedDocumentAssemblyListResponseV1(
                status="ERROR",
                values=(),
                error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
        else:
            actor = ActorContext(
                actor_type=ActorType.OPERATOR,
                operator_id=query.actor_id,
                session_id=query.session_id,
                request_id=query.request_id,
                authentication_time=query.authentication_time,
                permissions=frozenset(),
                source=ActorSource.APPLICATION_API,
            )
            try:
                values, next_cursor = service.list_recent(
                    actor=actor, limit=query.limit, cursor=query.cursor
                )
                response = CuratedDocumentAssemblyListResponseV1(
                    status="OK", values=values, next_cursor=next_cursor
                )
            except CuratedDocumentAssemblyError as exc:
                response = CuratedDocumentAssemblyListResponseV1(
                    status="ERROR", values=(), error_code=exc.code
                )
            except Exception:
                response = CuratedDocumentAssemblyListResponseV1(
                    status="ERROR",
                    values=(),
                    error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                )
        self.server.write_curated_document_assembly_list_response(self.wfile, response)

    def _stream_pdf_document_review_page(
        self,
        request: PdfDocumentReviewPageMediaQuery,
    ) -> None:
        try:
            media = self.server.registry.load_pdf_document_review_page_media(request)
        except RegistryError as exc:
            self.server.write_pdf_document_review_page_media_error(
                self.wfile,
                exc.code.value,
            )
            return
        except Exception:
            self.server.write_pdf_document_review_page_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_pdf_document_review_page_media_header(
            self.wfile,
            PdfDocumentReviewPageMediaResponse(
                status="OK",
                media_type="image/png",
                content_length=media.content_length,
                sha256=media.sha256,
            ),
        )
        chunks = media.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()

    def _ingest_office_document_review_source(
        self,
        request: OfficeDocumentReviewIntakeCommand | OfficeDocumentReviewIntakeCommandV3,
    ) -> None:
        intake = self.server.office_document_review_intake
        if intake is None:
            self.server.write_office_document_review_intake_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
            return
        descriptor = -1
        source: Path | None = None
        response: (
            OfficeDocumentReviewIntakeResponse | OfficeDocumentReviewIntakeResponseV3 | None
        ) = None
        error_code: str | None = None
        retained_source: OfficeDocumentReviewMemberPointerV2 | None = None
        use_v3 = isinstance(request, OfficeDocumentReviewIntakeCommandV3)
        suffix = {"PDF": ".pdf", "HWP": ".hwp", "HWPX": ".hwpx"}[request.source_format]
        try:
            descriptor, raw_path = tempfile.mkstemp(
                prefix="office-document-review-upload.",
                suffix=suffix,
                dir=intake.settings.staging_root,
            )
            source = Path(raw_path)
            os.fchmod(descriptor, 0o600)
            digest = hashlib.sha256()
            remaining = request.content_length
            while remaining:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise OfficeDocumentReviewIntakeError(
                        "DOCUMENT_REVIEW_UPLOAD_TRUNCATED",
                        "Document upload ended before its declared size",
                    )
                view = memoryview(chunk)
                while view:
                    written = os.write(descriptor, view)
                    if written < 1:
                        raise OfficeDocumentReviewIntakeError(
                            "DOCUMENT_REVIEW_UPLOAD_WRITE_FAILED",
                            "Document upload could not be staged",
                        )
                    view = view[written:]
                digest.update(chunk)
                remaining -= len(chunk)
            if self.rfile.read(1):
                raise OfficeDocumentReviewIntakeError(
                    "DOCUMENT_REVIEW_UPLOAD_EXCEEDED",
                    "Document upload exceeded its declared size",
                )
            os.fsync(descriptor)
            os.close(descriptor)
            descriptor = -1
            if "sha256:" + digest.hexdigest() != request.sha256:
                raise OfficeDocumentReviewIntakeError(
                    "DOCUMENT_REVIEW_UPLOAD_HASH_MISMATCH",
                    "Document upload differs from its declared hash",
                )
            document = intake.ingest(
                source,
                original_filename=request.original_filename,
                source_format=request.source_format,
                actor_id=request.actor_id,
                idempotency_key=request.idempotency_key,
                durable_source=use_v3,
            )
            if use_v3:
                if not isinstance(document, OfficeDocumentReviewSourcePointerV2):
                    raise OfficeDocumentReviewIntakeError(
                        "DOCUMENT_REVIEW_INTAKE_POINTER_INVALID",
                        "Durable Office intake returned a legacy pointer",
                    )
                response = OfficeDocumentReviewIntakeResponseV3(status="OK", document=document)
            else:
                if not isinstance(document, OfficeDocumentReviewSourcePointer):
                    raise OfficeDocumentReviewIntakeError(
                        "DOCUMENT_REVIEW_INTAKE_POINTER_INVALID",
                        "Legacy Office intake returned a successor pointer",
                    )
                response = OfficeDocumentReviewIntakeResponse(status="OK", document=document)
        except OfficeDocumentReviewIntakeError as exc:
            error_code = exc.code
            retained_source = exc.retained_source
        except Exception:
            error_code = CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if source is not None:
                try:
                    metadata = source.lstat()
                    if stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
                        source.unlink()
                except OSError:
                    pass
        if response is not None:
            if isinstance(response, OfficeDocumentReviewIntakeResponseV3):
                self.server.write_office_document_review_intake_response_v3(self.wfile, response)
            else:
                self.server.write_office_document_review_intake_response(self.wfile, response)
        else:
            if use_v3:
                self.server.write_office_document_review_intake_error_v3(
                    self.wfile,
                    error_code
                    or CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                    retained_source=retained_source,
                )
            else:
                self.server.write_office_document_review_intake_error(
                    self.wfile,
                    error_code
                    or CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                )

    def _apply_document_review_hwpx_corrections(
        self,
        request: ApplyDocumentReviewHwpxCorrections,
    ) -> None:
        corrections = self.server.document_review_hwpx_corrections
        if corrections is None:
            self.server.write_document_review_hwpx_correction_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
            return
        try:
            response = corrections.apply(request)
        except DocumentReviewHwpxCorrectionServiceError as exc:
            self.server.write_document_review_hwpx_correction_error(self.wfile, exc.code)
            return
        except Exception:
            self.server.write_document_review_hwpx_correction_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_document_review_hwpx_correction_response(self.wfile, response)

    def _create_document_review_evidence(
        self,
        request: CreateDocumentReviewEvidenceCommand,
    ) -> None:
        service = self.server.document_review_evidence
        if service is None:
            self.server.write_document_review_evidence_response(
                self.wfile,
                DocumentReviewEvidenceResponse(
                    status="ERROR",
                    error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
                ),
            )
            return
        try:
            plan = service.create(request)
            response = DocumentReviewEvidenceResponse(status="OK", plan=plan)
        except DocumentReviewEvidenceServiceError as exc:
            response = DocumentReviewEvidenceResponse(status="ERROR", error_code=exc.code)
        except Exception:
            response = DocumentReviewEvidenceResponse(
                status="ERROR",
                error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
        self.server.write_document_review_evidence_response(self.wfile, response)

    def _create_document_review_textbook_evidence(
        self, request: CreateDocumentReviewTextbookEvidenceCommand
    ) -> None:
        service = self.server.document_review_evidence
        if service is None:
            response = DocumentReviewTextbookEvidenceResponse(
                status="ERROR",
                error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
        else:
            try:
                binding = service.create_textbook(request)
                response = DocumentReviewTextbookEvidenceResponse(status="OK", binding=binding)
            except (
                DocumentReviewEvidenceServiceError,
                ReviewTextbookEvidenceError,
                KnowledgeRetrievalServiceError,
            ) as exc:
                response = DocumentReviewTextbookEvidenceResponse(
                    status="ERROR", error_code=exc.code
                )
            except Exception:
                response = DocumentReviewTextbookEvidenceResponse(
                    status="ERROR",
                    error_code=CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                )
        self.server.write_document_review_textbook_evidence_response(self.wfile, response)

    def _stream_document_review_corrected_hwpx(
        self,
        request: DocumentReviewHwpxCorrectionMediaQuery,
    ) -> None:
        corrections = self.server.document_review_hwpx_corrections
        if corrections is None:
            self.server.write_document_review_hwpx_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
            return
        try:
            media = corrections.load_output(request)
        except DocumentReviewHwpxCorrectionServiceError as exc:
            self.server.write_document_review_hwpx_media_error(self.wfile, exc.code)
            return
        except Exception:
            self.server.write_document_review_hwpx_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_document_review_hwpx_media_header(
            self.wfile,
            DocumentReviewHwpxCorrectionMediaResponse(
                status="OK",
                media_type="application/vnd.hancom.hwpx",
                content_length=media.content_length,
                sha256=media.sha256,
            ),
        )
        chunks = media.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()

    def _create_document_review_annotated_pdfs(
        self,
        request: (
            CreateDocumentReviewAnnotatedPdfs
            | CreateDocumentReviewAnnotatedPdfsV2
            | CreateDocumentReviewAnnotatedPdfsV3
            | CreateDocumentReviewAnnotatedPdfsV4
            | CreateDocumentReviewAnnotatedPdfsV5
        ),
    ) -> None:
        annotations = self.server.document_review_pdf_annotations
        if annotations is None:
            self.server.write_document_review_pdf_annotation_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
                native_panel=isinstance(
                    request,
                    (CreateDocumentReviewAnnotatedPdfsV3, CreateDocumentReviewAnnotatedPdfsV2),
                ),
                readable=isinstance(request, CreateDocumentReviewAnnotatedPdfsV5),
            )
            return
        try:
            response = annotations.create(request)
        except DocumentReviewPdfAnnotationServiceError as exc:
            self.server.write_document_review_pdf_annotation_error(
                self.wfile,
                exc.code,
                native_panel=isinstance(
                    request,
                    (CreateDocumentReviewAnnotatedPdfsV3, CreateDocumentReviewAnnotatedPdfsV2),
                ),
                readable=isinstance(request, CreateDocumentReviewAnnotatedPdfsV5),
            )
            return
        except Exception:
            self.server.write_document_review_pdf_annotation_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
                native_panel=isinstance(
                    request,
                    (CreateDocumentReviewAnnotatedPdfsV3, CreateDocumentReviewAnnotatedPdfsV2),
                ),
                readable=isinstance(request, CreateDocumentReviewAnnotatedPdfsV5),
            )
            return
        self.server.write_document_review_pdf_annotation_response(self.wfile, response)

    def _stream_document_review_annotated_pdf(
        self,
        request: DocumentReviewPdfAnnotationMediaQuery,
    ) -> None:
        annotations = self.server.document_review_pdf_annotations
        if annotations is None:
            self.server.write_document_review_pdf_annotation_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
            return
        try:
            media = annotations.load_output(request)
        except DocumentReviewPdfAnnotationServiceError as exc:
            self.server.write_document_review_pdf_annotation_media_error(self.wfile, exc.code)
            return
        except Exception:
            self.server.write_document_review_pdf_annotation_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_document_review_pdf_annotation_media_header(
            self.wfile,
            DocumentReviewPdfAnnotationMediaResponse(
                status="OK",
                media_type="application/pdf",
                content_length=media.content_length,
                sha256=media.sha256,
            ),
        )
        chunks = media.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()

    def _ingest_pdf_document_review_source(
        self,
        request: PdfDocumentReviewIntakeCommand,
    ) -> None:
        intake = self.server.pdf_document_review_intake
        if intake is None:
            self.server.write_pdf_document_review_intake_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE.value,
            )
            return
        descriptor = -1
        source: Path | None = None
        response: PdfDocumentReviewIntakeResponse | None = None
        error_code: str | None = None
        try:
            descriptor, raw_path = tempfile.mkstemp(
                prefix="pdf-document-review-upload.",
                suffix=".pdf",
                dir=intake.settings.staging_root,
            )
            source = Path(raw_path)
            os.fchmod(descriptor, 0o600)
            digest = hashlib.sha256()
            remaining = request.content_length
            while remaining:
                chunk = self.rfile.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise PdfDocumentReviewIntakeError(
                        "PDF_DOCUMENT_REVIEW_UPLOAD_TRUNCATED",
                        "PDF upload ended before its declared size",
                    )
                view = memoryview(chunk)
                while view:
                    written = os.write(descriptor, view)
                    if written < 1:
                        raise PdfDocumentReviewIntakeError(
                            "PDF_DOCUMENT_REVIEW_UPLOAD_WRITE_FAILED",
                            "PDF upload could not be staged",
                        )
                    view = view[written:]
                digest.update(chunk)
                remaining -= len(chunk)
            if self.rfile.read(1):
                raise PdfDocumentReviewIntakeError(
                    "PDF_DOCUMENT_REVIEW_UPLOAD_EXCEEDED",
                    "PDF upload exceeded its declared size",
                )
            os.fsync(descriptor)
            os.close(descriptor)
            descriptor = -1
            if "sha256:" + digest.hexdigest() != request.sha256:
                raise PdfDocumentReviewIntakeError(
                    "PDF_DOCUMENT_REVIEW_UPLOAD_HASH_MISMATCH",
                    "PDF upload differs from its declared hash",
                )
            document = intake.ingest(
                source,
                original_filename=request.original_filename,
                actor_id=request.actor_id,
                idempotency_key=request.idempotency_key,
            )
            response = PdfDocumentReviewIntakeResponse(status="OK", document=document)
        except PdfDocumentReviewIntakeError as exc:
            error_code = exc.code
        except Exception:
            error_code = CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if source is not None:
                try:
                    metadata = source.lstat()
                    if stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
                        source.unlink()
                except OSError:
                    pass
        if response is not None:
            self.server.write_pdf_document_review_intake_response(self.wfile, response)
        else:
            self.server.write_pdf_document_review_intake_error(
                self.wfile,
                error_code or CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )

    def _stream_item_component_media(self, request: ItemComponentMediaQuery) -> None:
        try:
            media = self.server.registry.load_item_component_media(
                request.item_revision_id,
                request.component_type,
                request.ordinal,
            )
        except RegistryError as exc:
            self.server.write_component_media_error(self.wfile, exc.code.value)
            return
        except Exception:
            self.server.write_component_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_component_media_header(
            self.wfile,
            CatalogItemComponentMediaResponse(
                status="OK",
                media_type="image/png",
                content_length=media.content_length,
                sha256=media.sha256,
            ),
        )
        chunks = media.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()

    def _write_assessment_pages(self, request: AssessmentPageListQuery) -> None:
        try:
            value = self.server.registry.assessment_pages(
                request.extraction_batch_id,
                request.assessment_occurrence_revision_id,
            )
            self.server.write_assessment_page_list_response(
                self.wfile,
                CatalogAssessmentPageListResponse(status="OK", pages=value.pages),
            )
        except RegistryError as exc:
            self.server.write_assessment_page_list_error(self.wfile, exc.code.value)
        except Exception:
            self.server.write_assessment_page_list_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )

    def _stream_assessment_page(self, request: AssessmentPageMediaQuery) -> None:
        try:
            media = self.server.registry.load_assessment_page_media(
                request.extraction_batch_id,
                request.assessment_occurrence_revision_id,
                request.page_input_id,
            )
        except RegistryError as exc:
            self.server.write_assessment_page_media_error(self.wfile, exc.code.value)
            return
        except Exception:
            self.server.write_assessment_page_media_error(
                self.wfile,
                CatalogApplicationErrorCode.CATALOG_APPLICATION_INTERNAL_ERROR.value,
            )
            return
        self.server.write_assessment_page_media_header(
            self.wfile,
            CatalogAssessmentPageMediaResponse(
                status="OK",
                media_type="image/png",
                content_length=media.content_length,
                sha256=media.sha256,
            ),
        )
        chunks = media.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()


class CatalogApplicationServer(_ThreadingUnixServer):
    """Private Catalog API; additional peer UIDs have only their fixed read purposes."""

    def __init__(
        self,
        imports: StructuredItemContentImportService,
        registry: RegistryService,
        knowledge_analysis: KnowledgeAnalysisApplicationService,
        knowledge_analysis_batches: KnowledgeAnalysisBatchService,
        knowledge_retrieval: KnowledgeRetrievalApplicationService,
        *,
        approved_item_graph_publication: ApprovedItemGraphPublicationService | None = None,
        mock_exam_item_reviews: MockExamItemReviewPublicationService | None = None,
        mock_exam_assemblies: MockExamAssemblyService | None = None,
        pdf_document_review_intake: PdfDocumentReviewIntakeService | None = None,
        office_document_review_intake: OfficeDocumentReviewIntakeService | None = None,
        material_learning_sources: MaterialLearningSourceService | None = None,
        material_learning_intake: MaterialLearningIntakeService | None = None,
        material_learning_reads: MaterialLearningReadService | None = None,
        material_learning_authorizations: CatalogMaterialLearningAuthorizationService | None = None,
        material_native_preparation: MaterialNativePreparationService | None = None,
        material_native_item_reads: MaterialNativeItemReadService | None = None,
        document_review_hwpx_corrections: DocumentReviewHwpxCorrectionService | None = None,
        document_review_pdf_annotations: DocumentReviewPdfAnnotationService | None = None,
        document_review_evidence: DocumentReviewEvidenceService | None = None,
        external_item_documents: ExternalItemDocumentMediaService | None = None,
        external_item_previews: ExternalItemPreviewProjectionService | None = None,
        curated_document_assemblies: CuratedDocumentAssemblyService | None = None,
        content_planning: ContentPlanningService | None = None,
        content_workbook_import: ContentWorkbookImportService | None = None,
        kakao_archive: KakaoArchiveService | None = None,
        kakao_students: KakaoStudentService | None = None,
        kakao_roster: KakaoStudentRosterService | None = None,
        kakao_rooms: KakaoRoomService | None = None,
        kakao_questions: KakaoQuestionApplication | None = None,
        kakao_concept_authorizations: CatalogKakaoConceptAuthorizationService | None = None,
        kakao_report_authorizations: CatalogKakaoReportAuthorizationService | None = None,
        kakao_reports: KakaoReportWorkspace | None = None,
        kakao_delivery: KakaoDeliveryApplication | None = None,
        kakao_manual: KakaoManualApplication | None = None,
        kakao_captures: KakaoCaptureIntakeService | None = None,
        kakao_supervised_sources: KakaoSupervisedSourceWorkspace | None = None,
        kakao_collections: KakaoCollectionService | None = None,
        kakao_periodic_windows: KakaoPeriodicWindowService | None = None,
        kakao_roster_recovery: KakaoScheduledRosterRecovery | None = None,
        chat_knowledge: ChatKnowledgeResolutionService | None = None,
        chat_rag: ChatRagResolutionService | None = None,
        inference_transfer_metadata: CatalogInferenceTransferMetadataService | None = None,
        similarity_context_reads: CatalogSimilarityContextReadService | None = None,
        exam_similarity_reads: CatalogExamSimilarityReadService | None = None,
        item_similarity_publications: CatalogItemSimilarityPublicationService | None = None,
        workflow_similarity_reads: CatalogWorkflowSimilarityReadService | None = None,
        external_item_learning_authorization: CatalogExternalItemLearningAuthorizationService
        | None = None,
        workflow_runner_uid: int | None = None,
        inference_transfer_snapshot: InferenceTransferSnapshotApplicationService | None = None,
        inference_transfer_workflow_reads: CatalogInferenceTransferWorkflowReadService
        | None = None,
        chat_owner_uid: int | None = None,
        socket_path: Path = CATALOG_APPLICATION_SOCKET,
        allowed_uid: int | None = None,
        expected_uid: int | None = None,
        expected_gid: int | None = None,
    ) -> None:
        self.imports = imports
        self.registry = registry
        self.knowledge_analysis = knowledge_analysis
        self.knowledge_analysis_batches = knowledge_analysis_batches
        self.knowledge_retrieval = knowledge_retrieval
        self.approved_item_graph_publication = approved_item_graph_publication
        self.mock_exam_item_reviews = mock_exam_item_reviews
        self.mock_exam_assemblies = mock_exam_assemblies
        self.pdf_document_review_intake = pdf_document_review_intake
        self.office_document_review_intake = office_document_review_intake
        self.material_learning_sources = material_learning_sources
        self.material_learning_intake = material_learning_intake
        self.material_learning_reads = material_learning_reads
        self.material_learning_authorizations = material_learning_authorizations
        self.material_native_preparation = material_native_preparation
        self.material_native_item_reads = material_native_item_reads
        self.document_review_hwpx_corrections = document_review_hwpx_corrections
        self.document_review_pdf_annotations = document_review_pdf_annotations
        self.document_review_evidence = document_review_evidence
        self.external_item_documents = external_item_documents
        self.external_item_previews = external_item_previews
        self.curated_document_assemblies = curated_document_assemblies
        self.content_planning = content_planning
        self.content_workbook_import = content_workbook_import
        self.kakao_archive = kakao_archive
        self.kakao_students = kakao_students
        self.kakao_roster = kakao_roster
        self.kakao_rooms = kakao_rooms
        self.kakao_questions = kakao_questions
        self.kakao_concept_authorizations = kakao_concept_authorizations
        self.kakao_report_authorizations = kakao_report_authorizations
        self.kakao_reports = kakao_reports
        self.kakao_delivery = kakao_delivery
        self.kakao_manual = kakao_manual
        self.kakao_captures = kakao_captures
        self.kakao_supervised_sources = kakao_supervised_sources
        self.kakao_collections = kakao_collections
        self.kakao_periodic_windows = kakao_periodic_windows
        self.kakao_roster_recovery = kakao_roster_recovery
        self.chat_knowledge = chat_knowledge
        self.chat_rag = chat_rag
        self.inference_transfer_metadata = inference_transfer_metadata
        self.similarity_context_reads = similarity_context_reads
        public_owner = (
            None if similarity_context_reads is None else similarity_context_reads.public_owner
        )
        self.item_db_similarity_selection = (
            CatalogItemDbSimilaritySelection(public_owner)
            if isinstance(public_owner, CatalogReferenceQueryReadOwner)
            else None
        )
        self.exam_similarity_reads = exam_similarity_reads
        self.authoring_reference_selection = (
            None
            if similarity_context_reads is None
            else CatalogAuthoringReferenceSelection(similarity_context_reads.owner)
        )
        self.item_similarity_publications = item_similarity_publications
        self.workflow_similarity_reads = workflow_similarity_reads
        self.external_item_learning_authorization = external_item_learning_authorization
        self.workflow_runner_uid = None
        self.inference_transfer_snapshot = inference_transfer_snapshot
        self.inference_transfer_workflow_reads = inference_transfer_workflow_reads
        self.chat_search = (
            None if chat_knowledge is None else ChatKnowledgeSearchService(chat_knowledge.engine)
        )
        if chat_owner_uid is None:
            with contextlib.suppress(KeyError):
                chat_owner_uid = pwd.getpwnam("eom-general-chat").pw_uid
        self.chat_owner_uid = chat_owner_uid
        self.socket_path = socket_path
        self.allowed_uid = pwd.getpwnam("eom-api").pw_uid if allowed_uid is None else allowed_uid
        if (
            workflow_similarity_reads is not None
            or external_item_learning_authorization is not None
            or material_learning_authorizations is not None
            or kakao_concept_authorizations is not None
            or kakao_report_authorizations is not None
        ):
            actual_runner_uid = (
                pwd.getpwnam("eom-workflow-runner").pw_uid
                if workflow_runner_uid is None
                else workflow_runner_uid
            )
            if (
                type(actual_runner_uid) is not int
                or actual_runner_uid <= 0
                or actual_runner_uid in {self.allowed_uid, self.chat_owner_uid, os.geteuid()}
            ):
                raise ValueError("CATALOG_WORKFLOW_SOCKET_IDENTITY_INVALID")
            self.workflow_runner_uid = actual_runner_uid
        self.expected_uid = os.geteuid() if expected_uid is None else expected_uid
        self.expected_gid = grp.getgrnam("eom-api").gr_gid if expected_gid is None else expected_gid
        self._validate_runtime_directory()
        if socket_path.exists() or socket_path.is_symlink():
            raise RuntimeError("Catalog application socket path is not fresh")
        super().__init__(str(socket_path), _CatalogApplicationHandler)
        socket_path.chmod(SOCKET_MODE)
        metadata = socket_path.lstat()
        if (
            not stat.S_ISSOCK(metadata.st_mode)
            or metadata.st_uid != self.expected_uid
            or metadata.st_gid != self.expected_gid
            or stat.S_IMODE(metadata.st_mode) != SOCKET_MODE
        ):
            self.server_close()
            raise RuntimeError("Catalog application socket metadata mismatch")
        if self.workflow_runner_uid is not None:
            try:
                grant_catalog_workflow_socket_access(
                    self.socket_path,
                    runner_uid=self.workflow_runner_uid,
                    owner_uid=self.expected_uid,
                    group_gid=self.expected_gid,
                )
            except Exception:
                self.server_close()
                raise RuntimeError("Catalog workflow socket access unavailable") from None

    def _validate_runtime_directory(self) -> None:
        parent = self.socket_path.parent
        metadata = parent.lstat()
        if (
            not stat.S_ISDIR(metadata.st_mode)
            or parent.is_symlink()
            or metadata.st_uid != self.expected_uid
            or metadata.st_gid != self.expected_gid
            or stat.S_IMODE(metadata.st_mode) != RUNTIME_DIRECTORY_MODE
        ):
            raise RuntimeError("Catalog application runtime directory contract mismatch")

    def peer_is_allowed(self, connection: socket.socket) -> bool:
        try:
            raw = connection.getsockopt(
                socket.SOL_SOCKET,
                socket.SO_PEERCRED,
                struct.calcsize("3i"),
            )
            if not isinstance(raw, bytes):
                return False
            _pid, uid, _gid = cast(tuple[int, int, int], struct.unpack("3i", raw))
        except (OSError, struct.error):
            return False
        return (
            uid == self.allowed_uid
            or uid == self.chat_owner_uid
            or (
                (
                    self.workflow_similarity_reads is not None
                    or self.external_item_learning_authorization is not None
                    or self.material_learning_authorizations is not None
                    or self.kakao_concept_authorizations is not None
                    or self.kakao_report_authorizations is not None
                )
                and uid == self.workflow_runner_uid
            )
        )

    def peer_can_operate(self, connection: socket.socket, operation: object) -> bool:
        try:
            raw = connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
            )
            _pid, uid, _gid = struct.unpack("3i", raw)
        except (OSError, struct.error):
            return False
        if operation == "READ_WORKFLOW_SIMILARITY_MATERIALS":
            return self.workflow_similarity_reads is not None and uid == self.workflow_runner_uid
        if operation == "AUTHORIZE_EXTERNAL_ITEM_LEARNING_INPUT":
            return (
                self.external_item_learning_authorization is not None
                and uid == self.workflow_runner_uid
            )
        if operation == "AUTHORIZE_MATERIAL_LEARNING_INPUT":
            return (
                self.material_learning_authorizations is not None
                and uid == self.workflow_runner_uid
            )
        if operation == "AUTHORIZE_KAKAO_CONCEPT_INPUT":
            return self.kakao_concept_authorizations is not None and uid == self.workflow_runner_uid
        if operation == REPORT_AUTHORIZATION_OPERATION:
            return self.kakao_report_authorizations is not None and uid == self.workflow_runner_uid
        return uid == self.allowed_uid or (
            uid == self.chat_owner_uid
            and operation
            in {
                "RESOLVE_CHAT_KNOWLEDGE",
                "SEARCH_CHAT_KNOWLEDGE",
                "CHAT_RAG",
                "RESOLVE_CHAT_PRIVATE_QUERY_SCOPE",
                "READ_CHAT_RANKED_CANDIDATES",
            }
        )

    def handle_error(self, _request: object, _client_address: object) -> None:
        return

    @staticmethod
    def write_response(
        stream: Any,
        response: CatalogApplicationResponse,
        *,
        content_schema_version: str | None = None,
        review_result_schema: str | None = None,
    ) -> None:
        # Remove only inactive top-level response variants. Nested nullable contract fields such as
        # a content-team inquiry must remain explicit for canonical JSON Schema validation.
        payload = {
            key: value
            for key, value in response.model_dump(mode="json").items()
            if value is not None
        }
        if response.content is not None:
            content_schema_version = response.content.schema_version
        if response.item_review is not None:
            review_result_schema = response.item_review.review_result_schema
        elif response.review_eligibility is not None:
            review_result_schema = response.review_eligibility.review_result_schema
        schemas = catalog_application_schema_route(
            response.operation,
            content_schema_version=content_schema_version,
            review_result_schema=review_result_schema,
        )
        validate_contract(schemas.response_schema, payload)
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        raw = encoded.encode("utf-8")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog application response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_assessment_page_list_response(
        stream: Any, response: CatalogAssessmentPageListResponse
    ) -> None:
        payload = {
            key: value
            for key, value in response.model_dump(mode="json").items()
            if value is not None
        }
        validate_contract("catalog-assessment-page-list-response", payload)
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog assessment page response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_pdf_document_review_intake_response(
        stream: Any,
        response: PdfDocumentReviewIntakeResponse,
    ) -> None:
        payload = response.model_dump(mode="json")
        # Keep nested nullable members such as page text layers explicit. Only the inactive
        # top-level discriminated response field is absent from the wire contract.
        payload.pop("error_code" if response.status == "OK" else "document")
        validate_contract("pdf-document-review-intake-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("PDF document-review intake response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_document_review_evidence_response(
        stream: Any,
        response: DocumentReviewEvidenceResponse,
    ) -> None:
        payload = response.model_dump(mode="json")
        payload.pop("error_code" if response.status == "OK" else "plan")
        validate_contract("document-review-evidence-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("document review evidence response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_document_review_textbook_evidence_response(
        stream: Any,
        response: DocumentReviewTextbookEvidenceResponse,
    ) -> None:
        payload = response.model_dump(mode="json")
        payload.pop("error_code" if response.status == "OK" else "binding")
        validate_contract("document-review-textbook-evidence-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("textbook review evidence response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_office_document_review_intake_response(
        stream: Any,
        response: OfficeDocumentReviewIntakeResponse,
    ) -> None:
        payload = response.model_dump(mode="json")
        payload.pop("error_code" if response.status == "OK" else "document")
        validate_contract("document-review-intake-response-v2", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Office document-review intake response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_office_document_review_intake_error(cls, stream: Any, error_code: str) -> None:
        cls.write_office_document_review_intake_response(
            stream,
            OfficeDocumentReviewIntakeResponse(status="ERROR", error_code=error_code),
        )

    @staticmethod
    def write_office_document_review_intake_response_v3(
        stream: Any,
        response: OfficeDocumentReviewIntakeResponseV3,
    ) -> None:
        # Nested nullable members such as page text layers are required by the
        # wire schema. Remove only the inactive top-level response variant.
        payload = response.model_dump(mode="json")
        if response.status == "OK":
            payload.pop("error_code")
            payload.pop("retained_source")
        else:
            payload.pop("document")
        validate_contract("document-review-intake-response-v3", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Office document-review V3 intake response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_office_document_review_intake_error_v3(
        cls,
        stream: Any,
        error_code: str,
        *,
        retained_source: OfficeDocumentReviewMemberPointerV2 | None,
    ) -> None:
        cls.write_office_document_review_intake_response_v3(
            stream,
            OfficeDocumentReviewIntakeResponseV3(
                status="ERROR",
                error_code=error_code,
                retained_source=retained_source,
            ),
        )

    @staticmethod
    def write_document_review_hwpx_correction_response(
        stream: Any,
        response: DocumentReviewHwpxCorrectionResponse,
    ) -> None:
        payload = response.model_dump(mode="json", exclude_none=True)
        validate_contract("document-review-hwpx-correction-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("HWPX correction response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_document_review_hwpx_correction_error(
        cls,
        stream: Any,
        error_code: str,
    ) -> None:
        cls.write_document_review_hwpx_correction_response(
            stream,
            DocumentReviewHwpxCorrectionResponse(status="ERROR", error_code=error_code),
        )

    @staticmethod
    def write_document_review_hwpx_media_header(
        stream: Any,
        response: DocumentReviewHwpxCorrectionMediaResponse,
    ) -> None:
        payload = response.model_dump(mode="json", exclude_none=True)
        validate_contract("document-review-hwpx-correction-media-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("HWPX correction media response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_document_review_hwpx_media_error(
        cls,
        stream: Any,
        error_code: str,
    ) -> None:
        cls.write_document_review_hwpx_media_header(
            stream,
            DocumentReviewHwpxCorrectionMediaResponse(status="ERROR", error_code=error_code),
        )

    @staticmethod
    def write_document_review_pdf_annotation_response(
        stream: Any,
        response: (
            DocumentReviewPdfAnnotationResponse
            | DocumentReviewPdfAnnotationResponseV2
            | DocumentReviewPdfAnnotationResponseV3
        ),
    ) -> None:
        payload = response.model_dump(mode="json", exclude_none=True)
        contract = (
            "document-review-pdf-annotation-response-v3"
            if isinstance(response, DocumentReviewPdfAnnotationResponseV3)
            else "document-review-pdf-annotation-response-v2"
            if isinstance(response, DocumentReviewPdfAnnotationResponseV2)
            else "document-review-pdf-annotation-response"
        )
        validate_contract(contract, payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("PDF annotation response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_document_review_pdf_annotation_error(
        cls,
        stream: Any,
        error_code: str,
        *,
        native_panel: bool = False,
        readable: bool = False,
    ) -> None:
        cls.write_document_review_pdf_annotation_response(
            stream,
            (
                DocumentReviewPdfAnnotationResponseV3(status="ERROR", error_code=error_code)
                if readable
                else DocumentReviewPdfAnnotationResponseV2(status="ERROR", error_code=error_code)
                if native_panel
                else DocumentReviewPdfAnnotationResponse(status="ERROR", error_code=error_code)
            ),
        )

    @staticmethod
    def write_document_review_pdf_annotation_media_header(
        stream: Any,
        response: DocumentReviewPdfAnnotationMediaResponse,
    ) -> None:
        payload = response.model_dump(mode="json", exclude_none=True)
        validate_contract("document-review-pdf-annotation-media-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("PDF annotation media response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_document_review_pdf_annotation_media_error(
        cls,
        stream: Any,
        error_code: str,
    ) -> None:
        cls.write_document_review_pdf_annotation_media_header(
            stream,
            DocumentReviewPdfAnnotationMediaResponse(status="ERROR", error_code=error_code),
        )

    @classmethod
    def write_pdf_document_review_intake_error(cls, stream: Any, error_code: str) -> None:
        cls.write_pdf_document_review_intake_response(
            stream,
            PdfDocumentReviewIntakeResponse(status="ERROR", error_code=error_code),
        )

    @staticmethod
    def write_pdf_document_review_page_media_header(
        stream: Any,
        response: PdfDocumentReviewPageMediaResponse,
    ) -> None:
        payload = response.model_dump(mode="json", exclude_none=True)
        validate_contract("pdf-document-review-page-media-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("PDF document-review page header exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_pdf_document_review_page_media_error(
        cls,
        stream: Any,
        error_code: str,
    ) -> None:
        cls.write_pdf_document_review_page_media_header(
            stream,
            PdfDocumentReviewPageMediaResponse(status="ERROR", error_code=error_code),
        )

    @classmethod
    def write_assessment_page_list_error(cls, stream: Any, error_code: str) -> None:
        cls.write_assessment_page_list_response(
            stream,
            CatalogAssessmentPageListResponse(status="ERROR", error_code=error_code),
        )

    @staticmethod
    def write_assessment_page_media_header(
        stream: Any, response: CatalogAssessmentPageMediaResponse
    ) -> None:
        payload = {
            key: value
            for key, value in response.model_dump(mode="json").items()
            if value is not None
        }
        validate_contract("catalog-assessment-page-media-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog assessment page media header exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_assessment_page_media_error(cls, stream: Any, error_code: str) -> None:
        cls.write_assessment_page_media_header(
            stream,
            CatalogAssessmentPageMediaResponse(status="ERROR", error_code=error_code),
        )

    @classmethod
    def write_error(
        cls,
        stream: Any,
        operation: str,
        error_code: str,
        *,
        content_schema_version: str | None = None,
        review_result_schema: str | None = None,
    ) -> None:
        cls.write_response(
            stream,
            CatalogApplicationResponse(
                status="ERROR",
                operation=cast(
                    Literal[
                        "IMPORT_REVIEWED_ITEM_CONTENT",
                        "GET_ITEM_CONTENT",
                        "CREATE_KNOWLEDGE_ANALYSIS",
                        "CREATE_KNOWLEDGE_ANALYSIS_BATCH",
                        "RECONCILE_KNOWLEDGE_ANALYSIS",
                        "REVIEW_KNOWLEDGE_ANALYSIS",
                        "CREATE_EVIDENCE_BUNDLE",
                        "CREATE_ITEM_PRODUCTION_EVIDENCE",
                        "PUBLISH_APPROVED_ITEM_ANALYSES",
                        "PUBLISH_MOCK_EXAM_ITEM_REVIEW",
                        "INSPECT_MOCK_EXAM_REVIEW_ELIGIBILITY",
                        "PREVIEW_MOCK_EXAM_ASSEMBLY_PLAN",
                        "CREATE_MOCK_EXAM_ASSEMBLY",
                        "CREATE_PLANNED_MOCK_EXAM_ASSEMBLY",
                        "INSPECT_MOCK_EXAM_ASSEMBLY",
                        "INSPECT_ITEM_REVISION_HWPX_ELIGIBILITY",
                        "APPROVE_ITEM_REVISION",
                    ],
                    operation,
                ),
                error_code=error_code,
            ),
            content_schema_version=content_schema_version,
            review_result_schema=review_result_schema,
        )

    @staticmethod
    def write_media_header(stream: Any, value: CatalogItemMediaResponse) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-item-media-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog media response header exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_media_error(cls, stream: Any, error_code: str) -> None:
        cls.write_media_header(
            stream,
            CatalogItemMediaResponse(status="ERROR", error_code=error_code),
        )

    @staticmethod
    def write_external_item_document_media_header(
        stream: Any, value: ExternalItemDocumentMediaResponse
    ) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-external-item-document-media-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog external Item document header exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_external_item_document_media_error(cls, stream: Any, error_code: str) -> None:
        cls.write_external_item_document_media_header(
            stream,
            ExternalItemDocumentMediaResponse(status="ERROR", error_code=error_code),
        )

    @staticmethod
    def write_external_item_preview_media_header(
        stream: Any, value: ExternalItemPreviewMediaResponse
    ) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-external-item-preview-media-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog external Item preview header exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_external_item_preview_media_error(cls, stream: Any, error_code: str) -> None:
        cls.write_external_item_preview_media_header(
            stream,
            ExternalItemPreviewMediaResponse(status="ERROR", error_code=error_code),
        )

    @staticmethod
    def write_external_item_preview_prepare_response(
        stream: Any, value: ExternalItemPreviewPrepareResponse
    ) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-external-item-preview-prepare-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog external Item preview response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_curated_document_delivery_response(
        stream: Any, value: CuratedDeliveryResponse
    ) -> None:
        # The pinned input contains required nullable component pointers. Do not
        # erase them recursively while shortening an outer response envelope.
        payload = value.model_dump(mode="json")
        validate_contract(
            f"catalog-curated-document-delivery-response-{delivery_contract_version(value)}",
            payload,
        )
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog curated delivery metadata exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_curated_document_assembly_response(
        stream: Any, value: CuratedDocumentAssemblyCreateResponseV1
    ) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-curated-document-assembly-create-response-v1", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog curated Assembly response exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_curated_document_assembly_read_response(
        stream: Any, value: CuratedDocumentAssemblyReadResponseV1
    ) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-curated-document-assembly-read-response-v1", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog curated Assembly read exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_curated_document_assembly_list_response(
        stream: Any, value: CuratedDocumentAssemblyListResponseV1
    ) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-curated-document-assembly-list-response-v1", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog curated Assembly list exceeded its fixed bound")
        stream.write(raw + b"\n")

    @staticmethod
    def write_component_media_header(stream: Any, value: CatalogItemComponentMediaResponse) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-item-component-media-response", payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(raw) + 1 > MAX_MESSAGE_BYTES:
            raise RuntimeError("Catalog component media response header exceeded its fixed bound")
        stream.write(raw + b"\n")

    @classmethod
    def write_component_media_error(cls, stream: Any, error_code: str) -> None:
        cls.write_component_media_header(
            stream,
            CatalogItemComponentMediaResponse(status="ERROR", error_code=error_code),
        )

    def server_close(self) -> None:
        super().server_close()
        try:
            metadata = self.socket_path.lstat()
        except OSError:
            return
        if (
            stat.S_ISSOCK(metadata.st_mode)
            and metadata.st_uid == self.expected_uid
            and metadata.st_gid == self.expected_gid
        ):
            self.socket_path.unlink()
