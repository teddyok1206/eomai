"""Loopback HTTP adapters for Application API and read-only Observability."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from urllib.parse import quote

import httpx
from eom_kakao_archive_contracts.report_workspace import (
    ReportAdoptIntent,
    ReportCreateIntent,
    ReportDocumentIntent,
    ReportDocumentOutcome,
    ReportPhotoDescriptor,
    ReportPhotoQuery,
    parse_report_outcome,
)
from eom_kakao_archive_contracts.supervised_view import (
    KakaoSupervisedCommand,
    KakaoSupervisedView,
    ReadSupervisedRoom,
)

from eom_web_gui.chat_grounding_contracts import (
    ChatGroundedTurnSubmission,
    ChatGroundingSubmission,
)
from eom_web_gui.chat_knowledge_contracts import ChatKnowledgeRequest, ChatKnowledgeSelection
from eom_web_gui.chat_model_settings_contracts import (
    ChatModelSettingsSubmission,
    ChatModelSettingsView,
)
from eom_web_gui.chat_rag_contracts import ChatGroundingViewsV2
from eom_web_gui.content_lifecycle_contracts import (
    LIFECYCLE_RESULT,
    LifecycleAction,
    LifecycleResult,
)
from eom_web_gui.content_planning_contracts import (
    PLANNING_RESULT,
    PlanningCommand,
    PlanningQuery,
    PlanningResult,
    PreparedDelivery,
    PrepareDelivery,
    PrintCommand,
    PrintResult,
    WriteResult,
)
from eom_web_gui.content_workbook_contracts import (
    WORKBOOK_MAX_BYTES,
    WORKBOOK_MEDIA_TYPE,
    WorkbookCommit,
    WorkbookImportResult,
    WorkbookPreview,
    WorkbookQuery,
)
from eom_web_gui.contracts import (
    AiItemDbEntry,
    AssessmentLearningBatchStatus,
    AssessmentLearningCorpusStatusV2,
    AssessmentLearningExamStatus,
    AssessmentLearningExamStatusV2,
    AssessmentLearningItemStatus,
    AssessmentLearningPageStatus,
    AssessmentLearningPageStatusV2,
    CodexAccountStatusView,
    CodexAuthEnrollmentStatusView,
    CodexControlCommandStatusView,
    CodexDeviceChallengeView,
    ContentIntakeOption,
    ContentIntakeSourcePointer,
    ContentTeamMaterialRequirementV2,
    CreativeItemDbEntry,
    CuratedAssemblyItemPointerView,
    CuratedAssemblyListView,
    CuratedAssemblyReadView,
    CuratedAssemblyRemovalSubmission,
    CuratedAssemblyRemovalView,
    CuratedAssemblySaveView,
    CuratedAssemblySourcePointerView,
    CurriculumEditorialOutline,
    CustomerSupportCaseView,
    CustomerSupportSubmission,
    DocumentReviewAnnotationSubmission,
    DocumentReviewAnnotationView,
    DocumentReviewCorrectionEligibilityView,
    DocumentReviewCorrectionSubmission,
    DocumentReviewCorrectionView,
    DocumentReviewSetView,
    DocumentReviewView,
    EducationalQualityCommandSubmission,
    ExecutionPresetModelOptions,
    ExecutionPresetStatusView,
    ExecutionPresetValidationView,
    ExplorerEntity,
    ExplorerQuery,
    ExplorerResult,
    ExternalItemDbDetail,
    ExternalItemDbEntry,
    ExternalItemDbFilterSubmission,
    FeatureModelSettingsView,
    GraphItemDbEntry,
    HwpxBuildRequest,
    HwpxBuildView,
    HwpxCapability,
    ItemBankEntry,
    ItemDbFilterOptions,
    ItemPreview,
    ItemRevisionApprovalSubmission,
    KnowledgeAnalysisBatchRangeStatus,
    KnowledgeAnalysisBatchStatus,
    MockExamAssemblySubmission,
    MockExamHwpxBuildRequest,
    MockExamHwpxBuildView,
    PairedDocumentReviewSubmission,
    PairedDocumentReviewView,
    PdfDocumentReviewSubmission,
    PdfDocumentReviewUploadIntentView,
    PdfDocumentReviewView,
    PlannedMockExamAssemblySubmission,
    RecentItemOption,
    StructuredItemImportRequest,
    StudioOperatorCreate,
    StudioOperatorReasonCommand,
    StudioOperatorRoleAssignment,
    StudioOperatorRoleRevocation,
    StudioOperatorVersionCommand,
    StudioOperatorView,
    StudioSelfCredentialUpdate,
    StudioWorkbenchCounts,
    StudioWorkbenchItem,
    StudioWorkbenchOverview,
)
from eom_web_gui.curated_hwpx_contracts import CuratedHwpxSubmission, CuratedHwpxView
from eom_web_gui.downloads import (
    DOWNLOAD_CONCURRENCY,
    DownloadCapacityBusy,
    DownloadContent,
    DownloadInvalid,
    bounded_error_response,
    close_download_response,
    read_verified_download,
)
from eom_web_gui.external_ai_item_contracts import (
    EXTERNAL_AI_INSPECTIONS,
    EXTERNAL_AI_ITEM_MEDIA,
    EXTERNAL_AI_ITEM_PATH,
    EXTERNAL_AI_XLSX,
    ExternalAiInspectionKind,
    ExternalAiSource,
    ExternalAiWorkbook,
)
from eom_web_gui.general_chat_contracts import (
    ChatConversation,
    ChatCreateSubmission,
    ChatDeleteSubmission,
    ChatDeletion,
    ChatList,
    ChatSlot,
    ChatTurnSubmission,
)
from eom_web_gui.item_db_similarity_contracts import (
    ItemDbSearchAnchorResult,
    ItemDbSearchHistory,
    ItemDbSearchView,
    ItemDbSimilarityListSubmission,
    ItemDbSimilarityResult,
    ItemDbSimilaritySubmission,
)
from eom_web_gui.item_preview_projection import (
    project_item_content,
    resolve_content_capability,
)
from eom_web_gui.item_variation_list_contracts import (
    ItemProductionPreparationView,
    SupportedProductionList,
    SupportedProductionRun,
    VariationListPage,
    VariationListView,
    VariationRunView,
)
from eom_web_gui.kakao_archive_contracts import (
    BindingCommand,
    BindingCreate,
    BindingMutation,
    BindingPage,
    BindingRetire,
    BindingUpdatePolicy,
    SourceBinding,
)
from eom_web_gui.kakao_capture_contracts import (
    AdoptSupervisedSource,
    AdoptSupervisedSourceResult,
    CaptureConfirm,
    CapturePage,
    PhotoCheckResult,
    PhotoCheckSelection,
    SupervisedSourcePage,
    SupervisedSourceScope,
)
from eom_web_gui.kakao_collection_contracts import (
    PeriodicResume,
    PeriodicWindowView,
    RoomCollectionStart,
    RoomCollectionStatus,
    RoomCollectionStatusView,
    RosterAuthHoldView,
    RosterScheduleResume,
)
from eom_web_gui.kakao_concept_contracts import (
    ConceptCreate,
    ConceptHistory,
    ConceptStarted,
    ConceptView,
)
from eom_web_gui.kakao_delivery_contracts import (
    ExportCreate,
    ExportMutation,
    ExportPage,
    PacketCreate,
    PacketMutation,
    PacketPage,
    PacketView,
    StudentExport,
)
from eom_web_gui.kakao_manual_contracts import (
    ManualCommand,
    ManualEnd,
    ManualMutation,
    ManualRenew,
    ManualSession,
    ManualStart,
    ManualWindowAttach,
    ManualWindowAttached,
    ManualWindowEnd,
    ManualWindowStatus,
)
from eom_web_gui.kakao_question_contracts import (
    QuestionCandidatePage,
    QuestionComposition,
    QuestionCompositionResult,
    QuestionCreate,
    QuestionEditContext,
    QuestionMerge,
    QuestionMutation,
    QuestionPage,
    QuestionReview,
    QuestionSourceRefresh,
    QuestionView,
)
from eom_web_gui.kakao_room_contracts import Room, RoomCommand, RoomMap, RoomMutation, RoomPage
from eom_web_gui.kakao_roster_contracts import RosterIntent, RosterOutcome, roster_outcome
from eom_web_gui.kakao_student_contracts import (
    Student,
    StudentCommand,
    StudentCreate,
    StudentMutation,
    StudentPage,
    StudentRename,
    StudentRetire,
)
from eom_web_gui.kakao_study_contracts import (
    StudyCreate,
    StudyExport,
    StudyExportCreate,
    StudyExportMutation,
    StudyMutation,
    StudyPage,
    StudyReferenceEdit,
    StudyReferenceImage,
    StudyReferenceList,
    StudyRevise,
    StudyView,
)
from eom_web_gui.knowledge_map_contracts import KnowledgeMapView
from eom_web_gui.material_learning_contracts import (
    MaterialExternalAiItemDbEntry,
    MaterialItemDbEntry,
    MaterialLearningAcceptance,
    MaterialLearningControl,
    MaterialLearningControlReply,
    MaterialLearningDetail,
    MaterialLearningRetry,
    MaterialLearningRetryReply,
    MaterialLearningRuns,
    MaterialLearningSourceReceipt,
    MaterialLearningSubmission,
    MaterialLearningTaskDetail,
    MaterialNativeItemDbEntry,
    MaterialNativeItemMetadata,
)
from eom_web_gui.redaction import sanitize_mapping
from eom_web_gui.reference_item_contracts import parse_reference_item_start_reply
from eom_web_gui.sessions import ApiTokens, WebSession

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{7,127}$")
SHA256_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
HWPX_BUILD_STATES = frozenset({"REQUESTED", "RUNNING", "VALIDATING", "SUCCEEDED", "FAILED"})
INTEGRATED_SCIENCE_OUTLINE_SHA256 = (
    "sha256:f11389c8ab26c2bd5b93acf66fe92d30fea9c1d0bc7e6b91a6b6751fdccb5108"
)
INTEGRATED_SCIENCE_CORPUS_KEY = "integrated-science-textbooks"
# Owner operations revalidate pinned evidence and use a bounded 45-second RPC.
# Leave 5 seconds for HTTP overhead; Catalog searches and other API requests keep
# their configured deadline. A timeout does not replay or regenerate a turn.
CHAT_OWNER_HTTP_TIMEOUT_SECONDS = 50.0


def _document_review_view(value: object) -> DocumentReviewView:
    if not isinstance(value, dict):
        raise ValueError("document-review response must be an object")
    if "documents" in value:
        return PairedDocumentReviewView.model_validate(value)
    return PdfDocumentReviewView.model_validate(value)


def _item_preview_approval(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict) or value.get("status") not in {"PENDING", "APPROVED"}:
        return None
    return {
        "status": value["status"],
        "human_review_required": value.get("human_review_required") is True,
        "approved_at": value.get("approved_at"),
        "approved_by": value.get("approved_by"),
        "approval_receipt_sha256": value.get("approval_receipt_sha256"),
        "hwpx_build_id": value.get("hwpx_build_id"),
    }


def _reviewable_item_revision_approval(revision: dict[str, Any]) -> dict[str, Any] | None:
    state = revision.get("revision_state")
    approval = revision.get("approval")
    if state == "APPROVED":
        if approval is None:
            return {
                "status": "APPROVED",
                "human_review_required": False,
                "approved_at": None,
                "approved_by": None,
                "approval_receipt_sha256": None,
                "hwpx_build_id": None,
            }
        projected = _item_preview_approval(approval)
        if projected is not None and projected["status"] == "APPROVED":
            return projected
        return None
    if (
        state == "IN_REVIEW"
        and isinstance(approval, dict)
        and approval.get("status") == "PENDING"
        and approval.get("human_review_required") is True
    ):
        return _item_preview_approval(approval)
    return None


def _verified_curriculum_graph_corpus_key(capability: dict[str, Any]) -> str | None:
    """Validate the complete API-owned READY projection before returning its corpus identity."""

    if (
        capability.get("schema_version") == "curriculum-graph-capability/1.0"
        and capability.get("capability_state") == "READY"
        and capability.get("graph_grounding_available") is True
        and capability.get("reason") == "READY"
        and capability.get("corpus_key") == INTEGRATED_SCIENCE_CORPUS_KEY
        and capability.get("outline_key") == "eom-integrated-science-editorial-outline"
        and capability.get("outline_revision") == "1.0"
        and capability.get("outline_sha256") == INTEGRATED_SCIENCE_OUTLINE_SHA256
        and isinstance(capability.get("graph_snapshot_revision_id"), str)
        and re.fullmatch(r"graphrev_[0-9a-f]{32}", capability["graph_snapshot_revision_id"])
        and isinstance(capability.get("snapshot_sha256"), str)
        and SHA256_PATTERN.fullmatch(capability["snapshot_sha256"])
        and isinstance(capability.get("framework_revision_id"), str)
        and re.fullmatch(r"curriculumrev_[0-9a-f]{32}", capability["framework_revision_id"])
        and capability.get("unit_count") == 43
        and capability.get("closure_count") == 119
    ):
        return INTEGRATED_SCIENCE_CORPUS_KEY
    return None


def _verified_mock_exam_plan(
    value: dict[str, Any],
    *,
    policy_revision_id: str,
    policy_sha256: str,
    graph_snapshot_revision_id: str,
    graph_snapshot_sha256: str,
    item_count: int,
) -> dict[str, Any] | None:
    """Validate the presentation projection without importing a domain/runtime package."""

    status = value.get("status")
    placements = value.get("placements")
    shortages = value.get("shortages")
    resolved_count = value.get("resolved_candidate_count")
    rated_count = value.get("rated_candidate_count")
    visited_nodes = value.get("search_visited_nodes")
    plan_schema_version = value.get("schema_version")
    if (
        plan_schema_version not in {"mock-exam-assembly-plan/1.0", "mock-exam-assembly-plan/2.0"}
        or status not in {"READY", "SHORTAGE"}
        or value.get("policy_revision_id") != policy_revision_id
        or value.get("policy_sha256") != policy_sha256
        or value.get("graph_snapshot_revision_id") != graph_snapshot_revision_id
        or value.get("graph_snapshot_sha256") != graph_snapshot_sha256
        or not isinstance(resolved_count, int)
        or isinstance(resolved_count, bool)
        or not isinstance(rated_count, int)
        or isinstance(rated_count, bool)
        or not 0 <= rated_count <= resolved_count <= 5_000
        or not isinstance(placements, list)
        or not isinstance(shortages, list)
        or not isinstance(value.get("usage_snapshot"), dict)
        or not isinstance(visited_nodes, int)
        or isinstance(visited_nodes, bool)
        or not 0 <= visited_nodes <= 100_000
        or not isinstance(value.get("plan_sha256"), str)
        or SHA256_PATTERN.fullmatch(value["plan_sha256"]) is None
        or not isinstance(value.get("planned_at"), str)
    ):
        return None
    try:
        planned_at = datetime.fromisoformat(value["planned_at"].replace("Z", "+00:00"))
    except ValueError:
        return None
    if planned_at.utcoffset() is None:
        return None
    hash_value = dict(value)
    claimed_hash = hash_value.pop("plan_sha256")
    try:
        canonical = json.dumps(
            hash_value,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    except (TypeError, ValueError):
        return None
    if "sha256:" + hashlib.sha256(canonical).hexdigest() != claimed_hash:
        return None
    if status == "SHORTAGE":
        if placements or not shortages or value.get("validation") is not None:
            return None
        return value
    if shortages or value.get("validation") is None or len(placements) != item_count:
        return None
    positions: list[int] = []
    revision_ids: list[str] = []
    for placement in placements:
        if not isinstance(placement, dict):
            return None
        position = placement.get("position")
        revision_id = placement.get("item_revision_id")
        review = placement.get("review")
        if (
            not isinstance(position, int)
            or isinstance(position, bool)
            or placement.get("display_number") != str(position)
            or not isinstance(revision_id, str)
            or re.fullmatch(r"itemrev_[0-9a-f]{32}", revision_id) is None
            or placement.get("coverage_role") not in {"REQUIRED", "BALANCE"}
            or not isinstance(placement.get("points_milli"), int)
            or isinstance(placement.get("points_milli"), bool)
            or not isinstance(placement.get("is_inquiry"), bool)
            or placement.get("material_profile")
            not in {"TEXT", "DATA", "TABLE", "IMAGE", "MIXED", "INQUIRY"}
            or not isinstance(placement.get("usage_count"), int)
            or isinstance(placement.get("usage_count"), bool)
            or not isinstance(review, dict)
            or review.get("final_rating") not in {"A", "B", "C"}
        ):
            return None
        content = placement.get("content")
        if not isinstance(content, dict):
            return None
        expected_content_schema = (
            "eom.assessment.item-content/3.0"
            if plan_schema_version == "mock-exam-assembly-plan/2.0"
            else "eom.assessment.item-content/2.0"
        )
        if (
            content.get("schema_ref") != expected_content_schema
            or content.get("media_type") != "application/json"
            or content.get("member_path") != "assessment-item-content.json"
            or content.get("editorial_markdown_member") != "content-team-item.md"
            or not isinstance(content.get("sha256"), str)
            or SHA256_PATTERN.fullmatch(content["sha256"]) is None
            or not isinstance(content.get("editorial_markdown_sha256"), str)
            or SHA256_PATTERN.fullmatch(content["editorial_markdown_sha256"]) is None
        ):
            return None
        if (
            plan_schema_version == "mock-exam-assembly-plan/2.0"
            and content.get("editorial_markdown_schema_ref")
            != "eom://schemas/hwpx/content-team-editorial-markdown/2.0"
        ):
            return None
        positions.append(position)
        revision_ids.append(revision_id)
    if positions != list(range(1, item_count + 1)) or len(revision_ids) != len(set(revision_ids)):
        return None
    return value


class GatewayError(RuntimeError):
    def __init__(self, *, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


class LoginResult:
    def __init__(self, *, operator: dict[str, Any], tokens: ApiTokens) -> None:
        self.operator = operator
        self.tokens = tokens


@dataclass(frozen=True)
class HwpxDownload:
    content: DownloadContent
    content_type: str
    content_disposition: str


@dataclass(frozen=True)
class ExternalItemDocumentDownload:
    content: DownloadContent
    content_type: str
    content_disposition: str
    etag: str


@dataclass(frozen=True)
class ExternalItemPreviewDownload:
    content: DownloadContent
    etag: str


@dataclass(frozen=True)
class ItemDbExcelDownload:
    content: bytes
    etag: str
    row_count: int


@dataclass(frozen=True)
class ItemMedia:
    content: bytes
    content_type: str
    etag: str


@dataclass(frozen=True)
class KakaoQuestionMedia:
    content: DownloadContent
    content_type: str
    etag: str


@dataclass(frozen=True)
class KakaoPdfDownload:
    content: DownloadContent
    etag: str


@dataclass(frozen=True)
class DocumentReviewPdfDownload:
    content: DownloadContent
    content_type: str
    content_disposition: str


@dataclass(frozen=True)
class KnowledgeAnalysisRangePage:
    values: tuple[KnowledgeAnalysisBatchRangeStatus, ...]
    next_cursor: str | None
    has_more: bool


@dataclass(frozen=True)
class ItemBankPage:
    values: tuple[ItemBankEntry, ...]
    next_cursor: str | None
    has_more: bool


@dataclass(frozen=True)
class ExternalItemDbPage:
    values: tuple[ExternalItemDbEntry, ...]
    next_cursor: str | None
    has_more: bool


@dataclass(frozen=True)
class GraphItemDbPage:
    values: tuple[GraphItemDbEntry, ...]
    next_cursor: str | None
    has_more: bool


@dataclass(frozen=True)
class RegisteredItemDbPage:
    values: tuple[
        CreativeItemDbEntry
        | AiItemDbEntry
        | MaterialItemDbEntry
        | MaterialNativeItemDbEntry
        | MaterialExternalAiItemDbEntry,
        ...,
    ]
    next_cursor: str | None
    has_more: bool


class ApplicationGateway(Protocol):
    async def kakao_photo_check(
        self, session: WebSession, value: PhotoCheckSelection
    ) -> PhotoCheckResult: ...

    async def kakao_capture_list(
        self, session: WebSession, source_binding_id: str
    ) -> CapturePage: ...

    async def kakao_capture_confirm(
        self, session: WebSession, value: CaptureConfirm, idempotency_key: str, if_match: str
    ) -> RoomMutation: ...

    async def kakao_supervised_source_list(
        self,
        session: WebSession,
        scope: SupervisedSourceScope,
    ) -> SupervisedSourcePage: ...

    async def kakao_supervised_source_adopt(
        self,
        session: WebSession,
        command: AdoptSupervisedSource,
        idempotency_key: str,
        if_match: str,
    ) -> AdoptSupervisedSourceResult: ...

    async def kakao_collection_start(
        self, session: WebSession, value: RoomCollectionStart, idempotency_key: str, if_match: str
    ) -> RoomCollectionStatus: ...

    async def kakao_collection_status(
        self,
        session: WebSession,
        source_binding_id: str,
        run_id: str,
        *,
        include_failure_reason: bool = False,
    ) -> RoomCollectionStatus | RoomCollectionStatusView: ...

    async def kakao_periodic_window(
        self, session: WebSession, source_binding_id: str
    ) -> PeriodicWindowView: ...

    async def kakao_periodic_resume(
        self, session: WebSession, command: PeriodicResume, if_match: str
    ) -> PeriodicWindowView: ...

    async def kakao_roster_auth_hold(
        self, session: WebSession, source_binding_id: str
    ) -> RosterAuthHoldView: ...

    async def kakao_roster_schedule_resume(
        self, session: WebSession, command: RosterScheduleResume
    ) -> RosterAuthHoldView: ...

    async def kakao_manual_start(
        self, session: WebSession, value: ManualStart, idempotency_key: str
    ) -> ManualMutation: ...

    async def kakao_manual_read(self, session: WebSession, lease_id: str) -> ManualSession: ...

    async def kakao_manual_window_read(
        self, session: WebSession, source_binding_id: str, window_run_id: str | None
    ) -> ManualWindowStatus: ...

    async def kakao_manual_window_attach(
        self, session: WebSession, value: ManualWindowAttach, idempotency_key: str
    ) -> ManualWindowAttached: ...

    async def kakao_manual_window_end(
        self, session: WebSession, value: ManualWindowEnd, if_match: str
    ) -> ManualWindowStatus: ...

    async def kakao_supervised_room(
        self,
        session: WebSession,
        lease_id: str,
        command: KakaoSupervisedCommand,
        idempotency_key: str | None = None,
    ) -> KakaoSupervisedView: ...

    async def kakao_manual_authorize(self, session: WebSession, lease_id: str) -> None: ...

    async def kakao_manual_command(
        self,
        session: WebSession,
        lease_id: str,
        value: ManualCommand,
        idempotency_key: str,
        if_match: str | None,
    ) -> ManualMutation: ...

    async def kakao_room_list(
        self,
        session: WebSession,
        source_binding_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
    ) -> RoomPage: ...

    async def kakao_room_read(
        self,
        session: WebSession,
        source_binding_id: str,
        room_id: str,
        *,
        mapping_revision_id: str | None = None,
    ) -> Room: ...

    async def kakao_room_command(
        self,
        session: WebSession,
        source_binding_id: str,
        room_id: str,
        value: RoomCommand,
        idempotency_key: str,
        if_match: str,
    ) -> RoomMutation: ...

    async def kakao_question_compose(
        self, session: WebSession, value: QuestionComposition, idempotency_key: str
    ) -> QuestionCompositionResult: ...

    async def kakao_question_list(
        self,
        session: WebSession,
        binding: str,
        *,
        room_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> QuestionPage: ...

    async def kakao_question_read(
        self,
        session: WebSession,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
    ) -> QuestionView: ...

    async def kakao_question_create(
        self,
        session: WebSession,
        value: QuestionCreate,
        idempotency_key: str,
    ) -> QuestionMutation: ...

    async def kakao_question_source_refresh(
        self,
        session: WebSession,
        question: str,
        value: QuestionSourceRefresh,
        idempotency_key: str,
        if_match: str,
    ) -> QuestionMutation: ...

    async def kakao_question_candidates(
        self,
        session: WebSession,
        binding: str,
        room: str,
        *,
        source_revision_id: str | None = None,
        after_ordinal: int = 0,
        limit: int = 50,
    ) -> QuestionCandidatePage: ...

    async def kakao_question_edit_context(
        self,
        session: WebSession,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
    ) -> QuestionEditContext: ...

    async def kakao_question_review(
        self,
        session: WebSession,
        binding: str,
        room: str,
        question: str,
        value: QuestionReview,
        idempotency_key: str,
        if_match: str,
    ) -> QuestionMutation: ...

    async def kakao_question_image(
        self,
        session: WebSession,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
        attachment: str,
    ) -> KakaoQuestionMedia: ...

    async def kakao_packet_create(
        self, session: WebSession, value: PacketCreate, idempotency_key: str
    ) -> PacketMutation: ...
    async def kakao_packet_list(
        self, session: WebSession, binding: str, *, limit: int = 50, cursor: str | None = None
    ) -> PacketPage: ...
    async def kakao_packet_read(
        self, session: WebSession, binding: str, packet: str, revision: str
    ) -> PacketView: ...
    async def kakao_export_create(
        self, session: WebSession, value: ExportCreate, idempotency_key: str
    ) -> ExportMutation: ...
    async def kakao_export_list(
        self, session: WebSession, binding: str, *, limit: int = 50, cursor: str | None = None
    ) -> ExportPage: ...
    async def kakao_export_read(
        self, session: WebSession, binding: str, export: str
    ) -> StudentExport: ...
    async def kakao_export_pdf(
        self, session: WebSession, binding: str, export: str, revision: str
    ) -> KakaoPdfDownload: ...

    async def kakao_concept_start(
        self, session: WebSession, value: ConceptCreate, idempotency_key: str
    ) -> ConceptStarted: ...
    async def kakao_concept_read(
        self, session: WebSession, binding: str, task: str
    ) -> ConceptView: ...
    async def kakao_concept_list(
        self, session: WebSession, binding: str, *, limit: int = 50, cursor: str | None = None
    ) -> ConceptHistory: ...
    async def kakao_concept_page(
        self, session: WebSession, binding: str, task: str, page: str
    ) -> KakaoQuestionMedia: ...
    async def kakao_study_save(
        self,
        session: WebSession,
        value: StudyCreate | StudyRevise | StudyReferenceEdit,
        idempotency_key: str,
    ) -> StudyMutation: ...
    async def kakao_study_list(
        self, session: WebSession, binding: str, *, limit: int = 30, cursor: str | None = None
    ) -> StudyPage: ...
    async def kakao_study_read(
        self, session: WebSession, binding: str, study: str, revision: str
    ) -> StudyView: ...
    async def kakao_study_references(
        self,
        session: WebSession,
        binding: str,
        study: str,
        revision: str,
        image: str | None,
    ) -> StudyReferenceList | bytes: ...
    async def kakao_study_selection(
        self, session: WebSession, binding: str, packet: str, revision: str, student: str
    ) -> StudyCreate: ...
    async def kakao_study_export_create(
        self, session: WebSession, value: StudyExportCreate, idempotency_key: str
    ) -> StudyExportMutation: ...
    async def kakao_study_export_read(
        self, session: WebSession, binding: str, export: str
    ) -> StudyExport: ...

    async def kakao_roster(
        self, session: WebSession, intent: RosterIntent, *, idempotency_key: str | None = None
    ) -> RosterOutcome: ...

    async def kakao_report(
        self, session: WebSession, intent: ReportDocumentIntent
    ) -> ReportDocumentOutcome: ...

    async def kakao_report_photo(
        self, session: WebSession, intent: ReportPhotoQuery
    ) -> KakaoQuestionMedia: ...

    async def kakao_student_list(
        self, session: WebSession, *, limit: int = 50, cursor: str | None = None
    ) -> StudentPage: ...

    async def kakao_student_create(
        self, session: WebSession, value: StudentCreate, idempotency_key: str
    ) -> StudentMutation: ...

    async def kakao_student_read(
        self, session: WebSession, student_id: str, *, display_revision_id: str | None = None
    ) -> Student: ...

    async def kakao_student_command(
        self,
        session: WebSession,
        student_id: str,
        value: StudentCommand,
        idempotency_key: str,
        if_match: str,
    ) -> StudentMutation: ...

    async def kakao_binding_list(
        self, session: WebSession, *, limit: int = 50, cursor: str | None = None
    ) -> BindingPage: ...

    async def kakao_binding_create(
        self, session: WebSession, value: BindingCreate, idempotency_key: str
    ) -> BindingMutation: ...

    async def kakao_binding_read(
        self, session: WebSession, source_binding_id: str
    ) -> SourceBinding: ...

    async def kakao_binding_command(
        self,
        session: WebSession,
        source_binding_id: str,
        value: BindingCommand,
        idempotency_key: str,
        if_match: str,
    ) -> BindingMutation: ...

    async def content_workbook_template(self, session: WebSession) -> bytes: ...

    async def content_workbook_upload(
        self,
        session: WebSession,
        *,
        original_filename: str,
        content_length: int,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> WorkbookPreview: ...

    async def content_workbook_query(
        self, session: WebSession, value: WorkbookQuery
    ) -> WorkbookPreview: ...

    async def content_workbook_commit(
        self, session: WebSession, value: WorkbookCommit, idempotency_key: str
    ) -> WorkbookImportResult: ...

    async def content_planning_lifecycle(
        self, session: WebSession, value: LifecycleAction, idempotency_key: str | None = None
    ) -> LifecycleResult: ...

    async def content_planning_delivery(
        self, session: WebSession, value: PrepareDelivery, idempotency_key: str
    ) -> PreparedDelivery: ...

    async def content_planning_write(
        self, session: WebSession, value: PlanningCommand, idempotency_key: str
    ) -> WriteResult: ...

    async def content_planning_query(
        self, session: WebSession, value: PlanningQuery
    ) -> PlanningResult: ...

    async def content_planning_print(
        self, session: WebSession, value: PrintCommand, idempotency_key: str
    ) -> PrintResult: ...

    async def material_learning_source(
        self,
        session: WebSession,
        *,
        original_filename: str,
        content_length: int,
        media_type: str,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> MaterialLearningSourceReceipt: ...

    async def create_material_learning(
        self, session: WebSession, value: MaterialLearningSubmission
    ) -> MaterialLearningAcceptance: ...

    async def external_ai_item_template(self, session: WebSession) -> bytes: ...

    async def inspect_external_ai_item(
        self,
        session: WebSession,
        *,
        kind: ExternalAiInspectionKind,
        content: AsyncIterator[bytes],
        content_length: int,
    ) -> ExternalAiSource | ExternalAiWorkbook: ...

    async def submit_external_ai_item(
        self,
        session: WebSession,
        *,
        content: AsyncIterator[bytes],
        content_length: int,
        idempotency_key: str,
    ) -> MaterialLearningAcceptance: ...

    async def prepare_native_material_exam(
        self,
        session: WebSession,
        *,
        content_length: int,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> MaterialLearningAcceptance: ...

    async def material_learning_runs(self, session: WebSession) -> MaterialLearningRuns: ...

    async def control_material_learning(
        self, session: WebSession, run_id: str, value: MaterialLearningControl
    ) -> MaterialLearningControlReply: ...

    async def retry_material_learning(
        self, session: WebSession, run_id: str, value: MaterialLearningRetry
    ) -> MaterialLearningRetryReply: ...

    async def material_learning_task(
        self, session: WebSession, run_id: str, task_id: str
    ) -> MaterialLearningTaskDetail: ...

    async def material_learning_run(
        self, session: WebSession, run_id: str, *, after_ordinal: int = 0
    ) -> MaterialLearningDetail: ...
    async def create_curated_hwpx(
        self,
        session: WebSession,
        assembly_id: str,
        value: CuratedHwpxSubmission,
        idempotency_key: str,
    ) -> CuratedHwpxView: ...

    async def read_curated_hwpx(
        self, session: WebSession, assembly_id: str, build_id: str
    ) -> CuratedHwpxView: ...

    async def latest_curated_hwpx(
        self, session: WebSession, assembly_id: str, value: CuratedHwpxSubmission
    ) -> CuratedHwpxView | None: ...

    async def download_curated_hwpx(
        self, session: WebSession, assembly_id: str, build_id: str
    ) -> HwpxDownload: ...

    async def item_db_registration_graph(
        self,
        session: WebSession,
        revision_id: str,
        manifest_sha256: str,
        *,
        source_class: Literal["APPROVED_ITEM", "PAST_EXAM"] | None = None,
        score_evidence: bool = False,
    ) -> GraphItemDbEntry | None: ...

    async def item_db_registration_source(
        self, session: WebSession, revision_id: str, manifest_sha256: str
    ) -> ExternalItemDbEntry | MaterialNativeItemMetadata | None: ...

    async def registered_item_db_entries(
        self,
        session: WebSession,
        kind: str,
        approval_state: str | None,
        filters: ExternalItemDbFilterSubmission,
        *,
        usage_state: str | None = None,
        usage_year: int | None = None,
        assigned_number: str | None = None,
    ) -> RegisteredItemDbPage: ...

    async def general_chat_knowledge_search(
        self, session: WebSession, value: ChatKnowledgeRequest
    ) -> ChatKnowledgeSelection: ...

    async def general_chat_slot(self, session: WebSession) -> ChatSlot: ...

    async def general_chat_list(self, session: WebSession, cursor: str | None) -> ChatList: ...

    async def general_chat_create(
        self, session: WebSession, value: ChatCreateSubmission
    ) -> ChatConversation: ...

    async def general_chat_get(
        self, session: WebSession, conversation_id: str, cursor: str | None
    ) -> ChatConversation: ...

    async def general_chat_submit(
        self, session: WebSession, conversation_id: str, value: ChatTurnSubmission
    ) -> ChatConversation: ...

    async def general_chat_delete(
        self, session: WebSession, conversation_id: str, value: ChatDeleteSubmission
    ) -> ChatDeletion: ...

    async def general_chat_grounded_submit(
        self, session: WebSession, conversation_id: str, value: ChatGroundedTurnSubmission
    ) -> ChatConversation: ...

    async def general_chat_grounding(
        self, session: WebSession, conversation_id: str, value: ChatGroundingSubmission
    ) -> ChatGroundingViewsV2: ...
    async def health(self) -> dict[str, str]: ...

    async def login(self, username: str, password: str) -> LoginResult: ...

    async def logout(self, session: WebSession) -> None: ...

    async def update_own_credentials(
        self, session: WebSession, value: StudioSelfCredentialUpdate
    ) -> LoginResult: ...

    async def operators(self, session: WebSession) -> tuple[StudioOperatorView, ...]: ...

    async def create_operator(
        self, session: WebSession, value: StudioOperatorCreate
    ) -> dict[str, Any]: ...

    async def assign_operator_role(
        self, session: WebSession, operator_id: str, value: StudioOperatorRoleAssignment
    ) -> dict[str, Any]: ...

    async def revoke_operator_role(
        self, session: WebSession, operator_id: str, value: StudioOperatorRoleRevocation
    ) -> dict[str, Any]: ...

    async def disable_operator(
        self, session: WebSession, operator_id: str, value: StudioOperatorReasonCommand
    ) -> dict[str, Any]: ...

    async def delete_operator(
        self, session: WebSession, operator_id: str, value: StudioOperatorReasonCommand
    ) -> dict[str, Any]: ...

    async def enable_operator(
        self, session: WebSession, operator_id: str, value: StudioOperatorVersionCommand
    ) -> dict[str, Any]: ...

    async def revoke_operator_sessions(
        self, session: WebSession, operator_id: str, value: StudioOperatorVersionCommand
    ) -> dict[str, Any]: ...

    async def accepted_intakes(self, session: WebSession) -> tuple[ContentIntakeOption, ...]: ...

    async def intake_sources(
        self, session: WebSession, intake_id: str
    ) -> tuple[ContentIntakeSourcePointer, ...]: ...

    async def curriculum_editorial_outline(
        self, session: WebSession
    ) -> CurriculumEditorialOutline: ...

    async def knowledge_map(
        self,
        session: WebSession,
        *,
        graph_snapshot_revision_id: str | None,
        snapshot_sha256: str | None,
        query: str,
        node_id: str | None,
        edge_id: str | None,
        layer: str | None = None,
    ) -> KnowledgeMapView: ...

    async def knowledge_map_item(
        self,
        session: WebSession,
        revision_id: str,
        graph_snapshot_revision_id: str,
        snapshot_sha256: str,
        manifest_sha256: str,
    ) -> GraphItemDbEntry: ...

    async def curriculum_graph_corpus_key(self, session: WebSession) -> str | None: ...

    async def start_workflow(
        self, session: WebSession, payload: dict[str, object], idempotency_key: str
    ) -> dict[str, Any]: ...

    async def create_customer_support_case(
        self,
        session: WebSession,
        value: CustomerSupportSubmission,
        *,
        inquiry_id: str,
        web_release_commit: str | None,
    ) -> dict[str, Any]: ...

    async def customer_support_cases(
        self,
        session: WebSession,
        *,
        cursor: str | None,
    ) -> tuple[tuple[CustomerSupportCaseView, ...], str | None, bool]: ...

    async def customer_support_case(
        self, session: WebSession, workflow_id: str
    ) -> CustomerSupportCaseView: ...

    async def create_pdf_document_review_upload_intent(
        self, session: WebSession, value: PdfDocumentReviewSubmission
    ) -> PdfDocumentReviewUploadIntentView: ...

    async def pdf_document_review_upload_intent(
        self, session: WebSession, upload_intent_id: str
    ) -> PdfDocumentReviewUploadIntentView: ...

    async def upload_pdf_document_review_content(
        self,
        session: WebSession,
        upload_intent_id: str,
        *,
        content_length: int,
        media_type: str,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> PdfDocumentReviewUploadIntentView: ...

    async def create_paired_document_review_set(
        self,
        session: WebSession,
        value: PairedDocumentReviewSubmission,
    ) -> DocumentReviewSetView: ...

    async def paired_document_review_set(
        self,
        session: WebSession,
        review_set_id: str,
    ) -> DocumentReviewSetView: ...

    async def upload_paired_document_review_member(
        self,
        session: WebSession,
        review_set_id: str,
        document_role: str,
        *,
        content_length: int,
        media_type: str,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> DocumentReviewSetView: ...

    async def pdf_document_reviews(
        self, session: WebSession, *, cursor: str | None
    ) -> tuple[tuple[DocumentReviewView, ...], str | None, bool]: ...

    async def pdf_document_review(
        self, session: WebSession, workflow_id: str
    ) -> DocumentReviewView: ...

    async def pdf_document_review_page_media(
        self, session: WebSession, workflow_id: str, page_number: int
    ) -> ItemMedia: ...

    async def paired_document_review_page_media(
        self,
        session: WebSession,
        workflow_id: str,
        document_role: str,
        page_number: int,
    ) -> ItemMedia: ...

    async def document_review_correction_eligibility(
        self, session: WebSession, workflow_id: str
    ) -> DocumentReviewCorrectionEligibilityView: ...

    async def apply_document_review_correction(
        self,
        session: WebSession,
        workflow_id: str,
        value: DocumentReviewCorrectionSubmission,
    ) -> DocumentReviewCorrectionView: ...

    async def document_review_correction(
        self,
        session: WebSession,
        workflow_id: str,
        correction_id: str,
    ) -> DocumentReviewCorrectionView: ...

    async def document_review_correction_download(
        self,
        session: WebSession,
        value: DocumentReviewCorrectionView,
    ) -> HwpxDownload: ...

    async def create_document_review_annotation(
        self,
        session: WebSession,
        workflow_id: str,
        value: DocumentReviewAnnotationSubmission,
    ) -> DocumentReviewAnnotationView: ...

    async def document_review_annotation(
        self,
        session: WebSession,
        workflow_id: str,
        annotation_id: str,
    ) -> DocumentReviewAnnotationView: ...

    async def document_review_annotation_download(
        self,
        session: WebSession,
        value: DocumentReviewAnnotationView,
        document_role: str,
    ) -> DocumentReviewPdfDownload: ...

    async def workflow_bundle(self, session: WebSession, workflow_id: str) -> dict[str, Any]: ...

    async def item_preview(
        self, session: WebSession, item_id: str, item_revision_id: str
    ) -> ItemPreview: ...

    async def item_material_requirement(
        self, session: WebSession, item_id: str, item_revision_id: str
    ) -> ContentTeamMaterialRequirementV2: ...

    async def item_media(
        self,
        session: WebSession,
        item_id: str,
        item_revision_id: str,
        block_id: str,
    ) -> ItemMedia: ...

    async def item_visual(
        self,
        session: WebSession,
        item_id: str,
        item_revision_id: str,
        ordinal: int,
    ) -> ItemMedia: ...

    async def recent_items(self, session: WebSession) -> tuple[RecentItemOption, ...]: ...

    async def studio_workbench_overview(self, session: WebSession) -> StudioWorkbenchOverview: ...

    async def latest_valid_hwpx_build(
        self, session: WebSession, item_revision_id: str
    ) -> HwpxBuildView | None: ...

    async def item_bank_entries(
        self,
        session: WebSession,
        *,
        curriculum_unit_key: str | None,
        administration_year: int | None,
        administration_month: int | None,
        item_number: int | None,
        cursor: str | None,
    ) -> ItemBankPage: ...

    async def graph_item_db_entries(
        self,
        session: WebSession,
        *,
        source_class: str,
        curriculum_unit_key: str | None,
        cursor: str | None,
        administration_year: int | None = None,
        administration_month: int | None = None,
        item_number: int | None = None,
        approval_state: str | None = None,
        usage_state: str | None = None,
        usage_year: int | None = None,
        item_revision_id: str | None = None,
        manifest_sha256: str | None = None,
    ) -> GraphItemDbPage: ...

    async def external_item_db_entries(
        self,
        session: WebSession,
        *,
        exact_number: str | None,
        major_unit: str | None,
        field_label: str | None,
        match_status: str | None,
        cursor: str | None,
    ) -> ExternalItemDbPage: ...

    async def external_item_db_detail(
        self, session: WebSession, source_id: str
    ) -> ExternalItemDbDetail: ...

    async def external_item_db_search(
        self, session: WebSession, filters: ExternalItemDbFilterSubmission
    ) -> ExternalItemDbPage: ...

    async def recent_variation_lists(
        self, session: WebSession, cursor: str | None
    ) -> VariationListPage: ...

    async def read_variation_list(self, session: WebSession, list_id: str) -> VariationListView: ...

    async def write_variation_list(
        self,
        session: WebSession,
        value: SupportedProductionList,
        key: str,
        *,
        target: tuple[str, str] | None = None,
    ) -> VariationListView: ...

    async def start_variation_run(
        self, session: WebSession, list_id: str, value: SupportedProductionRun, key: str
    ) -> VariationRunView: ...

    async def read_variation_run(self, session: WebSession, run_id: str) -> VariationRunView: ...

    async def latest_variation_run(self, session: WebSession, list_id: str) -> VariationRunView: ...

    async def variation_preparation(
        self, session: WebSession, list_id: str, *, if_match: str | None = None
    ) -> ItemProductionPreparationView: ...

    async def download_variation_run(self, session: WebSession, run_id: str) -> HwpxDownload: ...

    async def item_db_similarity_search(
        self,
        session: WebSession,
        value: ItemDbSimilaritySubmission,
        idempotency_key: str,
    ) -> ItemDbSimilarityResult: ...

    async def item_db_similarity_list_submit(
        self, session: WebSession, value: ItemDbSimilarityListSubmission, idempotency_key: str
    ) -> ItemDbSearchView: ...

    async def item_db_similarity_list_recent(
        self, session: WebSession, cursor: str | None
    ) -> ItemDbSearchHistory: ...

    async def item_db_similarity_list_check(
        self, session: WebSession, search_id: str, idempotency_key: str
    ) -> ItemDbSearchView: ...

    async def item_db_similarity_list_read(
        self, session: WebSession, search_id: str
    ) -> ItemDbSearchView: ...

    async def item_db_similarity_list_result(
        self, session: WebSession, search_id: str, ordinal: int
    ) -> ItemDbSearchAnchorResult: ...

    async def external_item_db_export(
        self,
        session: WebSession,
        filters: ExternalItemDbFilterSubmission,
        *,
        approval_state: str | None = None,
        usage_state: str | None = None,
        usage_year: int | None = None,
    ) -> ItemDbExcelDownload: ...

    async def save_curated_assembly(
        self, session: WebSession, draft: dict[str, object], idempotency_key: str
    ) -> CuratedAssemblySaveView: ...

    async def item_db_filter_options(self, session: WebSession) -> ItemDbFilterOptions: ...

    async def list_curated_assemblies(
        self, session: WebSession, limit: int, cursor: str | None
    ) -> CuratedAssemblyListView: ...

    async def read_curated_assembly(
        self, session: WebSession, assembly_id: str
    ) -> CuratedAssemblyReadView: ...

    async def remove_curated_assembly(
        self,
        session: WebSession,
        assembly_id: str,
        value: CuratedAssemblyRemovalSubmission,
        idempotency_key: str,
    ) -> CuratedAssemblyRemovalView: ...

    async def external_item_db_document_download(
        self, session: WebSession, source_id: str, source_revision_id: str, edition: int
    ) -> ExternalItemDocumentDownload: ...

    async def material_native_item_document_download(
        self,
        session: WebSession,
        revision_id: str,
        manifest_sha256: str,
        source_role: Literal["MAIN", "SOLUTIONS"],
    ) -> ExternalItemDocumentDownload: ...

    async def external_item_db_preview_download(
        self, session: WebSession, source_id: str, source_revision_id: str, edition: int
    ) -> ExternalItemPreviewDownload: ...

    async def external_item_db_prepare_preview(
        self, session: WebSession, source_id: str, source_revision_id: str, edition: int
    ) -> str: ...

    async def mock_exam_assembly_policy(self, session: WebSession) -> dict[str, Any]: ...

    async def educational_quality_workbench(
        self, session: WebSession, plan_id: str | None
    ) -> dict[str, Any]: ...

    async def submit_educational_quality_command(
        self,
        session: WebSession,
        value: EducationalQualityCommandSubmission,
    ) -> dict[str, Any]: ...

    async def mock_exam_assembly_plan(self, session: WebSession) -> dict[str, Any]: ...

    async def create_mock_exam_assembly(
        self, session: WebSession, value: MockExamAssemblySubmission
    ) -> dict[str, Any]: ...

    async def create_planned_mock_exam_assembly(
        self, session: WebSession, value: PlannedMockExamAssemblySubmission
    ) -> dict[str, Any]: ...

    async def create_mock_exam_hwpx_build(
        self, session: WebSession, value: MockExamHwpxBuildRequest
    ) -> dict[str, Any]: ...

    async def mock_exam_hwpx_build(
        self, session: WebSession, build_id: str
    ) -> MockExamHwpxBuildView: ...

    async def mock_exam_hwpx_download(self, session: WebSession, build_id: str) -> HwpxDownload: ...

    async def import_structured_item(
        self, session: WebSession, value: StructuredItemImportRequest
    ) -> dict[str, Any]: ...

    async def explorer(self, session: WebSession, query: ExplorerQuery) -> ExplorerResult: ...

    async def hwpx_capability(self, session: WebSession) -> HwpxCapability: ...

    async def create_hwpx_build(
        self, session: WebSession, value: HwpxBuildRequest
    ) -> dict[str, Any]: ...

    async def hwpx_build(self, session: WebSession, build_id: str) -> HwpxBuildView: ...

    async def approve_item_revision(
        self,
        session: WebSession,
        value: ItemRevisionApprovalSubmission,
    ) -> dict[str, Any]: ...

    async def hwpx_download(self, session: WebSession, build_id: str) -> HwpxDownload: ...

    async def codex_accounts(self, session: WebSession) -> tuple[dict[str, Any], ...]: ...

    async def knowledge_analysis_batches(
        self, session: WebSession
    ) -> tuple[KnowledgeAnalysisBatchStatus, ...]: ...

    async def assessment_learning_batches(
        self, session: WebSession
    ) -> tuple[AssessmentLearningBatchStatus, ...]: ...

    async def assessment_learning_corpus(
        self, session: WebSession
    ) -> AssessmentLearningCorpusStatusV2: ...

    async def assessment_learning_corpus_exams(
        self, session: WebSession
    ) -> tuple[AssessmentLearningExamStatusV2, ...]: ...

    async def assessment_learning_corpus_pages(
        self, session: WebSession, occurrence_revision_id: str
    ) -> tuple[AssessmentLearningPageStatusV2, ...]: ...

    async def assessment_learning_corpus_page_media(
        self,
        session: WebSession,
        occurrence_revision_id: str,
        page_input_id: str,
    ) -> ItemMedia: ...

    async def assessment_learning_exams(
        self, session: WebSession, batch_id: str
    ) -> tuple[AssessmentLearningExamStatus, ...]: ...

    async def assessment_learning_pages(
        self, session: WebSession, batch_id: str, occurrence_revision_id: str
    ) -> tuple[AssessmentLearningPageStatus, ...]: ...

    async def assessment_learning_items(
        self,
        session: WebSession,
        exam: AssessmentLearningExamStatus | AssessmentLearningExamStatusV2,
        *,
        item_number: int | None,
    ) -> tuple[AssessmentLearningItemStatus, ...]: ...

    async def assessment_learning_page_media(
        self,
        session: WebSession,
        batch_id: str,
        occurrence_revision_id: str,
        page_input_id: str,
    ) -> ItemMedia: ...

    async def knowledge_analysis_batch(
        self, session: WebSession, batch_id: str
    ) -> KnowledgeAnalysisBatchStatus: ...

    async def knowledge_analysis_batch_ranges(
        self, session: WebSession, batch_id: str, *, cursor: str | None
    ) -> KnowledgeAnalysisRangePage: ...

    async def codex_account_command(
        self,
        session: WebSession,
        binding_id: str,
        *,
        command_type: str,
        reason_code: str | None,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def codex_control_command(
        self, session: WebSession, command_id: str
    ) -> dict[str, Any]: ...

    async def start_codex_auth_enrollment(
        self,
        session: WebSession,
        binding_id: str,
        *,
        requested_account_label: str,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def codex_auth_enrollment(
        self, session: WebSession, enrollment_id: str
    ) -> CodexAuthEnrollmentStatusView: ...

    async def reveal_codex_auth_challenge(
        self, session: WebSession, enrollment_id: str
    ) -> CodexDeviceChallengeView: ...

    async def execution_presets(self, session: WebSession) -> tuple[dict[str, Any], ...]: ...

    async def feature_model_settings(self, session: WebSession) -> tuple[dict[str, Any], ...]: ...

    async def execution_preset(self, session: WebSession, preset_id: str) -> dict[str, Any]: ...

    async def chat_model_settings(self, session: WebSession) -> ChatModelSettingsView: ...

    async def change_chat_model_settings(
        self, session: WebSession, value: ChatModelSettingsSubmission
    ) -> dict[str, Any]: ...

    async def create_execution_preset_draft(
        self, session: WebSession, payload: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]: ...

    async def execution_preset_model_options(
        self, session: WebSession, preset_id: str
    ) -> ExecutionPresetModelOptions: ...

    async def evaluate_execution_preset(
        self,
        session: WebSession,
        draft_revision_id: str,
        *,
        base_revision_id: str,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def execution_preset_validation(
        self, session: WebSession, validation_id: str
    ) -> ExecutionPresetValidationView: ...

    async def release_execution_preset(
        self,
        session: WebSession,
        draft_revision_id: str,
        *,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def deprecate_execution_preset(
        self,
        session: WebSession,
        preset_id: str,
        *,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def close(self) -> None: ...


class ObserveClient:
    def __init__(
        self,
        *,
        base_url: str,
        timeout: float,
        access_token: str | None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )
        self._access_token = access_token
        self._authenticated = False
        self._login_lock = __import__("asyncio").Lock()

    async def health(self) -> str:
        try:
            response = await self._client.get("/observe/api/v1/health/live")
        except httpx.HTTPError:
            return "UNAVAILABLE"
        return "ACTIVE" if response.status_code == 200 else "UNAVAILABLE"

    async def get(self, path: str) -> dict[str, Any] | None:
        if self._access_token is None:
            return None
        await self._ensure_session()
        try:
            response = await self._client.get(path, headers={"Accept": "application/json"})
        except httpx.HTTPError:
            return None
        if response.status_code == 401:
            self._authenticated = False
            await self._ensure_session()
            try:
                response = await self._client.get(path, headers={"Accept": "application/json"})
            except httpx.HTTPError:
                return None
        if response.status_code != 200:
            return None
        try:
            value = response.json()
        except ValueError:
            return None
        return value if isinstance(value, dict) else None

    async def _ensure_session(self) -> None:
        if self._authenticated or self._access_token is None:
            return
        async with self._login_lock:
            if self._authenticated:
                return
            try:
                response = await self._client.post(
                    "/observe/api/v1/session",
                    json={"token": self._access_token},
                    headers={"Content-Type": "application/json"},
                )
            except httpx.HTTPError as exc:
                raise GatewayError(status=503, code="OBSERVABILITY_UNAVAILABLE") from exc
            if response.status_code != 204:
                raise GatewayError(status=503, code="OBSERVABILITY_AUTH_UNAVAILABLE")
            self._authenticated = True

    async def close(self) -> None:
        await self._client.aclose()


class HttpApplicationGateway:
    async def kakao_photo_check(
        self, session: WebSession, value: PhotoCheckSelection
    ) -> PhotoCheckResult:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/manual-captures/photo-occurrence",
            params=value.model_dump(mode="json"),
        )
        try:
            result = PhotoCheckResult.model_validate(self._data(response))
            if result.selection != value:
                raise ValueError("different capture selection")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_capture_list(self, session: WebSession, source_binding_id: str) -> CapturePage:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/manual-captures",
            params={"source_binding_id": source_binding_id},
        )
        try:
            result = CapturePage.model_validate(self._data(response))
            if result.source_binding_id != source_binding_id:
                raise ValueError("different capture scope")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_capture_confirm(
        self, session: WebSession, value: CaptureConfirm, idempotency_key: str, if_match: str
    ) -> RoomMutation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/manual-captures/confirm-room",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key, "If-Match": if_match},
        )
        try:
            result = RoomMutation.model_validate(self._data(response))
            if result.room.source_binding_id != value.source_binding_id:
                raise ValueError("different capture room")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_supervised_source_list(
        self,
        session: WebSession,
        scope: SupervisedSourceScope,
    ) -> SupervisedSourcePage:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/manual-captures/supervised-sources",
            params=scope.model_dump(mode="json"),
        )
        try:
            result = SupervisedSourcePage.model_validate(self._data(response))
            if (
                result.scope != scope
                or response.headers.get("ETag") != f'"v{result.head.resource_version}"'
            ):
                raise ValueError("different received-source scope")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_supervised_source_adopt(
        self,
        session: WebSession,
        command: AdoptSupervisedSource,
        idempotency_key: str,
        if_match: str,
    ) -> AdoptSupervisedSourceResult:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/manual-captures/supervised-sources",
            json=command.model_dump(mode="json"),
            headers={"If-Match": if_match, "Idempotency-Key": idempotency_key},
        )
        try:
            result = AdoptSupervisedSourceResult.model_validate(self._data(response))
            if (
                result.scope != command.scope
                or result.receipt.operation_id != command.pin.operation_id
                or result.receipt.resource_version != command.expected_head.resource_version + 1
                or response.headers.get("ETag") != f'"v{result.receipt.resource_version}"'
            ):
                raise ValueError("different received-source operation")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    @staticmethod
    def _kakao_periodic_result(
        data: object, source_binding_id: str, command: PeriodicResume | None = None
    ) -> PeriodicWindowView:
        try:
            view = PeriodicWindowView.model_validate(data)
            if view.source_binding_id != source_binding_id:
                raise ValueError("different collection binding")
            if command is not None:
                state = view.window
                if state is None or (state.window_key, state.state, state.resource_version) != (
                    command.window_key,
                    "OPEN",
                    command.expected_window_version + 1,
                ):
                    raise ValueError("different recovery checkpoint")
            return view
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_periodic_window(
        self, session: WebSession, source_binding_id: str
    ) -> PeriodicWindowView:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/collections/periodic/active",
            params={"source_binding_id": source_binding_id},
        )
        return self._kakao_periodic_result(self._data(response), source_binding_id)

    async def kakao_periodic_resume(
        self, session: WebSession, command: PeriodicResume, if_match: str
    ) -> PeriodicWindowView:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/collections/periodic/resume",
            headers={"If-Match": if_match, "Idempotency-Key": command.confirmation_idempotency_key},
            json=command.model_dump(mode="json"),
        )
        return self._kakao_periodic_result(self._data(response), command.source_binding_id, command)

    @staticmethod
    def _kakao_roster_hold_result(
        data: object, source_binding_id: str, failed_run_id: str | None = None
    ) -> RosterAuthHoldView:
        try:
            result = RosterAuthHoldView.model_validate(data)
            if result.source_binding_id != source_binding_id or (
                (result.accepted_at is None) != (failed_run_id is None)
            ):
                raise ValueError("wrong roster hold scope")
            if failed_run_id is not None and result.failed_roster_run_id != failed_run_id:
                raise ValueError("wrong roster recovery receipt")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_roster_auth_hold(
        self, session: WebSession, source_binding_id: str
    ) -> RosterAuthHoldView:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/collections/periodic/roster-auth",
            params={"source_binding_id": source_binding_id},
        )
        return self._kakao_roster_hold_result(self._data(response), source_binding_id)

    async def kakao_roster_schedule_resume(
        self, session: WebSession, command: RosterScheduleResume
    ) -> RosterAuthHoldView:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/collections/periodic/roster-auth",
            headers={"Idempotency-Key": command.confirmation_idempotency_key},
            json=command.model_dump(mode="json"),
        )
        return self._kakao_roster_hold_result(
            self._data(response), command.source_binding_id, command.failed_roster_run_id
        )

    async def kakao_collection_start(
        self, session: WebSession, value: RoomCollectionStart, idempotency_key: str, if_match: str
    ) -> RoomCollectionStatus:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/collections",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key, "If-Match": if_match},
        )
        return self._kakao_collection_result(
            self._data(response), value.selection.source_binding_id
        )

    async def kakao_collection_status(
        self,
        session: WebSession,
        source_binding_id: str,
        run_id: str,
        *,
        include_failure_reason: bool = False,
    ) -> RoomCollectionStatus | RoomCollectionStatusView:
        params: dict[str, str | int | float | bool | None] = {
            "source_binding_id": source_binding_id
        }
        if include_failure_reason:
            params["include_failure_reason"] = "true"
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/collections/{quote(run_id, safe='')}",
            params=params,
        )
        data = self._data(response)
        if (
            include_failure_reason
            and isinstance(data, dict)
            and data.get("schema_version") == "kakao-collection-status-view/1.0"
        ):
            try:
                view = RoomCollectionStatusView.model_validate(data)
                if (view.collection.source_binding_id, view.collection.run_id) != (
                    source_binding_id,
                    run_id,
                ):
                    raise ValueError("different collection scope")
                return view
            except ValueError as error:
                raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error
        return self._kakao_collection_result(data, source_binding_id, run_id)

    @staticmethod
    def _kakao_collection_result(
        data: object, source_binding_id: str, run_id: str | None = None
    ) -> RoomCollectionStatus:
        try:
            result = RoomCollectionStatus.model_validate(data)
            if result.source_binding_id != source_binding_id or (
                run_id is not None and result.run_id != run_id
            ):
                raise ValueError("different collection scope")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_manual_start(
        self, session: WebSession, value: ManualStart, idempotency_key: str
    ) -> ManualMutation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/manual-sessions",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
        )
        try:
            result = ManualMutation.model_validate(self._data(response))
            if (
                result.session.source_binding_id != value.source_binding_id
                or result.session.phase != "PREPARING"
                or result.session.ready
            ):
                raise ValueError("different manual start")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_manual_read(self, session: WebSession, lease_id: str) -> ManualSession:
        response = await self._authorized(
            session, "GET", f"/api/v1/kakao-archive/manual-sessions/{quote(lease_id, safe='')}"
        )
        try:
            result = ManualSession.model_validate(self._data(response))
            if result.lease_id != lease_id:
                raise ValueError("different manual lease")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_manual_window_read(
        self, session: WebSession, source_binding_id: str, window_run_id: str | None
    ) -> ManualWindowStatus:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/manual-sessions/window",
            params={
                "source_binding_id": source_binding_id,
                **({"window_run_id": window_run_id} if window_run_id is not None else {}),
            },
        )
        try:
            result = ManualWindowStatus.model_validate(self._data(response))
            if result.source_binding_id != source_binding_id or (
                window_run_id is not None and result.window_run_id != window_run_id
            ):
                raise ValueError("different manual window")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_manual_window_attach(
        self, session: WebSession, value: ManualWindowAttach, idempotency_key: str
    ) -> ManualWindowAttached:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/manual-sessions/window/attach",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
        )
        try:
            result = ManualWindowAttached.model_validate(self._data(response))
            item = result.mutation.session
            if (
                result.window_run_id != value.window_run_id
                or item.source_binding_id != value.source_binding_id
                or item.phase != "PREPARING"
                or item.resource_version != 1
                or item.ready
            ):
                raise ValueError("different manual window attachment")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_manual_window_end(
        self, session: WebSession, value: ManualWindowEnd, if_match: str
    ) -> ManualWindowStatus:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/manual-sessions/window/end",
            json=value.model_dump(mode="json"),
            headers={"If-Match": if_match},
        )
        try:
            result = ManualWindowStatus.model_validate(self._data(response))
            if (
                result.source_binding_id != value.source_binding_id
                or result.window_run_id != value.window_run_id
                or result.phase not in {"CLOSING", "CLOSED"}
            ):
                raise ValueError("different manual window closure")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_supervised_room(
        self,
        session: WebSession,
        lease_id: str,
        command: KakaoSupervisedCommand,
        idempotency_key: str | None = None,
    ) -> KakaoSupervisedView:
        path = f"/api/v1/kakao-archive/manual-sessions/{quote(lease_id, safe='')}/room-read"
        if isinstance(command, ReadSupervisedRoom):
            response = await self._authorized(
                session,
                "GET",
                path,
                params={"room_id": command.room_id, "operation_id": command.operation_id},
            )
        else:
            if idempotency_key is None:
                raise GatewayError(status=422, code="KAKAO_ARCHIVE_REQUEST_INVALID")
            response = await self._authorized(
                session,
                "POST",
                path,
                json=command.model_dump(mode="json"),
                headers={"Idempotency-Key": idempotency_key},
                timeout=36.0,
            )
        try:
            return KakaoSupervisedView.model_validate(self._data(response)).verify_scope(
                lease_id, command
            )
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_manual_authorize(self, session: WebSession, lease_id: str) -> None:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/manual-sessions/{quote(lease_id, safe='')}/authorize",
        )
        if response.status_code != 204 or response.content:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")

    async def kakao_manual_command(
        self,
        session: WebSession,
        lease_id: str,
        value: ManualCommand,
        idempotency_key: str,
        if_match: str | None,
    ) -> ManualMutation:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/kakao-archive/manual-sessions/{quote(lease_id, safe='')}/commands",
            json=value.model_dump(mode="json"),
            headers={
                "Idempotency-Key": idempotency_key,
                **({"If-Match": if_match} if if_match is not None else {}),
            },
        )
        try:
            result = ManualMutation.model_validate(self._data(response))
            item = result.session
            if item.lease_id != lease_id:
                raise ValueError("different manual lease")
            if isinstance(value, ManualRenew) and (
                item.phase != "ACTIVE" or item.grant_revision != value.expected_grant_revision + 1
            ):
                raise ValueError("different renewal")
            if isinstance(value, ManualEnd) and (
                item.phase != "STOPPING"
                or item.resource_version != value.expected_resource_version + 1
                or item.ready
            ):
                raise ValueError("different ending")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_room_list(
        self,
        session: WebSession,
        source_binding_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
    ) -> RoomPage:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/rooms",
            params={
                "source_binding_id": source_binding_id,
                "limit": limit,
                **({"cursor": cursor} if cursor else {}),
            },
        )
        try:
            result = RoomPage.model_validate(self._data(response))
            ids = [entry.room_id for entry in result.items]
            if (
                len(ids) > limit
                or ids != sorted(set(ids))
                or any(entry.source_binding_id != source_binding_id for entry in result.items)
                or any(cursor is not None and identity <= cursor for identity in ids)
                or (
                    result.next_cursor is not None
                    and (len(ids) != limit or result.next_cursor != ids[-1])
                )
            ):
                raise ValueError("different room page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_room_read(
        self,
        session: WebSession,
        source_binding_id: str,
        room_id: str,
        *,
        mapping_revision_id: str | None = None,
    ) -> Room:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/rooms/{quote(room_id, safe='')}",
            params={
                "source_binding_id": source_binding_id,
                **(
                    {"mapping_revision_id": mapping_revision_id}
                    if mapping_revision_id is not None
                    else {}
                ),
            },
        )
        try:
            result = Room.model_validate(self._data(response))
            if (
                result.source_binding_id != source_binding_id
                or result.room_id != room_id
                or (
                    mapping_revision_id is not None
                    and result.mapping.mapping_revision_id != mapping_revision_id
                )
            ):
                raise ValueError("different room revision")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_room_command(
        self,
        session: WebSession,
        source_binding_id: str,
        room_id: str,
        value: RoomCommand,
        idempotency_key: str,
        if_match: str,
    ) -> RoomMutation:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/kakao-archive/rooms/{quote(room_id, safe='')}/mapping",
            params={"source_binding_id": source_binding_id},
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key, "If-Match": if_match},
        )
        try:
            result = RoomMutation.model_validate(self._data(response))
            room, mapping = result.room, result.room.mapping
            if (
                room.source_binding_id != source_binding_id
                or room.room_id != room_id
                or room.state != "ACTIVE"
                or room.resource_version != value.expected_resource_version + 1
                or mapping.resource_version != room.resource_version
                or mapping.previous_revision_id != value.parent_revision_id
                or mapping.reason != value.reason
            ):
                raise ValueError("different room successor")
            if isinstance(value, RoomMap):
                if (
                    mapping.state != "MAPPED"
                    or mapping.student_id != value.student_id
                    or mapping.student_display_revision_id != value.student_display_revision_id
                ):
                    raise ValueError("different mapped student revision")
            elif mapping.state != "UNMAPPED" or any(
                x is not None
                for x in (
                    mapping.student_id,
                    mapping.student_display_revision_id,
                    mapping.student_display_name,
                )
            ):
                raise ValueError("different unmapped room")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_roster(
        self, session: WebSession, intent: RosterIntent, *, idempotency_key: str | None = None
    ) -> RosterOutcome:
        path = "/commands" if idempotency_key is not None else "/query"
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/roster" + path,
            json=intent.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key} if idempotency_key is not None else None,
        )
        try:
            return roster_outcome(intent, self._data(response))
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_student_list(
        self, session: WebSession, *, limit: int = 50, cursor: str | None = None
    ) -> StudentPage:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/students",
            params={"limit": limit, **({"cursor": cursor} if cursor else {})},
        )
        try:
            result = StudentPage.model_validate(self._data(response))
            ids = [entry.student_id for entry in result.items]
            if (
                len(ids) > limit
                or ids != sorted(set(ids))
                or any(cursor is not None and identity <= cursor for identity in ids)
                or (
                    result.next_cursor is not None
                    and (len(ids) != limit or result.next_cursor != ids[-1])
                )
            ):
                raise ValueError("different student page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_packet_create(
        self, session: WebSession, value: PacketCreate, idempotency_key: str
    ) -> PacketMutation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/question-packets",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=130.0,
        )
        try:
            result = PacketMutation.model_validate(self._data(response))
            p = result.packet
            if (
                any(
                    getattr(p, key) != getattr(value, key)
                    for key in (
                        "source_binding_id",
                        "title",
                        "display_start_date",
                        "display_end_date_inclusive",
                        "mode",
                        "include_replies",
                    )
                )
                or p.resource_version != 1
                or p.previous_revision_id is not None
            ):
                raise ValueError("different packet")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_packet_list(
        self, session: WebSession, binding: str, *, limit: int = 50, cursor: str | None = None
    ) -> PacketPage:
        _require_id(binding, "kakaobinding_")
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/question-packets",
            params={"source_binding_id": binding, "limit": limit, "cursor": cursor},
            timeout=130.0,
        )
        try:
            result = PacketPage.model_validate(self._data(response))
            ids = tuple(p.packet_id for p in result.items)
            if (
                len(ids) > limit
                or ids != tuple(sorted(set(ids)))
                or any(
                    p.source_binding_id != binding or (cursor is not None and p.packet_id <= cursor)
                    for p in result.items
                )
                or (
                    result.next_cursor is not None
                    and (len(ids) != limit or result.next_cursor != ids[-1])
                )
            ):
                raise ValueError("different packet page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_packet_read(
        self, session: WebSession, binding: str, packet: str, revision: str
    ) -> PacketView:
        for value, prefix in (
            (binding, "kakaobinding_"),
            (packet, "kakaopacket_"),
            (revision, "kakaopacketrev_"),
        ):
            _require_id(value, prefix)
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/question-packets/{packet}/revisions/{revision}",
            params={"source_binding_id": binding},
            timeout=130.0,
        )
        try:
            result = PacketView.model_validate(self._data(response))
            if (
                result.packet.source_binding_id,
                result.packet.packet_id,
                result.packet.packet_revision_id,
            ) != (binding, packet, revision):
                raise ValueError("different packet revision")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_study_save(
        self,
        session: WebSession,
        value: StudyCreate | StudyRevise | StudyReferenceEdit,
        idempotency_key: str,
    ) -> StudyMutation:
        payload = value.model_dump(mode="json")
        if isinstance(value, StudyReferenceEdit):
            value = value.command
        revising = isinstance(value, StudyRevise)
        path = "/api/v1/kakao-archive/studies"
        headers = {"Idempotency-Key": idempotency_key}
        if isinstance(value, StudyRevise):
            path += "/" + value.study_id
            headers["If-Match"] = f'"v{value.expected_resource_version}"'
        response = await self._authorized(
            session,
            "PATCH" if revising else "POST",
            path,
            json=payload,
            headers=headers,
            timeout=130.0,
        )
        try:
            result = StudyMutation.model_validate(self._data(response))
            study = result.study
            if any(
                getattr(study, key) != getattr(value, key)
                for key in (
                    "source_binding_id",
                    "packet_id",
                    "packet_revision_id",
                    "student_id",
                    "title",
                )
            ) or study.question_count != len(value.questions):
                raise ValueError("different study")
            if isinstance(value, StudyRevise):
                if (study.study_id, study.previous_revision_id, study.resource_version) != (
                    value.study_id,
                    value.parent_revision_id,
                    value.expected_resource_version + 1,
                ):
                    raise ValueError("different study parent")
            elif study.previous_revision_id is not None or study.resource_version != 1:
                raise ValueError("different initial study")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_concept_start(
        self, session: WebSession, value: ConceptCreate, idempotency_key: str
    ) -> ConceptStarted:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/concepts",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=130.0,
        )
        try:
            result = ConceptStarted.model_validate(self._data(response))
            if any(
                getattr(result.task, key) != getattr(value, key)
                for key in ("source_binding_id", "question_id", "question_revision_id")
            ):
                raise ValueError("different concept source")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_concept_read(self, session: WebSession, binding: str, task: str) -> ConceptView:
        _require_id(binding, "kakaobinding_")
        _require_id(task, "kakaoconcepttask_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/concepts/{task}",
            params={"source_binding_id": binding},
            timeout=130.0,
        )
        try:
            result = ConceptView.model_validate(self._data(response))
            if (result.task.source_binding_id, result.task.task_id) != (binding, task):
                raise ValueError("different concept")
            if result.blocks and (result.state != "COMPLETED" or result.result_sha256 is None):
                raise ValueError("uncompleted concept")
            if (result.state in {"COMPLETED", "NEEDS_INPUT"}) != (result.result_sha256 is not None):
                raise ValueError("concept completion pin missing or unexpected")
            for block in result.blocks:
                if any(
                    (cite.kind == "ORIGINAL_PASSAGE") != (cite.quote is not None)
                    for cite in block.citations
                ):
                    raise ValueError("unverified citation")
                if any(
                    capture.rectangle.x + capture.rectangle.width > 1
                    or capture.rectangle.y + capture.rectangle.height > 1
                    for capture in block.captures
                ):
                    raise ValueError("invalid capture bounds")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_concept_list(
        self, session: WebSession, binding: str, *, limit: int = 50, cursor: str | None = None
    ) -> ConceptHistory:
        _require_id(binding, "kakaobinding_")
        if cursor is not None:
            _require_id(cursor, "kakaoconcepttask_")
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/concepts",
            params={"source_binding_id": binding, "limit": limit, "cursor": cursor},
            timeout=130.0,
        )
        try:
            result = ConceptHistory.model_validate(self._data(response))
            ids = tuple(item.task_id for item in result.items)
            if (
                len(ids) > limit
                or ids != tuple(sorted(set(ids)))
                or any(
                    item.source_binding_id != binding
                    or (cursor is not None and item.task_id <= cursor)
                    for item in result.items
                )
                or (
                    result.next_cursor is not None
                    and (len(ids) != limit or result.next_cursor != ids[-1])
                )
            ):
                raise ValueError("different concept page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_concept_page(
        self, session: WebSession, binding: str, task: str, page: str
    ) -> KakaoQuestionMedia:
        _require_id(binding, "kakaobinding_")
        _require_id(task, "kakaoconcepttask_")
        if re.fullmatch(r"E[1-3]P[1-9][0-9]{0,4}", page) is None:
            raise GatewayError(status=422, code="KAKAO_ARCHIVE_REQUEST_INVALID")
        async with self._download(
            session,
            f"/api/v1/kakao-archive/concepts/{task}/pages/{page}",
            params={"source_binding_id": binding},
            timeout=130.0,
        ) as response:
            etag = response.headers.get("etag", "")
            if (
                response.headers.get("content-type", "").split(";", 1)[0] != "image/png"
                or response.headers.get("content-disposition") != "inline"
                or re.fullmatch(r'"sha256:[0-9a-f]{64}"', etag) is None
            ):
                raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
            content = await self._verified_download_body(
                response,
                error_code="APPLICATION_API_RESPONSE_INVALID",
                maximum_bytes=16 * 1024 * 1024,
                expected_sha256=etag[1:-1],
                prefixes=(b"\x89PNG\r\n\x1a\n",),
            )
            return KakaoQuestionMedia(content, "image/png", etag)

    async def kakao_study_list(
        self, session: WebSession, binding: str, *, limit: int = 30, cursor: str | None = None
    ) -> StudyPage:
        _require_id(binding, "kakaobinding_")
        if cursor is not None:
            _require_id(cursor, "kakaostudy_")
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/studies",
            params={"source_binding_id": binding, "limit": limit, "cursor": cursor},
            timeout=130.0,
        )
        try:
            result = StudyPage.model_validate(self._data(response))
            ids = tuple(item.study_id for item in result.items)
            if (
                len(ids) > limit
                or ids != tuple(sorted(set(ids)))
                or any(
                    item.source_binding_id != binding
                    or (cursor is not None and item.study_id <= cursor)
                    for item in result.items
                )
                or (
                    result.next_cursor is not None
                    and (len(ids) != limit or result.next_cursor != ids[-1])
                )
            ):
                raise ValueError("different study page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_study_read(
        self, session: WebSession, binding: str, study: str, revision: str
    ) -> StudyView:
        for value, prefix in (
            (binding, "kakaobinding_"),
            (study, "kakaostudy_"),
            (revision, "kakaostudyrev_"),
        ):
            _require_id(value, prefix)
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/studies/{study}/revisions/{revision}",
            params={"source_binding_id": binding},
            timeout=130.0,
        )
        try:
            result = StudyView.model_validate(self._data(response))
            if (
                result.study.source_binding_id,
                result.study.study_id,
                result.study.study_revision_id,
            ) != (binding, study, revision):
                raise ValueError("different study revision")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_study_references(
        self,
        session: WebSession,
        binding: str,
        study: str,
        revision: str,
        image: str | None,
    ) -> StudyReferenceList | bytes:
        for value, prefix in (
            (binding, "kakaobinding_"),
            (study, "kakaostudy_"),
            (revision, "kakaostudyrev_"),
        ):
            _require_id(value, prefix)
        params: dict[str, str | int | float | bool | None] = {"source_binding_id": binding}
        if image is not None:
            _require_id(image, "kakaostudyimage_")
            params["reference_image_id"] = image
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/studies/{study}/revisions/{revision}/reference-images",
            params=params,
            timeout=130.0,
        )
        try:
            raw = self._data(response)
            if image is None:
                result = StudyReferenceList.model_validate(raw)
                if (result.study_id, result.study_revision_id) == (study, revision):
                    return result
            else:
                value_image = StudyReferenceImage.model_validate(raw)
                if (
                    value_image.study_id,
                    value_image.study_revision_id,
                    value_image.reference_image_id,
                ) == (study, revision, image):
                    content = base64.b64decode(value_image.content_b64, validate=True)
                    if content.startswith(b"\x89PNG\r\n\x1a\n"):
                        return content
            raise ValueError("reference image scope differs")
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_study_selection(
        self, session: WebSession, binding: str, packet: str, revision: str, student: str
    ) -> StudyCreate:
        for value, prefix in (
            (binding, "kakaobinding_"),
            (packet, "kakaopacket_"),
            (revision, "kakaopacketrev_"),
            (student, "kakaostudent_"),
        ):
            _require_id(value, prefix)
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/question-packets/{packet}/revisions/{revision}/students/{student}/study-selection",
            params={"source_binding_id": binding},
            timeout=130.0,
        )
        try:
            result = StudyCreate.model_validate(self._data(response))
            if (
                result.source_binding_id,
                result.packet_id,
                result.packet_revision_id,
                result.student_id,
            ) != (binding, packet, revision, student):
                raise ValueError("different student study selection")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_study_export_create(
        self, session: WebSession, value: StudyExportCreate, idempotency_key: str
    ) -> StudyExportMutation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/study-exports",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=130.0,
        )
        try:
            result = StudyExportMutation.model_validate(self._data(response))
            if (
                result.result.study != value.study
                or result.result.export.source_binding_id != value.source_binding_id
            ):
                raise ValueError("different study PDF")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_study_export_read(
        self, session: WebSession, binding: str, export: str
    ) -> StudyExport:
        _require_id(binding, "kakaobinding_")
        _require_id(export, "kakaoexport_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/study-exports/{export}",
            params={"source_binding_id": binding},
            timeout=130.0,
        )
        try:
            result = StudyExport.model_validate(self._data(response))
            if (result.export.source_binding_id, result.export.export_id) != (binding, export):
                raise ValueError("different study PDF")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_export_create(
        self, session: WebSession, value: ExportCreate, idempotency_key: str
    ) -> ExportMutation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/exports",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=130.0,
        )
        try:
            result = ExportMutation.model_validate(self._data(response))
            if any(
                getattr(result.export, key) != getattr(value, key)
                for key in ("source_binding_id", "packet_id", "packet_revision_id", "student_id")
            ):
                raise ValueError("different student export")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_export_list(
        self, session: WebSession, binding: str, *, limit: int = 50, cursor: str | None = None
    ) -> ExportPage:
        _require_id(binding, "kakaobinding_")
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/exports",
            params={"source_binding_id": binding, "limit": limit, "cursor": cursor},
            timeout=130.0,
        )
        try:
            result = ExportPage.model_validate(self._data(response))
            ids = tuple(p.export_id for p in result.items)
            if (
                len(ids) > limit
                or ids != tuple(sorted(set(ids)))
                or any(
                    p.source_binding_id != binding or (cursor is not None and p.export_id <= cursor)
                    for p in result.items
                )
                or (
                    result.next_cursor is not None
                    and (len(ids) != limit or result.next_cursor != ids[-1])
                )
            ):
                raise ValueError("different export page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_export_read(
        self, session: WebSession, binding: str, export: str
    ) -> StudentExport:
        _require_id(binding, "kakaobinding_")
        _require_id(export, "kakaoexport_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/exports/{export}",
            params={"source_binding_id": binding},
            timeout=130.0,
        )
        try:
            result = StudentExport.model_validate(self._data(response))
            if (result.source_binding_id, result.export_id) != (binding, export):
                raise ValueError("different export")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_export_pdf(
        self, session: WebSession, binding: str, export: str, revision: str
    ) -> KakaoPdfDownload:
        for value, prefix in (
            (binding, "kakaobinding_"),
            (export, "kakaoexport_"),
            (revision, "kakaoexportrev_"),
        ):
            _require_id(value, prefix)
        async with self._download(
            session,
            f"/api/v1/kakao-archive/exports/{export}/file",
            params={"source_binding_id": binding, "revision_id": revision},
            timeout=130.0,
        ) as response:
            etag = response.headers.get("etag", "")
            if (
                response.headers.get("content-type", "").split(";", 1)[0] != "application/pdf"
                or response.headers.get("content-disposition")
                != f'attachment; filename="{export}.pdf"'
                or re.fullmatch(r'"sha256:[0-9a-f]{64}"', etag) is None
            ):
                raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
            content = await self._verified_download_body(
                response,
                error_code="APPLICATION_API_RESPONSE_INVALID",
                maximum_bytes=128 * 1024 * 1024,
                expected_sha256=etag[1:-1],
                prefixes=(b"%PDF-",),
            )
            return KakaoPdfDownload(content, etag)

    async def kakao_question_compose(
        self, session: WebSession, value: QuestionComposition, idempotency_key: str
    ) -> QuestionCompositionResult:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/questions/compose",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=130.0,
        )
        try:
            result = QuestionCompositionResult.model_validate(self._data(response))
            inputs = value.inputs if isinstance(value, QuestionMerge) else (value.input,)
            output_ids = {q.question_id for q in result.outputs}
            if (
                result.operation != value.operation
                or result.source_binding_id != value.source_binding_id
                or result.room_id != value.room_id
                or result.inputs != inputs
                or len(result.outputs)
                != (1 if isinstance(value, QuestionMerge) else len(value.partitions))
                or len(output_ids) != len(result.outputs)
                or len({q.question_revision_id for q in result.outputs}) != len(result.outputs)
                or output_ids.intersection(q.question_id for q in inputs)
                or any(
                    q.source_binding_id != value.source_binding_id
                    or q.room_id != value.room_id
                    or q.resource_version != 1
                    or q.previous_revision_id is not None
                    or q.review_state != "UNREVIEWED"
                    or q.student is None
                    or q.student != result.outputs[0].student
                    or q.created_at != result.outputs[0].created_at
                    for q in result.outputs
                )
            ):
                raise ValueError("different composition result")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_question_list(
        self,
        session: WebSession,
        binding: str,
        *,
        room_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> QuestionPage:
        _require_id(binding, "kakaobinding_")
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/questions",
            params={
                "source_binding_id": binding,
                "limit": limit,
                **({"room_id": room_id} if room_id else {}),
                **({"cursor": cursor} if cursor else {}),
            },
            timeout=130.0,
        )
        try:
            result = QuestionPage.model_validate(self._data(response))
            ids = tuple(item.question_id for item in result.items)
            if (
                len(ids) > limit
                or ids != tuple(sorted(set(ids)))
                or any(
                    item.source_binding_id != binding
                    or (room_id is not None and item.room_id != room_id)
                    or (cursor is not None and item.question_id <= cursor)
                    for item in result.items
                )
                or (
                    result.next_cursor is not None
                    and (len(ids) != limit or result.next_cursor != ids[-1])
                )
            ):
                raise ValueError("different question page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_question_read(
        self,
        session: WebSession,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
    ) -> QuestionView:
        for value, prefix in (
            (binding, "kakaobinding_"),
            (room, "kakaoroom_"),
            (question, "kakaoquestion_"),
            (revision, "kakaoquestionrev_"),
        ):
            if value is not None:
                _require_id(value, prefix)
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/questions/{question}/revisions/{revision}",
            params={"source_binding_id": binding, **({"room_id": room} if room else {})},
            timeout=130.0,
        )
        try:
            result = QuestionView.model_validate(self._data(response))
            q = result.question
            if (q.source_binding_id, q.question_id, q.question_revision_id) != (
                binding,
                question,
                revision,
            ) or (room is not None and q.room_id != room):
                raise ValueError("different question version")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_question_candidates(
        self,
        session: WebSession,
        binding: str,
        room: str,
        *,
        source_revision_id: str | None = None,
        after_ordinal: int = 0,
        limit: int = 50,
    ) -> QuestionCandidatePage:
        _require_id(binding, "kakaobinding_")
        _require_id(room, "kakaoroom_")
        if source_revision_id is not None:
            _require_id(source_revision_id, "kakaosourcerev_")
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/questions/candidates",
            params={
                "source_binding_id": binding,
                "room_id": room,
                "after_ordinal": after_ordinal,
                "limit": limit,
                **({"source_revision_id": source_revision_id} if source_revision_id else {}),
            },
            timeout=130.0,
        )
        try:
            result = QuestionCandidatePage.model_validate(self._data(response))
            if (result.source_binding_id, result.room_id) != (binding, room) or (
                source_revision_id is not None and result.source_revision_id != source_revision_id
            ):
                raise ValueError("different candidate source")
            if len(result.items) > limit or (
                result.items and result.items[0].candidate_ordinal != after_ordinal + 1
            ):
                raise ValueError("different candidate page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_question_edit_context(
        self,
        session: WebSession,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
    ) -> QuestionEditContext:
        for value, prefix in (
            (binding, "kakaobinding_"),
            (room, "kakaoroom_"),
            (question, "kakaoquestion_"),
            (revision, "kakaoquestionrev_"),
        ):
            if value is not None:
                _require_id(value, prefix)
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/questions/{question}/revisions/{revision}/edit-context",
            params={"source_binding_id": binding, **({"room_id": room} if room else {})},
            timeout=130.0,
        )
        try:
            result = QuestionEditContext.model_validate(self._data(response))
            if (result.source_binding_id, result.question_id, result.question_revision_id) != (
                binding,
                question,
                revision,
            ) or (room is not None and result.room_id != room):
                raise ValueError("different edit context")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_question_create(
        self,
        session: WebSession,
        value: QuestionCreate,
        idempotency_key: str,
    ) -> QuestionMutation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/questions",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=130.0,
        )
        try:
            result = QuestionMutation.model_validate(self._data(response))
            q = result.question
            if (
                (q.source_binding_id, q.room_id) != (value.source_binding_id, value.room_id)
                or q.resource_version != 1
                or q.previous_revision_id is not None
                or q.review_state != "UNREVIEWED"
            ):
                raise ValueError("different created question")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_question_source_refresh(
        self,
        session: WebSession,
        question: str,
        value: QuestionSourceRefresh,
        idempotency_key: str,
        if_match: str,
    ) -> QuestionMutation:
        _require_id(question, "kakaoquestion_")
        if question != value.question_id or if_match != f'"v{value.expected_resource_version}"':
            raise GatewayError(status=412, code="API_PRECONDITION_FAILED")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/kakao-archive/questions/{question}/refresh-source",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key, "If-Match": if_match},
            timeout=130.0,
        )
        try:
            result = QuestionMutation.model_validate(self._data(response))
            q = result.question
            if (
                q.source_binding_id,
                q.room_id,
                q.question_id,
                q.previous_revision_id,
                q.resource_version,
                q.review_state,
            ) != (
                value.source_binding_id,
                value.room_id,
                value.question_id,
                value.parent_revision_id,
                value.expected_resource_version + 1,
                "UNREVIEWED",
            ) or (
                q.student is not None
                and q.student.room_mapping_revision_id != value.expected_mapping_revision_id
            ):
                raise ValueError("different refreshed question")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_question_review(
        self,
        session: WebSession,
        binding: str,
        room: str,
        question: str,
        value: QuestionReview,
        idempotency_key: str,
        if_match: str,
    ) -> QuestionMutation:
        for identity, prefix in (
            (binding, "kakaobinding_"),
            (room, "kakaoroom_"),
            (question, "kakaoquestion_"),
        ):
            _require_id(identity, prefix)
        match = re.fullmatch(r'"v([1-9][0-9]*)"', if_match)
        if match is None:
            raise GatewayError(status=412, code="API_PRECONDITION_FAILED")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/kakao-archive/questions/{question}/review",
            params={"source_binding_id": binding, "room_id": room},
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key, "If-Match": if_match},
            timeout=130.0,
        )
        try:
            result = QuestionMutation.model_validate(self._data(response))
            q = result.question
            if (
                (q.source_binding_id, q.room_id, q.question_id) != (binding, room, question)
                or q.previous_revision_id != value.parent_revision_id
                or q.resource_version != int(match.group(1)) + 1
                or q.review_state != ("CONFIRMED" if value.action == "CONFIRM" else "EXCLUDED")
            ):
                raise ValueError("different reviewed question")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_question_image(
        self,
        session: WebSession,
        binding: str,
        room: str | None,
        question: str,
        revision: str,
        attachment: str,
    ) -> KakaoQuestionMedia:
        for identity, prefix in (
            (binding, "kakaobinding_"),
            (room, "kakaoroom_"),
            (question, "kakaoquestion_"),
            (revision, "kakaoquestionrev_"),
            (attachment, "kakaoattachment_"),
        ):
            if identity is not None:
                _require_id(identity, prefix)
        return await self._kakao_private_photo(
            session,
            f"/api/v1/kakao-archive/questions/{question}/revisions/{revision}/images/{attachment}",
            {"source_binding_id": binding, **({"room_id": room} if room else {})},
        )

    async def kakao_report(
        self, session: WebSession, intent: ReportDocumentIntent
    ) -> ReportDocumentOutcome:
        prefix = "/api/v1/kakao-archive/reports"
        if isinstance(intent, (ReportCreateIntent, ReportAdoptIntent)):
            response = await self._authorized(
                session,
                "POST",
                prefix + ("/adopt" if isinstance(intent, ReportAdoptIntent) else ""),
                json=intent.command.model_dump(mode="json"),
                headers={"Idempotency-Key": intent.idempotency_key},
                timeout=130.0,
            )
        else:
            response = await self._authorized(
                session,
                "POST",
                prefix + "/query",
                json=intent.model_dump(mode="json"),
                timeout=130.0,
            )
        try:
            outcome = parse_report_outcome(self._data(response), intent)
            if isinstance(outcome, ReportPhotoDescriptor):
                raise ValueError("unexpected report photo response")
            return outcome
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_report_photo(
        self, session: WebSession, intent: ReportPhotoQuery
    ) -> KakaoQuestionMedia:
        return await self._kakao_private_photo(
            session,
            "/api/v1/kakao-archive/reports/"
            f"{intent.batch_id}/children/{intent.child_id}/photos/{intent.photo_key}",
            {"source_binding_id": intent.source_binding_id},
        )

    async def _kakao_private_photo(
        self, session: WebSession, path: str, params: dict[str, str | int | float | bool | None]
    ) -> KakaoQuestionMedia:
        async with self._download(
            session,
            path,
            params=params,
            timeout=130.0,
        ) as response:
            media = response.headers.get("content-type", "").split(";", 1)[0]
            prefixes = {
                "image/png": (b"\x89PNG\r\n\x1a\n",),
                "image/jpeg": (b"\xff\xd8",),
                "image/webp": (b"RIFF",),
            }
            etag = response.headers.get("etag", "")
            if (
                media not in prefixes
                or response.headers.get("content-disposition") != "inline"
                or re.fullmatch(r'"sha256:[0-9a-f]{64}"', etag) is None
            ):
                raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
            content = await self._verified_download_body(
                response,
                error_code="APPLICATION_API_RESPONSE_INVALID",
                maximum_bytes=32 * 1024 * 1024,
                expected_sha256=etag[1:-1],
                prefixes=prefixes[media],
            )
            return KakaoQuestionMedia(content, media, etag)

    async def kakao_student_create(
        self, session: WebSession, value: StudentCreate, idempotency_key: str
    ) -> StudentMutation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/students",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
        )
        try:
            result = StudentMutation.model_validate(self._data(response))
            if (
                result.student.display_name != value.display_name
                or result.student.resource_version != 1
                or result.student.previous_revision_id is not None
                or result.student.state != "ACTIVE"
            ):
                raise ValueError("different student creation")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_student_read(
        self, session: WebSession, student_id: str, *, display_revision_id: str | None = None
    ) -> Student:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/students/{quote(student_id, safe='')}",
            params={"display_revision_id": display_revision_id}
            if display_revision_id is not None
            else {},
        )
        try:
            result = Student.model_validate(self._data(response))
            if result.student_id != student_id or (
                display_revision_id is not None
                and result.display_revision_id != display_revision_id
            ):
                raise ValueError("different student revision")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_student_command(
        self,
        session: WebSession,
        student_id: str,
        value: StudentCommand,
        idempotency_key: str,
        if_match: str,
    ) -> StudentMutation:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/kakao-archive/students/{quote(student_id, safe='')}/commands",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key, "If-Match": if_match},
        )
        try:
            result = StudentMutation.model_validate(self._data(response))
            student = result.student
            if (
                student.student_id != student_id
                or student.resource_version != value.expected_resource_version + 1
                or student.previous_revision_id != value.parent_revision_id
                or (isinstance(value, StudentRetire) and student.state != "RETIRED")
                or (
                    isinstance(value, StudentRename)
                    and (student.state != "ACTIVE" or student.display_name != value.display_name)
                )
            ):
                raise ValueError("different student successor")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_binding_list(
        self, session: WebSession, *, limit: int = 50, cursor: str | None = None
    ) -> BindingPage:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/kakao-archive/source-bindings",
            params={"limit": limit, **({"cursor": cursor} if cursor else {})},
        )
        try:
            result = BindingPage.model_validate(self._data(response))
            ids = [entry.source_binding_id for entry in result.items]
            if (
                len(ids) > limit
                or ids != sorted(set(ids))
                or any(cursor and identity <= cursor for identity in ids)
                or (result.next_cursor is not None and (not ids or result.next_cursor != ids[-1]))
            ):
                raise ValueError("different binding page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_binding_create(
        self, session: WebSession, value: BindingCreate, idempotency_key: str
    ) -> BindingMutation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/kakao-archive/source-bindings",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
        )
        try:
            result = BindingMutation.model_validate(self._data(response))
            if (
                result.binding.display_name != value.display_name
                or result.binding.policy_revision.policy != value.policy
                or result.binding.resource_version != 1
                or result.binding.state != "DRAFT"
            ):
                raise ValueError("different binding creation")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_binding_read(
        self, session: WebSession, source_binding_id: str
    ) -> SourceBinding:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/kakao-archive/source-bindings/{quote(source_binding_id, safe='')}",
        )
        try:
            result = SourceBinding.model_validate(self._data(response))
            if result.source_binding_id != source_binding_id:
                raise ValueError("different binding")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def kakao_binding_command(
        self,
        session: WebSession,
        source_binding_id: str,
        value: BindingCommand,
        idempotency_key: str,
        if_match: str,
    ) -> BindingMutation:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/kakao-archive/source-bindings/{quote(source_binding_id, safe='')}/commands",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key, "If-Match": if_match},
        )
        try:
            result = BindingMutation.model_validate(self._data(response))
            if (
                result.binding.source_binding_id != source_binding_id
                or result.binding.resource_version != value.expected_resource_version + 1
            ):
                raise ValueError("different binding command")
            policy = result.binding.policy_revision
            if isinstance(value, BindingRetire) and (
                result.binding.state != "RETIRED"
                or policy.policy_revision_id != value.parent_policy_revision_id
            ):
                raise ValueError("different retirement result")
            if isinstance(value, BindingUpdatePolicy) and (
                result.binding.state != "DRAFT"
                or policy.previous_revision_id != value.parent_policy_revision_id
                or policy.policy != value.policy
            ):
                raise ValueError("different policy successor")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def content_workbook_template(self, session: WebSession) -> bytes:
        response = await self._authorized(
            session, "GET", "/api/v1/content-planning/imports/template"
        )
        if (
            response.headers.get("content-type", "").split(";", 1)[0] != WORKBOOK_MEDIA_TYPE
            or not 8 <= len(response.content) <= WORKBOOK_MAX_BYTES
            or not response.content.startswith(b"PK")
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return response.content

    async def content_workbook_upload(
        self,
        session: WebSession,
        *,
        original_filename: str,
        content_length: int,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> WorkbookPreview:
        response = await self._authorized(
            session,
            "PUT",
            "/api/v1/content-planning/imports",
            params={"original_filename": original_filename},
            content=content,
            headers={
                "Content-Type": WORKBOOK_MEDIA_TYPE,
                "Content-Length": str(content_length),
                "Idempotency-Key": idempotency_key,
            },
            timeout=self._workflow_start_timeout,
        )
        try:
            result = WorkbookPreview.model_validate(self._data(response))
            if result.original_filename != original_filename or result.offset != 0:
                raise ValueError("different workbook preview")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def content_workbook_query(
        self, session: WebSession, value: WorkbookQuery
    ) -> WorkbookPreview:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/content-planning/imports/query",
            json=value.model_dump(mode="json"),
            timeout=self._workflow_start_timeout,
        )
        try:
            result = WorkbookPreview.model_validate(self._data(response))
            if (
                result.proposal != value.proposal
                or result.offset != value.offset
                or len(result.rows) > value.limit
            ):
                raise ValueError("different pinned workbook page")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def content_workbook_commit(
        self, session: WebSession, value: WorkbookCommit, idempotency_key: str
    ) -> WorkbookImportResult:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/content-planning/imports/commit",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        try:
            return WorkbookImportResult.model_validate(self._data(response))
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def content_planning_lifecycle(
        self, session: WebSession, value: LifecycleAction, idempotency_key: str | None = None
    ) -> LifecycleResult:
        changing = value.action_kind == "CHANGE_LIFECYCLE"
        if changing != (idempotency_key is not None):
            raise GatewayError(status=422, code="CONTENT_PLANNING_REQUEST_INVALID")
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/content-planning/lifecycle"
            if changing
            else "/api/v1/content-planning/lifecycle/query",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key} if idempotency_key else None,
        )
        try:
            result = LIFECYCLE_RESULT.validate_python(self._data(response))
            expected_kind = {
                "READ_LIFECYCLE": "LIFECYCLE_VIEW",
                "LIST_LIFECYCLE": "LIFECYCLE_LIST",
                "CHANGE_LIFECYCLE": "LIFECYCLE_MUTATION",
            }[value.action_kind]
            if result.result_kind != expected_kind:
                raise ValueError("different lifecycle result kind")
            if value.action_kind == "LIST_LIFECYCLE":
                if result.result_kind != "LIFECYCLE_LIST" or any(
                    row.target.target_kind != value.target_kind
                    or (
                        value.deliverable_id is not None
                        and row.deliverable_id != value.deliverable_id
                    )
                    or (
                        value.lifecycle_state != "ALL"
                        and row.lifecycle_state != value.lifecycle_state
                    )
                    for row in result.rows
                ):
                    raise ValueError("different lifecycle list scope")
                prefix = "deliverable_" if value.target_kind == "CONTENT" else "edition_"
                if result.next_id and not result.next_id.startswith(prefix):
                    raise ValueError("different lifecycle cursor")
            elif result.result_kind == "LIFECYCLE_LIST" or result.entry.target != value.target:
                raise ValueError("different lifecycle target")
            elif (
                value.action_kind == "CHANGE_LIFECYCLE"
                and result.entry.lifecycle_state != value.desired_state
            ):
                raise ValueError("different lifecycle mutation state")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def content_planning_delivery(
        self, session: WebSession, value: PrepareDelivery, idempotency_key: str
    ) -> PreparedDelivery:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/content-planning/deliveries",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        try:
            result = PreparedDelivery.model_validate(self._data(response))
            if any(
                getattr(result, name) != getattr(value, name)
                for name in (
                    "edition_id",
                    "revision_id",
                    "composition_sha256",
                )
            ):
                raise ValueError("different content delivery scope")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def content_planning_write(
        self, session: WebSession, value: PlanningCommand, idempotency_key: str
    ) -> WriteResult:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/content-planning/commands",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        try:
            result = WriteResult.model_validate(self._data(response))
            if (
                value.command_kind == "EDIT_EDITION"
                and result.composition.edition_id != value.edition_id
            ):
                raise ValueError("different content edition")
            if (
                value.command_kind == "CREATE_EDITION"
                and result.composition.deliverable_id != value.deliverable_id
            ):
                raise ValueError("different content")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def content_planning_query(
        self, session: WebSession, value: PlanningQuery
    ) -> PlanningResult:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/content-planning/query",
            json=value.model_dump(mode="json"),
        )
        try:
            result = PLANNING_RESULT.validate_python(self._data(response))
            expected_kind = {
                "LIST_CONTENTS": "CONTENTS",
                "LIST_EDITIONS": "EDITIONS",
                "READ_EDITION": "COMPOSITION",
                "READ_SECTION": "SECTION",
            }.get(value.query_kind, value.query_kind)
            if result.result_kind != expected_kind:
                raise ValueError("different content result kind")
            if value.query_kind == "READ_EDITION":
                if (
                    result.result_kind != "COMPOSITION"
                    or result.composition.edition_id != value.edition_id
                    or (
                        value.revision_id is not None
                        and result.composition.deliverable_revision_id != value.revision_id
                    )
                ):
                    raise ValueError("different pinned edition")
            elif value.query_kind == "READ_SECTION":
                if result.result_kind != "SECTION" or any(
                    getattr(result, name) != getattr(value, name)
                    for name in ("edition_id", "revision_id", "composition_sha256", "section_id")
                ):
                    raise ValueError("different pinned section")
            elif (
                value.query_kind in ("HISTORY", "PRINTS", "DELIVERIES")
                and getattr(result, "edition_id", None) != value.edition_id
            ):
                raise ValueError("different content history")
            elif value.query_kind == "LIST_EDITIONS" and (
                result.result_kind != "EDITIONS"
                or any(row.deliverable_id != value.deliverable_id for row in result.rows)
            ):
                raise ValueError("different content edition list")
            elif value.query_kind == "USAGE_SUMMARY" and (
                result.result_kind != "USAGE_SUMMARY"
                or tuple(row.target_index for row in result.rows)
                != tuple(range(len(value.targets)))
            ):
                raise ValueError("different content usage summary targets")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def content_planning_print(
        self, session: WebSession, value: PrintCommand, idempotency_key: str
    ) -> PrintResult:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/content-planning/prints",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
        )
        try:
            result = PrintResult.model_validate(self._data(response))
            if result.record.scope.edition_id != value.edition_id or (
                value.command_kind == "VOID_PRINT"
                and result.record.print_record_id != value.print_record_id
            ):
                raise ValueError("different print record")
            return result
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def material_learning_source(
        self,
        session: WebSession,
        *,
        original_filename: str,
        content_length: int,
        media_type: str,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> MaterialLearningSourceReceipt:
        response = await self._authorized(
            session,
            "PUT",
            "/api/v1/material-learning/sources",
            params={"original_filename": original_filename},
            content=content,
            headers={
                "Content-Type": media_type,
                "Content-Length": str(content_length),
                "Idempotency-Key": idempotency_key,
                "X-EOM-Rights-Confirmed": "true",
            },
            timeout=self._workflow_start_timeout,
        )
        try:
            return MaterialLearningSourceReceipt.model_validate(self._data(response))
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def create_material_learning(
        self, session: WebSession, value: MaterialLearningSubmission
    ) -> MaterialLearningAcceptance:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/material-learning",
            json=value.model_dump(mode="json", exclude={"idempotency_key"}),
            headers={"Idempotency-Key": value.idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        try:
            return MaterialLearningAcceptance.model_validate(self._data(response))
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def prepare_native_material_exam(
        self,
        session: WebSession,
        *,
        content_length: int,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> MaterialLearningAcceptance:
        # Stream the closed native-exam envelope to its existing API owner. The
        # API binds the actor and validates workbook bytes; BFF never unpacks it.
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/material-learning/native-exams",
            content=content,
            headers={
                "Content-Type": "application/vnd.eom.native-exam",
                "Content-Length": str(content_length),
                "Idempotency-Key": idempotency_key,
            },
            timeout=300.0,
        )
        try:
            return MaterialLearningAcceptance.model_validate(self._data(response))
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def external_ai_item_template(self, session: WebSession) -> bytes:
        response = await self._authorized(
            session, "GET", f"/api/v1{EXTERNAL_AI_ITEM_PATH}/template"
        )
        if (
            response.headers.get("content-type", "").split(";", 1)[0] != EXTERNAL_AI_XLSX
            or not 8 <= len(response.content) <= EXTERNAL_AI_INSPECTIONS["metadata"].maximum_bytes
            or not response.content.startswith(b"PK\x03\x04")
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return response.content

    async def inspect_external_ai_item(
        self,
        session: WebSession,
        *,
        kind: ExternalAiInspectionKind,
        content: AsyncIterator[bytes],
        content_length: int,
    ) -> ExternalAiSource | ExternalAiWorkbook:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1{EXTERNAL_AI_ITEM_PATH}/{kind}",
            content=content,
            headers={
                "Content-Type": EXTERNAL_AI_INSPECTIONS[kind].media_type,
                "Content-Length": str(content_length),
            },
        )
        try:
            model = ExternalAiWorkbook if kind == "metadata" else ExternalAiSource
            return model.model_validate(self._data(response))
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def submit_external_ai_item(
        self,
        session: WebSession,
        *,
        content: AsyncIterator[bytes],
        content_length: int,
        idempotency_key: str,
    ) -> MaterialLearningAcceptance:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1{EXTERNAL_AI_ITEM_PATH}",
            content=content,
            headers={
                "Content-Type": EXTERNAL_AI_ITEM_MEDIA,
                "Content-Length": str(content_length),
                "Idempotency-Key": idempotency_key,
            },
            timeout=300.0,
        )
        try:
            return MaterialLearningAcceptance.model_validate(self._data(response))
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def material_learning_runs(self, session: WebSession) -> MaterialLearningRuns:
        response = await self._authorized(session, "GET", "/api/v1/material-learning")
        try:
            return MaterialLearningRuns.model_validate(self._data(response))
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def material_learning_run(
        self, session: WebSession, run_id: str, *, after_ordinal: int = 0
    ) -> MaterialLearningDetail:
        _require_id(run_id, "materialrun_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/material-learning/{run_id}",
            params={"after_ordinal": after_ordinal},
        )
        try:
            reply = MaterialLearningDetail.model_validate(self._data(response))
            if reply.run.run_id != run_id:
                raise ValueError("Material learning reply identity differs")
            return reply
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def control_material_learning(
        self, session: WebSession, run_id: str, value: MaterialLearningControl
    ) -> MaterialLearningControlReply:
        _require_id(run_id, "materialrun_")
        key = f"material-control-v1:{run_id}:{value.action}:{value.expected_updated_at.isoformat()}"
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/material-learning/{run_id}/control",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": key},
        )
        try:
            reply = MaterialLearningControlReply.model_validate(self._data(response))
            if reply.run_id != run_id:
                raise ValueError("Material learning reply identity differs")
            return reply
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def retry_material_learning(
        self, session: WebSession, run_id: str, value: MaterialLearningRetry
    ) -> MaterialLearningRetryReply:
        _require_id(run_id, "materialrun_")
        key = f"material-retry-v1:{run_id}:{value.expected_updated_at.isoformat()}"
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/material-learning/{run_id}/retry",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": key},
        )
        try:
            reply = MaterialLearningRetryReply.model_validate(self._data(response))
            if reply.predecessor_run_id != run_id or reply.run_id == run_id:
                raise ValueError("Material retry identity differs")
            return reply
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    async def material_learning_task(
        self, session: WebSession, run_id: str, task_id: str
    ) -> MaterialLearningTaskDetail:
        _require_id(run_id, "materialrun_")
        _require_id(task_id, "materialtask_")
        response = await self._authorized(
            session, "GET", f"/api/v1/material-learning/{run_id}/tasks/{task_id}"
        )
        try:
            reply = MaterialLearningTaskDetail.model_validate(self._data(response))
            if reply.run_id != run_id or reply.task.task_id != task_id:
                raise ValueError("Material task identity differs")
            return reply
        except ValueError as error:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from error

    @staticmethod
    def _curated_hwpx_view(payload: object, assembly_id: str) -> CuratedHwpxView:
        try:
            view = CuratedHwpxView.model_validate(payload)
            if view.assembly_id != assembly_id:
                raise ValueError("curated build belongs to a different assembly")
            return view
        except ValueError as exc:
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_BUILD_RESPONSE_INVALID") from exc

    async def create_curated_hwpx(
        self,
        session: WebSession,
        assembly_id: str,
        value: CuratedHwpxSubmission,
        idempotency_key: str,
    ) -> CuratedHwpxView:
        _require_id(assembly_id, "assembly_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/item-db/assemblies/{assembly_id}/hwpx-builds",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=135.0,
        )
        view = self._curated_hwpx_view(self._data(response), assembly_id)
        if view.assembly_revision_id != value.assembly_revision_id:
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_BUILD_RESPONSE_INVALID")
        return view

    async def read_curated_hwpx(
        self, session: WebSession, assembly_id: str, build_id: str
    ) -> CuratedHwpxView:
        _require_id(assembly_id, "assembly_")
        _require_id(build_id, "hwpxbuild_")
        response = await self._authorized(
            session, "GET", f"/api/v1/item-db/assemblies/{assembly_id}/hwpx-builds/{build_id}"
        )
        view = self._curated_hwpx_view(self._data(response), assembly_id)
        if view.build_id != build_id:
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_BUILD_RESPONSE_INVALID")
        return view

    async def latest_curated_hwpx(
        self, session: WebSession, assembly_id: str, value: CuratedHwpxSubmission
    ) -> CuratedHwpxView | None:
        _require_id(assembly_id, "assembly_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/item-db/assemblies/{assembly_id}/hwpx-builds/latest",
            params=value.model_dump(mode="json"),
        )
        payload = response.json().get("data")
        if payload is None:
            return None
        view = self._curated_hwpx_view(payload, assembly_id)
        if view.assembly_revision_id != value.assembly_revision_id:
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_BUILD_RESPONSE_INVALID")
        return view

    async def download_curated_hwpx(
        self, session: WebSession, assembly_id: str, build_id: str
    ) -> HwpxDownload:
        _require_id(assembly_id, "assembly_")
        _require_id(build_id, "hwpxbuild_")
        async with self._download(
            session,
            f"/api/v1/item-db/assemblies/{assembly_id}/hwpx-builds/{build_id}/download",
            timeout=135.0,
        ) as response:
            if (
                response.headers.get("content-type", "").split(";", 1)[0]
                != "application/vnd.hancom.hwpx"
                or not re.fullmatch(
                    r'attachment; filename="[A-Za-z0-9_.-]+\.hwpx"',
                    response.headers.get("content-disposition", ""),
                )
                or response.headers.get("content-length") is None
            ):
                raise GatewayError(status=502, code="HWPX_DOWNLOAD_RESPONSE_INVALID")
            body = await self._verified_download_body(
                response,
                error_code="HWPX_DOWNLOAD_RESPONSE_INVALID",
                maximum_bytes=256 * 1024**2,
                expected_sha256=response.headers.get("etag", ""),
                prefixes=(b"PK\x03\x04",),
            )
            return HwpxDownload(
                body, response.headers["content-type"], response.headers["content-disposition"]
            )

    async def general_chat_knowledge_search(
        self, session: WebSession, value: ChatKnowledgeRequest
    ) -> ChatKnowledgeSelection:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/general-chat/knowledge/search",
            json=value.model_dump(mode="json"),
        )
        try:
            return ChatKnowledgeSelection.model_validate(response.json())
        except ValueError as exc:
            raise GatewayError(status=502, code="CHAT_KNOWLEDGE_RESPONSE_INVALID") from exc

    async def general_chat_slot(self, session: WebSession) -> ChatSlot:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/general-chat/slot",
            timeout=CHAT_OWNER_HTTP_TIMEOUT_SECONDS,
        )
        try:
            return ChatSlot.model_validate(response.json())
        except ValueError as exc:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID") from exc

    async def general_chat_list(self, session: WebSession, cursor: str | None) -> ChatList:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/general-chat/conversations",
            params={"cursor": cursor},
            timeout=CHAT_OWNER_HTTP_TIMEOUT_SECONDS,
        )
        try:
            return ChatList.model_validate(response.json())
        except ValueError as exc:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID") from exc

    async def general_chat_create(
        self, session: WebSession, value: ChatCreateSubmission
    ) -> ChatConversation:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/general-chat/conversations",
            json=value.model_dump(mode="json", exclude={"idempotency_key"}),
            headers={"Idempotency-Key": value.idempotency_key},
            timeout=CHAT_OWNER_HTTP_TIMEOUT_SECONDS,
        )
        try:
            return ChatConversation.model_validate(response.json())
        except ValueError as exc:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID") from exc

    async def general_chat_get(
        self, session: WebSession, conversation_id: str, cursor: str | None
    ) -> ChatConversation:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/general-chat/conversations/{conversation_id}",
            params={"cursor": cursor},
            timeout=CHAT_OWNER_HTTP_TIMEOUT_SECONDS,
        )
        try:
            return ChatConversation.model_validate(response.json())
        except ValueError as exc:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID") from exc

    async def general_chat_submit(
        self, session: WebSession, conversation_id: str, value: ChatTurnSubmission
    ) -> ChatConversation:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/general-chat/conversations/{conversation_id}/turns",
            json=value.model_dump(mode="json", exclude={"idempotency_key"}),
            headers={"Idempotency-Key": value.idempotency_key},
            timeout=CHAT_OWNER_HTTP_TIMEOUT_SECONDS,
        )
        try:
            return ChatConversation.model_validate(response.json())
        except ValueError as exc:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID") from exc

    async def general_chat_delete(
        self, session: WebSession, conversation_id: str, value: ChatDeleteSubmission
    ) -> ChatDeletion:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/general-chat/conversations/{conversation_id}/deletion",
            json=value.model_dump(mode="json", exclude={"idempotency_key"}),
            headers={"Idempotency-Key": value.idempotency_key},
            timeout=CHAT_OWNER_HTTP_TIMEOUT_SECONDS,
        )
        try:
            receipt = ChatDeletion.model_validate(response.json())
        except ValueError as exc:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID") from exc
        if receipt.conversation_id != conversation_id:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID")
        return receipt

    async def general_chat_grounded_submit(
        self, session: WebSession, conversation_id: str, value: ChatGroundedTurnSubmission
    ) -> ChatConversation:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/general-chat/conversations/{conversation_id}/grounded-turns",
            json=value.model_dump(mode="json", exclude={"idempotency_key"}),
            headers={"Idempotency-Key": value.idempotency_key},
            timeout=CHAT_OWNER_HTTP_TIMEOUT_SECONDS,
        )
        try:
            return ChatConversation.model_validate(response.json())
        except ValueError as exc:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID") from exc

    async def general_chat_grounding(
        self, session: WebSession, conversation_id: str, value: ChatGroundingSubmission
    ) -> ChatGroundingViewsV2:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/general-chat/conversations/{conversation_id}/grounding",
            json=value.model_dump(mode="json"),
            timeout=CHAT_OWNER_HTTP_TIMEOUT_SECONDS,
        )
        try:
            result = ChatGroundingViewsV2.model_validate(response.json())
            if result.conversation_id != conversation_id or {
                v.turn_id for v in result.values
            } != set(value.turn_ids):
                raise ValueError("grounding view identity differs")
            return result
        except ValueError as exc:
            raise GatewayError(status=502, code="GENERAL_CHAT_RESPONSE_INVALID") from exc

    def __init__(
        self,
        *,
        application_api_url: str,
        observability_url: str,
        timeout: float,
        observability_access_token: str | None,
        workflow_start_timeout: float = 150.0,
        reference_item_start_enabled: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        observability_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=application_api_url,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )
        self._workflow_start_timeout = workflow_start_timeout
        self._download_slots = asyncio.BoundedSemaphore(DOWNLOAD_CONCURRENCY)
        self._reference_item_start_enabled = reference_item_start_enabled
        self.observe = ObserveClient(
            base_url=observability_url,
            timeout=timeout,
            access_token=observability_access_token,
            transport=observability_transport,
        )

    async def health(self) -> dict[str, str]:
        results: dict[str, str] = {}
        for key, path in (
            ("application_api", "/api/v1/health/live"),
            ("application_api_ready", "/api/v1/health/ready"),
        ):
            try:
                response = await self._client.get(path)
            except httpx.HTTPError:
                results[key] = "UNAVAILABLE"
            else:
                results[key] = "ACTIVE" if response.status_code == 200 else "UNAVAILABLE"
        results["observability"] = await self.observe.health()
        return results

    async def login(self, username: str, password: str) -> LoginResult:
        response = await self._request(
            "POST",
            "/api/v1/auth/login",
            json={
                "username": username,
                "password": password,
                "client_name": "EOM Scientific Studio",
            },
        )
        data = self._data(response)
        tokens = _tokens(data)
        me = await self._application_request(
            "GET",
            "/api/v1/auth/account",
            headers={
                "Authorization": f"Bearer {tokens.access_token}",
                "Accept": "application/json",
            },
        )
        if me.status_code != 200:
            raise _gateway_error(me)
        operator = _operator_view(self._data(me))
        return LoginResult(operator=operator, tokens=tokens)

    async def logout(self, session: WebSession) -> None:
        try:
            await self._authorized(session, "POST", "/api/v1/auth/logout", json={})
        except GatewayError:
            return

    async def update_own_credentials(
        self, session: WebSession, value: StudioSelfCredentialUpdate
    ) -> LoginResult:
        payload = value.model_dump(mode="json", exclude_none=True)
        # Credential changes rotate the pair too. Hold the same lock as ordinary
        # refresh from the request through publication of the returned pair.
        # Calling _authorized here would try to acquire this lock again on 401.
        async with session.refresh_lock:

            async def send() -> httpx.Response:
                return await self._application_request(
                    "POST",
                    "/api/v1/auth/credentials",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {session.tokens.access_token}",
                        "Accept": "application/json",
                    },
                )

            response = await send()
            if response.status_code == 401:
                await self._refresh_locked(session)
                response = await send()
            if response.status_code >= 400:
                raise _gateway_error(response)
            data = self._data(response)
            tokens = data.get("tokens")
            operator = data.get("operator")
            if not isinstance(tokens, dict) or not isinstance(operator, dict):
                raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
            result = LoginResult(operator=_operator_view(operator), tokens=_tokens(tokens))
            session.operator = result.operator
            session.tokens = result.tokens
            return result

    async def operators(self, session: WebSession) -> tuple[StudioOperatorView, ...]:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/operators",
            params={"limit": 200},
        )
        try:
            return tuple(
                StudioOperatorView.model_validate(value) for value in self._list_data(response)
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def external_item_db_entries(
        self,
        session: WebSession,
        *,
        exact_number: str | None,
        major_unit: str | None,
        field_label: str | None,
        match_status: str | None,
        cursor: str | None,
    ) -> ExternalItemDbPage:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/item-db/external-sources",
            params={
                "exact_number": exact_number,
                "major_unit": major_unit,
                "field_label": field_label,
                "match_status": match_status,
                "limit": 50,
                "cursor": cursor,
            },
        )
        return self._external_item_db_page(response)

    async def item_db_registration_graph(
        self,
        session: WebSession,
        revision_id: str,
        manifest_sha256: str,
        *,
        source_class: Literal["APPROVED_ITEM", "PAST_EXAM"] | None = None,
        score_evidence: bool = False,
    ) -> GraphItemDbEntry | None:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/item-db/registrations/{revision_id}/graph",
            params={
                "manifest_sha256": manifest_sha256,
                "source_class": source_class,
                **({"score_evidence": "true"} if score_evidence else {}),
            },
        )
        document = self._document(response)
        try:
            value = document["data"]
            if value is None:
                return None
            candidate = GraphItemDbEntry.model_validate(value)
            same_revision = candidate.item_revision_id == revision_id
            pin_matches = (
                candidate.item_manifest_sha256 == manifest_sha256
                if same_revision
                else score_evidence and candidate.item_revision_state == "SUPERSEDED"
            )
            if not pin_matches or (
                source_class is not None and candidate.source_class != source_class
            ):
                raise ValueError("pinned Item differs")
            return candidate
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def item_db_registration_source(
        self, session: WebSession, revision_id: str, manifest_sha256: str
    ) -> ExternalItemDbEntry | MaterialNativeItemMetadata | None:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/item-db/registrations/{revision_id}/source",
            params={"manifest_sha256": manifest_sha256},
        )
        try:
            value = self._document(response)["data"]
            if value is None:
                return None
            if (
                isinstance(value, dict)
                and value.get("schema_version") == "material-imported-native-item-metadata/2.0"
            ):
                return MaterialNativeItemMetadata.model_validate(value)
            return ExternalItemDbEntry.model_validate(value)
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def registered_item_db_entries(
        self,
        session: WebSession,
        kind: str,
        approval_state: str | None,
        filters: ExternalItemDbFilterSubmission,
        *,
        usage_state: str | None = None,
        usage_year: int | None = None,
        assigned_number: str | None = None,
    ) -> RegisteredItemDbPage:
        if kind not in {"CREATIVE", "AI", "EXTERNAL", "EXTERNAL_AI"}:
            raise GatewayError(status=422, code="ITEM_DB_SOURCE_INVALID")
        if kind != "CREATIVE" and filters.conditions:
            raise GatewayError(status=422, code="ITEM_DB_FILTER_NOT_APPLICABLE")
        if assigned_number is not None and kind != "EXTERNAL_AI":
            raise GatewayError(status=422, code="ITEM_DB_FILTER_NOT_APPLICABLE")
        if kind == "CREATIVE":
            response = await self._authorized(
                session,
                "POST",
                "/api/v1/item-db/creative/search",
                params={
                    "approval_state": approval_state,
                    **(
                        {"usage_state": usage_state, "usage_year": usage_year}
                        if usage_state
                        else {}
                    ),
                },
                json=filters.model_dump(mode="json"),
            )
        else:
            response = await self._authorized(
                session,
                "GET",
                "/api/v1/item-db/materials" if kind != "AI" else "/api/v1/item-db/ai",
                params={
                    "approval_state": approval_state,
                    "limit": filters.limit,
                    "cursor": filters.cursor,
                    **(
                        {"source_class": kind, "assigned_number": assigned_number}
                        if kind in {"EXTERNAL", "EXTERNAL_AI"}
                        else {}
                    ),
                    **(
                        {"usage_state": usage_state, "usage_year": usage_year}
                        if usage_state
                        else {}
                    ),
                },
            )
        document = self._document(response)
        try:
            page = document["page"]
            if (
                not isinstance(page, dict)
                or not isinstance(document["data"], list)
                or (
                    page.get("next_cursor") is not None and not isinstance(page["next_cursor"], str)
                )
            ):
                raise ValueError("invalid page shape")
            values: tuple[
                CreativeItemDbEntry
                | AiItemDbEntry
                | MaterialItemDbEntry
                | MaterialNativeItemDbEntry
                | MaterialExternalAiItemDbEntry,
                ...,
            ]
            if kind == "CREATIVE":
                values = tuple(
                    CreativeItemDbEntry.model_validate(value) for value in document["data"]
                )
            elif kind == "EXTERNAL_AI":
                values = tuple(
                    MaterialExternalAiItemDbEntry.model_validate(value)
                    for value in document["data"]
                )
            elif kind == "EXTERNAL":
                values = tuple(
                    MaterialNativeItemDbEntry.model_validate(value)
                    if isinstance(value, dict)
                    and value.get("schema_version") == "material-item-db-entry/2.0"
                    else MaterialItemDbEntry.model_validate(value)
                    for value in document["data"]
                )
            else:
                values = tuple(AiItemDbEntry.model_validate(value) for value in document["data"])
            if not isinstance(page["has_more"], bool) or (
                page["has_more"] and not page.get("next_cursor")
            ):
                raise ValueError("invalid pagination")
            return RegisteredItemDbPage(values, page.get("next_cursor"), page["has_more"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def external_item_db_search(
        self, session: WebSession, filters: ExternalItemDbFilterSubmission
    ) -> ExternalItemDbPage:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/item-db/external-sources/search",
            json=filters.model_dump(mode="json"),
        )
        return self._external_item_db_page(response)

    async def external_item_db_export(
        self,
        session: WebSession,
        filters: ExternalItemDbFilterSubmission,
        *,
        approval_state: str | None = None,
        usage_state: str | None = None,
        usage_year: int | None = None,
    ) -> ItemDbExcelDownload:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/item-db/external-sources/export",
            params={
                "approval_state": approval_state,
                **({"usage_state": usage_state, "usage_year": usage_year} if usage_state else {}),
            },
            json=filters.model_dump(mode="json"),
            headers={"Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
        )
        digest = '"sha256:' + hashlib.sha256(response.content).hexdigest() + '"'
        row_count = response.headers.get("x-eom-row-count", "")
        if (
            response.headers.get("content-type", "").split(";", 1)[0]
            != "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            or response.headers.get("content-disposition")
            != "attachment; filename=EOM-item-database.xlsx"
            or response.headers.get("content-length") != str(len(response.content))
            or not 0 < len(response.content) <= 16 * 1024 * 1024
            or response.headers.get("etag") != digest
            or not row_count.isascii()
            or not row_count.isdecimal()
            or not 0 < int(row_count) <= 2000
            or not response.content.startswith(b"PK\x03\x04")
        ):
            raise GatewayError(status=502, code="ITEM_DB_EXPORT_RESPONSE_INVALID")
        return ItemDbExcelDownload(response.content, digest, int(row_count))

    async def item_db_filter_options(self, session: WebSession) -> ItemDbFilterOptions:
        response = await self._authorized(
            session, "GET", "/api/v1/item-db/external-sources/filter-options"
        )
        try:
            return ItemDbFilterOptions.model_validate(self._data(response))
        except (ValueError, TypeError, KeyError):
            raise GatewayError(status=502, code="ITEM_DB_FILTER_OPTIONS_INVALID") from None

    async def save_curated_assembly(
        self, session: WebSession, draft: dict[str, object], idempotency_key: str
    ) -> CuratedAssemblySaveView:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/item-db/assemblies",
            json=draft,
            headers={"Idempotency-Key": idempotency_key},
            timeout=135.0,
        )
        value = self._data(response)
        placements = value.get("placements")
        if value.get("schema_version") != "curated-document-assembly-manifest/1.0" or (
            not isinstance(placements, list)
        ):
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_RESPONSE_INVALID")
        try:
            return CuratedAssemblySaveView(
                assembly_id=value["assembly_id"],
                assembly_revision_id=value["assembly_revision_id"],
                selection_sha256=value["selection_sha256"],
                manifest_sha256=value["manifest_sha256"],
                placement_count=len(placements),
            )
        except (KeyError, ValueError) as exc:
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_RESPONSE_INVALID") from exc

    async def recent_variation_lists(
        self, session: WebSession, cursor: str | None
    ) -> VariationListPage:
        response = await self._authorized(
            session, "GET", "/api/v1/item-variation-lists", params={"cursor": cursor, "limit": 20}
        )
        try:
            document = self._document(response)
            return VariationListPage.model_validate(
                {"values": document["data"], "next_cursor": document["page"]["next_cursor"]}
            )
        except (ValueError, TypeError, KeyError) as error:
            raise GatewayError(status=502, code="ITEM_VARIATION_LIST_RESPONSE_INVALID") from error

    @classmethod
    def _variation_list_view(
        cls, response: httpx.Response, list_id: str | None = None
    ) -> VariationListView:
        try:
            result = VariationListView.model_validate(cls._data(response))
            if list_id is not None and result.list_id != list_id:
                raise ValueError("variation list response differs")
            return result
        except (ValueError, TypeError, KeyError) as error:
            raise GatewayError(status=502, code="ITEM_VARIATION_LIST_RESPONSE_INVALID") from error

    async def read_variation_list(self, session: WebSession, list_id: str) -> VariationListView:
        response = await self._authorized(session, "GET", f"/api/v1/item-variation-lists/{list_id}")
        return self._variation_list_view(response, list_id)

    async def write_variation_list(
        self,
        session: WebSession,
        value: SupportedProductionList,
        key: str,
        *,
        target: tuple[str, str] | None = None,
    ) -> VariationListView:
        path = "/api/v1/item-variation-lists"
        headers = {"Idempotency-Key": key}
        if target is not None:
            path += f"/{target[0]}"
            headers["If-Match"] = target[1]
        response = await self._authorized(
            session,
            "PUT" if target is not None else "POST",
            path,
            json=value.model_dump(mode="json"),
            headers=headers,
        )
        return self._variation_list_view(response, target[0] if target is not None else None)

    @classmethod
    def _variation_run_view(
        cls, response: httpx.Response, *, list_id: str | None = None, run_id: str | None = None
    ) -> VariationRunView:
        try:
            value = VariationRunView.model_validate(cls._data(response))
            if (list_id is not None and value.list_id != list_id) or (
                run_id is not None and value.run_id != run_id
            ):
                raise ValueError("variation run identity differs")
            return value
        except (ValueError, TypeError, KeyError) as error:
            raise GatewayError(status=502, code="ITEM_VARIATION_RUN_RESPONSE_INVALID") from error

    async def start_variation_run(
        self, session: WebSession, list_id: str, value: SupportedProductionRun, key: str
    ) -> VariationRunView:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/item-variation-lists/{list_id}/runs",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": key},
        )
        return self._variation_run_view(response, list_id=list_id)

    async def read_variation_run(self, session: WebSession, run_id: str) -> VariationRunView:
        response = await self._authorized(
            session, "GET", f"/api/v1/item-variation-lists/runs/{run_id}"
        )
        return self._variation_run_view(response, run_id=run_id)

    async def latest_variation_run(self, session: WebSession, list_id: str) -> VariationRunView:
        response = await self._authorized(
            session, "GET", f"/api/v1/item-variation-lists/{list_id}/runs/latest"
        )
        return self._variation_run_view(response, list_id=list_id)

    async def download_variation_run(self, session: WebSession, run_id: str) -> HwpxDownload:
        _require_id(run_id, "variationrun_")
        return await self._read_hwpx_download(
            session,
            f"/api/v1/item-variation-lists/runs/{run_id}/hwpx",
            maximum_bytes=256 * 1024**2,
        )

    async def variation_preparation(
        self, session: WebSession, list_id: str, *, if_match: str | None = None
    ) -> ItemProductionPreparationView:
        response = await self._authorized(
            session,
            "POST" if if_match else "GET",
            f"/api/v1/item-variation-lists/{list_id}/preparation",
            headers={"If-Match": if_match} if if_match else None,
        )
        try:
            value = ItemProductionPreparationView.model_validate(self._data(response))
            if value.list_id != list_id or (if_match and if_match != f'"v{value.list_version}"'):
                raise ValueError("preparation belongs to another list or version")
            return value
        except (ValueError, TypeError, KeyError) as error:
            raise GatewayError(status=502, code="ITEM_PRODUCTION_SETTINGS_INVALID") from error

    async def item_db_similarity_search(
        self,
        session: WebSession,
        value: ItemDbSimilaritySubmission,
        idempotency_key: str,
    ) -> ItemDbSimilarityResult:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/item-db/similarity",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=240.0,
        )
        try:
            result = ItemDbSimilarityResult.model_validate(self._data(response))
            if result.pinned_query is not None and (
                result.pinned_query.get("idempotency_key") != idempotency_key
                or result.pinned_query.get("top_k") != value.top_k
            ):
                raise ValueError("original query differs")
            return result
        except (ValueError, TypeError, KeyError):
            raise GatewayError(status=502, code="ITEM_DB_SIMILARITY_RESPONSE_INVALID") from None

    async def item_db_similarity_list_submit(
        self, session: WebSession, value: ItemDbSimilarityListSubmission, idempotency_key: str
    ) -> ItemDbSearchView:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/item-db/similarity/searches",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
            timeout=120.0,
        )
        try:
            result = ItemDbSearchView.model_validate(self._data(response))
            if result.selections != value.selections or result.top_k != value.top_k:
                raise ValueError("search intent differs")
            return result
        except (ValueError, TypeError, KeyError):
            raise GatewayError(status=502, code="ITEM_DB_SIMILARITY_RESPONSE_INVALID") from None

    async def item_db_similarity_list_recent(
        self, session: WebSession, cursor: str | None
    ) -> ItemDbSearchHistory:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/item-db/similarity/searches",
            params={"limit": 20, **({"cursor": cursor} if cursor is not None else {})},
        )
        try:
            raw = self._document(response)
            page = raw["page"]
            if page["has_more"] != (page["next_cursor"] is not None):
                raise ValueError("search page differs")
            return ItemDbSearchHistory(values=raw["data"], next_cursor=page["next_cursor"])
        except (ValueError, TypeError, KeyError):
            raise GatewayError(status=502, code="ITEM_DB_SIMILARITY_RESPONSE_INVALID") from None

    async def item_db_similarity_list_check(
        self, session: WebSession, search_id: str, idempotency_key: str
    ) -> ItemDbSearchView:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/item-db/similarity/searches/{quote(search_id, safe='')}/check",
            headers={"Idempotency-Key": idempotency_key},
            timeout=120.0,
        )
        try:
            result = ItemDbSearchView.model_validate(self._data(response))
            if result.search_id != search_id:
                raise ValueError("search identity differs")
            return result
        except (ValueError, TypeError, KeyError):
            raise GatewayError(status=502, code="ITEM_DB_SIMILARITY_RESPONSE_INVALID") from None

    async def item_db_similarity_list_read(
        self, session: WebSession, search_id: str
    ) -> ItemDbSearchView:
        response = await self._authorized(
            session, "GET", f"/api/v1/item-db/similarity/searches/{quote(search_id, safe='')}"
        )
        try:
            result = ItemDbSearchView.model_validate(self._data(response))
            if result.search_id != search_id:
                raise ValueError("search identity differs")
            return result
        except (ValueError, TypeError, KeyError):
            raise GatewayError(status=502, code="ITEM_DB_SIMILARITY_RESPONSE_INVALID") from None

    async def item_db_similarity_list_result(
        self, session: WebSession, search_id: str, ordinal: int
    ) -> ItemDbSearchAnchorResult:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/item-db/similarity/searches/{quote(search_id, safe='')}/results/{ordinal}",
            timeout=240.0,
        )
        try:
            result = ItemDbSearchAnchorResult.model_validate(self._data(response))
            if result.search_id != search_id or result.ordinal != ordinal:
                raise ValueError("search result identity differs")
            return result
        except (ValueError, TypeError, KeyError):
            raise GatewayError(status=502, code="ITEM_DB_SIMILARITY_RESPONSE_INVALID") from None

    async def list_curated_assemblies(
        self, session: WebSession, limit: int, cursor: str | None
    ) -> CuratedAssemblyListView:
        params: dict[str, str | int | float | bool | None] = {"limit": str(limit)}
        if cursor is not None:
            params["cursor"] = cursor
        response = await self._authorized(
            session, "GET", "/api/v1/item-db/assemblies/library", params=params
        )
        document = self._document(response)
        if not isinstance(document, dict):
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_RESPONSE_INVALID")
        try:
            data = document["data"]
            page = document["page"]
            if not isinstance(page, dict) or page.get("has_more") != (
                page.get("next_cursor") is not None
            ):
                raise ValueError("invalid page")
            return CuratedAssemblyListView(values=data, next_cursor=page["next_cursor"])
        except (KeyError, ValueError, TypeError) as exc:
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_RESPONSE_INVALID") from exc

    async def remove_curated_assembly(
        self,
        session: WebSession,
        assembly_id: str,
        value: CuratedAssemblyRemovalSubmission,
        idempotency_key: str,
    ) -> CuratedAssemblyRemovalView:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/item-db/assemblies/{assembly_id}/remove",
            json=value.model_dump(mode="json"),
            headers={"Idempotency-Key": idempotency_key},
        )
        try:
            result = CuratedAssemblyRemovalView.model_validate(self._data(response))
            if (
                result.assembly_id != assembly_id
                or result.assembly_revision_id != value.assembly_revision_id
                or result.manifest_sha256 != value.manifest_sha256
            ):
                raise ValueError("assembly removal receipt differs")
            return result
        except (ValueError, TypeError, KeyError):
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_RESPONSE_INVALID") from None

    async def read_curated_assembly(
        self, session: WebSession, assembly_id: str
    ) -> CuratedAssemblyReadView:
        response = await self._authorized(
            session, "GET", f"/api/v1/item-db/assemblies/{assembly_id}"
        )
        value = self._data(response)
        if value.get("assembly_id") != assembly_id or not isinstance(value.get("placements"), list):
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_RESPONSE_INVALID")
        try:
            pointers: list[CuratedAssemblySourcePointerView | CuratedAssemblyItemPointerView] = []
            for placement in value["placements"]:
                if not isinstance(placement, dict):
                    raise ValueError("invalid placement")
                names = (
                    (
                        "placement_kind",
                        "source_id",
                        "source_revision_id",
                        "observation_sha256",
                        "edition",
                        "source_format",
                        "external_number",
                    )
                    if placement.get("placement_kind") == "EXTERNAL_SOURCE_DOCUMENT"
                    else (
                        "placement_kind",
                        "item_id",
                        "item_revision_id",
                        "item_manifest_sha256",
                        "graph_snapshot_revision_id",
                        "graph_snapshot_sha256",
                    )
                )
                pointer = {name: placement[name] for name in names}
                if placement.get("placement_kind") == "EXTERNAL_SOURCE_DOCUMENT":
                    pointers.append(CuratedAssemblySourcePointerView.model_validate(pointer))
                else:
                    pointers.append(CuratedAssemblyItemPointerView.model_validate(pointer))
            return CuratedAssemblyReadView(
                assembly_id=value["assembly_id"],
                assembly_revision_id=value["assembly_revision_id"],
                selection_sha256=value["selection_sha256"],
                manifest_sha256=value["manifest_sha256"],
                placements=tuple(pointers),
            )
        except (KeyError, ValueError, TypeError) as exc:
            raise GatewayError(status=502, code="ITEM_DB_ASSEMBLY_RESPONSE_INVALID") from exc

    def _external_item_db_page(self, response: httpx.Response) -> ExternalItemDbPage:
        document = self._document(response)
        values = document.get("data") if isinstance(document, dict) else None
        page = document.get("page") if isinstance(document, dict) else None
        if (
            not isinstance(values, list)
            or not isinstance(page, dict)
            or not isinstance(page.get("has_more"), bool)
            or (page.get("next_cursor") is not None and not isinstance(page["next_cursor"], str))
            or (page["has_more"] and not page.get("next_cursor"))
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        try:
            return ExternalItemDbPage(
                values=tuple(ExternalItemDbEntry.model_validate(value) for value in values),
                next_cursor=page.get("next_cursor"),
                has_more=page["has_more"],
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def external_item_db_detail(
        self, session: WebSession, source_id: str
    ) -> ExternalItemDbDetail:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/item-db/external-sources/{source_id}",
        )
        try:
            value = ExternalItemDbDetail.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        if value.entry.source_id != source_id:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return value

    async def external_item_db_document_download(
        self, session: WebSession, source_id: str, source_revision_id: str, edition: int
    ) -> ExternalItemDocumentDownload:
        async with self._download(
            session,
            f"/api/v1/item-db/external-sources/{source_id}/editions/{edition}/download",
            params={"source_revision_id": source_revision_id},
            headers={"Accept": "application/vnd.hancom.hwp, application/vnd.hancom.hwpx"},
        ) as response:
            content_type = response.headers.get("content-type", "").split(";", 1)[0]
            disposition = response.headers.get("content-disposition", "")
            etag = response.headers.get("etag", "")
            if (
                content_type not in {"application/vnd.hancom.hwp", "application/vnd.hancom.hwpx"}
                or not disposition.startswith('attachment; filename="external-item-')
                or response.headers.get("content-length") is None
                or re.fullmatch(r'"sha256:[0-9a-f]{64}"', etag) is None
            ):
                raise GatewayError(status=502, code="EXTERNAL_ITEM_DOCUMENT_RESPONSE_INVALID")
            body = await self._verified_download_body(
                response,
                error_code="EXTERNAL_ITEM_DOCUMENT_RESPONSE_INVALID",
                maximum_bytes=100 * 1024**2,
                expected_sha256=etag[1:-1],
            )
            return ExternalItemDocumentDownload(body, content_type, disposition, etag)

    async def material_native_item_document_download(
        self,
        session: WebSession,
        revision_id: str,
        manifest_sha256: str,
        source_role: Literal["MAIN", "SOLUTIONS"],
    ) -> ExternalItemDocumentDownload:
        async with self._download(
            session,
            f"/api/v1/item-db/registrations/{revision_id}/native-document",
            params={"manifest_sha256": manifest_sha256, "source_role": source_role},
            headers={"Accept": "application/vnd.hancom.hwpx, application/hwp+zip"},
        ) as response:
            content_type = response.headers.get("content-type", "").split(";", 1)[0]
            disposition = response.headers.get("content-disposition", "")
            etag = response.headers.get("etag", "")
            expected = f'attachment; filename="eom-item-{source_role.lower()}.hwpx"'
            if (
                content_type not in {"application/vnd.hancom.hwpx", "application/hwp+zip"}
                or not disposition.startswith(expected)
                or any(char in disposition for char in "\r\n")
                or re.fullmatch(r'"sha256:[0-9a-f]{64}"', etag) is None
            ):
                raise GatewayError(status=502, code="MATERIAL_NATIVE_DOCUMENT_RESPONSE_INVALID")
            content = await self._verified_download_body(
                response,
                error_code="MATERIAL_NATIVE_DOCUMENT_RESPONSE_INVALID",
                maximum_bytes=50 * 1024 * 1024,
                expected_sha256=etag[1:-1],
            )
            return ExternalItemDocumentDownload(content, content_type, disposition, etag)

    async def external_item_db_preview_download(
        self, session: WebSession, source_id: str, source_revision_id: str, edition: int
    ) -> ExternalItemPreviewDownload:
        async with self._download(
            session,
            f"/api/v1/item-db/external-sources/{source_id}/editions/{edition}/preview.pdf",
            params={"source_revision_id": source_revision_id},
            headers={"Accept": "application/pdf"},
        ) as response:
            etag = response.headers.get("etag", "")
            if (
                response.headers.get("content-type", "").split(";", 1)[0] != "application/pdf"
                or response.headers.get("content-disposition")
                != 'inline; filename="external-item-preview.pdf"'
                or response.headers.get("content-length") is None
                or re.fullmatch(r'"sha256:[0-9a-f]{64}"', etag) is None
            ):
                raise GatewayError(status=502, code="EXTERNAL_ITEM_PREVIEW_RESPONSE_INVALID")
            body = await self._verified_download_body(
                response,
                error_code="EXTERNAL_ITEM_PREVIEW_RESPONSE_INVALID",
                maximum_bytes=256 * 1024**2,
                minimum_bytes=8,
                expected_sha256=etag[1:-1],
                prefixes=(b"%PDF-",),
            )
            return ExternalItemPreviewDownload(body, etag)

    async def external_item_db_prepare_preview(
        self, session: WebSession, source_id: str, source_revision_id: str, edition: int
    ) -> str:
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/item-db/external-sources/{source_id}/editions/{edition}/preview",
            params={"source_revision_id": source_revision_id},
            headers={"Idempotency-Key": f"external-item-preview-v1:{source_revision_id}:{edition}"},
            timeout=330.0,
        )
        try:
            payload = response.json()
            sha256 = payload["sha256"]
        except (ValueError, KeyError, TypeError) as exc:
            raise GatewayError(status=502, code="EXTERNAL_ITEM_PREVIEW_RESPONSE_INVALID") from exc
        if not isinstance(sha256, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", sha256) is None:
            raise GatewayError(status=502, code="EXTERNAL_ITEM_PREVIEW_RESPONSE_INVALID")
        return sha256

    async def create_operator(
        self, session: WebSession, value: StudioOperatorCreate
    ) -> dict[str, Any]:
        payload = value.model_dump(mode="json")
        idempotency_key = str(payload.pop("idempotency_key"))
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/operators",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        return sanitize_mapping(self._data(response))

    async def assign_operator_role(
        self, session: WebSession, operator_id: str, value: StudioOperatorRoleAssignment
    ) -> dict[str, Any]:
        _require_id(operator_id, "operator_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/operators/{operator_id}/roles/{value.role_key}",
            json={},
            headers={
                "Idempotency-Key": value.idempotency_key,
                "If-Match": f'"v{value.expected_resource_version}"',
            },
        )
        return sanitize_mapping(self._data(response))

    async def revoke_operator_role(
        self, session: WebSession, operator_id: str, value: StudioOperatorRoleRevocation
    ) -> dict[str, Any]:
        _require_id(operator_id, "operator_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/operators/{operator_id}/role-revocations",
            json={"role_key": value.role_key, "reason": value.reason},
            headers={
                "Idempotency-Key": value.idempotency_key,
                "If-Match": f'"v{value.expected_resource_version}"',
            },
        )
        return sanitize_mapping(self._data(response))

    async def disable_operator(
        self, session: WebSession, operator_id: str, value: StudioOperatorReasonCommand
    ) -> dict[str, Any]:
        _require_id(operator_id, "operator_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/operators/{operator_id}/disable",
            json={"reason": value.reason},
            headers=_operator_command_headers(value),
        )
        return sanitize_mapping(self._data(response))

    async def delete_operator(
        self, session: WebSession, operator_id: str, value: StudioOperatorReasonCommand
    ) -> dict[str, Any]:
        _require_id(operator_id, "operator_")
        response = await self._authorized(
            session,
            "DELETE",
            f"/api/v1/operators/{operator_id}",
            json={"reason": value.reason},
            headers=_operator_command_headers(value),
        )
        return sanitize_mapping(self._data(response))

    async def enable_operator(
        self, session: WebSession, operator_id: str, value: StudioOperatorVersionCommand
    ) -> dict[str, Any]:
        _require_id(operator_id, "operator_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/operators/{operator_id}/enable",
            json={},
            headers=_operator_command_headers(value),
        )
        return sanitize_mapping(self._data(response))

    async def revoke_operator_sessions(
        self, session: WebSession, operator_id: str, value: StudioOperatorVersionCommand
    ) -> dict[str, Any]:
        _require_id(operator_id, "operator_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/operators/{operator_id}/revoke-sessions",
            json={},
            headers=_operator_command_headers(value),
        )
        return sanitize_mapping(self._data(response))

    async def accepted_intakes(self, session: WebSession) -> tuple[ContentIntakeOption, ...]:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/content-intakes",
            params={"state": "ACCEPTED", "limit": 100},
        )
        values = self._list_data(response)
        try:
            return tuple(
                ContentIntakeOption.model_validate(
                    {
                        "intake_batch_id": value["intake_batch_id"],
                        "batch_name": value["batch_name"],
                        "state": value["state"],
                        "purpose": value["purpose"],
                        "updated_at": value["updated_at"],
                    }
                )
                for value in values
            )
        except (KeyError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def intake_sources(
        self, session: WebSession, intake_id: str
    ) -> tuple[ContentIntakeSourcePointer, ...]:
        _require_id(intake_id, "intake_")
        response = await self._authorized(session, "GET", f"/api/v1/content-intakes/{intake_id}")
        detail = self._data(response)
        sources = detail.get("source_files")
        if not isinstance(sources, list):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        try:
            return tuple(
                ContentIntakeSourcePointer.model_validate(
                    {
                        "source_file_id": source["source_file_id"],
                        "filename": source["filename"],
                        "artifact_id": source["artifact"]["artifact_id"],
                        "artifact_revision_id": source["artifact"]["artifact_revision_id"],
                        "artifact_member": source["artifact"]["artifact_member"],
                        "sha256": source["sha256"],
                        "media_type": source["media_type"],
                    }
                )
                for source in sources
                if isinstance(source, dict)
                and isinstance(source.get("artifact"), dict)
                and source.get("media_type") in {"image/png", "image/jpeg"}
            )
        except (KeyError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def knowledge_map(
        self,
        session: WebSession,
        *,
        graph_snapshot_revision_id: str | None,
        snapshot_sha256: str | None,
        query: str,
        node_id: str | None,
        edge_id: str | None,
        layer: str | None = None,
    ) -> KnowledgeMapView:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/knowledge-map",
            params={
                "graph_snapshot_revision_id": graph_snapshot_revision_id,
                "snapshot_sha256": snapshot_sha256,
                "query": query,
                "node_id": node_id,
                "edge_id": edge_id,
                "layer": layer,
            },
        )
        try:
            return KnowledgeMapView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def knowledge_map_item(
        self,
        session: WebSession,
        revision_id: str,
        graph_snapshot_revision_id: str,
        snapshot_sha256: str,
        manifest_sha256: str,
    ) -> GraphItemDbEntry:
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/knowledge-map/items/{revision_id}",
            params={
                "graph_snapshot_revision_id": graph_snapshot_revision_id,
                "snapshot_sha256": snapshot_sha256,
                "manifest_sha256": manifest_sha256,
            },
        )
        try:
            return GraphItemDbEntry.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def curriculum_editorial_outline(self, session: WebSession) -> CurriculumEditorialOutline:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/curriculum/integrated-science-editorial-outline",
        )
        value = self._data(response)
        units = value.get("units")
        if not isinstance(units, list):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        graph_mapping_status = "RESERVED_CANDIDATES_NOT_PUBLICATION_PROOF"
        graph_grounding_available = False
        try:
            capability_response = await self._authorized(
                session,
                "GET",
                "/api/v1/curriculum/integrated-science-graph-capability",
            )
            capability = self._data(capability_response)
            if (
                _verified_curriculum_graph_corpus_key(capability) is not None
                and capability.get("outline_key") == value.get("outline_key")
                and capability.get("outline_revision") == value.get("outline_revision")
            ):
                graph_mapping_status = "PUBLISHED_CURRICULUM_GRAPH_VERIFIED"
                graph_grounding_available = True
        except GatewayError:
            pass
        try:
            return CurriculumEditorialOutline.model_validate(
                {
                    "schema_version": "curriculum-editorial-outline-view/1.0",
                    "outline_key": value["outline_key"],
                    "outline_revision": value["outline_revision"],
                    "subject_key": value["subject_key"],
                    "subject_label": value["subject_label"],
                    "graph_mapping_status": graph_mapping_status,
                    "graph_grounding_available": graph_grounding_available,
                    "supported_product_levels": value["supported_product_levels"],
                    "unsupported_product_levels": value["unsupported_product_levels"],
                    "units": [
                        {
                            "key": unit["key"],
                            "level": unit["level"],
                            "code": unit["code"],
                            "label": unit["label"],
                            "parent_key": unit["parent_key"],
                            "ordinal": unit["ordinal"],
                        }
                        for unit in units
                        if isinstance(unit, dict)
                    ],
                }
            )
        except (KeyError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def curriculum_graph_corpus_key(self, session: WebSession) -> str | None:
        """Return the fresh API-owned corpus identity only while Graph grounding is READY."""

        try:
            response = await self._authorized(
                session,
                "GET",
                "/api/v1/curriculum/integrated-science-graph-capability",
            )
            capability = self._data(response)
        except GatewayError as exc:
            if exc.status in {404, 409, 503}:
                return None
            raise
        return _verified_curriculum_graph_corpus_key(capability)

    async def start_workflow(
        self, session: WebSession, payload: dict[str, object], idempotency_key: str
    ) -> dict[str, Any]:
        retrieval = payload.get("educational_retrieval")
        reference = (
            self._reference_item_start_enabled
            and isinstance(retrieval, dict)
            and (
                retrieval.get("schema_version")
                in {
                    "educational-retrieval-requirement/2.0",
                    "educational-retrieval-requirement/3.0",
                }
                or (
                    retrieval.get("schema_version") == "educational-retrieval-requirement/1.0"
                    and payload.get("definition_key") == "generic-item-development"
                    and payload.get("definition_version") == "1.16.0"
                )
            )
        )
        if reference:
            return await self._start_reference_workflow(session, payload, idempotency_key)
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/workflows",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        return sanitize_mapping(self._data(response))

    async def _start_reference_workflow(
        self, session: WebSession, payload: dict[str, object], idempotency_key: str
    ) -> dict[str, Any]:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/workflows/reference-starts",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        try:
            value = parse_reference_item_start_reply(self._data(response))
            if value.status == "PENDING":
                return value.model_dump(mode="json")
            assert value.command is not None
            return value.command.model_dump(mode="json")
        except ValueError:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from None

    async def create_customer_support_case(
        self,
        session: WebSession,
        value: CustomerSupportSubmission,
        *,
        inquiry_id: str,
        web_release_commit: str | None,
    ) -> dict[str, Any]:
        payload = value.model_dump(
            mode="json",
            exclude={"idempotency_key"},
            exclude_none=True,
        )
        payload.update(
            {
                "locale": "ko-KR",
                "inquiry_id": inquiry_id,
                "web_release_commit": web_release_commit,
            }
        )
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/customer-support/cases",
            json=payload,
            headers={"Idempotency-Key": value.idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        return sanitize_mapping(self._data(response))

    async def customer_support_cases(
        self,
        session: WebSession,
        *,
        cursor: str | None,
    ) -> tuple[tuple[CustomerSupportCaseView, ...], str | None, bool]:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/customer-support/cases",
            params={"limit": 25, "cursor": cursor},
        )
        document = self._document(response)
        values = document.get("data")
        page = document.get("page")
        if (
            not isinstance(values, list)
            or not isinstance(page, dict)
            or not isinstance(page.get("has_more"), bool)
            or (page.get("next_cursor") is not None and not isinstance(page["next_cursor"], str))
            or (page["has_more"] and not page.get("next_cursor"))
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        try:
            cases = tuple(CustomerSupportCaseView.model_validate(value) for value in values)
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        return cases, page.get("next_cursor"), page["has_more"]

    async def customer_support_case(
        self, session: WebSession, workflow_id: str
    ) -> CustomerSupportCaseView:
        _require_id(workflow_id, "workflow_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/customer-support/cases/{workflow_id}",
        )
        try:
            return CustomerSupportCaseView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def create_pdf_document_review_upload_intent(
        self, session: WebSession, value: PdfDocumentReviewSubmission
    ) -> PdfDocumentReviewUploadIntentView:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/pdf-document-reviews/upload-intents-v2",
            json=value.model_dump(mode="json", exclude={"idempotency_key"}, exclude_none=True),
            headers={"Idempotency-Key": value.idempotency_key},
        )
        command = self._data(response)
        upload_intent_id = command.get("resource_id")
        if (
            command.get("resource_type") != "document_review_upload_intent"
            or not isinstance(upload_intent_id, str)
            or re.fullmatch(r"pdfreviewintent_[0-9a-f]{32}", upload_intent_id) is None
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return await self.pdf_document_review_upload_intent(session, upload_intent_id)

    async def pdf_document_review_upload_intent(
        self, session: WebSession, upload_intent_id: str
    ) -> PdfDocumentReviewUploadIntentView:
        _require_id(upload_intent_id, "pdfreviewintent_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/pdf-document-reviews/upload-intents-v2/{upload_intent_id}",
        )
        try:
            value = PdfDocumentReviewUploadIntentView.model_validate(self._data(response))
            if value.upload_intent_id != upload_intent_id:
                raise ValueError("upload intent identity differs")
            return value
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def upload_pdf_document_review_content(
        self,
        session: WebSession,
        upload_intent_id: str,
        *,
        content_length: int,
        media_type: str,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> PdfDocumentReviewUploadIntentView:
        _require_id(upload_intent_id, "pdfreviewintent_")
        if not 8 <= content_length <= 256 * 1024 * 1024:
            raise GatewayError(status=422, code="PDF_DOCUMENT_REVIEW_UPLOAD_LENGTH_INVALID")
        try:
            response = await self._authorized(
                session,
                "PUT",
                f"/api/v1/pdf-document-reviews/upload-intents/{upload_intent_id}/content",
                content=content,
                headers={
                    "Content-Type": media_type,
                    "Content-Length": str(content_length),
                    "Idempotency-Key": idempotency_key,
                },
                timeout=self._workflow_start_timeout,
            )
        except GatewayError as error:
            if error.code != "APPLICATION_API_UNAVAILABLE" or error.status != 503:
                raise
            try:
                retained = await self.pdf_document_review_upload_intent(session, upload_intent_id)
            except GatewayError as observation_error:
                if observation_error.status in {401, 403}:
                    raise
                raise error from None
            if retained.state in {"PROCESSING", "STARTED"}:
                return retained
            raise
        command = self._data(response)
        if (
            command.get("resource_type") != "pdf_document_review"
            or command.get("status") != "ACCEPTED"
            or not isinstance(command.get("resource_id"), str)
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        intent = await self.pdf_document_review_upload_intent(session, upload_intent_id)
        if intent.state != "STARTED" or intent.workflow_id != command["resource_id"]:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return intent

    async def create_paired_document_review_set(
        self,
        session: WebSession,
        value: PairedDocumentReviewSubmission,
    ) -> DocumentReviewSetView:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/pdf-document-reviews/sets",
            json=value.model_dump(mode="json", exclude={"idempotency_key"}, exclude_none=True),
            headers={"Idempotency-Key": value.idempotency_key},
        )
        command = self._data(response)
        review_set_id = command.get("resource_id")
        if (
            command.get("resource_type") != "paired_document_review_set"
            or command.get("status") != "COMPLETED"
            or not isinstance(review_set_id, str)
            or re.fullmatch(r"docreviewset_[0-9a-f]{32}", review_set_id) is None
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return await self.paired_document_review_set(session, review_set_id)

    async def paired_document_review_set(
        self,
        session: WebSession,
        review_set_id: str,
    ) -> DocumentReviewSetView:
        _require_id(review_set_id, "docreviewset_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/pdf-document-reviews/sets/{review_set_id}",
        )
        try:
            value = DocumentReviewSetView.model_validate(self._data(response))
            if value.review_set_id != review_set_id:
                raise ValueError("review set identity differs")
            return value
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def upload_paired_document_review_member(
        self,
        session: WebSession,
        review_set_id: str,
        document_role: str,
        *,
        content_length: int,
        media_type: str,
        content: AsyncIterator[bytes],
        idempotency_key: str,
    ) -> DocumentReviewSetView:
        _require_id(review_set_id, "docreviewset_")
        if document_role not in {"QUESTION", "SOLUTION"}:
            raise GatewayError(status=422, code="PAIRED_DOCUMENT_REVIEW_ROLE_INVALID")
        if not 8 <= content_length <= 256 * 1024 * 1024:
            raise GatewayError(status=422, code="PDF_DOCUMENT_REVIEW_UPLOAD_LENGTH_INVALID")
        try:
            response = await self._authorized(
                session,
                "PUT",
                (
                    f"/api/v1/pdf-document-reviews/sets/{review_set_id}/documents/"
                    f"{document_role}/content"
                ),
                content=content,
                headers={
                    "Content-Type": media_type,
                    "Content-Length": str(content_length),
                    "Idempotency-Key": idempotency_key,
                },
                timeout=self._workflow_start_timeout,
            )
        except GatewayError as error:
            if error.code != "APPLICATION_API_UNAVAILABLE" or error.status != 503:
                raise
            try:
                retained = await self.paired_document_review_set(session, review_set_id)
            except GatewayError as observation_error:
                if observation_error.status in {401, 403}:
                    raise
                raise error from None
            member = next((row for row in retained.documents if row.role == document_role), None)
            if retained.state == "STARTED" or (
                member is not None and member.state in {"PROCESSING", "COMMITTED"}
            ):
                return retained
            raise
        command = self._data(response)
        resource_type = command.get("resource_type")
        resource_id = command.get("resource_id")
        valid_set_result = (
            resource_type == "paired_document_review_set"
            and command.get("status") == "COMPLETED"
            and resource_id == review_set_id
        )
        valid_workflow_result = (
            resource_type == "pdf_document_review"
            and command.get("status") == "ACCEPTED"
            and isinstance(resource_id, str)
            and re.fullmatch(r"workflow_[0-9a-f]{32}", resource_id) is not None
        )
        if not valid_set_result and not valid_workflow_result:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return await self.paired_document_review_set(session, review_set_id)

    async def document_review_correction_eligibility(
        self, session: WebSession, workflow_id: str
    ) -> DocumentReviewCorrectionEligibilityView:
        _require_id(workflow_id, "workflow_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/pdf-document-reviews/{workflow_id}/corrections/eligibility",
        )
        try:
            return DocumentReviewCorrectionEligibilityView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def apply_document_review_correction(
        self,
        session: WebSession,
        workflow_id: str,
        value: DocumentReviewCorrectionSubmission,
    ) -> DocumentReviewCorrectionView:
        _require_id(workflow_id, "workflow_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/pdf-document-reviews/{workflow_id}/corrections",
            json={"finding_ids": list(value.finding_ids)},
            headers={"Idempotency-Key": value.idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        command = self._data(response)
        correction_id = command.get("resource_id")
        if (
            command.get("resource_type") != "document_review_hwpx_correction"
            or command.get("status") != "COMPLETED"
            or not isinstance(correction_id, str)
            or re.fullmatch(r"doccorrection_[0-9a-f]{32}", correction_id) is None
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return await self.document_review_correction(
            session,
            workflow_id,
            correction_id,
        )

    async def document_review_correction(
        self,
        session: WebSession,
        workflow_id: str,
        correction_id: str,
    ) -> DocumentReviewCorrectionView:
        _require_id(workflow_id, "workflow_")
        _require_id(correction_id, "doccorrection_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/pdf-document-reviews/{workflow_id}/corrections/{correction_id}",
        )
        try:
            return DocumentReviewCorrectionView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def document_review_correction_download(
        self,
        session: WebSession,
        value: DocumentReviewCorrectionView,
    ) -> HwpxDownload:
        async with self._download(
            session,
            (
                f"/api/v1/pdf-document-reviews/{value.workflow_id}/corrections/"
                f"{value.correction_id}/download"
            ),
            headers={"Accept": "application/vnd.hancom.hwpx"},
        ) as response:
            content_type = response.headers.get("content-type", "")
            disposition = response.headers.get("content-disposition", "")
            if content_type.split(";", 1)[
                0
            ] != "application/vnd.hancom.hwpx" or not disposition.startswith(
                'attachment; filename="'
            ):
                raise GatewayError(status=502, code="HWPX_DOWNLOAD_RESPONSE_INVALID")
            body = await self._verified_download_body(
                response,
                error_code="HWPX_DOWNLOAD_RESPONSE_INVALID",
                maximum_bytes=256 * 1024**2,
                expected_length=value.output_content_length,
                expected_sha256=value.output_sha256,
            )
            return HwpxDownload(body, content_type, disposition)

    async def create_document_review_annotation(
        self,
        session: WebSession,
        workflow_id: str,
        value: DocumentReviewAnnotationSubmission,
    ) -> DocumentReviewAnnotationView:
        _require_id(workflow_id, "workflow_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/pdf-document-reviews/{workflow_id}/annotations",
            json={
                "include_all_findings": value.include_all_findings,
                "annotation_profile": value.annotation_profile,
                **(
                    {"presentation_style": value.presentation_style}
                    if value.presentation_style is not None
                    else {}
                ),
            },
            headers={"Idempotency-Key": value.idempotency_key},
            timeout=self._workflow_start_timeout,
        )
        command = self._data(response)
        annotation_id = command.get("resource_id")
        if (
            command.get("resource_type") != "document_review_pdf_annotation"
            or command.get("status") != "COMPLETED"
            or not isinstance(annotation_id, str)
            or re.fullmatch(r"docannotation_[0-9a-f]{32}", annotation_id) is None
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return await self.document_review_annotation(session, workflow_id, annotation_id)

    async def document_review_annotation(
        self,
        session: WebSession,
        workflow_id: str,
        annotation_id: str,
    ) -> DocumentReviewAnnotationView:
        _require_id(workflow_id, "workflow_")
        _require_id(annotation_id, "docannotation_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/pdf-document-reviews/{workflow_id}/annotations/{annotation_id}",
        )
        try:
            return DocumentReviewAnnotationView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def document_review_annotation_download(
        self,
        session: WebSession,
        value: DocumentReviewAnnotationView,
        document_role: str,
    ) -> DocumentReviewPdfDownload:
        output = next(
            (item for item in value.outputs if item.document_role == document_role),
            None,
        )
        if output is None:
            raise GatewayError(status=404, code="DOCUMENT_REVIEW_ANNOTATION_NOT_FOUND")
        async with self._download(
            session,
            (
                f"/api/v1/pdf-document-reviews/{value.workflow_id}/annotations/"
                f"{value.annotation_id}/documents/{document_role}/download"
            ),
            headers={"Accept": "application/pdf"},
        ) as response:
            content_type = response.headers.get("content-type", "")
            disposition = response.headers.get("content-disposition", "")
            if content_type.split(";", 1)[0] != "application/pdf" or not disposition.startswith(
                'attachment; filename="'
            ):
                raise GatewayError(status=502, code="PDF_DOWNLOAD_RESPONSE_INVALID")
            body = await self._verified_download_body(
                response,
                error_code="PDF_DOWNLOAD_RESPONSE_INVALID",
                maximum_bytes=256 * 1024**2,
                expected_length=output.content_length,
                expected_sha256=output.sha256,
            )
            return DocumentReviewPdfDownload(body, content_type, disposition)

    async def pdf_document_reviews(
        self, session: WebSession, *, cursor: str | None
    ) -> tuple[tuple[DocumentReviewView, ...], str | None, bool]:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/pdf-document-reviews",
            params={"limit": 25, "cursor": cursor},
        )
        document = self._document(response)
        values = document.get("data")
        page = document.get("page")
        if (
            not isinstance(values, list)
            or not isinstance(page, dict)
            or not isinstance(page.get("has_more"), bool)
            or (page.get("next_cursor") is not None and not isinstance(page["next_cursor"], str))
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        try:
            reviews = tuple(_document_review_view(value) for value in values)
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        return reviews, page.get("next_cursor"), page["has_more"]

    async def pdf_document_review(
        self, session: WebSession, workflow_id: str
    ) -> DocumentReviewView:
        _require_id(workflow_id, "workflow_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/pdf-document-reviews/{workflow_id}",
        )
        try:
            return _document_review_view(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def pdf_document_review_page_media(
        self, session: WebSession, workflow_id: str, page_number: int
    ) -> ItemMedia:
        _require_id(workflow_id, "workflow_")
        if page_number < 1:
            raise GatewayError(status=422, code="PDF_DOCUMENT_REVIEW_PAGE_INVALID")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/pdf-document-reviews/{workflow_id}/pages/{page_number}/image",
            headers={"Accept": "image/png"},
        )
        content_type = response.headers.get("content-type", "").split(";", 1)[0]
        content_length = response.headers.get("content-length", "")
        etag = response.headers.get("etag", "")
        actual_sha256 = "sha256:" + hashlib.sha256(response.content).hexdigest()
        if (
            content_type != "image/png"
            or response.headers.get("content-disposition") is not None
            or not content_length.isascii()
            or not content_length.isdigit()
            or int(content_length) != len(response.content)
            or not 0 < len(response.content) <= 16 * 1024 * 1024
            or etag != f'"{actual_sha256}"'
        ):
            raise GatewayError(status=502, code="PDF_DOCUMENT_REVIEW_PAGE_RESPONSE_INVALID")
        return ItemMedia(content=response.content, content_type=content_type, etag=etag)

    async def paired_document_review_page_media(
        self,
        session: WebSession,
        workflow_id: str,
        document_role: str,
        page_number: int,
    ) -> ItemMedia:
        _require_id(workflow_id, "workflow_")
        if document_role not in {"QUESTION", "SOLUTION"}:
            raise GatewayError(status=422, code="PAIRED_DOCUMENT_REVIEW_ROLE_INVALID")
        if not 1 <= page_number <= 64:
            raise GatewayError(status=422, code="PDF_DOCUMENT_REVIEW_PAGE_INVALID")
        response = await self._authorized(
            session,
            "GET",
            (
                f"/api/v1/pdf-document-reviews/{workflow_id}/documents/"
                f"{document_role}/pages/{page_number}/image"
            ),
            headers={"Accept": "image/png"},
        )
        content_type = response.headers.get("content-type", "").split(";", 1)[0]
        content_length = response.headers.get("content-length", "")
        etag = response.headers.get("etag", "")
        actual_sha256 = "sha256:" + hashlib.sha256(response.content).hexdigest()
        if (
            content_type != "image/png"
            or response.headers.get("content-disposition") is not None
            or not content_length.isascii()
            or not content_length.isdigit()
            or int(content_length) != len(response.content)
            or not 0 < len(response.content) <= 16 * 1024 * 1024
            or etag != f'"{actual_sha256}"'
        ):
            raise GatewayError(status=502, code="PDF_DOCUMENT_REVIEW_PAGE_RESPONSE_INVALID")
        return ItemMedia(content=response.content, content_type=content_type, etag=etag)

    async def codex_accounts(self, session: WebSession) -> tuple[dict[str, Any], ...]:
        response = await self._authorized(session, "GET", "/api/v1/codex-accounts")
        return tuple(_codex_account(item) for item in self._list_data(response))

    async def knowledge_analysis_batches(
        self, session: WebSession
    ) -> tuple[KnowledgeAnalysisBatchStatus, ...]:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/knowledge-analysis-batches",
            params={"limit": 20},
        )
        try:
            return tuple(_knowledge_analysis_batch(value) for value in self._list_data(response))
        except (KeyError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def assessment_learning_batches(
        self, session: WebSession
    ) -> tuple[AssessmentLearningBatchStatus, ...]:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/assessment-learning-batches",
            params={"limit": 20},
        )
        try:
            return tuple(
                AssessmentLearningBatchStatus.model_validate(value)
                for value in self._list_data(response)
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def assessment_learning_corpus(
        self, session: WebSession
    ) -> AssessmentLearningCorpusStatusV2:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/assessment-learning-corpus",
        )
        try:
            return AssessmentLearningCorpusStatusV2.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def assessment_learning_corpus_exams(
        self, session: WebSession
    ) -> tuple[AssessmentLearningExamStatusV2, ...]:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/assessment-learning-corpus/exams",
            params={"limit": 200},
        )
        try:
            return tuple(
                AssessmentLearningExamStatusV2.model_validate(value)
                for value in self._list_data(response)
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def assessment_learning_corpus_pages(
        self, session: WebSession, occurrence_revision_id: str
    ) -> tuple[AssessmentLearningPageStatusV2, ...]:
        _require_id(occurrence_revision_id, "occurrev_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/assessment-learning-corpus/exams/{occurrence_revision_id}/pages",
        )
        try:
            return tuple(
                AssessmentLearningPageStatusV2.model_validate(value)
                for value in self._list_data(response)
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def assessment_learning_corpus_page_media(
        self,
        session: WebSession,
        occurrence_revision_id: str,
        page_input_id: str,
    ) -> ItemMedia:
        _require_id(occurrence_revision_id, "occurrev_")
        _require_id(page_input_id, "assessmentpage_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/assessment-learning-corpus/exams/{occurrence_revision_id}/pages/"
            f"{page_input_id}/image",
            headers={"Accept": "image/png"},
        )
        return self._assessment_page_media(response)

    async def assessment_learning_exams(
        self, session: WebSession, batch_id: str
    ) -> tuple[AssessmentLearningExamStatus, ...]:
        _require_id(batch_id, "legacybatch_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/assessment-learning-batches/{batch_id}/exams",
            params={"limit": 200},
        )
        try:
            return tuple(
                AssessmentLearningExamStatus.model_validate(value)
                for value in self._list_data(response)
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def assessment_learning_pages(
        self, session: WebSession, batch_id: str, occurrence_revision_id: str
    ) -> tuple[AssessmentLearningPageStatus, ...]:
        _require_id(batch_id, "legacybatch_")
        _require_id(occurrence_revision_id, "occurrev_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/assessment-learning-batches/{batch_id}/exams/{occurrence_revision_id}/pages",
        )
        try:
            return tuple(
                AssessmentLearningPageStatus.model_validate(value)
                for value in self._list_data(response)
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def assessment_learning_items(
        self,
        session: WebSession,
        exam: AssessmentLearningExamStatus | AssessmentLearningExamStatusV2,
        *,
        item_number: int | None,
    ) -> tuple[AssessmentLearningItemStatus, ...]:
        params: dict[str, str | int | float | bool | None] = {
            "administration_year": exam.administration_year,
            "target_school_level": exam.target_school_level,
            "target_grade": exam.target_grade,
            "administration_month": exam.administration_month,
            "subject_key": exam.subject_key,
            "assessment_occurrence_revision_id": exam.assessment_occurrence_revision_id,
            "limit": 200,
        }
        if item_number is not None:
            if not 1 <= item_number <= 200:
                raise GatewayError(status=422, code="REQUEST_VALIDATION_FAILED")
            params["item_number"] = item_number
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/curriculum/assessment-occurrences/items",
            params=params,
        )
        try:
            values = tuple(
                AssessmentLearningItemStatus.model_validate(value)
                for value in self._list_data(response)
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        if any(
            value.assessment_occurrence_id != exam.assessment_occurrence_id
            or value.assessment_occurrence_revision_id != exam.assessment_occurrence_revision_id
            or value.assessment_occurrence_revision_sha256
            != exam.assessment_occurrence_revision_sha256
            or value.occurrence_display_label != exam.display_label
            or value.administration_year != exam.administration_year
            or value.administration_month != exam.administration_month
            or value.target_school_level != exam.target_school_level
            or value.target_grade != exam.target_grade
            or value.subject_key != exam.subject_key
            or (item_number is not None and value.item_number != item_number)
            for value in values
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return values

    async def assessment_learning_page_media(
        self,
        session: WebSession,
        batch_id: str,
        occurrence_revision_id: str,
        page_input_id: str,
    ) -> ItemMedia:
        _require_id(batch_id, "legacybatch_")
        _require_id(occurrence_revision_id, "occurrev_")
        _require_id(page_input_id, "assessmentpage_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/assessment-learning-batches/{batch_id}/exams/"
            f"{occurrence_revision_id}/pages/{page_input_id}/image",
            headers={"Accept": "image/png"},
        )
        return self._assessment_page_media(response)

    @staticmethod
    def _assessment_page_media(response: httpx.Response) -> ItemMedia:
        content_type = response.headers.get("content-type", "").split(";", 1)[0]
        etag = response.headers.get("etag", "")
        content_length = response.headers.get("content-length", "")
        actual_sha256 = "sha256:" + hashlib.sha256(response.content).hexdigest()
        if (
            content_type != "image/png"
            or response.headers.get("content-disposition") is not None
            or not content_length.isascii()
            or not content_length.isdigit()
            or int(content_length) != len(response.content)
            or not 0 < len(response.content) <= 32 * 1024 * 1024
            or etag != f'"{actual_sha256}"'
        ):
            raise GatewayError(status=502, code="ASSESSMENT_PAGE_MEDIA_RESPONSE_INVALID")
        return ItemMedia(content=response.content, content_type=content_type, etag=etag)

    async def knowledge_analysis_batch(
        self, session: WebSession, batch_id: str
    ) -> KnowledgeAnalysisBatchStatus:
        _require_id(batch_id, "analysisbatch_")
        response = await self._authorized(
            session, "GET", f"/api/v1/knowledge-analysis-batches/{batch_id}"
        )
        try:
            return _knowledge_analysis_batch(self._data(response))
        except (KeyError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def knowledge_analysis_batch_ranges(
        self, session: WebSession, batch_id: str, *, cursor: str | None
    ) -> KnowledgeAnalysisRangePage:
        _require_id(batch_id, "analysisbatch_")
        if cursor is not None and (not cursor or len(cursor) > 1024):
            raise GatewayError(status=400, code="WEB_REQUEST_INVALID")
        params: dict[str, str | int | float | bool | None] = {"limit": 200}
        if cursor is not None:
            params["cursor"] = cursor
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/knowledge-analysis-batches/{batch_id}/ranges",
            params=params,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        page = payload.get("page") if isinstance(payload, dict) else None
        if not isinstance(page, dict):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        next_cursor = page.get("next_cursor")
        has_more = page.get("has_more")
        if (
            (
                next_cursor is not None
                and (not isinstance(next_cursor, str) or not next_cursor or len(next_cursor) > 1024)
            )
            or not isinstance(has_more, bool)
            or has_more != (next_cursor is not None)
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        try:
            values = tuple(
                KnowledgeAnalysisBatchRangeStatus.model_validate(
                    {
                        "range_id": value["range_id"],
                        "batch_id": value["batch_id"],
                        "ordinal": value["ordinal"],
                        "document_id": value["document_id"],
                        "document_revision_id": value["document_revision_id"],
                        "first_physical_page": value["first_physical_page"],
                        "last_physical_page": value["last_physical_page"],
                        "curriculum_unit_keys": value["curriculum_unit_keys"],
                        "source_artifact_revision_id": value["source_artifact_revision_id"],
                        "source_sha256": value["source_sha256"],
                        "analysis_artifact_revision_id": value["analysis_artifact_revision_id"],
                        "analysis_schema_ref": value["analysis_schema_ref"],
                        "analysis_run_id": value.get("analysis_run_id"),
                        "state": value["state"],
                        "updated_at": value["updated_at"],
                    }
                )
                for value in self._list_data(response)
            )
        except (KeyError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        return KnowledgeAnalysisRangePage(
            values=values,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def codex_account_command(
        self,
        session: WebSession,
        binding_id: str,
        *,
        command_type: str,
        reason_code: str | None,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]:
        _require_id(binding_id, "authbinding_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/codex-accounts/{binding_id}/commands",
            json={"command_type": command_type, "reason_code": reason_code},
            headers={
                "If-Match": f'"v{resource_version}"',
                "Idempotency-Key": idempotency_key,
            },
        )
        return sanitize_mapping(self._data(response))

    async def codex_control_command(self, session: WebSession, command_id: str) -> dict[str, Any]:
        _require_id(command_id, "codexcmd_")
        response = await self._authorized(
            session, "GET", f"/api/v1/codex-control-commands/{command_id}"
        )
        return _codex_control_command(self._data(response))

    async def start_codex_auth_enrollment(
        self,
        session: WebSession,
        binding_id: str,
        *,
        requested_account_label: str,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]:
        _require_id(binding_id, "authbinding_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/codex-accounts/{binding_id}/reauthentications",
            json={
                "requested_account_label": requested_account_label,
                "acknowledge_drain": True,
            },
            headers={
                "If-Match": f'"v{resource_version}"',
                "Idempotency-Key": idempotency_key,
            },
        )
        return sanitize_mapping(self._data(response))

    async def codex_auth_enrollment(
        self, session: WebSession, enrollment_id: str
    ) -> CodexAuthEnrollmentStatusView:
        _require_id(enrollment_id, "authflow_")
        response = await self._authorized(
            session,
            "GET",
            f"/api/v1/codex-auth-enrollments/{enrollment_id}",
        )
        try:
            return CodexAuthEnrollmentStatusView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def reveal_codex_auth_challenge(
        self, session: WebSession, enrollment_id: str
    ) -> CodexDeviceChallengeView:
        _require_id(enrollment_id, "authflow_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/codex-auth-enrollments/{enrollment_id}/challenge",
            json={},
        )
        try:
            return CodexDeviceChallengeView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def feature_model_settings(self, session: WebSession) -> tuple[dict[str, Any], ...]:
        response = await self._authorized(session, "GET", "/api/v1/feature-model-settings")
        try:
            features = tuple(
                FeatureModelSettingsView.model_validate(item) for item in self._list_data(response)
            )
            if len(features) != 7 or len({v.feature_key for v in features}) != 7:
                raise ValueError("expected seven unique feature settings")
            preset_ids = [s.preset.preset_id for f in features for s in f.stages]
            if len(set(preset_ids)) != len(preset_ids):
                raise ValueError("preset belongs to multiple features")
            return tuple(v.model_dump(mode="json") for v in features)
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def execution_presets(self, session: WebSession) -> tuple[dict[str, Any], ...]:
        response = await self._authorized(session, "GET", "/api/v1/execution-presets")
        try:
            # Scalar summary redaction discards revisions and their pinned pointers.  This
            # explicit wire contract retains approved metadata while rejecting arbitrary payloads.
            return tuple(
                ExecutionPresetStatusView.model_validate(item).model_dump(mode="json")
                for item in self._list_data(response)
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def execution_preset(self, session: WebSession, preset_id: str) -> dict[str, Any]:
        _require_id(preset_id, "execpreset_")
        response = await self._authorized(session, "GET", f"/api/v1/execution-presets/{preset_id}")
        try:
            result = ExecutionPresetStatusView.model_validate(self._data(response))
            if result.preset_id != preset_id:
                raise ValueError("preset response identity differs")
            return result.model_dump(mode="json")
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def execution_preset_model_options(
        self, session: WebSession, preset_id: str
    ) -> ExecutionPresetModelOptions:
        _require_id(preset_id, "execpreset_")
        response = await self._authorized(
            session, "GET", f"/api/v1/execution-presets/{preset_id}/model-options"
        )
        try:
            return ExecutionPresetModelOptions.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def evaluate_execution_preset(
        self,
        session: WebSession,
        draft_revision_id: str,
        *,
        base_revision_id: str,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]:
        _require_id(draft_revision_id, "execpresetrev_")
        _require_id(base_revision_id, "execpresetrev_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/execution-preset-revisions/{draft_revision_id}/evaluations",
            json={"base_revision_id": base_revision_id},
            headers={
                "If-Match": f'"v{resource_version}"',
                "Idempotency-Key": idempotency_key,
            },
        )
        return sanitize_mapping(self._data(response))

    async def execution_preset_validation(
        self, session: WebSession, validation_id: str
    ) -> ExecutionPresetValidationView:
        _require_id(validation_id, "job_")
        response = await self._authorized(
            session, "GET", f"/api/v1/execution-preset-validations/{validation_id}"
        )
        try:
            return ExecutionPresetValidationView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def create_execution_preset_draft(
        self, session: WebSession, payload: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/execution-presets",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        return sanitize_mapping(self._data(response))

    async def chat_model_settings(self, session: WebSession) -> ChatModelSettingsView:
        response = await self._authorized(session, "GET", "/api/v1/general-chat/model-settings")
        try:
            return ChatModelSettingsView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def change_chat_model_settings(
        self, session: WebSession, value: ChatModelSettingsSubmission
    ) -> dict[str, Any]:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/general-chat/model-settings",
            json=value.model_dump(mode="json", include={"model", "reasoning_effort"}),
            headers={
                "If-Match": f'"v{value.resource_version}"',
                "Idempotency-Key": value.idempotency_key,
            },
        )
        return sanitize_mapping(self._data(response))

    async def release_execution_preset(
        self,
        session: WebSession,
        draft_revision_id: str,
        *,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]:
        _require_id(draft_revision_id, "execpresetrev_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/execution-preset-revisions/{draft_revision_id}/releases",
            json={},
            headers={
                "If-Match": f'"v{resource_version}"',
                "Idempotency-Key": idempotency_key,
            },
        )
        return sanitize_mapping(self._data(response))

    async def deprecate_execution_preset(
        self,
        session: WebSession,
        preset_id: str,
        *,
        resource_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]:
        _require_id(preset_id, "execpreset_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/execution-presets/{preset_id}/deprecations",
            json={},
            headers={
                "If-Match": f'"v{resource_version}"',
                "Idempotency-Key": idempotency_key,
            },
        )
        return sanitize_mapping(self._data(response))

    async def workflow_bundle(self, session: WebSession, workflow_id: str) -> dict[str, Any]:
        _require_id(workflow_id, "workflow_")
        workflow_response = await self._authorized(
            session, "GET", f"/api/v1/workflows/{workflow_id}"
        )
        steps_response = await self._authorized(
            session, "GET", f"/api/v1/workflows/{workflow_id}/steps"
        )
        events_response = await self._authorized(
            session, "GET", f"/api/v1/workflows/{workflow_id}/events"
        )
        observe = await self.observe.get(f"/observe/api/v1/workflows/{workflow_id}")
        return {
            "workflow": sanitize_mapping(self._data(workflow_response)),
            "etag": workflow_response.headers.get("etag"),
            "steps": [sanitize_mapping(item) for item in self._list_data(steps_response)],
            "events": [sanitize_mapping(item) for item in self._list_data(events_response)],
            "observe": _sanitize_observe_workflow(observe),
        }

    async def item_preview(
        self, session: WebSession, item_id: str, item_revision_id: str
    ) -> ItemPreview:
        _require_id(item_id, "item_")
        _require_id(item_revision_id, "itemrev_")
        item_response = await self._authorized(session, "GET", f"/api/v1/items/{item_id}")
        revision_response = await self._authorized(
            session, "GET", f"/api/v1/item-revisions/{item_revision_id}"
        )
        item = self._data(item_response)
        revision = self._data(revision_response)
        approval = _reviewable_item_revision_approval(revision)
        revision_etag = revision_response.headers.get("etag")
        workflow_id = revision.get("workflow_id")
        content_pack_release_id = revision.get("content_pack_release_id")
        if (
            item.get("item_id") != item_id
            or revision.get("item_revision_id") != item_revision_id
            or revision.get("item_id") != item_id
            or item.get("current_revision_id") != item_revision_id
            or approval is None
        ):
            raise GatewayError(status=409, code="ITEM_REVISION_POINTER_MISMATCH")
        if (
            not isinstance(workflow_id, str)
            or re.fullmatch(r"workflow_[a-z0-9]{8,55}", workflow_id) is None
            or not isinstance(content_pack_release_id, str)
            or re.fullmatch(r"packrel_[a-z0-9]{8,55}", content_pack_release_id) is None
            or revision_etag is None
            or re.fullmatch(r'"v[1-9][0-9]*"', revision_etag) is None
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        components_response = await self._authorized(
            session, "GET", f"/api/v1/item-revisions/{item_revision_id}/components"
        )
        components = self._list_data(components_response)
        try:
            capability = resolve_content_capability(components, item_revision_id)
        except (TypeError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        base = {
            "workflow_id": workflow_id,
            "item_id": item_id,
            "item_revision_id": item_revision_id,
            "revision_etag": revision_etag,
            "revision_state": revision["revision_state"],
            "approval": approval,
            "content_pack_release_id": content_pack_release_id,
            "content_schema_ref": capability.schema_ref,
            "template_delivery_available": capability.template_delivery_available,
        }
        if capability.profile is None:
            return ItemPreview(
                preview_state="UNSUPPORTED",
                unavailable_reason="UNSUPPORTED_CONTENT_SCHEMA",
                **base,
            )
        try:
            content_response = await self._authorized(
                session,
                "GET",
                f"/api/v1/item-revisions/{item_revision_id}/render-content",
            )
            projected = project_item_content(
                content=self._data(content_response),
                capability=capability,
                components=components,
                item_id=item_id,
                item_revision_id=item_revision_id,
            )
            return ItemPreview(
                preview_state="AVAILABLE",
                content_profile=projected.profile,
                locale=projected.locale,
                title=projected.title,
                item_number=projected.item_number,
                score_display=projected.score_display,
                blocks=projected.blocks,
                choices=projected.choices,
                answer=projected.answer,
                explanation=projected.explanation,
                concept_source=projected.concept_source,
                authoring_intent=projected.authoring_intent,
                statement_explanations=projected.statement_explanations,
                **base,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def item_material_requirement(
        self, session: WebSession, item_id: str, item_revision_id: str
    ) -> ContentTeamMaterialRequirementV2:
        """Derive one reviewed V2 presentation from the exact immutable source Item."""

        _require_id(item_id, "item_")
        _require_id(item_revision_id, "itemrev_")
        revision_response = await self._authorized(
            session, "GET", f"/api/v1/item-revisions/{item_revision_id}"
        )
        revision = self._data(revision_response)
        if (
            revision.get("item_revision_id") != item_revision_id
            or revision.get("item_id") != item_id
            or revision.get("revision_state") not in {"APPROVED", "SUPERSEDED"}
        ):
            raise GatewayError(status=409, code="ITEM_REVISION_POINTER_MISMATCH")
        material_response = await self._authorized(
            session,
            "GET",
            f"/api/v1/item-revisions/{item_revision_id}/material-requirement",
        )
        try:
            return ContentTeamMaterialRequirementV2.model_validate(self._data(material_response))
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def recent_items(self, session: WebSession) -> tuple[RecentItemOption, ...]:
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/items",
            params={"state": "ACTIVE", "limit": 20},
        )
        values = self._list_data(response)
        try:
            return tuple(
                RecentItemOption.model_validate(
                    {
                        "item_id": value["item_id"],
                        "item_revision_id": value["current_revision_id"],
                        "lifecycle_state": value["lifecycle_state"],
                        "approval": _item_preview_approval(value.get("approval"))
                        or {
                            "status": "APPROVED",
                            "human_review_required": False,
                        },
                        "human_reference_code": value.get("human_reference_code"),
                        "created_at": value["created_at"],
                    }
                )
                for value in values
                if (
                    isinstance(value, dict)
                    and value.get("current_revision_id") is not None
                    and (
                        not isinstance(value.get("approval"), dict)
                        or value["approval"].get("status") in {"PENDING", "APPROVED"}
                    )
                )
            )
        except (KeyError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def studio_workbench_overview(self, session: WebSession) -> StudioWorkbenchOverview:
        """Compose a bounded task projection without persisting derived state."""

        workflow_response, item_response = await asyncio.gather(
            self._authorized(
                session,
                "GET",
                "/api/v1/workflows",
                params={"limit": 50},
            ),
            self._authorized(
                session,
                "GET",
                "/api/v1/items",
                params={"state": "ACTIVE", "limit": 50},
            ),
        )

        def bounded_page(response: httpx.Response) -> tuple[list[dict[str, Any]], bool]:
            document = self._document(response)
            data = document.get("data")
            page = document.get("page")
            if (
                not isinstance(data, list)
                or not all(isinstance(value, dict) for value in data)
                or not isinstance(page, dict)
                or not isinstance(page.get("has_more"), bool)
            ):
                raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
            return data, page["has_more"]

        workflows, workflows_truncated = bounded_page(workflow_response)
        items, items_truncated = bounded_page(item_response)
        projected: list[StudioWorkbenchItem] = []
        in_progress = 0
        approval_waiting = 0
        hwpx_attention = 0
        recent_completed = 0
        terminal_workflow_states = frozenset({"COMPLETED", "FAILED", "CANCELLED"})

        try:
            for value in workflows:
                workflow_id = value["workflow_id"]
                workflow_state = value["state"]
                if (
                    workflow_state in terminal_workflow_states
                    or workflow_state == "AWAITING_HUMAN_APPROVAL"
                ):
                    continue
                in_progress += 1
                projected.append(
                    StudioWorkbenchItem(
                        kind="WORKFLOW",
                        title="진행 중인 문항 제작",
                        state=workflow_state,
                        next_action="OPEN_WORKFLOW",
                        approval_mode="NONE",
                        workflow_id=workflow_id,
                        item_id=None,
                        item_revision_id=None,
                        hwpx_build_id=None,
                        human_reference_code=None,
                        created_at=value["created_at"],
                    )
                )

            for value in items:
                revision_id = value.get("current_revision_id")
                approval = value.get("approval")
                if not isinstance(revision_id, str) or not isinstance(approval, dict):
                    continue
                status = approval.get("status")
                reference = value.get("human_reference_code")
                if status == "PENDING":
                    approval_waiting += 1
                    hwpx_attention += 1
                    projected.append(
                        StudioWorkbenchItem(
                            kind="ITEM_APPROVAL",
                            title=(
                                f"문항 {reference} 확인·승인"
                                if reference
                                else "완성 문항 확인·승인"
                            ),
                            state="PENDING",
                            next_action="BUILD_REVIEW_HWPX",
                            approval_mode="POST_REGISTRATION_HWPX",
                            workflow_id=None,
                            item_id=value["item_id"],
                            item_revision_id=revision_id,
                            hwpx_build_id=None,
                            human_reference_code=reference,
                            created_at=value["created_at"],
                        )
                    )
                elif status == "APPROVED":
                    recent_completed += 1
                    build_id = approval.get("hwpx_build_id")
                    projected.append(
                        StudioWorkbenchItem(
                            kind="HWPX_BUILD" if build_id is not None else "ITEM_APPROVAL",
                            title=(f"문항 {reference}" if reference else "승인된 문항"),
                            state="APPROVED",
                            next_action="OPEN_HWPX" if build_id is not None else "OPEN_ITEM",
                            approval_mode=(
                                "POST_REGISTRATION_HWPX"
                                if approval.get("human_review_required") is True
                                else "NONE"
                            ),
                            workflow_id=None,
                            item_id=value["item_id"],
                            item_revision_id=revision_id,
                            hwpx_build_id=build_id,
                            human_reference_code=reference,
                            created_at=value["created_at"],
                        )
                    )
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

        projected.sort(key=lambda value: value.created_at, reverse=True)
        action_priority = {
            "BUILD_REVIEW_HWPX": 0,
            "REVIEW_AND_APPROVE_ITEM": 0,
            "OPEN_WORKFLOW": 1,
            "OPEN_HWPX": 2,
            "OPEN_ITEM": 2,
        }
        projected.sort(key=lambda value: action_priority[value.next_action])
        return StudioWorkbenchOverview(
            generated_at=datetime.now(UTC),
            source_truncated=workflows_truncated or items_truncated,
            counts=StudioWorkbenchCounts(
                in_progress=in_progress,
                approval_waiting=approval_waiting,
                hwpx_attention=hwpx_attention,
                recent_completed=recent_completed,
            ),
            items=tuple(projected[:100]),
        )

    async def latest_valid_hwpx_build(
        self, session: WebSession, item_revision_id: str
    ) -> HwpxBuildView | None:
        _require_id(item_revision_id, "itemrev_")
        try:
            response = await self._authorized(
                session,
                "GET",
                f"/api/v1/item-revisions/{item_revision_id}/hwpx-builds/latest",
            )
        except GatewayError as exc:
            if exc.status == 404 and exc.code == "HWPX_BUILD_NOT_FOUND":
                return None
            raise
        try:
            value = HwpxBuildView.model_validate(self._data(response))
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        if value.item_revision_id != item_revision_id:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return value

    async def item_bank_entries(
        self,
        session: WebSession,
        *,
        curriculum_unit_key: str | None,
        administration_year: int | None,
        administration_month: int | None,
        item_number: int | None,
        cursor: str | None,
    ) -> ItemBankPage:
        params: dict[str, str | int | float | bool | None] = {
            "curriculum_unit_key": curriculum_unit_key,
            "administration_year": administration_year,
            "administration_month": administration_month,
            "target_school_level": "HIGH_SCHOOL",
            "target_grade": 1,
            "item_number": item_number,
            "limit": 50,
            "cursor": cursor,
        }
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/item-bank/entries",
            params=params,
        )
        document = self._document(response)
        values = document.get("data") if isinstance(document, dict) else None
        page = document.get("page") if isinstance(document, dict) else None
        if (
            not isinstance(values, list)
            or not all(isinstance(value, dict) for value in values)
            or not isinstance(page, dict)
            or not isinstance(page.get("has_more"), bool)
            or (page.get("next_cursor") is not None and not isinstance(page["next_cursor"], str))
            or (page["has_more"] and not page.get("next_cursor"))
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        try:
            return ItemBankPage(
                values=tuple(ItemBankEntry.model_validate(value) for value in values),
                next_cursor=page.get("next_cursor"),
                has_more=page["has_more"],
            )
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc

    async def graph_item_db_entries(
        self,
        session: WebSession,
        *,
        source_class: str,
        curriculum_unit_key: str | None,
        cursor: str | None,
        administration_year: int | None = None,
        administration_month: int | None = None,
        item_number: int | None = None,
        approval_state: str | None = None,
        usage_state: str | None = None,
        usage_year: int | None = None,
        item_revision_id: str | None = None,
        manifest_sha256: str | None = None,
    ) -> GraphItemDbPage:
        if source_class not in {"APPROVED_ITEM", "PAST_EXAM"}:
            raise GatewayError(status=422, code="ITEM_DB_GRAPH_SOURCE_INVALID")
        is_past_exam = source_class == "PAST_EXAM"
        if (item_revision_id is None) != (manifest_sha256 is None) or (
            item_revision_id is not None and not is_past_exam
        ):
            raise GatewayError(status=422, code="ITEM_DB_GRAPH_SOURCE_INVALID")
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/item-db/past-exams"
            if is_past_exam
            else "/api/v1/item-bank/production-candidates",
            params={
                **({} if is_past_exam else {"source_class": source_class}),
                **(
                    {"item_revision_id": item_revision_id, "manifest_sha256": manifest_sha256}
                    if item_revision_id is not None
                    else {}
                ),
                "curriculum_unit_key": curriculum_unit_key,
                "administration_year": administration_year,
                "administration_month": administration_month,
                "item_number": item_number,
                "approval_state": approval_state,
                "limit": 1 if item_revision_id is not None else 50,
                "cursor": cursor,
                **({"usage_state": usage_state, "usage_year": usage_year} if usage_state else {}),
            },
        )
        document = self._document(response)
        values = document.get("data") if isinstance(document, dict) else None
        page = document.get("page") if isinstance(document, dict) else None
        if (
            not isinstance(values, list)
            or not isinstance(page, dict)
            or not isinstance(page.get("has_more"), bool)
            or (page.get("next_cursor") is not None and not isinstance(page["next_cursor"], str))
            or (page["has_more"] and not page.get("next_cursor"))
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        try:
            if is_past_exam:
                if any(
                    not isinstance(value, dict)
                    or value.get("schema_version") != "past-exam-item-db-entry/1.0"
                    for value in values
                ):
                    raise ValueError("past exam DB projection version differs")
                parsed = tuple(
                    GraphItemDbEntry.model_validate(
                        value["candidate"]
                        | {
                            "past_exam_units": {"original": value["original_unit"]},
                            "operating_revision": value.get("operating_revision"),
                        }
                    )
                    for value in values
                )
            else:
                parsed = tuple(GraphItemDbEntry.model_validate(value) for value in values)
        except (KeyError, TypeError, ValueError) as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        if any(value.source_class != source_class for value in parsed):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        if item_revision_id is not None and any(
            value.item_revision_id != item_revision_id
            or value.item_manifest_sha256 != manifest_sha256
            for value in parsed
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return GraphItemDbPage(parsed, page.get("next_cursor"), page["has_more"])

    async def mock_exam_assembly_policy(self, session: WebSession) -> dict[str, Any]:
        response = await self._authorized(
            session, "GET", "/api/v1/assessment-assemblies/policy-view"
        )
        policy = self._data(response)
        if (
            policy.get("schema_version") != "mock-exam-assembly-policy-view/1.0"
            or policy.get("item_count") != 25
            or policy.get("total_points_milli") != 50_000
            or not isinstance(policy.get("policy_revision_id"), str)
            or not isinstance(policy.get("policy_sha256"), str)
            or not SHA256_PATTERN.fullmatch(policy["policy_sha256"])
            or not isinstance(policy.get("coverage_requirements"), list)
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return sanitize_mapping(policy)

    async def educational_quality_workbench(
        self, session: WebSession, plan_id: str | None
    ) -> dict[str, Any]:
        if plan_id is not None and re.fullmatch(r"qualityplan_[0-9a-f]{32}", plan_id) is None:
            raise GatewayError(status=422, code="RESOURCE_ID_INVALID")
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/educational-quality-reviews/workbench",
            params={"plan_id": plan_id},
        )
        value = self._data(response)
        if (
            value.get("schema_version") != "educational-quality-review-workbench/1.0"
            or not isinstance(value.get("candidate_assemblies"), list)
            or not isinstance(value.get("plans"), list)
            or (
                value.get("selected_plan") is not None
                and not isinstance(value["selected_plan"], dict)
            )
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return sanitize_mapping(value)

    async def submit_educational_quality_command(
        self,
        session: WebSession,
        value: EducationalQualityCommandSubmission,
    ) -> dict[str, Any]:
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/educational-quality-reviews/commands",
            json=value.model_dump(mode="json", exclude={"idempotency_key"}),
            headers={"Idempotency-Key": value.idempotency_key},
        )
        result = self._data(response)
        if (
            result.get("status") != "COMPLETED"
            or result.get("resource_type")
            not in {
                "educational_quality_review_plan",
                "educational_quality_review_session",
            }
            or not isinstance(result.get("resource_id"), str)
            or not isinstance(result.get("resource_version"), int)
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return sanitize_mapping(result)

    async def _mock_exam_planning_context(
        self, session: WebSession
    ) -> tuple[dict[str, Any], str, str]:
        policy = await self.mock_exam_assembly_policy(session)
        capability = self._data(
            await self._authorized(
                session,
                "GET",
                "/api/v1/curriculum/integrated-science-graph-capability",
            )
        )
        if _verified_curriculum_graph_corpus_key(capability) is None:
            raise GatewayError(status=409, code="CURRICULUM_GRAPH_UNAVAILABLE")
        return (
            policy,
            capability["graph_snapshot_revision_id"],
            capability["snapshot_sha256"],
        )

    async def mock_exam_assembly_plan(self, session: WebSession) -> dict[str, Any]:
        policy, graph_revision_id, graph_sha256 = await self._mock_exam_planning_context(session)
        response = await self._authorized(
            session,
            "GET",
            "/api/v1/assessment-assemblies/plan",
            params={
                "policy_revision_id": policy["policy_revision_id"],
                "policy_sha256": policy["policy_sha256"],
                "graph_snapshot_revision_id": graph_revision_id,
                "graph_snapshot_sha256": graph_sha256,
            },
        )
        plan = _verified_mock_exam_plan(
            self._data(response),
            policy_revision_id=policy["policy_revision_id"],
            policy_sha256=policy["policy_sha256"],
            graph_snapshot_revision_id=graph_revision_id,
            graph_snapshot_sha256=graph_sha256,
            item_count=policy["item_count"],
        )
        if plan is None:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return sanitize_mapping(plan)

    async def create_mock_exam_assembly(
        self, session: WebSession, value: MockExamAssemblySubmission
    ) -> dict[str, Any]:
        digest = hashlib.sha256(value.idempotency_key.encode("utf-8")).hexdigest()
        deliverable_response = await self._authorized(
            session,
            "POST",
            "/api/v1/deliverables",
            json={
                "deliverable_key": value.deliverable_key,
                "deliverable_type": "MOCK_EXAM",
                "title": value.title,
                "edition": value.edition,
            },
            headers={"Idempotency-Key": f"mockexam-deliverable-{digest}"},
        )
        deliverable_id = self._data(deliverable_response).get("resource_id")
        if not isinstance(deliverable_id, str) or not re.fullmatch(
            r"deliverable_[0-9a-f]{32}", deliverable_id
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        detail = self._data(
            await self._authorized(session, "GET", f"/api/v1/deliverables/{deliverable_id}")
        )
        deliverable_revision_id = detail.get("deliverable_revision_id")
        if not isinstance(deliverable_revision_id, str) or not re.fullmatch(
            r"delivrev_[0-9a-f]{32}", deliverable_revision_id
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        policy = await self.mock_exam_assembly_policy(session)
        assembly_response = await self._authorized(
            session,
            "POST",
            "/api/v1/assessment-assemblies",
            json={
                "deliverable_id": deliverable_id,
                "deliverable_revision_id": deliverable_revision_id,
                "form_key": value.form_key,
                "display_label": value.display_label,
                "policy_revision_id": policy["policy_revision_id"],
                "policy_sha256": policy["policy_sha256"],
                "graph_snapshot_revision_id": value.graph_snapshot_revision_id,
                "graph_snapshot_sha256": value.graph_snapshot_sha256,
                "placements": [row.model_dump(mode="json") for row in value.placements],
            },
            headers={"Idempotency-Key": f"mockexam-assembly-{digest}"},
        )
        return sanitize_mapping(self._data(assembly_response))

    async def create_planned_mock_exam_assembly(
        self, session: WebSession, value: PlannedMockExamAssemblySubmission
    ) -> dict[str, Any]:
        policy, graph_revision_id, graph_sha256 = await self._mock_exam_planning_context(session)
        current_time = datetime.now(UTC)
        if (
            value.policy_revision_id != policy["policy_revision_id"]
            or value.policy_sha256 != policy["policy_sha256"]
            or value.graph_snapshot_revision_id != graph_revision_id
            or value.graph_snapshot_sha256 != graph_sha256
            or not current_time - timedelta(minutes=15)
            <= value.planned_at
            <= current_time + timedelta(seconds=5)
        ):
            raise GatewayError(status=409, code="ASSEMBLY_PLAN_CHANGED")
        digest = hashlib.sha256(value.idempotency_key.encode("utf-8")).hexdigest()
        deliverable_response = await self._authorized(
            session,
            "POST",
            "/api/v1/deliverables",
            json={
                "deliverable_key": value.deliverable_key,
                "deliverable_type": "MOCK_EXAM",
                "title": value.title,
                "edition": value.edition,
            },
            headers={"Idempotency-Key": f"mockexam-deliverable-{digest}"},
        )
        deliverable_id = self._data(deliverable_response).get("resource_id")
        if not isinstance(deliverable_id, str) or not re.fullmatch(
            r"deliverable_[0-9a-f]{32}", deliverable_id
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        detail = self._data(
            await self._authorized(session, "GET", f"/api/v1/deliverables/{deliverable_id}")
        )
        deliverable_revision_id = detail.get("deliverable_revision_id")
        if not isinstance(deliverable_revision_id, str) or not re.fullmatch(
            r"delivrev_[0-9a-f]{32}", deliverable_revision_id
        ):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        assembly_response = await self._authorized(
            session,
            "POST",
            "/api/v1/assessment-assemblies/planned",
            json={
                "deliverable_id": deliverable_id,
                "deliverable_revision_id": deliverable_revision_id,
                "form_key": value.form_key,
                "display_label": value.display_label,
                "policy_revision_id": value.policy_revision_id,
                "policy_sha256": value.policy_sha256,
                "graph_snapshot_revision_id": value.graph_snapshot_revision_id,
                "graph_snapshot_sha256": value.graph_snapshot_sha256,
                "expected_plan_sha256": value.expected_plan_sha256,
                "planned_at": value.model_dump(mode="json")["planned_at"],
            },
            headers={"Idempotency-Key": f"mockexam-planned-assembly-{digest}"},
        )
        return sanitize_mapping(self._data(assembly_response))

    async def create_mock_exam_hwpx_build(
        self, session: WebSession, value: MockExamHwpxBuildRequest
    ) -> dict[str, Any]:
        _require_id(value.assessment_assembly_revision_id, "assemblyrev_")
        response = await self._authorized(
            session,
            "POST",
            "/api/v1/assessment-assembly-revisions/"
            f"{value.assessment_assembly_revision_id}/hwpx-builds",
            json={"renderer": "content-team-exam", "include_explanation": True},
            headers={"Idempotency-Key": value.idempotency_key},
        )
        return sanitize_mapping(self._data(response))

    async def mock_exam_hwpx_build(
        self, session: WebSession, build_id: str
    ) -> MockExamHwpxBuildView:
        _require_id(build_id, "hwpxbuild_")
        response = await self._authorized(
            session, "GET", f"/api/v1/assessment-hwpx-builds/{build_id}"
        )
        return MockExamHwpxBuildView.model_validate(self._data(response))

    async def mock_exam_hwpx_download(self, session: WebSession, build_id: str) -> HwpxDownload:
        _require_id(build_id, "hwpxbuild_")
        return await self._read_hwpx_download(
            session, f"/api/v1/assessment-hwpx-builds/{build_id}/download"
        )

    async def item_media(
        self,
        session: WebSession,
        item_id: str,
        item_revision_id: str,
        block_id: str,
    ) -> ItemMedia:
        _require_id(item_id, "item_")
        _require_id(item_revision_id, "itemrev_")
        _require_id(block_id, "block_")
        return await self._item_media_response(
            session,
            item_id=item_id,
            item_revision_id=item_revision_id,
            media_path=f"/api/v1/item-revisions/{item_revision_id}/media/{block_id}",
            allowed_types={"image/png", "image/jpeg"},
        )

    async def item_visual(
        self,
        session: WebSession,
        item_id: str,
        item_revision_id: str,
        ordinal: int,
    ) -> ItemMedia:
        _require_id(item_id, "item_")
        _require_id(item_revision_id, "itemrev_")
        if isinstance(ordinal, bool) or ordinal not in {0, 1}:
            raise GatewayError(status=422, code="WEB_REQUEST_INVALID")
        return await self._item_media_response(
            session,
            item_id=item_id,
            item_revision_id=item_revision_id,
            media_path=(
                f"/api/v1/item-revisions/{item_revision_id}/media-components/images/{ordinal}"
            ),
            allowed_types={"image/png"},
        )

    async def _item_media_response(
        self,
        session: WebSession,
        *,
        item_id: str,
        item_revision_id: str,
        media_path: str,
        allowed_types: set[str],
    ) -> ItemMedia:
        revision_response = await self._authorized(
            session,
            "GET",
            f"/api/v1/item-revisions/{item_revision_id}",
        )
        revision = self._data(revision_response)
        approval = _reviewable_item_revision_approval(revision)
        if (
            revision.get("item_revision_id") != item_revision_id
            or revision.get("item_id") != item_id
            or approval is None
        ):
            raise GatewayError(status=409, code="ITEM_REVISION_POINTER_MISMATCH")
        response = await self._authorized(
            session,
            "GET",
            media_path,
            headers={"Accept": "image/png,image/jpeg"},
        )
        content_type = response.headers.get("content-type", "").split(";", 1)[0]
        etag = response.headers.get("etag", "")
        content_length = response.headers.get("content-length", "")
        actual_sha256 = "sha256:" + hashlib.sha256(response.content).hexdigest()
        if (
            content_type not in allowed_types
            or response.headers.get("content-disposition") is not None
            or not content_length.isascii()
            or not content_length.isdigit()
            or int(content_length) != len(response.content)
            or len(response.content) < 1
            or len(response.content) > 16 * 1024 * 1024
            or etag != f'"{actual_sha256}"'
        ):
            raise GatewayError(status=502, code="ITEM_MEDIA_RESPONSE_INVALID")
        return ItemMedia(content=response.content, content_type=content_type, etag=etag)

    async def import_structured_item(
        self, session: WebSession, value: StructuredItemImportRequest
    ) -> dict[str, Any]:
        _require_id(value.base_revision_id, "itemrev_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/item-revisions/{value.base_revision_id}/structured-content-imports",
            json={
                "reviewed": value.reviewed,
                "review_reason": value.review_reason,
                "content": value.content,
            },
            headers={
                "If-Match": value.revision_etag,
                "Idempotency-Key": value.idempotency_key,
            },
        )
        return sanitize_mapping(self._data(response))

    async def hwpx_capability(self, session: WebSession) -> HwpxCapability:
        response = await self._authorized(session, "GET", "/api/v1/capabilities/hwpx")
        value = self._data(response)
        state = str(value.get("state") or "UNAVAILABLE")
        profiles_value = value.get("delivery_profiles")
        profiles = profiles_value if isinstance(profiles_value, list) else []
        template_ready = any(
            isinstance(profile, dict)
            and profile.get("renderer") == "eom-template"
            and profile.get("renderer_version") == "1.0.0"
            and profile.get("document_profile") == "eom-question-template-v1"
            and profile.get("source_schema_ref") == "eom.assessment.item-content/1.0"
            for profile in profiles
        )
        supported_content_team_profiles = {
            (
                "content-team",
                "2.0.0",
                "content-team-hwp-question-editor-v2",
                "eom.assessment.item-content/2.0",
            ),
            (
                "content-team",
                "3.0.0",
                "content-team-hwp-question-editor-v3",
                "eom.assessment.item-content/3.0",
            ),
        }
        content_team_ready = any(
            isinstance(profile, dict)
            and (
                profile.get("renderer"),
                profile.get("renderer_version"),
                profile.get("document_profile"),
                profile.get("source_schema_ref"),
            )
            in supported_content_team_profiles
            for profile in profiles
        )
        if state == "READY" and not (template_ready and content_team_ready):
            state = "DEGRADED"
        supports_value = value.get("supports")
        supports: dict[str, Any] = supports_value if isinstance(supports_value, dict) else {}
        messages = {
            "READY": ("승인된 EOM 문항 템플릿이 격리된 Kordoc 4.9.0 경계에서 준비되었습니다."),
            "PREPARED_NOT_DEPLOYED": "HWPX Renderer 운영 배포 필요",
            "DEGRADED": "HWPX renderer 무결성 또는 manager 상태를 점검해야 합니다.",
            "UNAVAILABLE": "HWPX renderer를 사용할 수 없습니다.",
        }
        return HwpxCapability.model_validate(
            {
                "state": state,
                "renderer_key": "item-revision-auto",
                "renderer_version": "1.0.0",
                "document_profile": "item-revision-auto",
                "build_available": state == "READY" and template_ready and content_team_ready,
                "native_equations": bool(supports.get("native_equations")),
                "native_tables": bool(supports.get("native_tables")),
                "detail_code": str(value.get("detail_code") or "HWPX_CAPABILITY_UNKNOWN"),
                "message": messages.get(state, messages["UNAVAILABLE"]),
            }
        )

    async def create_hwpx_build(
        self, session: WebSession, value: HwpxBuildRequest
    ) -> dict[str, Any]:
        _require_id(value.item_revision_id, "itemrev_")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/item-revisions/{value.item_revision_id}/hwpx-builds",
            json={
                "renderer": "auto",
                "options": {
                    "include_explanation": True,
                    "require_native_equations": value.require_native_equations,
                    "require_native_tables": value.require_native_tables,
                    "document_preset": "report",
                    "document_profile": "item-revision-auto",
                    "item_number": value.item_number,
                },
            },
            headers={"Idempotency-Key": value.idempotency_key},
        )
        return sanitize_mapping(self._data(response))

    async def hwpx_build(self, session: WebSession, build_id: str) -> HwpxBuildView:
        _require_id(build_id, "hwpxbuild_")
        response = await self._authorized(session, "GET", f"/api/v1/hwpx-builds/{build_id}")
        return HwpxBuildView.model_validate(self._data(response))

    async def approve_item_revision(
        self,
        session: WebSession,
        value: ItemRevisionApprovalSubmission,
    ) -> dict[str, Any]:
        _require_id(value.item_revision_id, "itemrev_")
        _require_id(value.hwpx_build_id, "hwpxbuild_")
        revision_response = await self._authorized(
            session,
            "GET",
            f"/api/v1/item-revisions/{value.item_revision_id}",
        )
        revision = self._data(revision_response)
        resource_version = revision.get("resource_version")
        approval = revision.get("approval")
        if (
            not isinstance(resource_version, int)
            or resource_version < 1
            or not isinstance(approval, dict)
            or approval.get("status") != "PENDING"
            or approval.get("human_review_required") is not True
        ):
            raise GatewayError(status=409, code="ITEM_APPROVAL_INELIGIBLE")
        response = await self._authorized(
            session,
            "POST",
            f"/api/v1/item-revisions/{value.item_revision_id}/approvals",
            json={
                "schema_version": "item-revision-approval-request/1.0",
                "hwpx_build_id": value.hwpx_build_id,
                "reason": value.reason,
            },
            headers={
                "Idempotency-Key": value.idempotency_key,
                "If-Match": f'"v{resource_version}"',
            },
        )
        return sanitize_mapping(self._data(response))

    async def hwpx_download(self, session: WebSession, build_id: str) -> HwpxDownload:
        _require_id(build_id, "hwpxbuild_")
        return await self._read_hwpx_download(session, f"/api/v1/hwpx-builds/{build_id}/download")

    async def _read_hwpx_download(
        self, session: WebSession, path: str, *, maximum_bytes: int = 64 * 1024**2
    ) -> HwpxDownload:
        async with self._download(
            session, path, headers={"Accept": "application/vnd.hancom.hwpx"}
        ) as response:
            content_type = response.headers.get("content-type", "")
            disposition = response.headers.get("content-disposition", "")
            if content_type.split(";", 1)[
                0
            ] != "application/vnd.hancom.hwpx" or not disposition.startswith(
                'attachment; filename="'
            ):
                raise GatewayError(status=502, code="HWPX_DOWNLOAD_RESPONSE_INVALID")
            body = await self._verified_download_body(
                response, error_code="HWPX_DOWNLOAD_RESPONSE_INVALID", maximum_bytes=maximum_bytes
            )
            return HwpxDownload(body, content_type, disposition)

    async def explorer(self, session: WebSession, query: ExplorerQuery) -> ExplorerResult:
        if query.entity == ExplorerEntity.ITEM_REVISIONS:
            return await self._item_revision_explorer(session, query)
        if query.entity in {ExplorerEntity.WORKFLOW_EVENTS, ExplorerEntity.WORKFLOW_COMMANDS}:
            return await self._event_explorer(session, query)
        if query.entity in OBSERVE_EXACT_ENTITIES:
            return await self._observe_explorer(query)
        if query.entity == ExplorerEntity.HWPX_BUILDS:
            hwpx_columns = (
                "build_id",
                "item_id",
                "item_revision_id",
                "state",
                "renderer",
                "validation_state",
                "native_equation_count",
                "native_table_count",
                "output_artifact_revision_id",
                "created_at",
                "completed_at",
            )
            if query.exact_id:
                _require_id(query.exact_id, "hwpxbuild_")
                response = await self._authorized(
                    session, "GET", f"/api/v1/hwpx-builds/{query.exact_id}"
                )
                values = [self._data(response)]
            else:
                requested_state = query.status if query.status in HWPX_BUILD_STATES else None
                response = await self._authorized(
                    session,
                    "GET",
                    "/api/v1/hwpx-builds",
                    params={
                        "limit": query.limit,
                        "cursor": query.cursor,
                        "state": requested_state,
                    },
                )
                values = self._list_data(response)
            hwpx_page = self._document(response).get("page", {})
            return ExplorerResult(
                entity=query.entity,
                columns=hwpx_columns,
                rows=tuple(_filtered_rows(values, hwpx_columns, query)),
                next_cursor=(hwpx_page.get("next_cursor") if isinstance(hwpx_page, dict) else None),
                has_more=(
                    bool(hwpx_page.get("has_more")) if isinstance(hwpx_page, dict) else False
                ),
            )
        spec = EXPLORER_SPECS.get(query.entity)
        if spec is None:
            raise GatewayError(status=422, code="EXPLORER_ENTITY_UNSUPPORTED")
        path, columns, detail_template = spec
        if query.exact_id and detail_template:
            _require_generic_id(query.exact_id)
            response = await self._authorized(
                session, "GET", detail_template.format(identifier=query.exact_id)
            )
            values = [self._data(response)]
            page: dict[str, Any] = {}
        else:
            params: dict[str, str | int | float | bool | None] = {"limit": query.limit}
            if query.cursor:
                params["cursor"] = query.cursor
            if query.status and query.entity in {ExplorerEntity.WORKFLOWS, ExplorerEntity.ITEMS}:
                params["state"] = query.status
            response = await self._authorized(session, "GET", path, params=params)
            values = self._list_data(response)
            page = self._document(response).get("page", {})
        rows = _filtered_rows(values, columns, query)
        return ExplorerResult(
            entity=query.entity,
            columns=columns,
            rows=tuple(rows),
            next_cursor=page.get("next_cursor") if isinstance(page, dict) else None,
            has_more=bool(page.get("has_more")) if isinstance(page, dict) else False,
        )

    async def _observe_explorer(self, query: ExplorerQuery) -> ExplorerResult:
        if not query.exact_id:
            return ExplorerResult(
                entity=query.entity,
                columns=OBSERVE_EXACT_ENTITIES[query.entity][1],
                rows=(),
                capability="EXACT_ID_REQUIRED",
            )
        _require_generic_id(query.exact_id)
        route, columns = OBSERVE_EXACT_ENTITIES[query.entity]
        value = await self.observe.get(route.format(identifier=query.exact_id))
        if value is None:
            raise GatewayError(status=404, code="EXPLORER_RECORD_NOT_FOUND")
        rows_source: list[dict[str, Any]]
        if query.entity == ExplorerEntity.ARTIFACT_REVISIONS:
            raw = value.get("revisions", [])
            rows_source = [item for item in raw if isinstance(item, dict)]
        elif query.entity == ExplorerEntity.STEP_RUNS:
            raw = value.get("step_runs", [])
            rows_source = [item for item in raw if isinstance(item, dict)]
        else:
            rows_source = [value]
        rows = _filtered_rows(rows_source, columns, query)
        return ExplorerResult(entity=query.entity, columns=columns, rows=tuple(rows))

    async def _event_explorer(self, session: WebSession, query: ExplorerQuery) -> ExplorerResult:
        columns = EXPLORER_SPECS[query.entity][1]
        params: dict[str, str | int | float | bool | None] = {"limit": query.limit}
        if query.cursor:
            params["after_cursor"] = query.cursor
        if query.exact_id:
            _require_generic_id(query.exact_id)
            params["aggregate_id"] = query.exact_id
        if query.date_from:
            params["from_time"] = query.date_from.isoformat()
        if query.date_to:
            params["to_time"] = query.date_to.isoformat()
        response = await self._authorized(session, "GET", "/api/v1/events", params=params)
        values = self._list_data(response)
        page = self._document(response).get("page", {})
        rows = _filtered_rows(values, columns, query)
        return ExplorerResult(
            entity=query.entity,
            columns=columns,
            rows=tuple(rows),
            next_cursor=page.get("next_cursor") if isinstance(page, dict) else None,
            has_more=bool(page.get("has_more")) if isinstance(page, dict) else False,
        )

    async def _item_revision_explorer(
        self, session: WebSession, query: ExplorerQuery
    ) -> ExplorerResult:
        columns = EXPLORER_SPECS[ExplorerEntity.ITEM_REVISIONS][1]
        if not query.exact_id:
            return ExplorerResult(
                entity=query.entity,
                columns=columns,
                rows=(),
                capability="EXACT_ID_REQUIRED",
            )
        _require_generic_id(query.exact_id)
        if query.exact_id.startswith("itemrev_"):
            response = await self._authorized(
                session, "GET", f"/api/v1/item-revisions/{query.exact_id}"
            )
            values = [self._data(response)]
        elif query.exact_id.startswith("item_"):
            response = await self._authorized(
                session, "GET", f"/api/v1/items/{query.exact_id}/revisions"
            )
            values = self._list_data(response)
        else:
            raise GatewayError(status=422, code="RESOURCE_ID_INVALID")
        rows = _filtered_rows(values, columns, query)
        return ExplorerResult(entity=query.entity, columns=columns, rows=tuple(rows))

    async def _authorized(
        self,
        session: WebSession,
        method: str,
        path: str,
        *,
        json: dict[str, object] | None = None,
        content: AsyncIterator[bytes] | None = None,
        headers: dict[str, str] | None = None,
        params: dict[str, str | int | float | bool | None] | None = None,
        timeout: float | None = None,
        stream_response: bool = False,
    ) -> httpx.Response:
        # HTTPX serializes ``None`` query values as empty strings. FastAPI then
        # treats those empty enum/integer/cursor values as supplied-but-invalid
        # input. Optional filters are absent values at this boundary, so omit
        # them once here for every Studio-to-Application-API request.
        request_params = (
            {key: value for key, value in params.items() if value is not None}
            if params is not None
            else None
        )
        used_access_token = session.tokens.access_token
        response = await self._application_request(
            method,
            path,
            json=json,
            content=content,
            params=request_params,
            headers={
                "Authorization": f"Bearer {used_access_token}",
                "Accept": "application/json",
                **(headers or {}),
            },
            timeout=timeout,
            stream_response=stream_response,
        )
        if response.status_code != 401:
            if response.status_code >= 400:
                raise _gateway_error(response)
            return response
        if content is not None:
            # Request streams are single-consumer.  The browser can safely replay
            # the same idempotency key after re-authentication; never send a
            # partially consumed stream a second time here.
            raise GatewayError(status=401, code="AUTH_REAUTHENTICATION_REQUIRED")
        async with session.refresh_lock:
            if session.tokens.access_token == used_access_token:
                await self._refresh_locked(session)
        response = await self._application_request(
            method,
            path,
            json=json,
            params=request_params,
            headers={
                "Authorization": f"Bearer {session.tokens.access_token}",
                "Accept": "application/json",
                **(headers or {}),
            },
            timeout=timeout,
            stream_response=stream_response,
        )
        if response.status_code >= 400:
            raise _gateway_error(response)
        return response

    async def _refresh_locked(self, session: WebSession) -> None:
        """Caller owns refresh_lock; update only after a valid rotated pair arrives."""
        refresh = await self._request(
            "POST", "/api/v1/auth/refresh", json={"refresh_token": session.tokens.refresh_token}
        )
        session.tokens = _tokens(self._data(refresh))

    async def _request(self, method: str, path: str, *, json: dict[str, object]) -> httpx.Response:
        response = await self._application_request(
            method,
            path,
            json=json,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        if response.status_code >= 400:
            raise _gateway_error(response)
        return response

    async def _application_request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, object] | None = None,
        content: AsyncIterator[bytes] | None = None,
        headers: dict[str, str] | None = None,
        params: dict[str, str | int | float | bool] | None = None,
        timeout: float | None = None,
        stream_response: bool = False,
    ) -> httpx.Response:
        try:
            if stream_response:
                if method != "GET" or content is not None or json is not None:
                    raise ValueError("streamed downloads require a read-only GET")
                request = self._client.build_request(
                    method,
                    path,
                    headers=headers,
                    params=params,
                    timeout=self._client.timeout if timeout is None else timeout,
                )
                response = await self._client.send(request, stream=True)
                if response.status_code >= 400:
                    try:
                        response = await bounded_error_response(response)
                    except DownloadInvalid as exc:
                        raise GatewayError(
                            status=502, code="APPLICATION_API_RESPONSE_INVALID"
                        ) from exc
            elif timeout is None:
                response = await self._client.request(
                    method,
                    path,
                    json=json,
                    content=content,
                    headers=headers,
                    params=params,
                )
            else:
                response = await self._client.request(
                    method,
                    path,
                    json=json,
                    content=content,
                    headers=headers,
                    params=params,
                    timeout=timeout,
                )
        except (httpx.HTTPError, TimeoutError) as exc:
            raise GatewayError(status=503, code="APPLICATION_API_UNAVAILABLE") from exc
        return response

    @asynccontextmanager
    async def _download(
        self,
        session: WebSession,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, str | int | float | bool | None] | None = None,
        timeout: float | None = None,
    ) -> AsyncIterator[httpx.Response]:
        response = await self._authorized(
            session,
            "GET",
            path,
            params=params,
            headers={"Accept-Encoding": "identity", **(headers or {})},
            timeout=timeout,
            stream_response=True,
        )
        try:
            yield response
        finally:
            try:
                await close_download_response(response)
            except (httpx.HTTPError, TimeoutError) as exc:
                raise GatewayError(status=503, code="APPLICATION_API_UNAVAILABLE") from exc

    async def _verified_download_body(
        self,
        response: httpx.Response,
        *,
        error_code: str,
        maximum_bytes: int,
        minimum_bytes: int = 1,
        expected_length: int | None = None,
        expected_sha256: str | None = None,
        prefixes: tuple[bytes, ...] = (),
    ) -> DownloadContent:
        try:
            return await read_verified_download(
                response,
                slots=self._download_slots,
                maximum_bytes=maximum_bytes,
                minimum_bytes=minimum_bytes,
                expected_length=expected_length,
                expected_sha256=expected_sha256,
                prefixes=prefixes,
            )
        except DownloadInvalid as exc:
            raise GatewayError(status=502, code=error_code) from exc
        except DownloadCapacityBusy as exc:
            raise GatewayError(status=503, code="DOWNLOAD_CAPACITY_BUSY") from exc
        except (httpx.HTTPError, TimeoutError) as exc:
            raise GatewayError(status=503, code="APPLICATION_API_UNAVAILABLE") from exc

    @staticmethod
    def _document(response: httpx.Response) -> dict[str, Any]:
        try:
            value = response.json()
        except ValueError as exc:
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc
        if not isinstance(value, dict):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return value

    @classmethod
    def _data(cls, response: httpx.Response) -> dict[str, Any]:
        data = cls._document(response).get("data")
        if not isinstance(data, dict):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return data

    @classmethod
    def _list_data(cls, response: httpx.Response) -> list[dict[str, Any]]:
        data = cls._document(response).get("data")
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID")
        return data

    async def close(self) -> None:
        await self._client.aclose()
        await self.observe.close()


EXPLORER_SPECS: dict[ExplorerEntity, tuple[str, tuple[str, ...], str | None]] = {
    ExplorerEntity.WORKFLOWS: (
        "/api/v1/workflows",
        ("workflow_id", "state", "stage", "current_step_key", "created_at", "updated_at"),
        "/api/v1/workflows/{identifier}",
    ),
    ExplorerEntity.ITEMS: (
        "/api/v1/items",
        ("item_id", "lifecycle_state", "current_revision_id", "created_at"),
        "/api/v1/items/{identifier}",
    ),
    ExplorerEntity.ITEM_REVISIONS: (
        "/api/v1/items",
        (
            "item_revision_id",
            "item_id",
            "revision_number",
            "revision_state",
            "workflow_id",
            "created_at",
        ),
        "/api/v1/item-revisions/{identifier}",
    ),
    ExplorerEntity.CONTENT_PACK_RELEASES: (
        "/api/v1/content-pack-releases",
        ("content_pack_release_id", "pack_key", "release_version", "release_state", "created_at"),
        "/api/v1/content-pack-releases/{identifier}",
    ),
    ExplorerEntity.USAGE_PLANS: (
        "/api/v1/usage-plans",
        ("usage_plan_id", "item_id", "usage_type", "status", "created_at"),
        "/api/v1/usage-plans/{identifier}",
    ),
    ExplorerEntity.USAGE_RECORDS: (
        "/api/v1/usage-records",
        ("usage_record_id", "usage_plan_id", "item_id", "status", "created_at"),
        "/api/v1/usage-records/{identifier}",
    ),
    ExplorerEntity.WORKFLOW_EVENTS: (
        "/api/v1/events",
        ("event_id", "aggregate_type", "aggregate_id", "event_type", "new_state", "created_at"),
        None,
    ),
    ExplorerEntity.WORKFLOW_COMMANDS: (
        "/api/v1/events",
        ("event_id", "aggregate_id", "event_type", "actor_id", "created_at"),
        None,
    ),
}

OBSERVE_EXACT_ENTITIES: dict[ExplorerEntity, tuple[str, tuple[str, ...]]] = {
    ExplorerEntity.STEP_RUNS: (
        "/observe/api/v1/workflows/{identifier}",
        (
            "step_run_id",
            "step_key",
            "attempt",
            "state",
            "platform_job_id",
            "started_at",
            "finished_at",
        ),
    ),
    ExplorerEntity.JOBS: (
        "/observe/api/v1/jobs/{identifier}",
        (
            "job_id",
            "status",
            "task_type",
            "worker_slot_id",
            "created_at",
            "updated_at",
            "completed_at",
        ),
    ),
    ExplorerEntity.ARTIFACTS: (
        "/observe/api/v1/artifacts/{identifier}",
        ("artifact_id", "artifact_type", "approved", "job_id", "created_at"),
    ),
    ExplorerEntity.ARTIFACT_REVISIONS: (
        "/observe/api/v1/artifacts/{identifier}",
        ("revision_id", "content_hash", "manifest_hash", "content_bytes", "approved", "created_at"),
    ),
}


def _tokens(data: dict[str, Any]) -> ApiTokens:
    try:
        access = str(data["access_token"])
        refresh = str(data["refresh_token"])
        access_expiry = _datetime(data["access_expires_at"])
        refresh_expiry = _datetime(data["refresh_expires_at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise GatewayError(status=502, code="APPLICATION_API_AUTH_RESPONSE_INVALID") from exc
    if not access.startswith("eom_at_") or not refresh.startswith("eom_rt_"):
        raise GatewayError(status=502, code="APPLICATION_API_AUTH_RESPONSE_INVALID")
    return ApiTokens(access, refresh, access_expiry, refresh_expiry)


def _datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp missing")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp must be UTC")
    return parsed.astimezone(UTC)


def _gateway_error(response: httpx.Response) -> GatewayError:
    code = "APPLICATION_API_REQUEST_FAILED"
    try:
        value = response.json()
        if isinstance(value, dict) and isinstance(value.get("error_code"), str):
            candidate = value["error_code"]
            if candidate.replace("_", "").isalnum() and candidate.upper() == candidate:
                code = candidate[:64]
    except ValueError:
        pass
    return GatewayError(status=response.status_code, code=code)


def _operator_view(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("schema_version") != "auth-current-account/1.0":
        raise GatewayError(status=502, code="APPLICATION_API_OPERATOR_INVALID")
    roles = value.get("roles", [])
    permissions = value.get("effective_permissions", [])
    if not isinstance(roles, list) or not all(isinstance(item, str) for item in roles):
        raise GatewayError(status=502, code="APPLICATION_API_OPERATOR_INVALID")
    if not isinstance(permissions, list) or not all(isinstance(item, str) for item in permissions):
        raise GatewayError(status=502, code="APPLICATION_API_OPERATOR_INVALID")
    result: dict[str, Any] = {}
    for key in ("operator_id", "username", "display_name", "password_change_required"):
        item = value.get(key)
        if isinstance(item, (str, bool)):
            result[key] = item
    resource_version = value.get("resource_version")
    if (
        not isinstance(resource_version, int)
        or isinstance(resource_version, bool)
        or resource_version < 1
    ):
        raise GatewayError(status=502, code="APPLICATION_API_OPERATOR_INVALID")
    result["resource_version"] = resource_version
    result["roles"] = roles
    result["effective_permissions"] = permissions
    return result


def _operator_command_headers(
    value: StudioOperatorReasonCommand | StudioOperatorVersionCommand,
) -> dict[str, str]:
    return {
        "Idempotency-Key": value.idempotency_key,
        "If-Match": f'"v{value.expected_resource_version}"',
    }


def _codex_account(value: dict[str, Any]) -> dict[str, Any]:
    try:
        return CodexAccountStatusView.model_validate(value).model_dump(mode="json")
    except ValueError as exc:
        raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc


def _codex_control_command(value: dict[str, Any]) -> dict[str, Any]:
    try:
        return CodexControlCommandStatusView.model_validate(value).model_dump(mode="json")
    except ValueError as exc:
        raise GatewayError(status=502, code="APPLICATION_API_RESPONSE_INVALID") from exc


def _require_id(value: str, prefix: str) -> None:
    if not value.startswith(prefix) or ID_PATTERN.fullmatch(value) is None:
        raise GatewayError(status=422, code="RESOURCE_ID_INVALID")


def _knowledge_analysis_batch(value: dict[str, Any]) -> KnowledgeAnalysisBatchStatus:
    return KnowledgeAnalysisBatchStatus.model_validate(
        {
            "batch_id": value["batch_id"],
            "state": value["state"],
            "total_range_count": value["total_range_count"],
            "accepted_range_count": value["accepted_range_count"],
            "failed_range_count": value["failed_range_count"],
            "failure_code": value.get("failure_code"),
            "resource_version": value["resource_version"],
            "created_at": value["created_at"],
            "started_at": value.get("started_at"),
            "completed_at": value.get("completed_at"),
            "updated_at": value["updated_at"],
        }
    )


def _require_generic_id(value: str) -> None:
    if ID_PATTERN.fullmatch(value) is None:
        raise GatewayError(status=422, code="RESOURCE_ID_INVALID")


def _sanitize_observe_workflow(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    result: dict[str, Any] = dict(sanitize_mapping(value))
    for key in ("step_runs", "approvals", "events"):
        values = value.get(key, [])
        if isinstance(values, list):
            result[key] = [sanitize_mapping(item) for item in values if isinstance(item, dict)]
    return result


def _filtered_rows(
    values: list[dict[str, Any]], columns: tuple[str, ...], query: ExplorerQuery
) -> list[dict[str, Any]]:
    rows = [
        {key: sanitize_mapping({key: value.get(key)}).get(key) for key in columns}
        for value in values
    ]
    if query.status:
        rows = [
            row
            for row in rows
            if query.status
            in {
                str(row.get(key) or "")
                for key in ("state", "status", "revision_state", "release_state")
            }
        ]
    timestamp_key = "updated_at" if query.sort.startswith("updated") else "created_at"
    if query.date_from:
        rows = [row for row in rows if _row_time(row.get(timestamp_key)) >= query.date_from]
    if query.date_to:
        rows = [row for row in rows if _row_time(row.get(timestamp_key)) <= query.date_to]
    rows.sort(
        key=lambda row: (str(row.get(timestamp_key) or ""), str(next(iter(row.values()), ""))),
        reverse=query.sort.endswith("desc"),
    )
    return rows[: query.limit]


def _row_time(value: object) -> datetime:
    if isinstance(value, str):
        try:
            return _datetime(value)
        except ValueError:
            pass
    return datetime.min.replace(tzinfo=UTC)
