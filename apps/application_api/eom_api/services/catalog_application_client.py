"""Application API adapter for the private Catalog application socket."""

from __future__ import annotations

import grp
import hashlib
import json
import os
import pwd
import socket
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

from eom_api_contracts.curated_document_assembly import CuratedDocumentAssemblyDraftV1
from eom_catalog_contracts import (
    CATALOG_APPLICATION_MAX_MESSAGE_BYTES,
    CATALOG_APPLICATION_SOCKET_MODE,
    CATALOG_APPLICATION_SOCKET_PATH,
    CATALOG_ASSESSMENT_PAGE_MAX_BYTES,
    CATALOG_ITEM_MEDIA_MAX_BYTES,
    EXTERNAL_ITEM_DOCUMENT_MAX_BYTES,
    EXTERNAL_ITEM_PREVIEW_MAX_BYTES,
    PDF_DOCUMENT_REVIEW_PAGE_MAX_BYTES,
    ApplyDocumentReviewHwpxCorrections,
    ApplyDocumentReviewHwpxCorrectionsV2,
    ApplyDocumentReviewHwpxCorrectionsV3,
    ApprovedItemGraphPublicationResult,
    ApproveItemRevisionCommandV1,
    AssessmentItemContentContract,
    AssessmentPageImagePointer,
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
    CuratedDocumentAssemblyListEntryV1,
    CuratedDocumentAssemblyListQueryV1,
    CuratedDocumentAssemblyListResponseV1,
    CuratedDocumentAssemblyManifestV1,
    CuratedDocumentAssemblyReadQueryV1,
    CuratedDocumentAssemblyReadResponseV1,
    DocumentReviewEvidencePlan,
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
    EvidenceBundlePublicationResult,
    EvidenceBundlePublicationResultV2,
    EvidenceBundlePublicationResultV3,
    EvidenceBundlePublicationResultV4,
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
    ItemRevisionApprovalReceiptV1,
    ItemRevisionHwpxEligibilityV1,
    KnowledgeAnalysisApplicationResult,
    KnowledgeAnalysisBatchApplicationResult,
    MockExamAssemblyManifestContract,
    MockExamAssemblyPlanContract,
    MockExamItemReviewPublicationResult,
    MockExamReviewEligibilityResult,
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
    PdfReviewArtifactMemberPointer,
    PreviewMockExamAssemblyPlanCommand,
    PublishApprovedItemAnalysesCommand,
    PublishMockExamItemReviewCommand,
    ReconcileKnowledgeAnalysisCommand,
    ReviewedItemContentImportCommand,
    ReviewedItemContentImportResult,
    ReviewKnowledgeAnalysisCommand,
    ReviewTextbookEvidence,
    catalog_application_schema_route,
    validate_contract,
)
from eom_catalog_contracts.content_delivery import ContentDeliveryPrepared, PrepareContentDelivery
from eom_catalog_contracts.content_lifecycle import (
    ContentLifecycleAction,
    ContentLifecycleList,
    ContentLifecycleMutation,
    ContentLifecycleResult,
    ContentLifecycleView,
)
from eom_catalog_contracts.content_planning_commands import (
    ContentPlanningCommand,
    ContentPlanningWriteResult,
)
from eom_catalog_contracts.content_planning_queries import (
    ContentPlanningQuery,
    ContentPlanningQueryResult,
)
from eom_catalog_contracts.content_planning_rpc import (
    ContentPlanningDeliveryRequest,
    ContentPlanningLifecycleRequest,
    ContentPlanningPrintRequest,
    ContentPlanningQueryRequest,
    ContentPlanningReply,
    ContentPlanningRequest,
    ContentPlanningWriteRequest,
    check_content_planning_reply,
    parse_content_planning_reply,
    parse_content_planning_request,
)
from eom_catalog_contracts.content_print_commands import (
    ContentPrintCommand,
    ContentPrintMutationResult,
)
from eom_catalog_contracts.content_workbook_import import (
    ContentWorkbookError,
    ContentWorkbookImportResult,
    ContentWorkbookPreview,
    ContentWorkbookRequest,
    PrepareContentWorkbookRequest,
    check_content_workbook_reply,
    parse_content_workbook_reply,
    parse_content_workbook_request,
)
from eom_catalog_contracts.creative_visual_presentation import ItemVisualPresentation
from eom_catalog_contracts.curated_document_assembly_library import (
    CuratedAssemblyLibraryRequest,
    CuratedAssemblyLibraryResponse,
    CuratedDocumentAssemblyCreateCommandV2,
    CuratedDocumentAssemblyCreateResponseV2,
    CuratedDocumentAssemblyDraftV2,
    CuratedDocumentAssemblyListEntryV2,
    CuratedDocumentAssemblyListQueryV2,
    CuratedDocumentAssemblyListResponseV2,
    CuratedDocumentAssemblyRemovalInput,
    CuratedDocumentAssemblyRemovalReceipt,
    CuratedDocumentAssemblyRemoveCommandV1,
    CuratedDocumentAssemblyRemoveResponseV1,
    parse_curated_library_request,
    parse_curated_library_response,
)
from eom_catalog_contracts.curated_document_delivery_application import (
    CuratedDeliveryQuery,
    CuratedDeliveryResponse,
    CuratedDocumentDeliveryResponseV1,
    CuratedDocumentDeliveryResponseV2,
    delivery_contract_version,
)
from eom_catalog_contracts.kakao_archive_binding import (
    KakaoBindingCommand,
    KakaoBindingCreate,
    KakaoBindingMutation,
    KakaoBindingPage,
    KakaoSourceBinding,
)
from eom_catalog_contracts.kakao_archive_rpc import (
    CommandKakaoBindingRequest,
    CreateKakaoBindingRequest,
    KakaoBindingFailure,
    KakaoBindingRequest,
    ListKakaoBindingsRequest,
    ReadKakaoBindingRequest,
    check_kakao_binding_reply,
    parse_kakao_binding_reply,
    parse_kakao_binding_request,
)
from eom_catalog_contracts.kakao_capability import ConfirmKakaoCapability
from eom_catalog_contracts.kakao_capture_intake import (
    ConfirmKakaoManualCapture,
    KakaoManualCapturePage,
    KakaoPhotoCheckResult,
    KakaoPhotoCheckSelection,
)
from eom_catalog_contracts.kakao_capture_rpc import (
    AdoptKakaoSupervisedSourceRequest,
    CheckKakaoPhotoRequest,
    ConfirmKakaoCaptureRequest,
    KakaoCaptureFailure,
    KakaoCaptureRequest,
    ListKakaoCapturesRequest,
    ListKakaoSupervisedSourcesRequest,
    check_kakao_capture_reply,
    parse_kakao_capture_reply,
    parse_kakao_capture_request,
)
from eom_catalog_contracts.kakao_collection import KakaoCollectionStatus, KakaoCollectionStatusView
from eom_catalog_contracts.kakao_collection_rpc import (
    CollectionRequest,
    CollectionResult,
    GetKakaoPeriodicWindowRequest,
    GetKakaoRoomCollectionRequest,
    GetKakaoRoomCollectionViewRequest,
    GetKakaoRosterAuthHoldRequest,
    KakaoRoomCollectionFailure,
    ResumeKakaoPeriodicWindowRequest,
    ResumeKakaoRosterScheduleRequest,
    StartKakaoRoomCollectionRequest,
    check_collection_reply,
    parse_collection_reply,
    parse_collection_request,
)
from eom_catalog_contracts.kakao_concept_rpc import (
    ConceptFailure,
    ConceptPageView,
    ConceptRequest,
    ConceptResult,
    ReadConceptPageRequest,
    check_concept_reply,
    parse_concept_reply,
    parse_concept_request,
)
from eom_catalog_contracts.kakao_delivery_rpc import (
    KakaoDeliveryFailure,
    KakaoDeliveryRequest,
    KakaoDeliveryResult,
    KakaoExportPdf,
    ReadKakaoExportPdfRequest,
    check_kakao_delivery_reply,
    parse_kakao_delivery_reply,
    parse_kakao_delivery_request,
)
from eom_catalog_contracts.kakao_manual import (
    KakaoManualEnd,
    KakaoManualMutation,
    KakaoManualRenew,
    KakaoManualSession,
    KakaoManualStart,
)
from eom_catalog_contracts.kakao_manual_rpc import (
    CommandKakaoManualRequest,
    KakaoManualFailure,
    KakaoManualRequest,
    KakaoManualWindowAttached,
    KakaoManualWindowRequest,
    ManualWindowCommand,
    ReadKakaoManualRequest,
    StartKakaoManualRequest,
    check_kakao_manual_reply,
    parse_kakao_manual_reply,
    parse_kakao_manual_request,
)
from eom_catalog_contracts.kakao_manual_window import KakaoManualWindowStatus
from eom_catalog_contracts.kakao_periodic_resume import (
    KakaoPeriodicResume,
    KakaoPeriodicWindowView,
    KakaoRosterAuthHoldView,
    KakaoRosterScheduleResume,
)
from eom_catalog_contracts.kakao_question_candidates import (
    KakaoCandidateFailure,
    KakaoQuestionCandidatePage,
    ListKakaoQuestionCandidates,
    check_candidate_reply,
    parse_candidate_reply,
    parse_candidate_request,
)
from eom_catalog_contracts.kakao_question_compose_rpc import (
    ComposeKakaoQuestionsRequest,
    KakaoComposeFailure,
    check_kakao_compose_reply,
    parse_kakao_compose_reply,
    parse_kakao_compose_request,
)
from eom_catalog_contracts.kakao_question_composition import KakaoQuestionComposition
from eom_catalog_contracts.kakao_question_composition_result import KakaoQuestionCompositionResult
from eom_catalog_contracts.kakao_question_edit_context import (
    KakaoQuestionEditContext,
    KakaoQuestionEditContextFailure,
    ReadKakaoQuestionEditContext,
    check_edit_context_reply,
    parse_edit_context_reply,
    parse_edit_context_request,
)
from eom_catalog_contracts.kakao_question_refresh import (
    KakaoQuestionSourceRefresh,
    RefreshKakaoQuestionSourceFailure,
    RefreshKakaoQuestionSourceRequest,
    check_refresh_reply,
    parse_refresh_reply,
    parse_refresh_request,
)
from eom_catalog_contracts.kakao_question_rpc import (
    ChangeKakaoQuestionRequest,
    CreateKakaoQuestionRequest,
    KakaoQuestionFailure,
    KakaoQuestionImageDescriptor,
    KakaoQuestionRequest,
    KakaoQuestionView,
    ListKakaoQuestionsRequest,
    ReadKakaoQuestionImageReply,
    ReadKakaoQuestionImageRequest,
    ReadKakaoQuestionRequest,
    check_kakao_question_reply,
    parse_kakao_question_reply,
    parse_kakao_question_request,
)
from eom_catalog_contracts.kakao_question_store import (
    KakaoQuestionChange,
    KakaoQuestionCreate,
    KakaoQuestionMutation,
    KakaoQuestionPage,
)
from eom_catalog_contracts.kakao_report_rpc import (
    KakaoReportFailure,
    KakaoReportRequest,
    parse_report_reply,
    parse_report_request,
)
from eom_catalog_contracts.kakao_room_rpc import (
    CommandKakaoRoomRequest,
    KakaoRoomFailure,
    KakaoRoomRequest,
    ListKakaoRoomsRequest,
    ReadKakaoRoomRequest,
    check_kakao_room_reply,
    parse_kakao_room_reply,
    parse_kakao_room_request,
)
from eom_catalog_contracts.kakao_rooms import (
    KakaoRoom,
    KakaoRoomCommand,
    KakaoRoomMutation,
    KakaoRoomPage,
)
from eom_catalog_contracts.kakao_roster_rpc import (
    KakaoRosterFailure,
    KakaoRosterIntent,
    KakaoRosterOutcome,
    KakaoRosterRequest,
    parse_roster_reply,
    validate_roster_outcome,
    validate_roster_wire,
)
from eom_catalog_contracts.kakao_student_rpc import (
    CommandKakaoStudentRequest,
    CreateKakaoStudentRequest,
    KakaoStudentFailure,
    KakaoStudentRequest,
    ListKakaoStudentsRequest,
    ReadKakaoStudentRequest,
    check_kakao_student_reply,
    parse_kakao_student_reply,
    parse_kakao_student_request,
)
from eom_catalog_contracts.kakao_students import (
    KakaoStudent,
    KakaoStudentCommand,
    KakaoStudentCreate,
    KakaoStudentMutation,
    KakaoStudentPage,
)
from eom_catalog_contracts.kakao_supervised import KakaoSupervisedReply, KakaoSupervisedRequest
from eom_catalog_contracts.kakao_supervised_intake import (
    AdoptSupervisedSource,
    AdoptSupervisedSourceResult,
    SupervisedSourcePage,
    SupervisedSourceScope,
)
from eom_catalog_contracts.material_learning_intake import (
    ControlMaterialLearningRunCommand,
    GetMaterialLearningRunQuery,
    GetMaterialLearningTaskQuery,
    ListMaterialLearningRunsQuery,
    MaterialLearningAcceptance,
    MaterialLearningControlResult,
    MaterialLearningErrorResponse,
    MaterialLearningRetryResult,
    MaterialLearningRunDetail,
    MaterialLearningRunList,
    MaterialLearningTaskDetail,
    MaterialSourceUploadCommand,
    MaterialSourceUploadReceipt,
    RetryMaterialLearningRunCommand,
)
from eom_catalog_contracts.material_native_intake import (
    MaterialLearningCreate,
    parse_material_learning_create,
)
from eom_catalog_contracts.material_native_item_read import (
    MaterialNativeItemReadRequest,
    MaterialNativeItemReadResponse,
    MaterialNativeItemSource,
)
from eom_catalog_contracts.material_native_prepare import PrepareNativeMaterialExamCommand
from eom_catalog_contracts.registered_item_variation_source import (
    RegisteredVariationSelectionQuery,
    RegisteredVariationSelectionReply,
)
from eom_item_registry import RegistryError, RegistryErrorCode
from eom_kakao_archive_contracts.report_workspace import (
    ReportDocumentIntent,
    ReportDocumentOutcome,
    ReportOutcome,
    ReportPhotoDescriptor,
    ReportPhotoQuery,
    parse_report_outcome,
)
from eom_kakao_archive_contracts.supervised_view import KakaoSupervisedCommand, KakaoSupervisedView
from eom_operator_identity import ActorContext
from eom_workflow import PdfReviewDocumentPointer
from jsonschema import ValidationError as JsonSchemaValidationError
from pydantic import BaseModel, ValidationError

from eom_api.services.content_workbook_upload import (
    send_native_exam_workbook_upload,
    send_workbook_upload,
)

CONNECT_TIMEOUT_SECONDS = 5.0
RESPONSE_TIMEOUT_SECONDS = 30.0
# Evidence selection validates and ranks a bounded Graph snapshot before publishing its immutable
# bundle. It can exceed the short metadata RPC bound, so these evidence-producing operations use a
# larger bounded window. API idempotency ownership is independently CAS-protected against a stale
# callback, and its default lease includes margin around this socket wait.
EVIDENCE_RESPONSE_TIMEOUT_SECONDS = 120.0
# Exact-cohort planning validates 25 immutable Item, review, Graph, and Artifact pointer chains.
# Keep this privileged Catalog/NAS work off the API process and give the bounded socket operation
# the same reviewed idle-response window as evidence construction.
ASSEMBLY_RESPONSE_TIMEOUT_SECONDS = 120.0
PDF_DOCUMENT_REVIEW_UPLOAD_TIMEOUT_SECONDS = 300.0
PDF_DOCUMENT_REVIEW_RESPONSE_TIMEOUT_SECONDS = 1800.0
# An owner must outlive the supported connect/upload/response cycle and its
# short workflow-registration continuation, not expire during the response wait.
DOCUMENT_REVIEW_PROCESSING_LEASE_FLOOR_SECONDS = int(
    CONNECT_TIMEOUT_SECONDS
    + PDF_DOCUMENT_REVIEW_UPLOAD_TIMEOUT_SECONDS
    + PDF_DOCUMENT_REVIEW_RESPONSE_TIMEOUT_SECONDS
    + RESPONSE_TIMEOUT_SECONDS
    + 60
)
EXTERNAL_ITEM_PREVIEW_PREPARE_TIMEOUT_SECONDS = 300.0
MATERIAL_NATIVE_PREPARATION_TIMEOUT_SECONDS = 300.0


@dataclass(frozen=True)
class ProxiedItemMedia:
    connection: socket.socket
    media_type: str
    content_length: int
    sha256: str

    def iter_chunks(self) -> Iterator[bytes]:
        digest = hashlib.sha256()
        remaining = self.content_length
        try:
            while remaining:
                chunk = self.connection.recv(min(1024 * 1024, remaining))
                if not chunk:
                    raise RuntimeError("Catalog media stream ended before its declared size")
                remaining -= len(chunk)
                digest.update(chunk)
                yield chunk
            if self.connection.recv(1):
                raise RuntimeError("Catalog media stream exceeded its declared size")
            if "sha256:" + digest.hexdigest() != self.sha256:
                raise RuntimeError("Catalog media stream failed end-to-end SHA-256 validation")
        finally:
            self.connection.close()


@dataclass(frozen=True)
class ProxiedExternalItemDocument(ProxiedItemMedia):
    filename: str


class CatalogApplicationClientError(RuntimeError):
    def __init__(
        self,
        code: str | CatalogApplicationErrorCode,
        message: str,
        *,
        retained_source: OfficeDocumentReviewMemberPointerV2 | None = None,
    ) -> None:
        super().__init__(message)
        self.code = str(code)
        self.retained_source = retained_source


class CatalogApplicationClient:
    def __init__(
        self,
        socket_path: Path = Path(CATALOG_APPLICATION_SOCKET_PATH),
        *,
        expected_uid: int | None = None,
        expected_gid: int | None = None,
    ) -> None:
        self.socket_path = socket_path
        self.expected_uid = expected_uid
        self.expected_gid = grp.getgrnam("eom-api").gr_gid if expected_gid is None else expected_gid

    @staticmethod
    def _kakao_identity(actor: ActorContext) -> dict[str, object]:
        return {
            "actor_id": actor.operator_id,
            "session_id": actor.session_id,
            "request_id": actor.request_id,
            "authentication_time": actor.authentication_time,
        }

    def create_kakao_binding(
        self, command: KakaoBindingCreate, *, actor: ActorContext, idempotency_key: str
    ) -> KakaoBindingMutation:
        request = CreateKakaoBindingRequest.model_validate(
            {**self._kakao_identity(actor), "command": command, "idempotency_key": idempotency_key}
        )
        return cast(KakaoBindingMutation, self._request_kakao_binding(request))

    def list_kakao_manual_captures(
        self, source_binding_id: str, *, actor: ActorContext
    ) -> KakaoManualCapturePage:
        request = ListKakaoCapturesRequest.model_validate(
            {**self._kakao_identity(actor), "source_binding_id": source_binding_id}
        )
        return cast(KakaoManualCapturePage, self._request_kakao_capture(request))

    def start_kakao_room_collection(
        self,
        selection: ConfirmKakaoCapability,
        *,
        expected_policy_revision_id: str,
        actor: ActorContext,
        idempotency_key: str,
    ) -> KakaoCollectionStatus:
        result = self._request_kakao_collection(
            StartKakaoRoomCollectionRequest.model_validate(
                {
                    **self._kakao_identity(actor),
                    "selection": selection,
                    "expected_policy_revision_id": expected_policy_revision_id,
                    "idempotency_key": idempotency_key,
                }
            )
        )
        assert isinstance(result, KakaoCollectionStatus)
        return result

    def get_kakao_room_collection(
        self,
        source_binding_id: str,
        run_id: str,
        *,
        actor: ActorContext,
    ) -> KakaoCollectionStatus:
        result = self._request_kakao_collection(
            GetKakaoRoomCollectionRequest.model_validate(
                {
                    **self._kakao_identity(actor),
                    "source_binding_id": source_binding_id,
                    "run_id": run_id,
                }
            )
        )
        assert isinstance(result, KakaoCollectionStatus)
        return result

    def get_kakao_room_collection_view(
        self, source_binding_id: str, run_id: str, *, actor: ActorContext
    ) -> KakaoCollectionStatusView:
        result = self._request_kakao_collection(
            GetKakaoRoomCollectionViewRequest.model_validate(
                {
                    **self._kakao_identity(actor),
                    "source_binding_id": source_binding_id,
                    "run_id": run_id,
                }
            )
        )
        assert isinstance(result, KakaoCollectionStatusView)
        return result

    def get_kakao_periodic_window(
        self, source_binding_id: str, *, actor: ActorContext
    ) -> KakaoPeriodicWindowView:
        result = self._request_kakao_collection(
            GetKakaoPeriodicWindowRequest.model_validate(
                {**self._kakao_identity(actor), "source_binding_id": source_binding_id}
            )
        )
        assert isinstance(result, KakaoPeriodicWindowView)
        return result

    def resume_kakao_periodic_window(
        self, command: KakaoPeriodicResume, *, actor: ActorContext
    ) -> KakaoPeriodicWindowView:
        result = self._request_kakao_collection(
            ResumeKakaoPeriodicWindowRequest.model_validate(
                {**self._kakao_identity(actor), "command": command}
            )
        )
        assert isinstance(result, KakaoPeriodicWindowView)
        return result

    def get_kakao_roster_auth_hold(
        self, source_binding_id: str, *, actor: ActorContext
    ) -> KakaoRosterAuthHoldView:
        result = self._request_kakao_collection(
            GetKakaoRosterAuthHoldRequest.model_validate(
                {**self._kakao_identity(actor), "source_binding_id": source_binding_id}
            )
        )
        assert isinstance(result, KakaoRosterAuthHoldView)
        return result

    def resume_kakao_roster_schedule(
        self, command: KakaoRosterScheduleResume, *, actor: ActorContext
    ) -> KakaoRosterAuthHoldView:
        result = self._request_kakao_collection(
            ResumeKakaoRosterScheduleRequest.model_validate(
                {**self._kakao_identity(actor), "command": command}
            )
        )
        assert isinstance(result, KakaoRosterAuthHoldView)
        return result

    def _request_kakao_collection(self, request: CollectionRequest) -> CollectionResult:
        try:
            validated = parse_collection_request(request.model_dump(mode="json"))
            reply = parse_collection_reply(
                self._raw_request(
                    validated.model_dump(mode="json"),
                    timeout_seconds=RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_collection_reply(validated, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Collection response invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoRoomCollectionFailure):
            raise CatalogApplicationClientError(reply.error_code, "Collection request failed")
        return reply.result

    def confirm_kakao_manual_capture(
        self, command: ConfirmKakaoManualCapture, *, actor: ActorContext, idempotency_key: str
    ) -> KakaoRoomMutation:
        request = ConfirmKakaoCaptureRequest.model_validate(
            {**self._kakao_identity(actor), "command": command, "idempotency_key": idempotency_key}
        )
        return cast(KakaoRoomMutation, self._request_kakao_capture(request))

    def check_kakao_manual_photo(
        self, selection: KakaoPhotoCheckSelection, *, actor: ActorContext
    ) -> KakaoPhotoCheckResult:
        request = CheckKakaoPhotoRequest.model_validate(
            {**self._kakao_identity(actor), "selection": selection}
        )
        return cast(KakaoPhotoCheckResult, self._request_kakao_capture(request))

    def list_kakao_supervised_sources(
        self, scope: SupervisedSourceScope, *, actor: ActorContext
    ) -> SupervisedSourcePage:
        request = ListKakaoSupervisedSourcesRequest.model_validate(
            {**self._kakao_identity(actor), "scope": scope}
        )
        return cast(SupervisedSourcePage, self._request_kakao_capture(request))

    def adopt_kakao_supervised_source(
        self, command: AdoptSupervisedSource, *, actor: ActorContext
    ) -> AdoptSupervisedSourceResult:
        request = AdoptKakaoSupervisedSourceRequest.model_validate(
            {**self._kakao_identity(actor), "command": command}
        )
        return cast(AdoptSupervisedSourceResult, self._request_kakao_capture(request))

    def _request_kakao_capture(
        self, request: KakaoCaptureRequest
    ) -> (
        KakaoManualCapturePage
        | KakaoRoomMutation
        | KakaoPhotoCheckResult
        | SupervisedSourcePage
        | AdoptSupervisedSourceResult
    ):
        try:
            parsed = parse_kakao_capture_request(request.model_dump(mode="json"))
            reply = parse_kakao_capture_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"), timeout_seconds=RESPONSE_TIMEOUT_SECONDS
                )
            )
            check_kakao_capture_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private capture response invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoCaptureFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private capture request failed")
        return reply.result

    def command_kakao_binding(
        self,
        source_binding_id: str,
        command: KakaoBindingCommand,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> KakaoBindingMutation:
        request = CommandKakaoBindingRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": source_binding_id,
                "command": command,
                "idempotency_key": idempotency_key,
            }
        )
        return cast(KakaoBindingMutation, self._request_kakao_binding(request))

    def read_kakao_binding(
        self, source_binding_id: str, *, actor: ActorContext
    ) -> KakaoSourceBinding:
        request = ReadKakaoBindingRequest.model_validate(
            {**self._kakao_identity(actor), "source_binding_id": source_binding_id}
        )
        return cast(KakaoSourceBinding, self._request_kakao_binding(request))

    def list_kakao_bindings(
        self, *, actor: ActorContext, limit: int = 50, cursor: str | None = None
    ) -> KakaoBindingPage:
        request = ListKakaoBindingsRequest.model_validate(
            {**self._kakao_identity(actor), "limit": limit, "cursor": cursor}
        )
        return cast(KakaoBindingPage, self._request_kakao_binding(request))

    def _request_kakao_binding(
        self, request: KakaoBindingRequest
    ) -> KakaoBindingMutation | KakaoBindingPage | KakaoSourceBinding:
        try:
            parsed = parse_kakao_binding_request(request.model_dump(mode="json"))
            reply = parse_kakao_binding_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"),
                    timeout_seconds=RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_kakao_binding_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private binding response invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoBindingFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private binding request failed")
        return reply.result

    def create_kakao_student(
        self, command: KakaoStudentCreate, *, actor: ActorContext, idempotency_key: str
    ) -> KakaoStudentMutation:
        request = CreateKakaoStudentRequest.model_validate(
            {**self._kakao_identity(actor), "command": command, "idempotency_key": idempotency_key}
        )
        return cast(KakaoStudentMutation, self._request_kakao_student(request))

    def command_kakao_student(
        self,
        student_id: str,
        command: KakaoStudentCommand,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> KakaoStudentMutation:
        request = CommandKakaoStudentRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "student_id": student_id,
                "command": command,
                "idempotency_key": idempotency_key,
            }
        )
        return cast(KakaoStudentMutation, self._request_kakao_student(request))

    def read_kakao_student(
        self, student_id: str, *, actor: ActorContext, display_revision_id: str | None = None
    ) -> KakaoStudent:
        request = ReadKakaoStudentRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "student_id": student_id,
                "display_revision_id": display_revision_id,
            }
        )
        return cast(KakaoStudent, self._request_kakao_student(request))

    def list_kakao_students(
        self, *, actor: ActorContext, limit: int = 50, cursor: str | None = None
    ) -> KakaoStudentPage:
        request = ListKakaoStudentsRequest.model_validate(
            {**self._kakao_identity(actor), "limit": limit, "cursor": cursor}
        )
        return cast(KakaoStudentPage, self._request_kakao_student(request))

    def kakao_roster(self, intent: KakaoRosterIntent, *, actor: ActorContext) -> KakaoRosterOutcome:
        try:
            request = KakaoRosterRequest.model_validate(
                {**self._kakao_identity(actor), "intent": intent}
            )
            payload = request.model_dump(mode="json")
            validate_roster_wire(payload)
            reply = parse_roster_reply(
                self._raw_request(payload, timeout_seconds=RESPONSE_TIMEOUT_SECONDS)
            )
            if reply.request_id != request.request_id:
                raise ValueError("KAKAO_ARCHIVE_RESULT_INVALID")
            if not isinstance(reply, KakaoRosterFailure):
                validate_roster_outcome(intent, reply.outcome)
                return reply.outcome
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private roster response invalid or unavailable"
            ) from error
        raise CatalogApplicationClientError(reply.error_code, "Private roster request failed")

    def kakao_report(
        self, intent: ReportDocumentIntent, *, actor: ActorContext
    ) -> ReportDocumentOutcome:
        try:
            frame = KakaoReportRequest.model_validate(
                {**self._kakao_identity(actor), "intent": intent}
            )
            payload = frame.model_dump(mode="json")
            parse_report_request(payload)
            raw = self._raw_request(payload, timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
            value = self._kakao_report_outcome(frame, raw)
            if isinstance(value, ReportPhotoDescriptor):
                raise ValueError("unexpected report image response")
            return value
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private report response invalid or unavailable"
            ) from error

    @staticmethod
    def _kakao_report_outcome(
        request: KakaoReportRequest, value: dict[str, object]
    ) -> ReportOutcome:
        reply = parse_report_reply(value)
        if reply.request_id != request.request_id:
            raise ValueError("different report request")
        if isinstance(reply, KakaoReportFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private report request failed")
        return parse_report_outcome(reply.outcome.model_dump(mode="json"), request.intent)

    def kakao_report_photo(
        self, intent: ReportPhotoQuery, *, actor: ActorContext
    ) -> ProxiedItemMedia:
        frame = KakaoReportRequest.model_validate({**self._kakao_identity(actor), "intent": intent})
        payload = frame.model_dump(mode="json")
        parse_report_request(payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            connection.sendall(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
            )
            connection.settimeout(EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
            outcome = self._kakao_report_outcome(
                frame, json.loads(self._read_media_header(connection))
            )
            if not isinstance(outcome, ReportPhotoDescriptor):
                raise ValueError("not a report photo")
            return ProxiedItemMedia(
                connection=connection,
                media_type=outcome.media_type,
                content_length=outcome.content_length,
                sha256=outcome.sha256,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            connection.close()
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private report photo unavailable"
            ) from error

    def _request_kakao_student(
        self, request: KakaoStudentRequest
    ) -> KakaoStudentMutation | KakaoStudentPage | KakaoStudent:
        try:
            parsed = parse_kakao_student_request(request.model_dump(mode="json"))
            reply = parse_kakao_student_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"),
                    timeout_seconds=RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_kakao_student_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private student response invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoStudentFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private student request failed")
        return reply.result

    def command_kakao_room(
        self,
        source_binding_id: str,
        room_id: str,
        command: KakaoRoomCommand,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> KakaoRoomMutation:
        request = CommandKakaoRoomRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": source_binding_id,
                "room_id": room_id,
                "command": command,
                "idempotency_key": idempotency_key,
            }
        )
        return cast(KakaoRoomMutation, self._request_kakao_room(request))

    def read_kakao_room(
        self,
        source_binding_id: str,
        room_id: str,
        *,
        actor: ActorContext,
        mapping_revision_id: str | None = None,
    ) -> KakaoRoom:
        request = ReadKakaoRoomRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": source_binding_id,
                "room_id": room_id,
                "mapping_revision_id": mapping_revision_id,
            }
        )
        return cast(KakaoRoom, self._request_kakao_room(request))

    def list_kakao_rooms(
        self,
        source_binding_id: str,
        *,
        actor: ActorContext,
        limit: int = 50,
        cursor: str | None = None,
    ) -> KakaoRoomPage:
        request = ListKakaoRoomsRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": source_binding_id,
                "limit": limit,
                "cursor": cursor,
            }
        )
        return cast(KakaoRoomPage, self._request_kakao_room(request))

    def _request_kakao_room(
        self, request: KakaoRoomRequest
    ) -> KakaoRoomMutation | KakaoRoomPage | KakaoRoom:
        try:
            parsed = parse_kakao_room_request(request.model_dump(mode="json"))
            reply = parse_kakao_room_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"), timeout_seconds=RESPONSE_TIMEOUT_SECONDS
                )
            )
            check_kakao_room_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private room response invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoRoomFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private room request failed")
        return reply.result

    def request_kakao_concept(self, request: ConceptRequest) -> ConceptResult:
        if isinstance(request, ReadConceptPageRequest):
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_REQUEST_INVALID", "Use the bounded original-page boundary"
            )
        try:
            parsed = parse_concept_request(request.model_dump(mode="json"))
            reply = parse_concept_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"),
                    timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_concept_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private concept response invalid or unavailable"
            ) from error
        if isinstance(reply, ConceptFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private concept request failed")
        return reply.result

    def download_kakao_concept_page(self, request: ReadConceptPageRequest) -> ProxiedItemMedia:
        payload = request.model_dump(mode="json")
        parse_concept_request(payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            connection.sendall(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
            )
            connection.settimeout(EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
            value = json.loads(self._read_media_header(connection))
            if not isinstance(value, dict):
                raise ValueError("invalid private page header")
            reply = parse_concept_reply(value)
            check_concept_reply(request, reply)
            if isinstance(reply, ConceptFailure):
                raise CatalogApplicationClientError(reply.error_code, "Private page unavailable")
            if not isinstance(reply.result, ConceptPageView):
                raise ValueError("unrelated private page response")
            page = reply.result
            return ProxiedItemMedia(connection, page.media_type, page.content_length, page.sha256)
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            connection.close()
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private page boundary unavailable"
            ) from error

    def request_kakao_delivery(self, request: KakaoDeliveryRequest) -> KakaoDeliveryResult:
        if isinstance(request, ReadKakaoExportPdfRequest):
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_REQUEST_INVALID", "Use the bounded PDF download boundary"
            )
        try:
            parsed = parse_kakao_delivery_request(request.model_dump(mode="json"))
            reply = parse_kakao_delivery_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"),
                    timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_kakao_delivery_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private delivery response invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoDeliveryFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private delivery request failed")
        return reply.result

    def download_kakao_export_pdf(self, request: ReadKakaoExportPdfRequest) -> ProxiedItemMedia:
        payload = request.model_dump(mode="json")
        parse_kakao_delivery_request(payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            connection.sendall(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
            )
            connection.settimeout(EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
            value = json.loads(self._read_media_header(connection))
            if not isinstance(value, dict):
                raise ValueError("invalid private PDF header")
            reply = parse_kakao_delivery_reply(value)
            check_kakao_delivery_reply(request, reply)
            if isinstance(reply, KakaoDeliveryFailure):
                raise CatalogApplicationClientError(reply.error_code, "Private PDF unavailable")
            if not isinstance(reply.result, KakaoExportPdf):
                raise ValueError("unrelated private PDF response")
            pdf = reply.result
            return ProxiedItemMedia(connection, pdf.media_type, pdf.content_length, pdf.sha256)
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            connection.close()
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private PDF boundary unavailable"
            ) from error

    def compose_kakao_questions(
        self,
        command: KakaoQuestionComposition,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> KakaoQuestionCompositionResult:
        try:
            request = parse_kakao_compose_request(
                ComposeKakaoQuestionsRequest.model_validate(
                    {
                        **self._kakao_identity(actor),
                        "command": command,
                        "idempotency_key": idempotency_key,
                    }
                ).model_dump(mode="json")
            )
            reply = parse_kakao_compose_reply(
                self._raw_request(
                    request.model_dump(mode="json"),
                    timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_kakao_compose_reply(request, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private composition response invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoComposeFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private composition failed")
        return reply.result

    def refresh_kakao_question_source(
        self, command: KakaoQuestionSourceRefresh, *, actor: ActorContext, idempotency_key: str
    ) -> KakaoQuestionMutation:
        try:
            request = parse_refresh_request(
                RefreshKakaoQuestionSourceRequest.model_validate(
                    {
                        **self._kakao_identity(actor),
                        "command": command,
                        "idempotency_key": idempotency_key,
                    },
                ).model_dump(mode="json")
            )
            reply = parse_refresh_reply(
                self._raw_request(
                    request.model_dump(mode="json"),
                    timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_refresh_reply(request, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE",
                "Private source refresh response invalid or unavailable",
            ) from error
        if isinstance(reply, RefreshKakaoQuestionSourceFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private source refresh failed")
        return reply.result

    def create_kakao_question(
        self,
        command: KakaoQuestionCreate,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> KakaoQuestionMutation:
        request = CreateKakaoQuestionRequest.model_validate(
            {**self._kakao_identity(actor), "command": command, "idempotency_key": idempotency_key}
        )
        return cast(KakaoQuestionMutation, self._request_kakao_question(request))

    def change_kakao_question(
        self,
        command: KakaoQuestionChange,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> KakaoQuestionMutation:
        request = ChangeKakaoQuestionRequest.model_validate(
            {**self._kakao_identity(actor), "command": command, "idempotency_key": idempotency_key}
        )
        return cast(KakaoQuestionMutation, self._request_kakao_question(request))

    def read_kakao_question(
        self,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
        *,
        actor: ActorContext,
    ) -> KakaoQuestionView:
        request = ReadKakaoQuestionRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": binding,
                "room_id": room,
                "question_id": question,
                "question_revision_id": revision,
            }
        )
        return cast(KakaoQuestionView, self._request_kakao_question(request))

    def list_kakao_question_candidates(
        self,
        binding: str,
        room: str,
        *,
        actor: ActorContext,
        source_revision_id: str | None = None,
        after_ordinal: int = 0,
        limit: int = 50,
    ) -> KakaoQuestionCandidatePage:
        request = ListKakaoQuestionCandidates.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": binding,
                "room_id": room,
                "source_revision_id": source_revision_id,
                "after_ordinal": after_ordinal,
                "limit": limit,
            }
        )
        try:
            parsed = parse_candidate_request(request.model_dump(mode="json"))
            reply = parse_candidate_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"),
                    timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_candidate_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private candidate list invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoCandidateFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private candidate list failed")
        return reply.result

    def read_kakao_question_edit_context(
        self,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
        *,
        actor: ActorContext,
    ) -> KakaoQuestionEditContext:
        request = ReadKakaoQuestionEditContext.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": binding,
                "room_id": room,
                "question_id": question,
                "question_revision_id": revision,
            }
        )
        try:
            parsed = parse_edit_context_request(request.model_dump(mode="json"))
            reply = parse_edit_context_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"),
                    timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_edit_context_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private edit context invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoQuestionEditContextFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private edit context failed")
        return reply.result

    def list_kakao_questions(
        self,
        binding: str,
        *,
        actor: ActorContext,
        room_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> KakaoQuestionPage:
        request = ListKakaoQuestionsRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": binding,
                "room_id": room_id,
                "limit": limit,
                "cursor": cursor,
            }
        )
        return cast(KakaoQuestionPage, self._request_kakao_question(request))

    def _request_kakao_question(
        self,
        request: KakaoQuestionRequest,
    ) -> (
        KakaoQuestionMutation | KakaoQuestionView | KakaoQuestionPage | KakaoQuestionImageDescriptor
    ):
        try:
            request = parse_kakao_question_request(request.model_dump(mode="json"))
            reply = parse_kakao_question_reply(
                self._raw_request(
                    request.model_dump(mode="json"),
                    timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS,
                )
            )
            check_kakao_question_reply(request, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private question response invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoQuestionFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private question request failed")
        return reply.result

    def download_kakao_question_image(
        self,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
        attachment: str,
        *,
        actor: ActorContext,
    ) -> ProxiedItemMedia:
        request = ReadKakaoQuestionImageRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "source_binding_id": binding,
                "room_id": room,
                "question_id": question,
                "question_revision_id": revision,
                "attachment_id": attachment,
            }
        )
        payload = request.model_dump(mode="json")
        parse_kakao_question_request(payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            connection.sendall(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
            )
            connection.settimeout(EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
            value = json.loads(self._read_media_header(connection))
            if not isinstance(value, dict):
                raise ValueError("invalid private image header")
            reply = parse_kakao_question_reply(value)
            check_kakao_question_reply(request, reply)
            if isinstance(reply, KakaoQuestionFailure):
                raise CatalogApplicationClientError(
                    reply.error_code, "Private question image unavailable"
                )
            if not isinstance(reply, ReadKakaoQuestionImageReply):
                raise ValueError("unrelated private image response")
            return ProxiedItemMedia(
                connection=connection,
                media_type=reply.result.media_type,
                content_length=reply.result.content_length,
                sha256=reply.result.sha256,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            connection.close()
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private question media boundary unavailable"
            ) from error

    def start_kakao_manual(
        self, command: KakaoManualStart, *, actor: ActorContext, idempotency_key: str
    ) -> KakaoManualMutation:
        request = StartKakaoManualRequest.model_validate(
            {**self._kakao_identity(actor), "command": command, "idempotency_key": idempotency_key}
        )
        return cast(KakaoManualMutation, self._request_kakao_manual(request))

    def command_kakao_manual(
        self,
        lease_id: str,
        command: KakaoManualRenew | KakaoManualEnd,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> KakaoManualMutation:
        request = CommandKakaoManualRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "lease_id": lease_id,
                "command": command,
                "idempotency_key": idempotency_key,
            }
        )
        return cast(KakaoManualMutation, self._request_kakao_manual(request))

    def read_kakao_manual(self, lease_id: str, *, actor: ActorContext) -> KakaoManualSession:
        request = ReadKakaoManualRequest.model_validate(
            {**self._kakao_identity(actor), "lease_id": lease_id}
        )
        return cast(KakaoManualSession, self._request_kakao_manual(request))

    def authorize_kakao_manual(self, lease_id: str, *, actor: ActorContext) -> KakaoManualSession:
        """Current runtime admission, not historical state or a renewal command."""
        request = ReadKakaoManualRequest.model_validate(
            {
                **self._kakao_identity(actor),
                "operation": "AUTHORIZE_KAKAO_MANUAL",
                "lease_id": lease_id,
            }
        )
        return cast(KakaoManualSession, self._request_kakao_manual(request))

    def kakao_manual_window(
        self,
        command: ManualWindowCommand,
        *,
        actor: ActorContext,
        idempotency_key: str | None = None,
    ) -> KakaoManualWindowStatus | KakaoManualWindowAttached:
        request = KakaoManualWindowRequest.model_validate(
            {**self._kakao_identity(actor), "command": command, "idempotency_key": idempotency_key}
        )
        return cast(
            KakaoManualWindowStatus | KakaoManualWindowAttached, self._request_kakao_manual(request)
        )

    def _request_kakao_manual(
        self, request: KakaoManualRequest
    ) -> (
        KakaoManualMutation
        | KakaoManualSession
        | KakaoManualWindowStatus
        | KakaoManualWindowAttached
    ):
        try:
            parsed = parse_kakao_manual_request(request.model_dump(mode="json"))
            reply = parse_kakao_manual_reply(
                self._raw_request(
                    parsed.model_dump(mode="json"), timeout_seconds=RESPONSE_TIMEOUT_SECONDS
                )
            )
            check_kakao_manual_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Private manual session invalid or unavailable"
            ) from error
        if isinstance(reply, KakaoManualFailure):
            raise CatalogApplicationClientError(reply.error_code, "Private manual session failed")
        return reply.result

    def kakao_supervised_room(
        self,
        lease_id: str,
        command: KakaoSupervisedCommand,
        *,
        actor: ActorContext,
        idempotency_key: str | None,
    ) -> KakaoSupervisedView:
        try:
            request = KakaoSupervisedRequest.model_validate(
                self._kakao_identity(actor)
                | {"lease_id": lease_id, "command": command, "idempotency_key": idempotency_key}
            )
            reply = KakaoSupervisedReply.model_validate(
                self._raw_request(
                    request.model_dump(mode="json"), timeout_seconds=RESPONSE_TIMEOUT_SECONDS
                )
            ).verify_request(request)
        except (OSError, ValueError, JsonSchemaValidationError) as error:
            raise CatalogApplicationClientError(
                "KAKAO_ARCHIVE_UNAVAILABLE", "Supervised room result invalid or unavailable"
            ) from error
        if reply.result is None:
            raise CatalogApplicationClientError(
                reply.error_code or "KAKAO_ARCHIVE_UNAVAILABLE", "Supervised room request failed"
            )
        return reply.result

    def content_workbook(
        self, command: ContentWorkbookRequest, *, content: bytes | None = None
    ) -> ContentWorkbookPreview | ContentWorkbookImportResult:
        """Use the same authenticated Catalog owner for preparation, read and commit."""
        try:
            payload = command.model_dump(mode="json")
            parsed = parse_content_workbook_request(payload)
            if isinstance(parsed, PrepareContentWorkbookRequest):
                if content is None:
                    raise ValueError("workbook upload omitted bytes")
                value = send_workbook_upload(
                    parsed,
                    content,
                    socket_path=self.socket_path,
                    validate_socket=self._validate_socket,
                    read_response=self._read_response,
                    connect_timeout=CONNECT_TIMEOUT_SECONDS,
                    response_timeout=EVIDENCE_RESPONSE_TIMEOUT_SECONDS,
                )
            else:
                if content is not None:
                    raise ValueError("workbook metadata request cannot carry bytes")
                value = self._raw_request(
                    payload, timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS
                )
            reply = parse_content_workbook_reply(value)
            check_content_workbook_reply(parsed, reply)
        except (OSError, ValueError, JsonSchemaValidationError) as exc:
            raise CatalogApplicationClientError(
                "CONTENT_IMPORT_UNAVAILABLE", "Catalog workbook response is invalid or unavailable"
            ) from exc
        if isinstance(reply, ContentWorkbookError):
            raise CatalogApplicationClientError(reply.error_code, "Workbook operation failed")
        return reply

    def create_material_learning(
        self, command: MaterialLearningCreate
    ) -> MaterialLearningAcceptance:
        parsed = parse_material_learning_create(command.model_dump(mode="json"))
        return self._material_learning_read(parsed, MaterialLearningAcceptance)

    def prepare_native_material_exam(
        self, command: PrepareNativeMaterialExamCommand, *, content: bytes
    ) -> MaterialLearningAcceptance:
        """Upload once to the existing authorized Catalog owner; never parse native files here."""
        try:
            parsed = PrepareNativeMaterialExamCommand.model_validate(
                command.model_dump(mode="json")
            )
            value = send_native_exam_workbook_upload(
                parsed,
                content,
                socket_path=self.socket_path,
                validate_socket=self._validate_socket,
                read_response=self._read_response,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                response_timeout=MATERIAL_NATIVE_PREPARATION_TIMEOUT_SECONDS,
            )
            if value.get("schema_version") == "material-learning-error/1.0":
                error = MaterialLearningErrorResponse.model_validate(value)
                raise CatalogApplicationClientError(
                    error.error_code, "Native material preparation failed"
                )
            return MaterialLearningAcceptance.model_validate(value)
        except (OSError, ValueError, JsonSchemaValidationError) as exc:
            raise CatalogApplicationClientError(
                "MATERIAL_LEARNING_UNAVAILABLE", "Native material preparation is unavailable"
            ) from exc

    def list_material_learning_runs(
        self, query: ListMaterialLearningRunsQuery
    ) -> MaterialLearningRunList:
        return self._material_learning_read(query, MaterialLearningRunList)

    def read_material_learning_run(
        self, query: GetMaterialLearningRunQuery
    ) -> MaterialLearningRunDetail:
        return self._material_learning_read(query, MaterialLearningRunDetail)

    def _material_learning_read[Reply: BaseModel](
        self,
        request: MaterialLearningCreate
        | ControlMaterialLearningRunCommand
        | ListMaterialLearningRunsQuery
        | GetMaterialLearningRunQuery
        | GetMaterialLearningTaskQuery
        | RetryMaterialLearningRunCommand,
        reply_type: type[Reply],
    ) -> Reply:
        value = self._raw_request(request.model_dump(mode="json"), timeout_seconds=60.0)
        if value.get("schema_version") == "material-learning-error/1.0":
            error = MaterialLearningErrorResponse.model_validate(value)
            raise CatalogApplicationClientError(
                error.error_code, "Material learning request failed"
            )
        return reply_type.model_validate(value)

    def control_material_learning_run(
        self, command: ControlMaterialLearningRunCommand
    ) -> MaterialLearningControlResult:
        return self._material_learning_read(command, MaterialLearningControlResult)

    def retry_material_learning_run(
        self, command: RetryMaterialLearningRunCommand
    ) -> MaterialLearningRetryResult:
        reply = self._material_learning_read(command, MaterialLearningRetryResult)
        if reply.predecessor_run_id != command.run_id or reply.run_id == command.run_id:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Material retry response identity differs",
            )
        return reply

    def read_material_learning_task(
        self, query: GetMaterialLearningTaskQuery
    ) -> MaterialLearningTaskDetail:
        reply = self._material_learning_read(query, MaterialLearningTaskDetail)
        if reply.run_id != query.run_id or reply.task.task_id != query.task_id:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Material task response identity differs",
            )
        return reply

    def ingest_material_learning_source(
        self, source: Path, command: MaterialSourceUploadCommand
    ) -> MaterialSourceUploadReceipt:
        """Stream one API-private staged input, retaining Catalog as commit owner."""
        command = MaterialSourceUploadCommand.model_validate(command.model_dump(mode="json"))
        descriptor = -1
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            descriptor = os.open(
                source, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
            )
            before = os.fstat(descriptor)
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_nlink != 1
                or before.st_size != command.content_length
                or before.st_uid != os.geteuid()
                or stat.S_IMODE(before.st_mode) != 0o600
            ):
                raise ValueError("Material learning upload file identity is invalid")
            self._validate_socket()
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            header = json.dumps(command.model_dump(mode="json"), separators=(",", ":")).encode()
            if len(header) + 1 > CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
                raise ValueError("Material learning upload header exceeds its bound")
            connection.settimeout(180.0)
            connection.sendall(header + b"\n")
            digest = hashlib.sha256()
            remaining = before.st_size
            while remaining:
                chunk = os.read(descriptor, min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("Material learning upload changed while streaming")
                connection.sendall(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
            after = os.fstat(descriptor)
            if (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mode,
                before.st_uid,
                before.st_nlink,
                before.st_mtime_ns,
                before.st_ctime_ns,
            ) != (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mode,
                after.st_uid,
                after.st_nlink,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ) or "sha256:" + digest.hexdigest() != command.sha256:
                raise ValueError("Material learning upload changed while streaming")
            connection.shutdown(socket.SHUT_WR)
            value = json.loads(self._read_response(connection))
            if (
                isinstance(value, dict)
                and value.get("schema_version") == "material-learning-error/1.0"
            ):
                error = MaterialLearningErrorResponse.model_validate(value)
                raise CatalogApplicationClientError(
                    error.error_code, "Material learning source upload failed"
                )
            reply = MaterialSourceUploadReceipt.model_validate(value)
            if (
                reply.uploaded_by != command.actor_id
                or reply.original.sha256 != command.sha256
                or reply.original.bytes != command.content_length
                or reply.original_filename != command.original_filename
                or reply.source_format != command.source_format
            ):
                raise ValueError("Material learning source receipt differs from request")
            return reply
        except CatalogApplicationClientError:
            raise
        except (OSError, ValueError) as error:
            raise CatalogApplicationClientError(
                "MATERIAL_LEARNING_UNAVAILABLE", "Material learning upload boundary is unavailable"
            ) from error
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            connection.close()

    def import_reviewed(
        self,
        command: ReviewedItemContentImportCommand,
    ) -> ReviewedItemContentImportResult:
        response = self._request(command)
        if response.operation != command.operation or response.result is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog application import response is invalid",
            )
        return response.result

    def ingest_pdf_document_review_source(
        self,
        source: Path,
        *,
        actor_id: str,
        original_filename: str,
        idempotency_key: str,
    ) -> PdfReviewDocumentPointer:
        """Stream one stable local PDF to Catalog and return its immutable pointer."""

        descriptor = -1
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            descriptor = os.open(
                source,
                os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
            )
            before = os.fstat(descriptor)
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_nlink != 1
                or not 8 <= before.st_size <= 256 * 1024 * 1024
            ):
                raise ValueError("PDF review upload is not one bounded regular file")
            digest = hashlib.sha256()
            remaining = before.st_size
            while remaining:
                chunk = os.read(descriptor, min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("PDF review upload ended before its opened size")
                digest.update(chunk)
                remaining -= len(chunk)
            os.lseek(descriptor, 0, os.SEEK_SET)
            command = PdfDocumentReviewIntakeCommand(
                actor_id=actor_id,
                original_filename=original_filename,
                idempotency_key=idempotency_key,
                content_length=before.st_size,
                sha256="sha256:" + digest.hexdigest(),
            )
            payload = command.model_dump(mode="json")
            validate_contract("pdf-document-review-intake-request", payload)
            self._validate_socket()
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            header = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            if len(header) + 1 > CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
                raise ValueError("PDF review intake header exceeds its fixed bound")
            connection.settimeout(PDF_DOCUMENT_REVIEW_UPLOAD_TIMEOUT_SECONDS)
            connection.sendall(header + b"\n")
            sent_digest = hashlib.sha256()
            remaining = before.st_size
            while remaining:
                chunk = os.read(descriptor, min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("PDF review upload changed while streaming")
                connection.sendall(chunk)
                sent_digest.update(chunk)
                remaining -= len(chunk)
            after = os.fstat(descriptor)
            if (
                before.st_dev,
                before.st_ino,
                before.st_mode,
                before.st_uid,
                before.st_gid,
                before.st_nlink,
                before.st_size,
                before.st_mtime_ns,
            ) != (
                after.st_dev,
                after.st_ino,
                after.st_mode,
                after.st_uid,
                after.st_gid,
                after.st_nlink,
                after.st_size,
                after.st_mtime_ns,
            ) or "sha256:" + sent_digest.hexdigest() != command.sha256:
                raise ValueError("PDF review upload identity changed while streaming")
            connection.shutdown(socket.SHUT_WR)
            connection.settimeout(PDF_DOCUMENT_REVIEW_RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_response(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("PDF review intake response is not an object")
            validate_contract("pdf-document-review-intake-response", value)
            response = PdfDocumentReviewIntakeResponse.model_validate(value)
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.document is not None
            return response.document
        except CatalogApplicationClientError:
            raise
        except (
            OSError,
            ValueError,
            json.JSONDecodeError,
            JsonSchemaValidationError,
            ValidationError,
        ) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog PDF document-review intake boundary is unavailable",
            ) from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            connection.close()

    def ingest_office_document_review_source(
        self,
        source: Path,
        *,
        actor_id: str,
        original_filename: str,
        source_format: Literal["PDF", "HWP", "HWPX"],
        media_type: Literal[
            "application/pdf",
            "application/vnd.hancom.hwp",
            "application/vnd.hancom.hwpx",
        ],
        idempotency_key: str,
    ) -> OfficeDocumentReviewSourcePointer | OfficeDocumentReviewSourcePointerV2:
        """Stream one stable document to Catalog and return its immutable PDF projection."""

        descriptor = -1
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            descriptor = os.open(
                source,
                os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
            )
            before = os.fstat(descriptor)
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_nlink != 1
                or not 8 <= before.st_size <= 256 * 1024 * 1024
            ):
                raise ValueError("Document review upload is not one bounded regular file")
            digest = hashlib.sha256()
            remaining = before.st_size
            while remaining:
                chunk = os.read(descriptor, min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("Document review upload ended before its opened size")
                digest.update(chunk)
                remaining -= len(chunk)
            os.lseek(descriptor, 0, os.SEEK_SET)
            if source_format == "PDF":
                command: OfficeDocumentReviewIntakeCommand | OfficeDocumentReviewIntakeCommandV3 = (
                    OfficeDocumentReviewIntakeCommand(
                        actor_id=actor_id,
                        original_filename=original_filename,
                        source_format=source_format,
                        media_type=media_type,
                        idempotency_key=idempotency_key,
                        content_length=before.st_size,
                        sha256="sha256:" + digest.hexdigest(),
                    )
                )
            else:
                command = OfficeDocumentReviewIntakeCommandV3(
                    actor_id=actor_id,
                    original_filename=original_filename,
                    source_format=source_format,
                    media_type=cast(
                        Literal[
                            "application/vnd.hancom.hwp",
                            "application/vnd.hancom.hwpx",
                        ],
                        media_type,
                    ),
                    idempotency_key=idempotency_key,
                    content_length=before.st_size,
                    sha256="sha256:" + digest.hexdigest(),
                )
            payload = command.model_dump(mode="json")
            use_v3 = isinstance(command, OfficeDocumentReviewIntakeCommandV3)
            validate_contract(
                "document-review-intake-request-v3"
                if use_v3
                else "document-review-intake-request-v2",
                payload,
            )
            self._validate_socket()
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            header = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            if len(header) + 1 > CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
                raise ValueError("Document review intake header exceeds its fixed bound")
            connection.settimeout(PDF_DOCUMENT_REVIEW_UPLOAD_TIMEOUT_SECONDS)
            connection.sendall(header + b"\n")
            sent_digest = hashlib.sha256()
            remaining = before.st_size
            while remaining:
                chunk = os.read(descriptor, min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("Document review upload changed while streaming")
                connection.sendall(chunk)
                sent_digest.update(chunk)
                remaining -= len(chunk)
            after = os.fstat(descriptor)
            if (
                before.st_dev,
                before.st_ino,
                before.st_mode,
                before.st_uid,
                before.st_gid,
                before.st_nlink,
                before.st_size,
                before.st_mtime_ns,
            ) != (
                after.st_dev,
                after.st_ino,
                after.st_mode,
                after.st_uid,
                after.st_gid,
                after.st_nlink,
                after.st_size,
                after.st_mtime_ns,
            ) or "sha256:" + sent_digest.hexdigest() != command.sha256:
                raise ValueError("Document review upload identity changed while streaming")
            connection.shutdown(socket.SHUT_WR)
            connection.settimeout(PDF_DOCUMENT_REVIEW_RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_response(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("Document review intake response is not an object")
            validate_contract(
                "document-review-intake-response-v3"
                if use_v3
                else "document-review-intake-response-v2",
                value,
            )
            response = (
                OfficeDocumentReviewIntakeResponseV3.model_validate(value)
                if use_v3
                else OfficeDocumentReviewIntakeResponse.model_validate(value)
            )
            if response.status == "ERROR":
                if isinstance(response, OfficeDocumentReviewIntakeResponseV3):
                    raise CatalogApplicationClientError(
                        response.error_code or "CATALOG_APPLICATION_INTERNAL_ERROR",
                        "Catalog Office document-review intake failed",
                        retained_source=response.retained_source,
                    )
                self._raise_remote_error(response.error_code)
            assert response.document is not None
            return response.document
        except CatalogApplicationClientError:
            raise
        except (
            OSError,
            ValueError,
            json.JSONDecodeError,
            JsonSchemaValidationError,
            ValidationError,
        ) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog Office document-review intake boundary is unavailable",
            ) from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            connection.close()

    def apply_document_review_hwpx_corrections(
        self,
        command: ApplyDocumentReviewHwpxCorrections,
    ) -> DocumentReviewHwpxCorrectionResponse:
        payload = command.model_dump(mode="json")
        validate_contract(
            "document-review-hwpx-correction-request-v3"
            if isinstance(command, ApplyDocumentReviewHwpxCorrectionsV3)
            else "document-review-hwpx-correction-request-v2"
            if isinstance(command, ApplyDocumentReviewHwpxCorrectionsV2)
            else "document-review-hwpx-correction-request",
            payload,
        )
        value = self._raw_request(
            payload, timeout_seconds=PDF_DOCUMENT_REVIEW_RESPONSE_TIMEOUT_SECONDS
        )
        validate_contract("document-review-hwpx-correction-response", value)
        response = DocumentReviewHwpxCorrectionResponse.model_validate(value)
        if response.status == "ERROR":
            self._raise_remote_error(response.error_code)
        return response

    def download_document_review_corrected_hwpx(
        self,
        query: DocumentReviewHwpxCorrectionMediaQuery,
    ) -> ProxiedItemMedia:
        payload = query.model_dump(mode="json")
        validate_contract("document-review-hwpx-correction-media-request", payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            connection.sendall(encoded + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_media_header(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("HWPX correction media header is not an object")
            validate_contract("document-review-hwpx-correction-media-response", value)
            response = DocumentReviewHwpxCorrectionMediaResponse.model_validate(value)
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.media_type is not None
            assert response.content_length is not None
            assert response.sha256 is not None
            if (
                response.content_length != query.output.content_length
                or response.sha256 != query.output.sha256
            ):
                raise ValueError("Catalog HWPX bytes differ from their pinned pointer")
            return ProxiedItemMedia(
                connection=connection,
                media_type=response.media_type,
                content_length=response.content_length,
                sha256=response.sha256,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (
            OSError,
            ValueError,
            json.JSONDecodeError,
            UnicodeError,
            ValidationError,
            JsonSchemaValidationError,
        ) as exc:
            connection.close()
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog corrected HWPX media boundary is unavailable",
            ) from exc

    def create_document_review_annotated_pdfs(
        self,
        command: (
            CreateDocumentReviewAnnotatedPdfs
            | CreateDocumentReviewAnnotatedPdfsV2
            | CreateDocumentReviewAnnotatedPdfsV3
            | CreateDocumentReviewAnnotatedPdfsV4
            | CreateDocumentReviewAnnotatedPdfsV5
            | CreateDocumentReviewAnnotatedPdfsV6
            | CreateDocumentReviewAnnotatedPdfsV7
        ),
    ) -> (
        DocumentReviewPdfAnnotationResponse
        | DocumentReviewPdfAnnotationResponseV2
        | DocumentReviewPdfAnnotationResponseV3
    ):
        payload = command.model_dump(mode="json")
        native_panel = isinstance(
            command,
            (CreateDocumentReviewAnnotatedPdfsV3, CreateDocumentReviewAnnotatedPdfsV2),
        )
        request_contract = (
            "document-review-pdf-annotation-request-v7"
            if isinstance(command, CreateDocumentReviewAnnotatedPdfsV7)
            else "document-review-pdf-annotation-request-v6"
            if isinstance(command, CreateDocumentReviewAnnotatedPdfsV6)
            else "document-review-pdf-annotation-request-v5"
            if isinstance(command, CreateDocumentReviewAnnotatedPdfsV5)
            else "document-review-pdf-annotation-request-v4"
            if isinstance(command, CreateDocumentReviewAnnotatedPdfsV4)
            else "document-review-pdf-annotation-request-v3"
            if isinstance(command, CreateDocumentReviewAnnotatedPdfsV3)
            else (
                "document-review-pdf-annotation-request-v2"
                if native_panel
                else "document-review-pdf-annotation-request"
            )
        )
        response_contract = (
            "document-review-pdf-annotation-response-v3"
            if isinstance(command, CreateDocumentReviewAnnotatedPdfsV5)
            else "document-review-pdf-annotation-response-v2"
            if native_panel
            else "document-review-pdf-annotation-response"
        )
        validate_contract(request_contract, payload)
        value = self._raw_request(
            payload,
            timeout_seconds=PDF_DOCUMENT_REVIEW_RESPONSE_TIMEOUT_SECONDS,
        )
        validate_contract(response_contract, value)
        response = (
            DocumentReviewPdfAnnotationResponseV3.model_validate(value)
            if isinstance(command, CreateDocumentReviewAnnotatedPdfsV5)
            else DocumentReviewPdfAnnotationResponseV2.model_validate(value)
            if native_panel
            else DocumentReviewPdfAnnotationResponse.model_validate(value)
        )
        if response.status == "ERROR":
            self._raise_remote_error(response.error_code)
        return response

    def download_document_review_annotated_pdf(
        self,
        query: DocumentReviewPdfAnnotationMediaQuery,
    ) -> ProxiedItemMedia:
        payload = query.model_dump(mode="json")
        validate_contract("document-review-pdf-annotation-media-request", payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            connection.sendall(encoded + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_media_header(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("PDF annotation media header is not an object")
            validate_contract("document-review-pdf-annotation-media-response", value)
            response = DocumentReviewPdfAnnotationMediaResponse.model_validate(value)
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.media_type is not None
            assert response.content_length is not None
            assert response.sha256 is not None
            if (
                response.content_length != query.output.content_length
                or response.sha256 != query.output.sha256
            ):
                raise ValueError("Catalog annotated PDF bytes differ from their pinned pointer")
            return ProxiedItemMedia(
                connection=connection,
                media_type=response.media_type,
                content_length=response.content_length,
                sha256=response.sha256,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (
            OSError,
            ValueError,
            json.JSONDecodeError,
            UnicodeError,
            ValidationError,
            JsonSchemaValidationError,
        ) as exc:
            connection.close()
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog annotated PDF media boundary is unavailable",
            ) from exc

    def download_pdf_document_review_page(
        self,
        *,
        document_id: str,
        document_revision_id: str,
        page_number: int,
        page_image: PdfReviewArtifactMemberPointer,
    ) -> ProxiedItemMedia:
        command = PdfDocumentReviewPageMediaQuery(
            document_id=document_id,
            document_revision_id=document_revision_id,
            page_number=page_number,
            page_image=page_image,
        )
        payload = command.model_dump(mode="json")
        validate_contract("pdf-document-review-page-media-request", payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            connection.sendall(encoded + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_media_header(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
            validate_contract("pdf-document-review-page-media-response", value)
            response = PdfDocumentReviewPageMediaResponse.model_validate(value)
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.media_type is not None
            assert response.content_length is not None
            assert response.sha256 is not None
            if (
                response.content_length > PDF_DOCUMENT_REVIEW_PAGE_MAX_BYTES
                or response.content_length != page_image.content_length
                or response.sha256 != page_image.sha256
            ):
                raise ValueError("Catalog PDF review page differs from its pinned pointer")
            return ProxiedItemMedia(
                connection=connection,
                media_type=response.media_type,
                content_length=response.content_length,
                sha256=response.sha256,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (
            OSError,
            ValueError,
            json.JSONDecodeError,
            UnicodeError,
            ValidationError,
            JsonSchemaValidationError,
        ) as exc:
            connection.close()
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog PDF document-review page boundary is unavailable",
            ) from exc

    def load_item_content(self, item_revision_id: str) -> AssessmentItemContentContract:
        command = ItemContentQuery(item_revision_id=item_revision_id)
        response = self._request(command)
        if response.operation != command.operation or response.content is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog application content response is invalid",
            )
        return response.content

    def select_registered_variation_source(
        self, query: RegisteredVariationSelectionQuery
    ) -> RegisteredVariationSelectionReply:
        value = self._raw_request(
            query.model_dump(mode="json"), timeout_seconds=RESPONSE_TIMEOUT_SECONDS
        )
        try:
            reply = RegisteredVariationSelectionReply.model_validate(value)
            if reply.source is not None and reply.source.target != query.target:
                raise ValueError("registered variation selection changed the target")
        except (ValueError, JsonSchemaValidationError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog registered variation selection is invalid",
            ) from exc
        return reply

    def load_item_visual_presentation(self, item_revision_id: str) -> ItemVisualPresentation:
        """Read an explicitly identified rendering, without changing the canonical query."""
        from eom_catalog_contracts.creative_visual_presentation import (
            ItemVisualPresentationQuery,
            ItemVisualPresentationResponse,
        )

        command = ItemVisualPresentationQuery(item_revision_id=item_revision_id)
        payload = command.model_dump(mode="json")
        try:
            validate_contract("catalog-item-visual-presentation-request-v1", payload)
            value = self._raw_request(payload, timeout_seconds=RESPONSE_TIMEOUT_SECONDS)
            validate_contract("catalog-item-visual-presentation-response-v2", value)
            response = ItemVisualPresentationResponse.model_validate(value)
        except (JsonSchemaValidationError, ValidationError, ValueError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog item visual-presentation response is invalid",
            ) from exc
        if response.status == "ERROR":
            self._raise_remote_error(response.error_code)
        if (
            response.presentation is None
            or response.presentation.item_revision_id != item_revision_id
        ):
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog item visual-presentation identity differs",
            )
        return response.presentation

    def download_item_media(self, item_revision_id: str, block_id: str) -> ProxiedItemMedia:
        command = ItemMediaQuery(item_revision_id=item_revision_id, block_id=block_id)
        return self._download_item_media(command)

    def read_native_material_item_source(
        self, query: MaterialNativeItemReadRequest
    ) -> MaterialNativeItemSource:
        try:
            parsed = MaterialNativeItemReadRequest.model_validate(query.model_dump(mode="json"))
            if parsed.operation != "GET_NATIVE_MATERIAL_ITEM_SOURCE":
                raise ValueError("Native source read operation differs")
            value = self._raw_request(
                parsed.model_dump(mode="json"), timeout_seconds=RESPONSE_TIMEOUT_SECONDS
            )
            reply = MaterialNativeItemReadResponse.model_validate(value)
            if reply.operation != parsed.operation:
                raise ValueError("Native source response operation differs")
            if reply.status == "ERROR":
                raise CatalogApplicationClientError(
                    reply.error_code or "MATERIAL_NATIVE_READ_UNAVAILABLE",
                    "Native material source read failed",
                )
            assert reply.source is not None
            return reply.source
        except (OSError, ValueError, JsonSchemaValidationError) as exc:
            raise CatalogApplicationClientError(
                "MATERIAL_NATIVE_READ_UNAVAILABLE", "Native material source is unavailable"
            ) from exc

    def download_native_material_item_document(
        self, query: MaterialNativeItemReadRequest
    ) -> ProxiedExternalItemDocument:
        connection: socket.socket | None = None
        try:
            parsed = MaterialNativeItemReadRequest.model_validate(query.model_dump(mode="json"))
            if parsed.operation != "GET_NATIVE_MATERIAL_ITEM_DOCUMENT":
                raise ValueError("Native document read operation differs")
            self._validate_socket()
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            payload = json.dumps(
                parsed.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
            connection.sendall(payload + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            reply = MaterialNativeItemReadResponse.model_validate_json(
                self._read_media_header(connection)
            )
            if reply.operation != parsed.operation:
                raise ValueError("Native document response operation differs")
            if reply.status == "ERROR":
                raise CatalogApplicationClientError(
                    reply.error_code or "MATERIAL_NATIVE_READ_UNAVAILABLE",
                    "Native material document read failed",
                )
            assert reply.media_type is not None
            assert reply.content_length is not None
            assert reply.sha256 is not None
            assert reply.filename is not None
            return ProxiedExternalItemDocument(
                connection=connection,
                media_type=reply.media_type,
                content_length=reply.content_length,
                sha256=reply.sha256,
                filename=reply.filename,
            )
        except CatalogApplicationClientError:
            if connection is not None:
                connection.close()
            raise
        except (OSError, ValueError, JsonSchemaValidationError) as exc:
            if connection is not None:
                connection.close()
            raise CatalogApplicationClientError(
                "MATERIAL_NATIVE_READ_UNAVAILABLE", "Native material document is unavailable"
            ) from exc

    def download_external_item_document(
        self, source_id: str, source_revision_id: str, edition: int
    ) -> ProxiedExternalItemDocument:
        command = ExternalItemDocumentMediaQuery(
            source_id=source_id,
            source_revision_id=source_revision_id,
            edition=edition,
        )
        payload = command.model_dump(mode="json")
        validate_contract("catalog-external-item-document-media-request", payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            connection.sendall(encoded + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_media_header(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("Catalog external Item document header is not an object")
            validate_contract("catalog-external-item-document-media-response", value)
            response = ExternalItemDocumentMediaResponse.model_validate(value)
            if response.operation != command.operation:
                raise ValueError("Catalog external Item document operation differs")
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.media_type is not None
            assert response.content_length is not None
            assert response.sha256 is not None
            assert response.filename is not None
            if response.content_length > EXTERNAL_ITEM_DOCUMENT_MAX_BYTES:
                raise ValueError("Catalog external Item document exceeds its fixed bound")
            return ProxiedExternalItemDocument(
                connection=connection,
                media_type=response.media_type,
                content_length=response.content_length,
                sha256=response.sha256,
                filename=response.filename,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (OSError, ValueError, JsonSchemaValidationError, ValidationError) as exc:
            connection.close()
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog external Item document response is unavailable",
            ) from exc

    def download_external_item_preview(
        self, source_id: str, source_revision_id: str, edition: int
    ) -> ProxiedItemMedia:
        command = ExternalItemPreviewMediaQuery(
            source_id=source_id,
            source_revision_id=source_revision_id,
            edition=edition,
        )
        payload = command.model_dump(mode="json")
        validate_contract("catalog-external-item-preview-media-request", payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            connection.sendall(encoded + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_media_header(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("Catalog external Item preview header is not an object")
            validate_contract("catalog-external-item-preview-media-response", value)
            response = ExternalItemPreviewMediaResponse.model_validate(value)
            if response.operation != command.operation:
                raise ValueError("Catalog external Item preview operation differs")
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.media_type == "application/pdf"
            assert response.content_length is not None
            assert response.sha256 is not None
            if response.content_length > EXTERNAL_ITEM_PREVIEW_MAX_BYTES:
                raise ValueError("Catalog external Item preview exceeds its fixed bound")
            return ProxiedItemMedia(
                connection=connection,
                media_type=response.media_type,
                content_length=response.content_length,
                sha256=response.sha256,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (OSError, ValueError, JsonSchemaValidationError, ValidationError) as exc:
            connection.close()
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog external Item preview response is unavailable",
            ) from exc

    def prepare_external_item_preview(
        self, source_id: str, source_revision_id: str, edition: int
    ) -> str:
        command = ExternalItemPreviewPrepareCommand(
            source_id=source_id, source_revision_id=source_revision_id, edition=edition
        )
        payload = command.model_dump(mode="json")
        validate_contract("catalog-external-item-preview-prepare-request", payload)
        self._validate_socket()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(CONNECT_TIMEOUT_SECONDS)
                connection.connect(str(self.socket_path))
                encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
                connection.sendall(encoded + b"\n")
                connection.settimeout(EXTERNAL_ITEM_PREVIEW_PREPARE_TIMEOUT_SECONDS)
                raw = self._read_media_header(connection)
                response_payload: Any = json.loads(raw)
                if not isinstance(response_payload, dict):
                    raise ValueError("Catalog external Item preview prepare result is invalid")
                validate_contract(
                    "catalog-external-item-preview-prepare-response", response_payload
                )
                response = ExternalItemPreviewPrepareResponse.model_validate(response_payload)
                if response.operation != command.operation:
                    raise ValueError("Catalog external Item preview prepare operation differs")
                if response.status == "ERROR":
                    self._raise_remote_error(response.error_code)
                assert response.sha256 is not None
                return response.sha256
        except CatalogApplicationClientError:
            raise
        except (OSError, ValueError, JsonSchemaValidationError, ValidationError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog external Item preview prepare response is unavailable",
            ) from exc

    def resolve_curated_document_delivery(
        self, query: CuratedDeliveryQuery
    ) -> CuratedDeliveryResponse:
        payload = query.model_dump(mode="json", exclude_none=True)
        version = delivery_contract_version(query)
        validate_contract(f"catalog-curated-document-delivery-request-{version}", payload)
        raw = self._raw_request(payload, timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
        try:
            validate_contract(f"catalog-curated-document-delivery-response-{version}", raw)
            response_type = (
                CuratedDocumentDeliveryResponseV2
                if version == "v2"
                else CuratedDocumentDeliveryResponseV1
            )
            result = response_type.model_validate(raw)
            if result.status == "ERROR":
                self._raise_remote_error(result.error_code)
            assert result.manifest is not None
            if (
                result.manifest.assembly_id != query.assembly_id
                or result.manifest.assembly_revision_id != query.assembly_revision_id
                or result.manifest.manifest_sha256 != query.manifest_sha256
                or (result.inputs is not None) != (query.purpose == "PIN_INPUTS")
            ):
                raise ValueError("Catalog delivery identity or purpose differs")
            return result
        except (JsonSchemaValidationError, ValidationError, ValueError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog delivery resolution is invalid",
            ) from exc

    def create_curated_document_assembly(
        self,
        draft: CuratedDocumentAssemblyDraftV1 | CuratedDocumentAssemblyDraftV2,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> CuratedDocumentAssemblyManifestV1:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("curated assembly requires one authenticated operator session")
        if isinstance(draft, CuratedDocumentAssemblyDraftV2):
            result = self._request_assembly_library(
                CuratedDocumentAssemblyCreateCommandV2(
                    actor_id=actor.operator_id,
                    session_id=actor.session_id,
                    request_id=actor.request_id,
                    authentication_time=actor.authentication_time,
                    idempotency_key=idempotency_key,
                    draft=draft,
                )
            )
            if (
                not isinstance(result, CuratedDocumentAssemblyCreateResponseV2)
                or result.manifest is None
                or result.manifest.created_by != actor.actor_id
            ):
                raise ValueError("titled assembly response identity differs")
            return result.manifest
        command = CuratedDocumentAssemblyCreateCommandV1(
            actor_id=actor.operator_id,
            session_id=actor.session_id,
            request_id=actor.request_id,
            authentication_time=actor.authentication_time,
            idempotency_key=idempotency_key,
            draft=draft,
        )
        payload = command.model_dump(mode="json")
        validate_contract("catalog-curated-document-assembly-create-request-v1", payload)
        self._validate_socket()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(CONNECT_TIMEOUT_SECONDS)
                connection.connect(str(self.socket_path))
                encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
                connection.sendall(encoded + b"\n")
                connection.settimeout(EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
                response_payload: Any = json.loads(self._read_response(connection))
                if not isinstance(response_payload, dict):
                    raise ValueError("Catalog curated Assembly result is invalid")
                validate_contract(
                    "catalog-curated-document-assembly-create-response-v1", response_payload
                )
                response = CuratedDocumentAssemblyCreateResponseV1.model_validate(response_payload)
                if response.operation != command.operation:
                    raise ValueError("Catalog curated Assembly response operation differs")
                if response.status == "ERROR":
                    self._raise_remote_error(response.error_code)
                assert response.manifest is not None
                return response.manifest
        except CatalogApplicationClientError:
            raise
        except (OSError, ValueError, JsonSchemaValidationError, ValidationError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog curated Assembly response is unavailable",
            ) from exc

    def list_titled_curated_document_assemblies(
        self, *, actor: ActorContext, limit: int = 20, cursor: str | None = None
    ) -> tuple[tuple[CuratedDocumentAssemblyListEntryV2, ...], str | None]:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("titled assembly list requires an authenticated operator")
        result = self._request_assembly_library(
            CuratedDocumentAssemblyListQueryV2(
                actor_id=actor.operator_id,
                session_id=actor.session_id,
                request_id=actor.request_id,
                authentication_time=actor.authentication_time,
                limit=limit,
                cursor=cursor,
            )
        )
        if not isinstance(result, CuratedDocumentAssemblyListResponseV2):
            raise ValueError("titled assembly list response differs")
        return result.values, result.next_cursor

    def prepare_content_delivery(
        self, command: PrepareContentDelivery, *, actor: ActorContext, idempotency_key: str
    ) -> ContentDeliveryPrepared:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("content delivery requires an authenticated operator")
        reply = self._request_content_planning(
            ContentPlanningDeliveryRequest(
                actor_id=actor.operator_id,
                session_id=actor.session_id,
                request_id=actor.request_id,
                authentication_time=actor.authentication_time,
                command=command,
                idempotency_key=idempotency_key,
            )
        )
        assert isinstance(reply.result, ContentDeliveryPrepared)
        return reply.result

    def write_content_planning(
        self, command: ContentPlanningCommand, *, actor: ActorContext, idempotency_key: str
    ) -> ContentPlanningWriteResult:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("content editing requires an authenticated operator")
        reply = self._request_content_planning(
            ContentPlanningWriteRequest(
                actor_id=actor.operator_id,
                session_id=actor.session_id,
                request_id=actor.request_id,
                authentication_time=actor.authentication_time,
                idempotency_key=idempotency_key,
                command=command,
            )
        )
        if not isinstance(reply.result, ContentPlanningWriteResult):
            raise ValueError("content write response differs")
        return reply.result

    def query_content_planning(
        self, query: ContentPlanningQuery, *, actor: ActorContext
    ) -> ContentPlanningQueryResult:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("content read requires an authenticated operator")
        reply = self._request_content_planning(
            ContentPlanningQueryRequest(
                actor_id=actor.operator_id,
                session_id=actor.session_id,
                request_id=actor.request_id,
                authentication_time=actor.authentication_time,
                query=query,
            )
        )
        if reply.result is None or isinstance(
            reply.result,
            (
                ContentPlanningWriteResult,
                ContentPrintMutationResult,
                ContentDeliveryPrepared,
                ContentLifecycleView,
                ContentLifecycleList,
                ContentLifecycleMutation,
            ),
        ):
            raise ValueError("content query response differs")
        return reply.result

    def content_planning_lifecycle(
        self,
        action: ContentLifecycleAction,
        *,
        actor: ActorContext,
        idempotency_key: str | None = None,
    ) -> ContentLifecycleResult:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("content lifecycle requires an authenticated operator")
        reply = self._request_content_planning(
            ContentPlanningLifecycleRequest(
                actor_id=actor.operator_id,
                session_id=actor.session_id,
                request_id=actor.request_id,
                authentication_time=actor.authentication_time,
                action=action,
                idempotency_key=idempotency_key,
            )
        )
        if not isinstance(
            reply.result, (ContentLifecycleView, ContentLifecycleList, ContentLifecycleMutation)
        ):
            raise ValueError("content lifecycle response differs")
        return reply.result

    def record_content_print(
        self, command: ContentPrintCommand, *, actor: ActorContext, idempotency_key: str
    ) -> ContentPrintMutationResult:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("content printing requires an authenticated operator")
        reply = self._request_content_planning(
            ContentPlanningPrintRequest(
                actor_id=actor.operator_id,
                session_id=actor.session_id,
                request_id=actor.request_id,
                authentication_time=actor.authentication_time,
                idempotency_key=idempotency_key,
                command=command,
            )
        )
        if not isinstance(reply.result, ContentPrintMutationResult):
            raise ValueError("content print response differs")
        return reply.result

    def _request_content_planning(self, request: ContentPlanningRequest) -> ContentPlanningReply:
        payload = request.model_dump(mode="json")
        parse_content_planning_request(payload)
        try:
            reply = parse_content_planning_reply(
                self._raw_request(payload, timeout_seconds=EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
            )
            check_content_planning_reply(request, reply)
        except (ValueError, JsonSchemaValidationError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog content-planning response is invalid",
            ) from exc
        if reply.status == "ERROR":
            raise CatalogApplicationClientError(
                reply.error_code or "CATALOG_APPLICATION_UNAVAILABLE",
                "Catalog content-planning operation failed",
            )
        return reply

    def remove_curated_document_assembly(
        self,
        assembly_id: str,
        selection: CuratedDocumentAssemblyRemovalInput,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> CuratedDocumentAssemblyRemovalReceipt:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("assembly removal requires an authenticated operator")
        result = self._request_assembly_library(
            CuratedDocumentAssemblyRemoveCommandV1(
                actor_id=actor.operator_id,
                session_id=actor.session_id,
                request_id=actor.request_id,
                authentication_time=actor.authentication_time,
                idempotency_key=idempotency_key,
                assembly_id=assembly_id,
                selection=selection,
            )
        )
        if (
            not isinstance(result, CuratedDocumentAssemblyRemoveResponseV1)
            or result.receipt is None
            or result.receipt.assembly_id != assembly_id
            or result.receipt.assembly_revision_id != selection.assembly_revision_id
            or result.receipt.manifest_sha256 != selection.manifest_sha256
        ):
            raise ValueError("assembly removal receipt differs")
        return result.receipt

    def _request_assembly_library(
        self, command: CuratedAssemblyLibraryRequest
    ) -> CuratedAssemblyLibraryResponse:
        payload = parse_curated_library_request(command.model_dump(mode="json"))
        self._validate_socket()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(CONNECT_TIMEOUT_SECONDS)
                connection.connect(str(self.socket_path))
                encoded = json.dumps(
                    payload.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
                if len(encoded) + 1 > CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
                    raise ValueError("assembly library request exceeds its bound")
                connection.sendall(encoded + b"\n")
                connection.settimeout(EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
                result = parse_curated_library_response(json.loads(self._read_response(connection)))
            if result.operation != command.operation:
                raise ValueError("assembly library response operation differs")
            if result.status == "ERROR":
                self._raise_remote_error(result.error_code)
            return result
        except CatalogApplicationClientError:
            raise
        except (OSError, ValueError, JsonSchemaValidationError, ValidationError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog assembly library boundary is unavailable",
            ) from exc

    def read_curated_document_assembly(
        self, assembly_id: str, *, actor: ActorContext
    ) -> CuratedDocumentAssemblyManifestV1:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("curated assembly requires one authenticated operator session")
        query = CuratedDocumentAssemblyReadQueryV1(
            actor_id=actor.operator_id,
            session_id=actor.session_id,
            request_id=actor.request_id,
            authentication_time=actor.authentication_time,
            assembly_id=assembly_id,
        )
        payload = query.model_dump(mode="json")
        validate_contract("catalog-curated-document-assembly-read-request-v1", payload)
        self._validate_socket()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(CONNECT_TIMEOUT_SECONDS)
                connection.connect(str(self.socket_path))
                encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
                connection.sendall(encoded + b"\n")
                connection.settimeout(EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
                response_payload: Any = json.loads(self._read_response(connection))
                if not isinstance(response_payload, dict):
                    raise ValueError("Catalog curated Assembly read result is invalid")
                validate_contract(
                    "catalog-curated-document-assembly-read-response-v1", response_payload
                )
                response = CuratedDocumentAssemblyReadResponseV1.model_validate(response_payload)
                if response.operation != query.operation:
                    raise ValueError("Catalog curated Assembly read operation differs")
                if response.status == "ERROR":
                    self._raise_remote_error(response.error_code)
                assert response.manifest is not None
                return response.manifest
        except CatalogApplicationClientError:
            raise
        except (OSError, ValueError, JsonSchemaValidationError, ValidationError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog curated Assembly read response is unavailable",
            ) from exc

    def list_curated_document_assemblies(
        self, *, actor: ActorContext, limit: int = 20, cursor: str | None = None
    ) -> tuple[tuple[CuratedDocumentAssemblyListEntryV1, ...], str | None]:
        if actor.operator_id is None or actor.session_id is None:
            raise ValueError("curated assembly requires one authenticated operator session")
        query = CuratedDocumentAssemblyListQueryV1(
            actor_id=actor.operator_id,
            session_id=actor.session_id,
            request_id=actor.request_id,
            authentication_time=actor.authentication_time,
            limit=limit,
            cursor=cursor,
        )
        payload = query.model_dump(mode="json", exclude_none=True)
        validate_contract("catalog-curated-document-assembly-list-request-v1", payload)
        self._validate_socket()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(CONNECT_TIMEOUT_SECONDS)
                connection.connect(str(self.socket_path))
                encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
                connection.sendall(encoded + b"\n")
                connection.settimeout(EVIDENCE_RESPONSE_TIMEOUT_SECONDS)
                response_payload: Any = json.loads(self._read_response(connection))
                if not isinstance(response_payload, dict):
                    raise ValueError("Catalog curated Assembly list result is invalid")
                validate_contract(
                    "catalog-curated-document-assembly-list-response-v1", response_payload
                )
                response = CuratedDocumentAssemblyListResponseV1.model_validate(response_payload)
                if response.operation != query.operation:
                    raise ValueError("Catalog curated Assembly list operation differs")
                if response.status == "ERROR":
                    self._raise_remote_error(response.error_code)
                return response.values, response.next_cursor
        except CatalogApplicationClientError:
            raise
        except (OSError, ValueError, JsonSchemaValidationError, ValidationError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog curated Assembly list response is unavailable",
            ) from exc

    def download_item_component_media(
        self,
        item_revision_id: str,
        component_type: Literal["IMAGE"],
        ordinal: int,
    ) -> ProxiedItemMedia:
        command = ItemComponentMediaQuery.model_validate(
            {
                "item_revision_id": item_revision_id,
                "component_type": component_type,
                "ordinal": ordinal,
            }
        )
        return self._download_item_media(command)

    def _download_item_media(
        self,
        command: ItemMediaQuery | ItemComponentMediaQuery,
    ) -> ProxiedItemMedia:
        component_request = isinstance(command, ItemComponentMediaQuery)
        request_contract = (
            "catalog-item-component-media-request"
            if component_request
            else "catalog-item-media-request"
        )
        response_contract = (
            "catalog-item-component-media-response"
            if component_request
            else "catalog-item-media-response"
        )
        payload = command.model_dump(mode="json")
        validate_contract(request_contract, payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            connection.sendall(encoded + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_media_header(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
            validate_contract(response_contract, value)
            response = (
                CatalogItemComponentMediaResponse.model_validate(value)
                if component_request
                else CatalogItemMediaResponse.model_validate(value)
            )
            if response.operation != command.operation:
                raise ValueError("Catalog media response operation differs")
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.media_type is not None
            assert response.content_length is not None
            assert response.sha256 is not None
            if response.content_length > CATALOG_ITEM_MEDIA_MAX_BYTES:
                raise ValueError("Catalog media response exceeds its fixed bound")
            return ProxiedItemMedia(
                connection=connection,
                media_type=response.media_type,
                content_length=response.content_length,
                sha256=response.sha256,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (
            OSError,
            ValueError,
            json.JSONDecodeError,
            UnicodeError,
            ValidationError,
            JsonSchemaValidationError,
        ) as exc:
            connection.close()
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog media boundary is unavailable",
            ) from exc

    def assessment_pages(
        self,
        extraction_batch_id: str,
        assessment_occurrence_revision_id: str,
    ) -> tuple[AssessmentPageImagePointer, ...]:
        command = AssessmentPageListQuery(
            extraction_batch_id=extraction_batch_id,
            assessment_occurrence_revision_id=assessment_occurrence_revision_id,
        )
        payload = command.model_dump(mode="json")
        validate_contract("catalog-assessment-page-list-request", payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            connection.sendall(encoded + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_response(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
            validate_contract("catalog-assessment-page-list-response", value)
            response = CatalogAssessmentPageListResponse.model_validate(value)
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.pages is not None
            return response.pages
        except CatalogApplicationClientError:
            raise
        except (
            OSError,
            ValueError,
            json.JSONDecodeError,
            UnicodeError,
            ValidationError,
            JsonSchemaValidationError,
        ) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog assessment page-list boundary is unavailable",
            ) from exc
        finally:
            connection.close()

    def download_assessment_page(
        self,
        extraction_batch_id: str,
        assessment_occurrence_revision_id: str,
        page_input_id: str,
    ) -> ProxiedItemMedia:
        command = AssessmentPageMediaQuery(
            extraction_batch_id=extraction_batch_id,
            assessment_occurrence_revision_id=assessment_occurrence_revision_id,
            page_input_id=page_input_id,
        )
        payload = command.model_dump(mode="json")
        validate_contract("catalog-assessment-page-media-request", payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
            connection.sendall(encoded + b"\n")
            connection.settimeout(RESPONSE_TIMEOUT_SECONDS)
            raw = self._read_media_header(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
            validate_contract("catalog-assessment-page-media-response", value)
            response = CatalogAssessmentPageMediaResponse.model_validate(value)
            if response.status == "ERROR":
                self._raise_remote_error(response.error_code)
            assert response.media_type is not None
            assert response.content_length is not None
            assert response.sha256 is not None
            if response.content_length > CATALOG_ASSESSMENT_PAGE_MAX_BYTES:
                raise ValueError("Catalog assessment page exceeds its fixed bound")
            return ProxiedItemMedia(
                connection=connection,
                media_type=response.media_type,
                content_length=response.content_length,
                sha256=response.sha256,
            )
        except CatalogApplicationClientError:
            connection.close()
            raise
        except (
            OSError,
            ValueError,
            json.JSONDecodeError,
            UnicodeError,
            ValidationError,
            JsonSchemaValidationError,
        ) as exc:
            connection.close()
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog assessment page-media boundary is unavailable",
            ) from exc

    def create_knowledge_analysis(
        self, command: CreateKnowledgeAnalysisCommand
    ) -> KnowledgeAnalysisApplicationResult:
        return self._analysis_request(command)

    def create_knowledge_solution_analysis(
        self, command: CreateKnowledgeSolutionAnalysisCommand
    ) -> KnowledgeAnalysisApplicationResult:
        return self._analysis_request(command)

    def create_knowledge_analysis_batch(
        self, command: CreateKnowledgeAnalysisBatchCommand
    ) -> KnowledgeAnalysisBatchApplicationResult:
        response = self._request(command)
        if response.operation != command.operation or response.analysis_batch is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog Knowledge Analysis batch response is invalid",
            )
        return response.analysis_batch

    def reconcile_knowledge_analysis(
        self, command: ReconcileKnowledgeAnalysisCommand
    ) -> KnowledgeAnalysisApplicationResult:
        return self._analysis_request(command)

    def review_knowledge_analysis(
        self, command: ReviewKnowledgeAnalysisCommand
    ) -> KnowledgeAnalysisApplicationResult:
        return self._analysis_request(command)

    def create_evidence_bundle(
        self, command: CreateEvidenceBundleCommand
    ) -> (
        EvidenceBundlePublicationResult
        | EvidenceBundlePublicationResultV3
        | EvidenceBundlePublicationResultV4
    ):
        response = self._request(command)
        if response.operation != command.operation or response.evidence is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog Evidence Bundle response is invalid",
            )
        return response.evidence

    def create_item_production_evidence(
        self, command: CreateItemProductionEvidenceCommand
    ) -> (
        EvidenceBundlePublicationResultV2
        | EvidenceBundlePublicationResultV3
        | EvidenceBundlePublicationResultV4
    ):
        response = self._request(command)
        if response.operation != command.operation or response.item_production_evidence is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog item production Evidence Bundle response is invalid",
            )
        return response.item_production_evidence

    def create_document_review_evidence(
        self,
        command: CreateDocumentReviewEvidenceCommand,
    ) -> DocumentReviewEvidencePlan:
        """Resolve one exact paired review into bounded Graph evidence."""

        payload = command.model_dump(mode="json")
        try:
            validate_contract("document-review-evidence-request", payload)
            value = self._raw_request(
                payload,
                timeout_seconds=PDF_DOCUMENT_REVIEW_RESPONSE_TIMEOUT_SECONDS,
            )
            validate_contract("document-review-evidence-response", value)
            response = DocumentReviewEvidenceResponse.model_validate(value)
        except CatalogApplicationClientError:
            raise
        except (JsonSchemaValidationError, ValidationError, ValueError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog document review evidence response is invalid",
            ) from exc
        if response.status == "ERROR":
            self._raise_remote_error(response.error_code)
        if response.plan is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog document review evidence plan is missing",
            )
        return response.plan

    def create_document_review_textbook_evidence(
        self,
        command: CreateDocumentReviewTextbookEvidenceCommand,
    ) -> ReviewTextbookEvidence:
        """Resolve exactly one/two document revisions to an authorized textbook bundle."""

        payload = command.model_dump(mode="json")
        try:
            validate_contract("document-review-textbook-evidence-request", payload)
            value = self._raw_request(
                payload,
                timeout_seconds=PDF_DOCUMENT_REVIEW_RESPONSE_TIMEOUT_SECONDS,
            )
            validate_contract("document-review-textbook-evidence-response", value)
            response = DocumentReviewTextbookEvidenceResponse.model_validate(value)
        except CatalogApplicationClientError:
            raise
        except (JsonSchemaValidationError, ValidationError, ValueError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog textbook review evidence response is invalid",
            ) from exc
        if response.status == "ERROR":
            self._raise_remote_error(response.error_code)
        if response.binding is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog textbook review evidence binding is missing",
            )
        return response.binding

    def publish_approved_item_analyses(
        self,
        command: PublishApprovedItemAnalysesCommand,
    ) -> ApprovedItemGraphPublicationResult:
        response = self._request(command)
        if response.operation != command.operation or response.graph_publication is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog approved Item Graph publication response is invalid",
            )
        return response.graph_publication

    def publish_mock_exam_item_review(
        self,
        command: PublishMockExamItemReviewCommand,
    ) -> MockExamItemReviewPublicationResult:
        response = self._request(command)
        if response.operation != command.operation or response.item_review is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog mock-exam Item review response is invalid",
            )
        return response.item_review

    def inspect_mock_exam_review_eligibility(
        self,
        query: InspectMockExamReviewEligibilityQuery,
    ) -> MockExamReviewEligibilityResult:
        response = self._request(query)
        if response.operation != query.operation or response.review_eligibility is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog mock-exam review eligibility response is invalid",
            )
        return response.review_eligibility

    def preview_mock_exam_assembly_plan(
        self,
        command: PreviewMockExamAssemblyPlanCommand,
    ) -> MockExamAssemblyPlanContract:
        response = self._request(command)
        if response.operation != command.operation or response.assembly_plan is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog mock-exam assembly plan response is invalid",
            )
        return response.assembly_plan

    def create_mock_exam_assembly(
        self,
        command: CreateMockExamAssemblyCommand,
    ) -> MockExamAssemblyManifestContract:
        return self._assembly_request(command)

    def create_planned_mock_exam_assembly(
        self,
        command: CreatePlannedMockExamAssemblyCommand,
    ) -> MockExamAssemblyManifestContract:
        return self._assembly_request(command)

    def inspect_mock_exam_assembly(
        self,
        query: InspectMockExamAssemblyQuery,
    ) -> MockExamAssemblyManifestContract:
        return self._assembly_request(query)

    def approve_item_revision(
        self, command: ApproveItemRevisionCommandV1
    ) -> ItemRevisionApprovalReceiptV1:
        response = self._request(command)
        if response.operation != command.operation or response.item_approval is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog Item approval response is invalid",
            )
        return response.item_approval

    def inspect_item_revision_hwpx_eligibility(
        self, query: InspectItemRevisionHwpxEligibilityQueryV1
    ) -> ItemRevisionHwpxEligibilityV1:
        response = self._request(query)
        if response.operation != query.operation or response.hwpx_review_eligibility is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog Item HWPX review eligibility response is invalid",
            )
        return response.hwpx_review_eligibility

    def _assembly_request(
        self,
        command: (
            CreateMockExamAssemblyCommand
            | CreatePlannedMockExamAssemblyCommand
            | InspectMockExamAssemblyQuery
        ),
    ) -> MockExamAssemblyManifestContract:
        response = self._request(command)
        if response.operation != command.operation or response.assembly is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog mock-exam assembly response is invalid",
            )
        return response.assembly

    def _analysis_request(
        self,
        command: CreateKnowledgeAnalysisCommand
        | CreateKnowledgeSolutionAnalysisCommand
        | ReconcileKnowledgeAnalysisCommand
        | ReviewKnowledgeAnalysisCommand,
    ) -> KnowledgeAnalysisApplicationResult:
        response = self._request(command)
        if response.operation != command.operation or response.analysis is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog knowledge analysis response is invalid",
            )
        return response.analysis

    def _raw_request(
        self,
        payload: dict[str, object],
        *,
        timeout_seconds: float,
    ) -> dict[str, object]:
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            if len(encoded) + 1 > CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
                raise ValueError("Catalog application request exceeds its fixed bound")
            connection.sendall(encoded + b"\n")
            connection.settimeout(timeout_seconds)
            raw = self._read_response(connection)
            value: object = json.loads(raw)
            if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
                raise ValueError("Catalog application response is not an object")
            return value
        except CatalogApplicationClientError:
            raise
        except (
            OSError,
            UnicodeError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog application boundary is unavailable",
            ) from exc
        finally:
            connection.close()

    def _request(
        self,
        command: ReviewedItemContentImportCommand
        | ItemContentQuery
        | CreateKnowledgeAnalysisCommand
        | CreateKnowledgeSolutionAnalysisCommand
        | ReconcileKnowledgeAnalysisCommand
        | ReviewKnowledgeAnalysisCommand
        | CreateKnowledgeAnalysisBatchCommand
        | CreateEvidenceBundleCommand
        | CreateItemProductionEvidenceCommand
        | PublishApprovedItemAnalysesCommand
        | PublishMockExamItemReviewCommand
        | InspectMockExamReviewEligibilityQuery
        | PreviewMockExamAssemblyPlanCommand
        | CreateMockExamAssemblyCommand
        | CreatePlannedMockExamAssemblyCommand
        | InspectMockExamAssemblyQuery
        | InspectItemRevisionHwpxEligibilityQueryV1
        | ApproveItemRevisionCommandV1,
    ) -> CatalogApplicationResponse:
        payload = CatalogApplicationRequest(root=command).model_dump(mode="json")
        content_schema_version = (
            command.content.schema_version
            if isinstance(command, ReviewedItemContentImportCommand)
            else None
        )
        request_schemas = catalog_application_schema_route(
            command.operation,
            content_schema_version=content_schema_version,
            retrieval_requirement_schema_version=(
                command.requirement.schema_version
                if isinstance(command, CreateItemProductionEvidenceCommand)
                else None
            ),
        )
        validate_contract(request_schemas.request_schema, payload)
        self._validate_socket()
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(CONNECT_TIMEOUT_SECONDS)
            connection.connect(str(self.socket_path))
            encoded = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            if len(encoded) + 1 > CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
                raise ValueError("Catalog application request exceeds its fixed bound")
            connection.sendall(encoded + b"\n")
            connection.settimeout(self._response_timeout_seconds(command))
            raw = self._read_response(connection)
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
            response_content_schema_version: str | None = content_schema_version
            raw_content = value.get("content")
            if isinstance(raw_content, dict):
                raw_content_schema_version = raw_content.get("schema_version")
                if isinstance(raw_content_schema_version, str):
                    response_content_schema_version = raw_content_schema_version
            review_result_schema: str | None = None
            for field in ("item_review", "review_eligibility"):
                raw_review = value.get(field)
                if isinstance(raw_review, dict):
                    raw_review_result_schema = raw_review.get("review_result_schema")
                    if isinstance(raw_review_result_schema, str):
                        review_result_schema = raw_review_result_schema
                        break
            response_schemas = catalog_application_schema_route(
                command.operation,
                content_schema_version=response_content_schema_version,
                review_result_schema=review_result_schema,
                retrieval_requirement_schema_version=(
                    command.requirement.schema_version
                    if isinstance(command, CreateItemProductionEvidenceCommand)
                    else None
                ),
            )
            validate_contract(response_schemas.response_schema, value)
            response = CatalogApplicationResponse.model_validate(value)
        except CatalogApplicationClientError:
            raise
        except (
            OSError,
            UnicodeError,
            ValueError,
            json.JSONDecodeError,
            JsonSchemaValidationError,
            ValidationError,
        ) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog application boundary is unavailable",
            ) from exc
        finally:
            connection.close()
        if response.status == "ERROR":
            self._raise_remote_error(response.error_code)
        return response

    @staticmethod
    def _response_timeout_seconds(
        command: ReviewedItemContentImportCommand
        | ItemContentQuery
        | CreateKnowledgeAnalysisCommand
        | CreateKnowledgeSolutionAnalysisCommand
        | ReconcileKnowledgeAnalysisCommand
        | ReviewKnowledgeAnalysisCommand
        | CreateKnowledgeAnalysisBatchCommand
        | CreateEvidenceBundleCommand
        | CreateItemProductionEvidenceCommand
        | PublishApprovedItemAnalysesCommand
        | PublishMockExamItemReviewCommand
        | InspectMockExamReviewEligibilityQuery
        | PreviewMockExamAssemblyPlanCommand
        | CreateMockExamAssemblyCommand
        | CreatePlannedMockExamAssemblyCommand
        | InspectMockExamAssemblyQuery
        | InspectItemRevisionHwpxEligibilityQueryV1
        | ApproveItemRevisionCommandV1,
    ) -> float:
        if isinstance(command, (CreateEvidenceBundleCommand, CreateItemProductionEvidenceCommand)):
            return EVIDENCE_RESPONSE_TIMEOUT_SECONDS
        if isinstance(
            command,
            (
                PreviewMockExamAssemblyPlanCommand,
                CreateMockExamAssemblyCommand,
                CreatePlannedMockExamAssemblyCommand,
                InspectMockExamAssemblyQuery,
            ),
        ):
            return ASSEMBLY_RESPONSE_TIMEOUT_SECONDS
        return RESPONSE_TIMEOUT_SECONDS

    def _validate_socket(self) -> None:
        try:
            metadata = self.socket_path.lstat()
            expected_uid = (
                pwd.getpwnam("eom-catalog-manager").pw_uid
                if self.expected_uid is None
                else self.expected_uid
            )
        except (KeyError, OSError) as exc:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog application socket is unavailable",
            ) from exc
        if (
            not stat.S_ISSOCK(metadata.st_mode)
            or self.socket_path.is_symlink()
            or metadata.st_uid != expected_uid
            or metadata.st_gid != self.expected_gid
            or stat.S_IMODE(metadata.st_mode) != CATALOG_APPLICATION_SOCKET_MODE
        ):
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog application socket metadata is invalid",
            )

    @staticmethod
    def _read_response(connection: socket.socket) -> bytes:
        value = bytearray()
        while len(value) <= CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
            chunk = connection.recv(
                min(64 * 1024, CATALOG_APPLICATION_MAX_MESSAGE_BYTES + 1 - len(value))
            )
            if not chunk:
                break
            newline = chunk.find(b"\n")
            if newline >= 0:
                value.extend(chunk[:newline])
                if newline != len(chunk) - 1:
                    raise ValueError("Catalog application response has trailing bytes")
                return bytes(value)
            value.extend(chunk)
        raise ValueError("Catalog application response is absent or exceeds its fixed bound")

    @staticmethod
    def _read_media_header(connection: socket.socket) -> bytes:
        value = bytearray()
        while len(value) <= CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
            chunk = connection.recv(1)
            if not chunk:
                break
            if chunk == b"\n":
                return bytes(value)
            value.extend(chunk)
        raise ValueError("Catalog media header is absent or exceeds its fixed bound")

    @staticmethod
    def _raise_remote_error(error_code: str | None) -> None:
        if error_code is None:
            raise CatalogApplicationClientError(
                CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                "Catalog application response omitted its error code",
            )
        try:
            registry_code = RegistryErrorCode(error_code)
        except ValueError:
            try:
                catalog_code = CatalogApplicationErrorCode(error_code)
            except ValueError as exc:
                if error_code.startswith("KNOWLEDGE_ANALYSIS_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog knowledge analysis operation failed",
                    ) from None
                if error_code.startswith("KNOWLEDGE_RETRIEVAL_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog knowledge retrieval operation failed",
                    ) from None
                if error_code.startswith("KNOWLEDGE_GRAPH_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog knowledge Graph operation failed",
                    ) from None
                if error_code.startswith("APPROVED_ITEM_GRAPH_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog approved Item Graph publication failed",
                    ) from None
                if error_code.startswith("ITEM_REVIEW_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog mock-exam Item review publication failed",
                    ) from None
                if error_code.startswith("ASSEMBLY_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog mock-exam assembly operation failed",
                    ) from None
                if error_code.startswith("PDF_DOCUMENT_REVIEW_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog PDF document-review intake failed",
                    ) from None
                if error_code.startswith("DOCUMENT_REVIEW_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog document-review derivative operation failed",
                    ) from None
                if error_code.startswith("REVIEW_TEXTBOOK_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog textbook review evidence is unavailable",
                    ) from None
                if error_code.startswith("OFFICE_DOCUMENT_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog Office document conversion failed",
                    ) from None
                if error_code.startswith("EXTERNAL_ITEM_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog external Item resolution failed",
                    ) from None
                if error_code.startswith("ITEM_VISUAL_PRESENTATION_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog Item visual presentation is unavailable",
                    ) from None
                if error_code.startswith("CURATED_"):
                    raise CatalogApplicationClientError(
                        error_code,
                        "Catalog curated Assembly resolution failed",
                    ) from None
                raise CatalogApplicationClientError(
                    CatalogApplicationErrorCode.CATALOG_APPLICATION_UNAVAILABLE,
                    "Catalog application returned an unknown error code",
                ) from exc
            raise CatalogApplicationClientError(
                catalog_code,
                "Catalog application operation failed",
            ) from None
        raise RegistryError(registry_code, "Catalog application operation failed")
