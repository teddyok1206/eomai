"""Immutable workflow definition and placeholder role contracts."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Any, Literal, cast

from eom_catalog_contracts import (
    AnchorId,
    AssessmentItemContent,
    AssessmentItemContentV2,
    AssessmentItemContentV3,
    ContentTeamMaterialRequirementV1,
    ContentTeamMaterialRequirementV2,
    EducationalRetrievalRequirement,
    EducationalRetrievalRequirementV2,
    EducationalRetrievalRequirementV3,
    EquationBlock,
    ExternalItemLearningResult,
    IntegratedScienceCurriculumScope,
    ItemScore,
    ItemSolution,
    KnowledgeAnalysisRequestV2,
    KnowledgeAnalysisRequestV3,
    KnowledgeAnalysisRequestV4,
    KnowledgeAnalysisRequestV5,
    KnowledgeAnalysisRequestV6,
    KnowledgeAnalysisRequestV7,
    KnowledgeAnalysisRequestV8,
    KnowledgeAnalysisRequestV9,
    KnowledgeAnalysisRequestV10,
    KnowledgeAnalysisRequestV11,
    KnowledgeAnalysisWorkerProposal,
    KnowledgeAnalysisWorkerProposalV2,
    KnowledgeAnalysisWorkerProposalV3,
    KnowledgeAnalysisWorkerProposalV4,
    KnowledgeAnalysisWorkerProposalV5,
    KnowledgeAnalysisWorkerProposalV6,
    KnowledgeAnalysisWorkerProposalV7,
    KnowledgeAnalysisWorkerProposalV8,
    LegacyItemEditorialCompatibilityProposal,
    LegacyItemEditorialCompatibilityRequest,
    LegacyItemExtractionRequest,
    LegacyItemExtractionResult,
    ParagraphBlock,
    ReviewTextbookEvidence,
    SingleChoiceInteraction,
    StatementSetBlock,
    TableBlock,
    normalize_reviewed_authoring_guidance,
    validate_content_team_material_selection,
    validate_integrated_science_curriculum_scope,
    validate_item_reference_contract,
    validate_reviewed_authoring_guidance,
)
from eom_catalog_contracts.external_item_learning_result_v2 import ExternalItemLearningResultV2
from eom_catalog_contracts.inference_transfer_pair_result_v11 import PairComparisonResultV11
from eom_catalog_contracts.item_inference_transfer import PairComparisonResult
from eom_catalog_contracts.material_knowledge_analysis import KnowledgeAnalysisRequestV12
from eom_catalog_contracts.material_learning import (
    MaterialDiscoveryResult,
    MaterialExtractionResultV2,
    MaterialLearningResult,
)
from eom_catalog_contracts.material_native_visual_coverage import MaterialNativeVisualCoverage
from eom_catalog_contracts.mock_exam_production_plan import ContentTeamMockExamSlotV1
from eom_catalog_contracts.office_item_learning import (
    CreativeLearningWorkInput,
    OfficeVisualBindings,
)
from eom_identifiers import content_sha256
from eom_image_contracts import sanitize_svg_overlay
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from eom_workflow.creative_learning_profile import CREATIVE_LEARNING_PRESET_KEYS
from eom_workflow.document_review import (
    PairedDocumentReviewOutput,
    PairedDocumentReviewOutputV3,
    PairedDocumentReviewOutputV4,
    PairedDocumentReviewRequest,
    PairedDocumentReviewRequestV2,
    PairedDocumentReviewWorkerRequest,
    PairedDocumentReviewWorkerRequestV2,
    PairedDocumentReviewWorkerRequestV3,
    PdfDocumentReviewOutput,
    PdfDocumentReviewOutputV4,
    PdfDocumentReviewOutputV5,
    PdfDocumentReviewRequest,
    PdfDocumentReviewRequestV2,
    PdfDocumentReviewWorkerRequest,
    PdfDocumentReviewWorkerRequestV5,
    PdfDocumentReviewWorkerRequestV7,
)
from eom_workflow.inference_transfer import (
    InferenceTransferPairWorkerRequest,
    InferenceTransferPairWorkerRequestV11,
)
from eom_workflow.item_production_settings import (
    ItemProductionSettingsOutput,
    ItemProductionSettingsWork,
    ItemProductionSettingsWorkerRequest,
)
from eom_workflow.kakao_concept_request import KakaoConceptWorkerRequest
from eom_workflow.kakao_report_request import REPORT_ROLE_PROTOCOL, KakaoReportWorkerRequest
from eom_workflow.material_learning_request import (
    MaterialLearningWorkerRequest,
    MaterialLearningWorkerRequestV2,
    MaterialLearningWorkerRequestV3,
    parse_material_learning_worker_request,
)


def _require_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must use UTC")
    return value


UtcDatetime = Annotated[datetime, AfterValidator(_require_utc)]
JobId = Annotated[str, Field(pattern=r"^job_[0-9a-f]{32}$")]
WorkflowId = Annotated[str, Field(pattern=r"^workflow_[0-9a-f]{32}$")]
StepRunId = Annotated[str, Field(pattern=r"^steprun_[0-9a-f]{32}$")]
ArtifactId = Annotated[str, Field(pattern=r"^artifact_[0-9a-f]{32}$")]
RevisionId = Annotated[str, Field(pattern=r"^rev_[0-9a-f]{32}$")]
Sha256 = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)


class StepType(StrEnum):
    AGENT = "agent"
    DECISION = "decision"
    HUMAN_GATE = "human_gate"
    TERMINAL = "terminal"


class DecisionOperator(StrEnum):
    INPUT_EQUALS = "input_equals"
    INPUT_IN = "input_in"
    STEP_SUCCEEDED = "step_succeeded"
    STEP_SKIPPED = "step_skipped"
    APPROVAL_DECISION = "approval_decision"
    STEP_RESULT_IMAGE_COUNT = "step_result_image_count"


class WorkflowLimits(FrozenModel):
    max_rework_cycles: int = Field(ge=0, le=10)
    max_step_attempts: int = Field(ge=1, le=10)


class AutomaticReviewReworkPolicy(FrozenModel):
    """Definition-owned source and target for bounded review-driven rework."""

    source_review_step: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    target_authoring_step: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")


class AgentStep(FrozenModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    type: Literal["agent"]
    worker_role: Literal["authoring", "image", "review", "item_management", "support"]
    result_schema: str = Field(pattern=r"^[a-z][a-z-]+-result@[0-9]+\.[0-9]+$")
    on_success: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")


class DecisionStep(FrozenModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    type: Literal["decision"]
    operator: DecisionOperator
    field: str = Field(pattern=r"^(?:/(?:[^~/]|~[01])*)+$")
    branches: dict[str, str] = Field(min_length=1, max_length=10)
    source_step: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,63}$")

    @model_validator(mode="after")
    def validate_source(self) -> DecisionStep:
        if self.operator == DecisionOperator.STEP_RESULT_IMAGE_COUNT:
            if self.source_step is None:
                raise ValueError("step-result decisions require one source step")
        elif self.source_step is not None:
            raise ValueError("input decisions cannot declare a source step")
        return self


class HumanGateStep(FrozenModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    type: Literal["human_gate"]
    allowed_actor_roles: tuple[Literal["reviewer", "admin"], ...] = Field(min_length=1)
    allowed_rework_targets: tuple[str, ...] = Field(min_length=1)
    on_approve: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")


class TerminalStep(FrozenModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    type: Literal["terminal"]
    terminal_status: Literal["COMPLETED"]


StepDefinition = Annotated[
    AgentStep | DecisionStep | HumanGateStep | TerminalStep,
    Field(discriminator="type"),
]


class WorkflowDefinition(FrozenModel):
    schema_version: Literal["1.0"]
    definition_key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    definition_version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    start_step: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    limits: WorkflowLimits
    automatic_review_rework: AutomaticReviewReworkPolicy | None = None
    steps: tuple[StepDefinition, ...] = Field(min_length=2, max_length=64)


class WorkerRequest(FrozenModel):
    request_name: Literal[
        "PLACEHOLDER_REQUEST",
        "KNOWLEDGE_ITEM_REQUEST",
        "GENERATED_KNOWLEDGE_ITEM_REQUEST",
    ]
    image_mode: Literal["skip", "required"]


class KnowledgeAnalysisWorkerRequest(FrozenModel):
    request_name: Literal["KNOWLEDGE_ANALYSIS_REQUEST"] = "KNOWLEDGE_ANALYSIS_REQUEST"
    analysis_request: (
        KnowledgeAnalysisRequestV2
        | KnowledgeAnalysisRequestV3
        | KnowledgeAnalysisRequestV4
        | KnowledgeAnalysisRequestV5
        | KnowledgeAnalysisRequestV6
        | KnowledgeAnalysisRequestV7
        | KnowledgeAnalysisRequestV8
        | KnowledgeAnalysisRequestV9
        | KnowledgeAnalysisRequestV10
        | KnowledgeAnalysisRequestV11
        | KnowledgeAnalysisRequestV12
    )


class LegacyItemExtractionWorkerRequest(FrozenModel):
    request_name: Literal["LEGACY_ITEM_EXTRACTION_REQUEST"] = "LEGACY_ITEM_EXTRACTION_REQUEST"
    extraction_request: LegacyItemExtractionRequest


class ExternalItemLearningWorkerRequest(FrozenModel):
    request_name: Literal["EXTERNAL_ITEM_LEARNING_REQUEST"] = "EXTERNAL_ITEM_LEARNING_REQUEST"
    work_input: CreativeLearningWorkInput


class LegacyItemEditorialCompatibilityWorkerRequest(FrozenModel):
    request_name: Literal["LEGACY_ITEM_EDITORIAL_COMPATIBILITY_REQUEST"] = (
        "LEGACY_ITEM_EDITORIAL_COMPATIBILITY_REQUEST"
    )
    compatibility_request: LegacyItemEditorialCompatibilityRequest


class CustomerSupportDiagnostics(FrozenModel):
    """Small server-authored facts supplied to a read-only support worker."""

    observed_at: UtcDatetime
    browser_route: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
        pattern=r"^/[^\x00-\x1f?#]*$",
    )
    inquiry_id: str | None = Field(default=None, pattern=r"^webreq_[0-9a-f]{24}$")
    stable_error_code: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    api_release_commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    web_release_commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")


class CustomerSupportCase(FrozenModel):
    """One immutable, bounded in-product support question."""

    schema_version: Literal["customer-support-case/1.0"] = "customer-support-case/1.0"
    category: Literal["HOW_TO", "TECHNICAL_ERROR", "CONTENT_QUALITY", "FEATURE_REQUEST"]
    subject: str = Field(
        min_length=3,
        max_length=120,
        pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]+$",
    )
    question: str = Field(
        min_length=10,
        max_length=4000,
        pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]+$",
    )
    locale: Literal["ko-KR"] = "ko-KR"
    diagnostics: CustomerSupportDiagnostics


class CustomerSupportWorkerRequest(FrozenModel):
    request_name: Literal["CUSTOMER_SUPPORT_REQUEST"] = "CUSTOMER_SUPPORT_REQUEST"
    case: CustomerSupportCase


class ItemBrief(FrozenModel):
    subject: str = Field(min_length=1, max_length=80)
    topic: str = Field(min_length=1, max_length=160)
    task_type: Literal["calculation", "conceptual", "data_interpretation"]
    difficulty: Literal["easy", "medium", "hard"]
    choice_count: Literal[5] = 5
    equation_required: Literal[True] = True
    image_required: Literal[True] = True
    quality_profile: Literal["fast", "balanced", "deep"]
    original_request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ItemBriefV2(ItemBrief):
    """Reviewed authoring intent plus an optional immutable curriculum breadcrumb."""

    schema_version: Literal["2.0"] = "2.0"
    authoring_guidance: str = Field(min_length=10, max_length=2000)
    authoring_guidance_sha256: Sha256
    curriculum_scope: IntegratedScienceCurriculumScope | None = None

    @field_validator("authoring_guidance")
    @classmethod
    def normalize_authoring_guidance(cls, value: str) -> str:
        return normalize_reviewed_authoring_guidance(value)

    @model_validator(mode="after")
    def validate_authoring_guidance_hash(self) -> ItemBriefV2:
        validate_reviewed_authoring_guidance(
            self.authoring_guidance, self.authoring_guidance_sha256
        )
        if self.curriculum_scope is not None:
            validate_integrated_science_curriculum_scope(self.curriculum_scope)
        return self


class ContentTeamItemBrief(FrozenModel):
    """Reviewed intent without EOM-authored content-shape requirements."""

    schema_version: Literal["3.0"] = "3.0"
    subject: str = Field(min_length=1, max_length=80)
    topic: str = Field(min_length=1, max_length=160)
    task_type: str = Field(min_length=1, max_length=80)
    difficulty: str = Field(min_length=1, max_length=80)
    authoring_guidance: str = Field(min_length=10, max_length=2000)
    authoring_guidance_sha256: Sha256
    curriculum_scope: IntegratedScienceCurriculumScope | None = None
    mock_exam_slot: ContentTeamMockExamSlotV1 | None = None
    original_request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("authoring_guidance")
    @classmethod
    def normalize_authoring_guidance(cls, value: str) -> str:
        return normalize_reviewed_authoring_guidance(value)

    @model_validator(mode="after")
    def validate_authoring_guidance_hash(self) -> ContentTeamItemBrief:
        validate_reviewed_authoring_guidance(
            self.authoring_guidance, self.authoring_guidance_sha256
        )
        if self.curriculum_scope is not None:
            validate_integrated_science_curriculum_scope(self.curriculum_scope)
        if self.mock_exam_slot is not None:
            if self.curriculum_scope is None:
                raise ValueError("mock-exam slot requires one resolved curriculum scope")
            if (
                self.curriculum_scope.selected_unit_key
                != self.mock_exam_slot.curriculum_selected_unit_key
                or self.curriculum_scope.large_unit_key != self.mock_exam_slot.large_unit_key
                or self.difficulty != self.mock_exam_slot.preferred_difficulty
                or self.task_type != self.mock_exam_slot.preferred_material_profiles[0]
            ):
                raise ValueError("content-team brief differs from its typed mock-exam slot")
        return self


class ContentTeamItemBriefV4(ContentTeamItemBrief):
    """Reviewed content-team intent with an explicit student-visible material form."""

    schema_version: Literal["4.0"] = "4.0"  # type: ignore[assignment]
    material_requirement: ContentTeamMaterialRequirementV1

    @model_validator(mode="after")
    def validate_authoring_guidance_hash(self) -> ContentTeamItemBriefV4:
        validate_reviewed_authoring_guidance(
            self.authoring_guidance,
            self.authoring_guidance_sha256,
        )
        if self.curriculum_scope is not None:
            validate_integrated_science_curriculum_scope(self.curriculum_scope)
        if self.mock_exam_slot is not None:
            if self.curriculum_scope is None:
                raise ValueError("mock-exam slot requires one resolved curriculum scope")
            if (
                self.curriculum_scope.selected_unit_key
                != self.mock_exam_slot.curriculum_selected_unit_key
                or self.curriculum_scope.large_unit_key != self.mock_exam_slot.large_unit_key
                or self.difficulty != self.mock_exam_slot.preferred_difficulty
            ):
                raise ValueError("content-team V4 brief differs from its typed mock-exam slot")
            validate_content_team_material_selection(
                self.material_requirement,
                task_type=self.task_type,
                allowed_forms=self.mock_exam_slot.preferred_material_profiles,
                inquiry_required=self.mock_exam_slot.inquiry_required,
            )
        return self


class ContentTeamItemBriefV5(ContentTeamItemBriefV4):
    """Natural-presentation successor with an explicit IMAGE supporting-data decision."""

    schema_version: Literal["5.0"] = "5.0"  # type: ignore[assignment]
    material_requirement: ContentTeamMaterialRequirementV2


class StimulusAssetSelection(FrozenModel):
    asset_key: Literal["eom-question-template-reference-v1"]


class ContentPackSelection(FrozenModel):
    pack_key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    environment: Literal["development", "test"]


class WorkflowProductionOccurrence(FrozenModel):
    """One orchestrator-owned occurrence included only in Workflow identity."""

    schema_version: Literal["workflow-production-occurrence/1.0"] = (
        "workflow-production-occurrence/1.0"
    )
    production_request_id: str = Field(pattern=r"^productionreq_[0-9a-f]{32}$")
    workflow_call_id: str = Field(pattern=r"^workflowcall_[0-9a-f]{32}$")


class ExpectedWorkflowResolution(FrozenModel):
    """Exact immutable catalog and control-plane dependencies required at start."""

    schema_version: Literal["workflow-expected-resolution/1.0"] = "workflow-expected-resolution/1.0"
    workflow_definition_key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    content_pack_release_id: str = Field(pattern=r"^packrel_[0-9a-f]{32}$")
    content_pack_key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    content_pack_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    content_pack_bundle_sha256: Sha256
    content_pack_source_tree_sha256: Sha256
    execution_preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    execution_preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    execution_preset_key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,127}$")
    execution_preset_content_sha256: Sha256


class WorkflowProfiles(FrozenModel):
    authoring: str = Field(pattern=r"^[a-z][a-z0-9-]{2,127}$")
    review: str = Field(pattern=r"^[a-z][a-z0-9-]{2,127}$")
    image: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{2,127}$")
    registration: str = Field(pattern=r"^[a-z][a-z0-9-]{2,127}$")


class SourceIntakeSelection(FrozenModel):
    batch_ids: tuple[Annotated[str, Field(pattern=r"^intake_[0-9a-f]{32}$")], ...] = Field(
        max_length=100
    )


class RegistryIntent(FrozenModel):
    mode: Literal["CREATE_ITEM", "REVISE_ITEM"]
    item_id: str | None = Field(default=None, pattern=r"^item_[0-9a-f]{32}$")
    base_revision_id: str | None = Field(default=None, pattern=r"^itemrev_[0-9a-f]{32}$")

    @model_validator(mode="after")
    def validate_revision_pointers(self) -> RegistryIntent:
        has_pointers = self.item_id is not None or self.base_revision_id is not None
        if self.mode == "CREATE_ITEM" and has_pointers:
            raise ValueError("CREATE_ITEM cannot include existing Item pointers")
        if self.mode == "REVISE_ITEM" and (self.item_id is None or self.base_revision_id is None):
            raise ValueError("REVISE_ITEM requires Item and base revision pointers")
        return self


class WorkflowRequest(FrozenModel):
    request_name: Literal[
        "PLACEHOLDER_REQUEST",
        "KNOWLEDGE_ITEM_REQUEST",
        "GENERATED_KNOWLEDGE_ITEM_REQUEST",
        "KNOWLEDGE_ANALYSIS_REQUEST",
        "LEGACY_ITEM_EXTRACTION_REQUEST",
        "LEGACY_ITEM_EDITORIAL_COMPATIBILITY_REQUEST",
        "CUSTOMER_SUPPORT_REQUEST",
        "PDF_DOCUMENT_REVIEW_REQUEST",
        "PAIRED_DOCUMENT_REVIEW_REQUEST",
        "EXTERNAL_ITEM_LEARNING_REQUEST",
        "ITEM_PRODUCTION_SETTINGS_REQUEST",
    ]
    image_mode: Literal["skip", "required"]
    content_pack: ContentPackSelection | None = None
    profiles: WorkflowProfiles | None = None
    source_intake: SourceIntakeSelection | None = None
    registry_intent: RegistryIntent | None = None
    item_brief: (
        ItemBrief
        | ItemBriefV2
        | ContentTeamItemBriefV5
        | ContentTeamItemBriefV4
        | ContentTeamItemBrief
        | None
    ) = None
    stimulus_asset: StimulusAssetSelection | None = None
    execution_preset_key: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{2,63}$")
    educational_retrieval: (
        EducationalRetrievalRequirementV3
        | EducationalRetrievalRequirementV2
        | EducationalRetrievalRequirement
        | None
    ) = None
    production_occurrence: WorkflowProductionOccurrence | None = None
    expected_resolution: ExpectedWorkflowResolution | None = None
    analysis_request: (
        KnowledgeAnalysisRequestV2
        | KnowledgeAnalysisRequestV3
        | KnowledgeAnalysisRequestV4
        | KnowledgeAnalysisRequestV5
        | KnowledgeAnalysisRequestV6
        | KnowledgeAnalysisRequestV7
        | KnowledgeAnalysisRequestV8
        | KnowledgeAnalysisRequestV9
        | KnowledgeAnalysisRequestV10
        | KnowledgeAnalysisRequestV11
        | KnowledgeAnalysisRequestV12
        | None
    ) = None
    legacy_extraction_request: LegacyItemExtractionRequest | None = None
    external_item_learning_work: CreativeLearningWorkInput | None = None
    legacy_editorial_compatibility_request: LegacyItemEditorialCompatibilityRequest | None = None
    customer_support_case: CustomerSupportCase | None = None
    item_production_settings: ItemProductionSettingsWork | None = None
    pdf_document_review_request: PdfDocumentReviewRequestV2 | PdfDocumentReviewRequest | None = None
    document_review_textbook_evidence: ReviewTextbookEvidence | None = None
    paired_document_review_request: (
        PairedDocumentReviewRequestV2 | PairedDocumentReviewRequest | None
    ) = None

    @model_serializer(mode="wrap")
    def preserve_historical_request_wire(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, Any]:
        # Existing request hashes and retrieval bindings include explicit JSON nulls.
        # Never add the new settings key to those historical request documents.
        document = cast(dict[str, Any], handler(self))
        if self.item_production_settings is None:
            document.pop("item_production_settings", None)
        return document

    @model_validator(mode="after")
    def validate_catalog_request(self) -> WorkflowRequest:
        if self.request_name == "ITEM_PRODUCTION_SETTINGS_REQUEST":
            if (
                self.item_production_settings is None
                or self.image_mode != "skip"
                or self.model_fields_set
                - {"request_name", "image_mode", "item_production_settings"}
            ):
                raise ValueError("settings preparation accepts only its exact work input")
            return self
        if self.item_production_settings is not None:
            raise ValueError("only settings preparation may include its work input")
        if self.request_name == "EXTERNAL_ITEM_LEARNING_REQUEST":
            if (
                self.external_item_learning_work is None
                or self.image_mode != "skip"
                or self.execution_preset_key not in CREATIVE_LEARNING_PRESET_KEYS
                or any(
                    value is not None
                    for value in (
                        self.content_pack,
                        self.profiles,
                        self.source_intake,
                        self.registry_intent,
                        self.item_brief,
                        self.stimulus_asset,
                        self.educational_retrieval,
                        self.production_occurrence,
                        self.expected_resolution,
                        self.analysis_request,
                        self.legacy_extraction_request,
                        self.legacy_editorial_compatibility_request,
                        self.customer_support_case,
                        self.pdf_document_review_request,
                        self.document_review_textbook_evidence,
                        self.paired_document_review_request,
                    )
                )
            ):
                raise ValueError("creative learning requires only its pinned work input")
            return self
        if self.external_item_learning_work is not None:
            raise ValueError("only creative learning may include its work input")
        if (
            self.request_name != "PDF_DOCUMENT_REVIEW_REQUEST"
            and self.pdf_document_review_request is not None
        ):
            raise ValueError("only PDF document review may include a PDF document review request")
        if (
            isinstance(self.pdf_document_review_request, PdfDocumentReviewRequestV2)
            and self.document_review_textbook_evidence is None
        ):
            raise ValueError("extended PDF review requires its textbook evidence")
        if self.document_review_textbook_evidence is not None:
            review_hash = (
                self.pdf_document_review_request.request_sha256
                if self.request_name == "PDF_DOCUMENT_REVIEW_REQUEST"
                and self.pdf_document_review_request is not None
                else self.paired_document_review_request.request_sha256
                if self.request_name == "PAIRED_DOCUMENT_REVIEW_REQUEST"
                and isinstance(self.paired_document_review_request, PairedDocumentReviewRequest)
                and not isinstance(
                    self.paired_document_review_request, PairedDocumentReviewRequestV2
                )
                else None
            )
            if self.document_review_textbook_evidence.review_input_sha256 != review_hash:
                raise ValueError("document review textbook evidence differs from its request")
        if (
            self.request_name != "PAIRED_DOCUMENT_REVIEW_REQUEST"
            and self.paired_document_review_request is not None
        ):
            raise ValueError("only paired document review may include a paired review request")
        if (self.production_occurrence is None) != (self.expected_resolution is None):
            raise ValueError(
                "production occurrence and expected resolution must be supplied together"
            )
        if self.expected_resolution is not None:
            expected = self.expected_resolution
            if (
                self.request_name != "GENERATED_KNOWLEDGE_ITEM_REQUEST"
                or self.educational_retrieval is None
                or self.content_pack is None
                or expected.content_pack_key != self.content_pack.pack_key
                or expected.execution_preset_key != self.execution_preset_key
            ):
                raise ValueError("expected resolution differs from the catalog selection")
        required_catalog_values = (self.content_pack, self.profiles, self.registry_intent)
        if any(value is not None for value in required_catalog_values) and not all(
            value is not None for value in required_catalog_values
        ):
            raise ValueError("catalog workflow request fields must be supplied together")
        if self.source_intake is not None and self.content_pack is None:
            raise ValueError("source Intake pointers require a Content Pack")
        if (
            self.execution_preset_key is not None
            and self.content_pack is None
            and self.request_name
            not in {
                "CUSTOMER_SUPPORT_REQUEST",
                "PDF_DOCUMENT_REVIEW_REQUEST",
                "PAIRED_DOCUMENT_REVIEW_REQUEST",
            }
        ):
            raise ValueError("execution preset requires a pinned Content Pack workflow")
        if self.educational_retrieval is not None and (
            self.request_name != "GENERATED_KNOWLEDGE_ITEM_REQUEST"
            or self.execution_preset_key is None
        ):
            raise ValueError(
                "educational retrieval requires a generated item request and execution preset"
            )
        if self.educational_retrieval is not None and isinstance(
            self.item_brief, (ItemBriefV2, ContentTeamItemBrief)
        ):
            scope = self.item_brief.curriculum_scope
            if isinstance(self.educational_retrieval, EducationalRetrievalRequirementV2):
                if (
                    self.registry_intent is None
                    or self.registry_intent.mode != "CREATE_ITEM"
                    or self.registry_intent.item_id is not None
                    or self.registry_intent.base_revision_id is not None
                ):
                    raise ValueError("past-exam variation must create one new logical Item")
                if isinstance(self.educational_retrieval, EducationalRetrievalRequirementV3) and (
                    scope is None
                    or self.educational_retrieval.curriculum_root_key != scope.graph_root_stable_key
                ):
                    raise ValueError(
                        "textbook-grounded variation requires the selected curriculum graph root"
                    )
            elif (
                scope is None
                or self.educational_retrieval.curriculum_root_key != scope.graph_root_stable_key
                or self.educational_retrieval.topic_keys
            ):
                raise ValueError(
                    "V2 grounded item requests require only the selected curriculum graph root"
                )
        if self.request_name == "KNOWLEDGE_ITEM_REQUEST":
            if (
                self.content_pack is None
                or self.item_brief is None
                or self.stimulus_asset is None
                or self.image_mode != "required"
                or self.profiles is None
                or self.profiles.image is None
            ):
                raise ValueError(
                    "knowledge item workflow requires pack, brief, fixed stimulus, and image"
                )
        elif self.request_name == "GENERATED_KNOWLEDGE_ITEM_REQUEST":
            content_team_request = isinstance(self.item_brief, ContentTeamItemBrief)
            if (
                self.content_pack is None
                or self.item_brief is None
                or self.stimulus_asset is not None
            ):
                raise ValueError(
                    "generated knowledge workflow requires a source-free pack and reviewed brief"
                )
            if self.source_intake is not None and self.source_intake.batch_ids:
                raise ValueError("generated knowledge workflow cannot claim source Intake batches")
            if self.profiles is None:
                raise ValueError("generated knowledge workflow requires pinned profiles")
            if content_team_request:
                conditional_image = (
                    self.image_mode == "required" and self.profiles.image is not None
                )
                historical_no_image = self.image_mode == "skip" and self.profiles.image is None
                if not (conditional_image or historical_no_image):
                    raise ValueError(
                        "content-team image mode and profile must describe one coherent release"
                    )
            elif self.image_mode != "required" or self.profiles.image is None:
                raise ValueError(
                    "legacy generated knowledge workflow requires the pinned image role"
                )
        elif self.request_name == "KNOWLEDGE_ANALYSIS_REQUEST":
            analysis_image_mode = (
                "required"
                if isinstance(
                    self.analysis_request,
                    (KnowledgeAnalysisRequestV9, KnowledgeAnalysisRequestV10),
                )
                else "skip"
            )
            if (
                self.analysis_request is None
                or self.image_mode != analysis_image_mode
                or any(
                    value is not None
                    for value in (
                        self.content_pack,
                        self.profiles,
                        self.source_intake,
                        self.registry_intent,
                        self.item_brief,
                        self.stimulus_asset,
                        self.execution_preset_key,
                    )
                )
            ):
                raise ValueError(
                    "knowledge analysis requires one pinned request, matching image mode, "
                    "and no item fields"
                )
            if self.legacy_extraction_request is not None:
                raise ValueError("knowledge analysis cannot include a legacy extraction request")
            if self.legacy_editorial_compatibility_request is not None:
                raise ValueError(
                    "knowledge analysis cannot include an editorial compatibility request"
                )
        elif self.request_name == "LEGACY_ITEM_EXTRACTION_REQUEST":
            if (
                self.legacy_extraction_request is None
                or self.analysis_request is not None
                or self.image_mode != "skip"
                or any(
                    value is not None
                    for value in (
                        self.content_pack,
                        self.profiles,
                        self.source_intake,
                        self.registry_intent,
                        self.item_brief,
                        self.stimulus_asset,
                        self.execution_preset_key,
                        self.educational_retrieval,
                    )
                )
            ):
                raise ValueError(
                    "legacy item extraction requires one pinned request and no item fields"
                )
            if self.legacy_editorial_compatibility_request is not None:
                raise ValueError(
                    "legacy item extraction cannot include an editorial compatibility request"
                )
        elif self.request_name == "LEGACY_ITEM_EDITORIAL_COMPATIBILITY_REQUEST":
            if (
                self.legacy_editorial_compatibility_request is None
                or self.analysis_request is not None
                or self.legacy_extraction_request is not None
                or self.image_mode != "skip"
                or any(
                    value is not None
                    for value in (
                        self.content_pack,
                        self.profiles,
                        self.source_intake,
                        self.registry_intent,
                        self.item_brief,
                        self.stimulus_asset,
                        self.execution_preset_key,
                        self.educational_retrieval,
                    )
                )
            ):
                raise ValueError(
                    "legacy editorial compatibility requires one pinned request and no item fields"
                )
        elif self.request_name == "CUSTOMER_SUPPORT_REQUEST":
            if (
                self.customer_support_case is None
                or self.analysis_request is not None
                or self.legacy_extraction_request is not None
                or self.legacy_editorial_compatibility_request is not None
                or self.image_mode != "skip"
                or any(
                    value is not None
                    for value in (
                        self.content_pack,
                        self.profiles,
                        self.source_intake,
                        self.registry_intent,
                        self.item_brief,
                        self.stimulus_asset,
                        self.educational_retrieval,
                        self.production_occurrence,
                        self.expected_resolution,
                    )
                )
            ):
                raise ValueError(
                    "customer support requires one bounded case, skip image mode, and no content "
                    "or analysis fields"
                )
            if self.execution_preset_key != "customer-support":
                raise ValueError("customer support requires its exact execution preset")
        elif self.request_name == "PDF_DOCUMENT_REVIEW_REQUEST":
            if (
                self.pdf_document_review_request is None
                or self.analysis_request is not None
                or self.legacy_extraction_request is not None
                or self.legacy_editorial_compatibility_request is not None
                or self.customer_support_case is not None
                or self.image_mode != "skip"
                or any(
                    value is not None
                    for value in (
                        self.content_pack,
                        self.profiles,
                        self.source_intake,
                        self.registry_intent,
                        self.item_brief,
                        self.stimulus_asset,
                        self.educational_retrieval,
                        self.production_occurrence,
                        self.expected_resolution,
                    )
                )
            ):
                raise ValueError(
                    "PDF document review requires one immutable review request, skip image mode, "
                    "and no item or analysis fields"
                )
            if self.execution_preset_key != "pdf-document-review":
                raise ValueError("PDF document review requires its exact execution preset")
        elif self.request_name == "PAIRED_DOCUMENT_REVIEW_REQUEST":
            if (
                self.paired_document_review_request is None
                or self.pdf_document_review_request is not None
                or self.analysis_request is not None
                or self.legacy_extraction_request is not None
                or self.legacy_editorial_compatibility_request is not None
                or self.customer_support_case is not None
                or self.image_mode != "skip"
                or any(
                    value is not None
                    for value in (
                        self.content_pack,
                        self.profiles,
                        self.source_intake,
                        self.registry_intent,
                        self.item_brief,
                        self.stimulus_asset,
                        self.educational_retrieval,
                        self.production_occurrence,
                        self.expected_resolution,
                    )
                )
            ):
                raise ValueError(
                    "paired document review requires one immutable pair, skip image mode, "
                    "and no item or analysis fields"
                )
            if self.execution_preset_key != "pdf-document-review":
                raise ValueError("paired document review requires its exact execution preset")
        else:
            if (
                self.analysis_request is not None
                or self.legacy_extraction_request is not None
                or self.legacy_editorial_compatibility_request is not None
                or self.customer_support_case is not None
                or self.pdf_document_review_request is not None
                or self.paired_document_review_request is not None
            ):
                raise ValueError("non-analysis workflow cannot include an analysis request")
            if self.item_brief is not None or self.stimulus_asset is not None:
                raise ValueError("placeholder workflow cannot include a knowledge item brief")
            if self.content_pack is not None and (
                self.source_intake is None or not self.source_intake.batch_ids
            ):
                raise ValueError("placeholder Content Pack requires source Intake evidence")
        return self

    def worker_request(
        self,
    ) -> (
        WorkerRequest
        | ItemProductionSettingsWorkerRequest
        | KnowledgeAnalysisWorkerRequest
        | LegacyItemExtractionWorkerRequest
        | ExternalItemLearningWorkerRequest
        | LegacyItemEditorialCompatibilityWorkerRequest
        | CustomerSupportWorkerRequest
        | PdfDocumentReviewWorkerRequest
        | PdfDocumentReviewWorkerRequestV5
        | PdfDocumentReviewWorkerRequestV7
        | PairedDocumentReviewWorkerRequestV2
        | PairedDocumentReviewWorkerRequestV3
        | PairedDocumentReviewWorkerRequest
    ):
        if self.item_production_settings is not None:
            return ItemProductionSettingsWorkerRequest(work=self.item_production_settings)
        if self.external_item_learning_work is not None:
            return ExternalItemLearningWorkerRequest(work_input=self.external_item_learning_work)
        if self.paired_document_review_request is not None:
            if self.document_review_textbook_evidence is not None:
                return PairedDocumentReviewWorkerRequestV3(
                    review_request=self.paired_document_review_request,
                    textbook_evidence=self.document_review_textbook_evidence,
                )
            if isinstance(self.paired_document_review_request, PairedDocumentReviewRequestV2):
                return PairedDocumentReviewWorkerRequestV2(
                    review_request=self.paired_document_review_request
                )
            return PairedDocumentReviewWorkerRequest(
                review_request=self.paired_document_review_request
            )
        if self.pdf_document_review_request is not None:
            if self.document_review_textbook_evidence is not None:
                if isinstance(self.pdf_document_review_request, PdfDocumentReviewRequestV2):
                    return PdfDocumentReviewWorkerRequestV7(
                        review_request=self.pdf_document_review_request,
                        textbook_evidence=self.document_review_textbook_evidence,
                    )
                return PdfDocumentReviewWorkerRequestV5(
                    review_request=self.pdf_document_review_request,
                    textbook_evidence=self.document_review_textbook_evidence,
                )
            return PdfDocumentReviewWorkerRequest(review_request=self.pdf_document_review_request)
        if self.customer_support_case is not None:
            return CustomerSupportWorkerRequest(case=self.customer_support_case)
        if self.legacy_editorial_compatibility_request is not None:
            return LegacyItemEditorialCompatibilityWorkerRequest(
                compatibility_request=self.legacy_editorial_compatibility_request
            )
        if self.legacy_extraction_request is not None:
            return LegacyItemExtractionWorkerRequest(
                extraction_request=self.legacy_extraction_request
            )
        if self.analysis_request is not None:
            return KnowledgeAnalysisWorkerRequest(analysis_request=self.analysis_request)
        if self.request_name == "KNOWLEDGE_ANALYSIS_REQUEST":
            raise ValueError("knowledge analysis worker request is missing its pinned request")
        if self.request_name == "LEGACY_ITEM_EXTRACTION_REQUEST":
            raise ValueError("legacy extraction worker request is missing its pinned request")
        if self.request_name == "EXTERNAL_ITEM_LEARNING_REQUEST":
            raise ValueError("creative learning worker request is missing its pinned work input")
        if self.request_name == "LEGACY_ITEM_EDITORIAL_COMPATIBILITY_REQUEST":
            raise ValueError("editorial compatibility worker request is missing its pinned request")
        if self.request_name == "CUSTOMER_SUPPORT_REQUEST":
            raise ValueError("customer support worker request is missing its bounded case")
        if self.request_name == "PDF_DOCUMENT_REVIEW_REQUEST":
            raise ValueError("PDF document review worker request is missing its pinned request")
        if self.request_name == "PAIRED_DOCUMENT_REVIEW_REQUEST":
            raise ValueError("paired document review worker request is missing its pinned request")
        if self.request_name == "ITEM_PRODUCTION_SETTINGS_REQUEST":
            raise ValueError("settings preparation is missing its pinned work input")
        return WorkerRequest(request_name=self.request_name, image_mode=self.image_mode)


class ArtifactSpec(FrozenModel):
    logical_artifact_id: ArtifactId
    revision_id: RevisionId
    file_name: Literal["result.json"] = "result.json"
    media_type: Literal["application/json"] = "application/json"


class ArtifactPointer(FrozenModel):
    step_key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    attempt: int = Field(ge=1)
    job_id: JobId
    logical_artifact_id: ArtifactId
    revision_id: RevisionId
    content_hash: Sha256
    result_schema: str = Field(min_length=1, max_length=128)


class WorkflowReviewReworkDirective(FrozenModel):
    """Self-hashed decision over one exact authoring/review Artifact pair."""

    schema_version: Literal["workflow-review-rework-directive/1.0"] = (
        "workflow-review-rework-directive/1.0"
    )
    observed_rework_cycle_count: int = Field(ge=0, le=3)
    max_rework_cycles: Literal[3] = 3
    outcome: Literal["READY_FOR_HUMAN", "REWORK_AUTHORING", "HUMAN_REVIEW_REQUIRED"]
    prior_authoring: ArtifactPointer
    source_review: ArtifactPointer
    verified_blocking_finding_codes: tuple[str, ...] = Field(max_length=20)
    repairable_finding_codes: tuple[str, ...] = Field(max_length=20)
    human_required_finding_codes: tuple[str, ...] = Field(max_length=20)
    disregarded_finding_codes: tuple[str, ...] = Field(max_length=20)
    decision_sha256: Sha256

    @model_validator(mode="after")
    def exact_sources_codes_outcome_and_hash(self) -> WorkflowReviewReworkDirective:
        successor = self.model_dump(mode="json").get("schema_version") == (
            "workflow-review-rework-directive/2.0"
        )
        authoring_schema = "authoring-result@12.0" if successor else "authoring-result@11.0"
        review_schema = "review-result@12.0" if successor else "review-result@11.0"
        if (
            self.prior_authoring.step_key != "authoring"
            or self.prior_authoring.result_schema != authoring_schema
            or self.source_review.step_key != "review"
            or self.source_review.result_schema != review_schema
        ):
            raise ValueError("review rework directive source pointers differ")
        if self.prior_authoring.attempt > 10 or self.source_review.attempt > 10:
            raise ValueError("review rework directive source attempt exceeds the workflow limit")
        groups = (
            self.verified_blocking_finding_codes,
            self.repairable_finding_codes,
            self.human_required_finding_codes,
            self.disregarded_finding_codes,
        )
        for values in groups:
            if values != tuple(sorted(set(values))):
                raise ValueError("review rework finding codes must be sorted and unique")
            if any(re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", value) is None for value in values):
                raise ValueError("review rework finding code is invalid")
        repairable = set(self.repairable_finding_codes)
        human = set(self.human_required_finding_codes)
        disregarded = set(self.disregarded_finding_codes)
        if repairable & human or (repairable | human) & disregarded:
            raise ValueError("review rework finding code classes must be disjoint")
        if set(self.verified_blocking_finding_codes) != repairable | human:
            raise ValueError("verified blocking findings differ from classified findings")
        expected_outcome: str
        if human:
            expected_outcome = "HUMAN_REVIEW_REQUIRED"
        elif repairable and self.observed_rework_cycle_count < self.max_rework_cycles:
            expected_outcome = "REWORK_AUTHORING"
        elif repairable:
            expected_outcome = "HUMAN_REVIEW_REQUIRED"
        else:
            expected_outcome = "READY_FOR_HUMAN"
        if self.outcome != expected_outcome:
            raise ValueError("review rework outcome differs from its finding classes or limit")
        if (
            content_sha256(self.model_dump(mode="json", exclude={"decision_sha256"}))
            != self.decision_sha256
        ):
            raise ValueError("review rework directive hash differs")
        return self


class WorkflowReviewReworkDirectiveV2(WorkflowReviewReworkDirective):
    schema_version: Literal["workflow-review-rework-directive/2.0"] = (
        "workflow-review-rework-directive/2.0"  # type: ignore[assignment]
    )


ReviewEscalationReason = Literal[
    "CANDIDATE_FINDING_PRESENT",
    "COMPLEX_ITEM",
    "EVIDENCE_GAP",
    "EVIDENCE_UNCERTAINTY",
    "VISUAL_RISK",
]


class WorkflowReviewEscalationDirective(FrozenModel):
    """One self-hashed, plan-bound successor attempt for the same logical review step."""

    schema_version: Literal["workflow-review-escalation-directive/1.0"] = (
        "workflow-review-escalation-directive/1.0"
    )
    workflow_id: WorkflowId
    reviewed_authoring: ArtifactPointer
    source_review: ArtifactPointer
    source_attempt: int = Field(ge=1, le=10)
    next_attempt: int = Field(ge=2, le=10)
    reason_codes: tuple[ReviewEscalationReason, ...] = Field(min_length=1, max_length=5)
    structural_complexity_score: int = Field(ge=0, le=10)
    primary_model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    primary_reasoning_effort: Literal["minimal", "low", "medium", "high", "xhigh"]
    escalation_model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    escalation_reasoning_effort: Literal["minimal", "low", "medium", "high", "xhigh"]
    decision_sha256: Sha256

    @model_validator(mode="after")
    def exact_sources_attempts_candidates_and_hash(self) -> WorkflowReviewEscalationDirective:
        if (
            self.reviewed_authoring.step_key != "authoring"
            or self.reviewed_authoring.result_schema != "authoring-result@12.0"
            or self.source_review.step_key != "review"
            or self.source_review.result_schema != "review-result@12.0"
            or self.source_review.attempt != self.source_attempt
            or self.next_attempt != self.source_attempt + 1
        ):
            raise ValueError("review escalation source pointers or attempts differ")
        if self.reason_codes != tuple(sorted(set(self.reason_codes))):
            raise ValueError("review escalation reasons must be sorted and unique")
        if (self.primary_model, self.primary_reasoning_effort) == (
            self.escalation_model,
            self.escalation_reasoning_effort,
        ):
            raise ValueError("review escalation candidate must differ from the primary candidate")
        if (
            content_sha256(self.model_dump(mode="json", exclude={"decision_sha256"}))
            != self.decision_sha256
        ):
            raise ValueError("review escalation directive hash differs")
        return self


class RoleWorkerInput(FrozenModel):
    schema_version: Literal["1.0"] = "1.0"
    protocol_version: Literal[
        "workflow-role/1.0.1",
        "workflow-role/1.1.0",
        "workflow-role/1.2.0",
        "workflow-role/1.3.0",
        "workflow-role/1.4.0",
        "workflow-role/1.5.0",
        "workflow-role/1.6.0",
        "workflow-role/1.7.0",
        "workflow-role/1.8.0",
        "workflow-role/1.9.0",
        "workflow-role/1.10.0",
        "workflow-role/1.11.0",
        "workflow-role/1.12.0",
        "workflow-role/1.13.0",
        "workflow-role/1.14.0",
        "workflow-role/1.15.0",
        "workflow-role/1.16.0",
        "workflow-role/1.17.0",
        "workflow-role/1.18.0",
        "workflow-role/1.19.0",
        "workflow-role/1.20.0",
        "workflow-role/1.21.0",
        "workflow-role/1.22.0",
        "workflow-role/1.23.0",
        "workflow-role/1.24.0",
        "workflow-role/1.25.0",
        "workflow-role/1.26.0",
        "workflow-role/1.27.0",
        "workflow-role/1.28.0",
        "workflow-role/1.29.0",
        "workflow-role/1.30.0",
        "workflow-role/1.31.0",
        "workflow-role/1.32.0",
        "workflow-role/1.33.0",
        "workflow-role/1.34.0",
        "workflow-role/1.35.0",
        "workflow-role/1.36.0",
        "workflow-role/1.37.0",
        "workflow-role/1.38.0",
        "workflow-role/1.39.0",
        "workflow-role/1.40.0",
        "workflow-role/1.41.0",
        "workflow-role/1.42.0",
        "workflow-role/1.43.0",
        "workflow-role/1.44.0",
    ] = "workflow-role/1.0.1"
    job_id: JobId
    workflow_id: WorkflowId
    step_run_id: StepRunId
    attempt: int = Field(ge=1, le=10)
    role: Literal["authoring", "image", "review", "item_management", "support"]
    request: (
        WorkerRequest
        | ItemProductionSettingsWorkerRequest
        | KnowledgeAnalysisWorkerRequest
        | LegacyItemExtractionWorkerRequest
        | ExternalItemLearningWorkerRequest
        | MaterialLearningWorkerRequest
        | MaterialLearningWorkerRequestV2
        | MaterialLearningWorkerRequestV3
        | KakaoConceptWorkerRequest
        | KakaoReportWorkerRequest
        | LegacyItemEditorialCompatibilityWorkerRequest
        | CustomerSupportWorkerRequest
        | PdfDocumentReviewWorkerRequest
        | PdfDocumentReviewWorkerRequestV5
        | PdfDocumentReviewWorkerRequestV7
        | PairedDocumentReviewWorkerRequestV2
        | PairedDocumentReviewWorkerRequestV3
        | PairedDocumentReviewWorkerRequest
        | InferenceTransferPairWorkerRequest
        | InferenceTransferPairWorkerRequestV11
    )
    upstream_artifacts: tuple[ArtifactPointer, ...]
    artifact: ArtifactSpec

    @field_validator("request", mode="before")
    @classmethod
    def normalize_worker_request(
        cls, value: object
    ) -> (
        WorkerRequest
        | ItemProductionSettingsWorkerRequest
        | KnowledgeAnalysisWorkerRequest
        | LegacyItemExtractionWorkerRequest
        | ExternalItemLearningWorkerRequest
        | MaterialLearningWorkerRequest
        | MaterialLearningWorkerRequestV2
        | MaterialLearningWorkerRequestV3
        | KakaoConceptWorkerRequest
        | KakaoReportWorkerRequest
        | LegacyItemEditorialCompatibilityWorkerRequest
        | CustomerSupportWorkerRequest
        | PdfDocumentReviewWorkerRequest
        | PdfDocumentReviewWorkerRequestV5
        | PdfDocumentReviewWorkerRequestV7
        | PairedDocumentReviewWorkerRequestV2
        | PairedDocumentReviewWorkerRequestV3
        | PairedDocumentReviewWorkerRequest
        | InferenceTransferPairWorkerRequest
        | InferenceTransferPairWorkerRequestV11
    ):
        if isinstance(value, BaseModel):
            value = value.model_dump(mode="json")
        if not isinstance(value, dict):
            raise ValueError("worker request must be an object")
        if value.get("request_name") == "ITEM_PRODUCTION_SETTINGS_REQUEST":
            return ItemProductionSettingsWorkerRequest.model_validate(value)
        if value.get("request_name") == "KNOWLEDGE_ANALYSIS_REQUEST":
            return KnowledgeAnalysisWorkerRequest.model_validate(value)
        if value.get("request_name") == "LEGACY_ITEM_EXTRACTION_REQUEST":
            return LegacyItemExtractionWorkerRequest.model_validate(value)
        if value.get("request_name") == "EXTERNAL_ITEM_LEARNING_REQUEST":
            return ExternalItemLearningWorkerRequest.model_validate(value)
        if value.get("request_name") == "MATERIAL_LEARNING_REQUEST":
            return parse_material_learning_worker_request(value)
        if value.get("request_name") == "KAKAO_CONCEPT_REQUEST":
            return KakaoConceptWorkerRequest.model_validate(value)
        if value.get("request_name") == "KAKAO_REPORT_REQUEST":
            return KakaoReportWorkerRequest.model_validate(value)
        if value.get("request_name") == "LEGACY_ITEM_EDITORIAL_COMPATIBILITY_REQUEST":
            return LegacyItemEditorialCompatibilityWorkerRequest.model_validate(value)
        if value.get("request_name") == "CUSTOMER_SUPPORT_REQUEST":
            return CustomerSupportWorkerRequest.model_validate(value)
        if value.get("request_name") == "ITEM_INFERENCE_TRANSFER_PAIR_REQUEST":
            return InferenceTransferPairWorkerRequest.model_validate(value)
        if value.get("request_name") == "ITEM_INFERENCE_TRANSFER_PAIR_REQUEST_V11":
            return InferenceTransferPairWorkerRequestV11.model_validate(value)
        if value.get("request_name") == "PDF_DOCUMENT_REVIEW_REQUEST":
            nested = value.get("review_request")
            if isinstance(nested, dict) and nested.get("schema_version") == (
                "pdf-document-review-request/2.0"
            ):
                return PdfDocumentReviewWorkerRequestV7.model_validate(value)
            if "textbook_evidence" in value:
                return PdfDocumentReviewWorkerRequestV5.model_validate(value)
            return PdfDocumentReviewWorkerRequest.model_validate(value)
        if value.get("request_name") == "PAIRED_DOCUMENT_REVIEW_REQUEST":
            if "textbook_evidence" in value:
                return PairedDocumentReviewWorkerRequestV3.model_validate(value)
            nested = value.get("review_request")
            if isinstance(nested, dict) and nested.get("schema_version") == (
                "paired-document-review-request/2.0"
            ):
                return PairedDocumentReviewWorkerRequestV2.model_validate(value)
            return PairedDocumentReviewWorkerRequest.model_validate(value)
        return WorkerRequest.model_validate(
            {"request_name": value.get("request_name"), "image_mode": value.get("image_mode")}
        )

    @model_validator(mode="after")
    def inference_transfer_purpose_matches_protocol(self) -> RoleWorkerInput:
        is_report = isinstance(self.request, KakaoReportWorkerRequest)
        if is_report != (self.protocol_version == REPORT_ROLE_PROTOCOL) or (
            is_report and (self.role != "support" or self.upstream_artifacts or self.attempt != 1)
        ):
            raise ValueError("Kakao reports require their isolated one-attempt support protocol")
        is_material_knowledge = isinstance(
            self.request, KnowledgeAnalysisWorkerRequest
        ) and isinstance(self.request.analysis_request, KnowledgeAnalysisRequestV12)
        if is_material_knowledge != (self.protocol_version == "workflow-role/1.38.0") or (
            is_material_knowledge and (self.role != "support" or self.upstream_artifacts)
        ):
            raise ValueError("uploaded knowledge requires its source-only support protocol")
        is_material = isinstance(self.request, MaterialLearningWorkerRequest)
        if is_material != (self.protocol_version == "workflow-role/1.37.0") or (
            is_material and (self.role != "support" or self.upstream_artifacts)
        ):
            raise ValueError("material learning requires its isolated support protocol and input")
        is_material_v2 = isinstance(
            self.request, MaterialLearningWorkerRequestV2
        ) and not isinstance(self.request, MaterialLearningWorkerRequestV3)
        if is_material_v2 != (self.protocol_version == "workflow-role/1.39.0") or (
            is_material_v2 and (self.role != "support" or self.upstream_artifacts)
        ):
            raise ValueError(
                "material learning v2 requires its isolated support protocol and input"
            )
        is_material_v3 = isinstance(self.request, MaterialLearningWorkerRequestV3)
        if is_material_v3 != (self.protocol_version == "workflow-role/1.40.0") or (
            is_material_v3 and (self.role != "support" or self.upstream_artifacts)
        ):
            raise ValueError(
                "material learning v3 requires its isolated support protocol and input"
            )
        is_transfer = isinstance(self.request, InferenceTransferPairWorkerRequest)
        expected_protocol = (
            "workflow-role/1.30.0"
            if isinstance(self.request, InferenceTransferPairWorkerRequestV11)
            else "workflow-role/1.29.0"
        )
        if (is_transfer and self.protocol_version != expected_protocol) or (
            not is_transfer
            and self.protocol_version in {"workflow-role/1.29.0", "workflow-role/1.30.0"}
        ):
            raise ValueError(
                "inference-transfer requests require their isolated protocol successor"
            )
        if is_transfer and (self.role != "support" or self.upstream_artifacts):
            raise ValueError("inference-transfer input requires support with no upstream artifacts")
        is_extended_review = isinstance(self.request, PdfDocumentReviewWorkerRequestV7)
        if is_extended_review != (self.protocol_version == "workflow-role/1.44.0") or (
            is_extended_review and (self.role != "support" or self.upstream_artifacts)
        ):
            raise ValueError("extended single review requires its isolated support protocol")
        is_textbook_review = (
            isinstance(self.request, PdfDocumentReviewWorkerRequestV5) and not is_extended_review
        )
        if (is_textbook_review and self.protocol_version != "workflow-role/1.31.0") or (
            not is_textbook_review and self.protocol_version == "workflow-role/1.31.0"
        ):
            raise ValueError("textbook review requires its isolated protocol successor")
        is_paired_textbook_review = isinstance(self.request, PairedDocumentReviewWorkerRequestV3)
        if (is_paired_textbook_review and self.protocol_version != "workflow-role/1.32.0") or (
            not is_paired_textbook_review and self.protocol_version == "workflow-role/1.32.0"
        ):
            raise ValueError("paired textbook review requires its isolated protocol successor")
        return self


class AuthoringDraft(FrozenModel):
    title: Literal["PLACEHOLDER_CONTENT"]
    body: Literal["PLACEHOLDER_CONTENT"]


class AuthoringMetadata(FrozenModel):
    domain: Literal["placeholder"]


class AuthoringOutput(FrozenModel):
    draft: AuthoringDraft
    metadata: AuthoringMetadata


class ImageSpec(FrozenModel):
    kind: Literal["placeholder"]
    description: Literal["PLACEHOLDER_IMAGE_SPEC"]


class ImageOutput(FrozenModel):
    image_spec: ImageSpec


class Review(FrozenModel):
    decision: Literal["ready_for_human"]
    findings: tuple[Any, ...] = Field(max_length=0)
    summary: Literal["PLACEHOLDER_REVIEW"]


class ReviewOutput(FrozenModel):
    review: Review


class Registration(FrozenModel):
    result: Literal["registered_placeholder"]
    summary: Literal["PLACEHOLDER_REGISTRATION"]


class RegistrationOutput(FrozenModel):
    registration: Registration


class RoleResultBase(FrozenModel):
    schema_version: Literal["1.0"] = "1.0"
    protocol_version: Literal[
        "workflow-role/1.0.1",
        "workflow-role/1.1.0",
        "workflow-role/1.2.0",
        "workflow-role/1.3.0",
        "workflow-role/1.4.0",
        "workflow-role/1.5.0",
        "workflow-role/1.6.0",
        "workflow-role/1.7.0",
        "workflow-role/1.8.0",
        "workflow-role/1.9.0",
        "workflow-role/1.10.0",
        "workflow-role/1.11.0",
        "workflow-role/1.12.0",
        "workflow-role/1.13.0",
        "workflow-role/1.14.0",
        "workflow-role/1.15.0",
        "workflow-role/1.16.0",
        "workflow-role/1.17.0",
        "workflow-role/1.18.0",
        "workflow-role/1.19.0",
        "workflow-role/1.20.0",
        "workflow-role/1.21.0",
        "workflow-role/1.22.0",
        "workflow-role/1.23.0",
        "workflow-role/1.24.0",
        "workflow-role/1.25.0",
        "workflow-role/1.26.0",
        "workflow-role/1.27.0",
        "workflow-role/1.28.0",
        "workflow-role/1.29.0",
        "workflow-role/1.30.0",
        "workflow-role/1.31.0",
        "workflow-role/1.32.0",
        "workflow-role/1.33.0",
        "workflow-role/1.34.0",
        "workflow-role/1.35.0",
        "workflow-role/1.36.0",
        "workflow-role/1.37.0",
        "workflow-role/1.38.0",
        "workflow-role/1.39.0",
        "workflow-role/1.40.0",
        "workflow-role/1.41.0",
        "workflow-role/1.42.0",
        "workflow-role/1.43.0",
        "workflow-role/1.44.0",
    ] = "workflow-role/1.0.1"
    job_id: JobId
    workflow_id: WorkflowId
    step_run_id: StepRunId
    status: Literal["ok"] = "ok"
    artifact: ArtifactSpec
    completed_at: UtcDatetime


class ItemProductionSettingsRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.42.0"] = "workflow-role/1.42.0"
    role: Literal["authoring"] = "authoring"
    output: ItemProductionSettingsOutput


class KakaoConceptRoleResultHeader(RoleResultBase):
    """Core execution metadata; the explicit optional parser supplies the typed payload."""

    protocol_version: Literal["workflow-role/1.41.0"] = "workflow-role/1.41.0"
    role: Literal["support"] = "support"


class KakaoReportRoleResultHeader(RoleResultBase):
    """Only execution metadata belongs in the generic job and workflow layers."""

    protocol_version: Literal["workflow-role/1.43.0"] = REPORT_ROLE_PROTOCOL
    role: Literal["support"] = "support"


class AuthoringRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.0.1"] = "workflow-role/1.0.1"
    role: Literal["authoring"]
    output: AuthoringOutput


class ImageRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.0.1"] = "workflow-role/1.0.1"
    role: Literal["image"]
    output: ImageOutput


class ReviewRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.0.1"] = "workflow-role/1.0.1"
    role: Literal["review"]
    output: ReviewOutput


class RegistrationRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.0.1"] = "workflow-role/1.0.1"
    role: Literal["item_management"]
    output: RegistrationOutput


class KnowledgeAuthoringMetadata(FrozenModel):
    subject: str = Field(min_length=1, max_length=80)
    topic: str = Field(min_length=1, max_length=160)
    difficulty: Literal["easy", "medium", "hard"]
    knowledge_source_mode: Literal["general_model_knowledge"]


class KnowledgeAuthoringOutput(FrozenModel):
    content: AssessmentItemContent
    metadata: KnowledgeAuthoringMetadata


class KnowledgeAuthoringRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.1.0"] = "workflow-role/1.1.0"
    role: Literal["authoring"]
    output: KnowledgeAuthoringOutput


class KnowledgeImageReview(FrozenModel):
    decision: Literal["asset_approved"]
    artifact_revision_id: RevisionId
    summary: str = Field(min_length=1, max_length=2000)


class KnowledgeImageOutput(FrozenModel):
    image_review: KnowledgeImageReview


class KnowledgeImageRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.1.0"] = "workflow-role/1.1.0"
    role: Literal["image"]
    output: KnowledgeImageOutput


class ReviewFinding(FrozenModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    severity: Literal["info", "warning", "blocking"]
    message: str = Field(min_length=1, max_length=2000)


class KnowledgeReview(FrozenModel):
    decision: Literal["ready_for_human"]
    findings: tuple[ReviewFinding, ...] = Field(max_length=20)
    summary: str = Field(min_length=1, max_length=4000)


class KnowledgeReviewOutput(FrozenModel):
    review: KnowledgeReview


class KnowledgeReviewRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.1.0"] = "workflow-role/1.1.0"
    role: Literal["review"]
    output: KnowledgeReviewOutput


class KnowledgeRegistration(FrozenModel):
    result: Literal["ready_for_registration"]
    summary: str = Field(min_length=1, max_length=2000)


class KnowledgeRegistrationOutput(FrozenModel):
    registration: KnowledgeRegistration


class KnowledgeRegistrationRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.1.0"] = "workflow-role/1.1.0"
    role: Literal["item_management"]
    output: KnowledgeRegistrationOutput


class GeneratedImageBrief(FrozenModel):
    kind: Literal["line_graph"] = "line_graph"
    block_id: Literal["block_image"] = "block_image"
    alt_text: str = Field(min_length=1, max_length=1000)
    x_axis_label: str = Field(pattern=r"^[A-Za-z0-9 ()/_-]{1,24}$")
    y_axis_label: str = Field(pattern=r"^[A-Za-z0-9 ()/_-]{1,24}$")
    series_label: str = Field(pattern=r"^[A-Za-z0-9 ()/_-]{1,24}$")
    x_values: tuple[int, ...] = Field(min_length=2, max_length=8)
    y_values: tuple[int, ...] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def validate_series(self) -> GeneratedImageBrief:
        if len(self.x_values) != len(self.y_values):
            raise ValueError("generated image coordinates must have equal lengths")
        if any(value < -1000 or value > 1000 for value in (*self.x_values, *self.y_values)):
            raise ValueError("generated image coordinate is outside the bounded range")
        if any(right <= left for left, right in pairwise(self.x_values)):
            raise ValueError("generated image x coordinates must be strictly increasing")
        return self


def _validate_generated_item_template_contract(
    *,
    stem: ParagraphBlock,
    data_table: TableBlock,
    equation: EquationBlock,
    prompt: ParagraphBlock,
    statements: StatementSetBlock,
    interaction: SingleChoiceInteraction,
    score: ItemScore,
) -> None:
    if stem.purpose != "stem" or data_table.purpose != "data":
        raise ValueError("generated item stem or data table purpose is invalid")
    if equation.purpose != "stimulus" or equation.notation != "hancom-equation-script":
        raise ValueError("generated item equation contract is invalid")
    if prompt.purpose != "prompt":
        raise ValueError("generated item prompt purpose is invalid")
    if len(data_table.headers) != 3 or len(data_table.rows) != 1:
        raise ValueError("generated item table must be 3 columns by 1 row")
    if len(statements.statements) != 3 or tuple(item.label for item in statements.statements) != (
        "ㄱ",
        "ㄴ",
        "ㄷ",
    ):
        raise ValueError("generated item statements must be ordered ㄱ/ㄴ/ㄷ")
    if len(interaction.choices) != 5 or score.points not in {2, 3}:
        raise ValueError("generated item choice or score contract is invalid")


class GeneratedItemDraft(FrozenModel):
    schema_version: Literal["1.0"] = "1.0"
    locale: Literal["ko-KR"] = "ko-KR"
    title: str = Field(min_length=1, max_length=20_000)
    stem: ParagraphBlock
    data_table: TableBlock
    image_brief: GeneratedImageBrief
    equation: EquationBlock
    prompt: ParagraphBlock
    statements: StatementSetBlock
    interaction: SingleChoiceInteraction
    solution: ItemSolution
    score: ItemScore

    @model_validator(mode="after")
    def validate_template_shape(self) -> GeneratedItemDraft:
        _validate_generated_item_template_contract(
            stem=self.stem,
            data_table=self.data_table,
            equation=self.equation,
            prompt=self.prompt,
            statements=self.statements,
            interaction=self.interaction,
            score=self.score,
        )
        return self


class GeneratedAuthoringOutput(FrozenModel):
    draft: GeneratedItemDraft
    metadata: KnowledgeAuthoringMetadata


class GeneratedAuthoringRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.2.0"] = "workflow-role/1.2.0"
    role: Literal["authoring"]
    output: GeneratedAuthoringOutput


class GeneratedLineGraphDrawing(GeneratedImageBrief):
    width_px: Literal[800] = 800
    height_px: Literal[500] = 500
    stroke_color: Literal["blue", "green", "orange"]
    point_style: Literal["circle", "square"]


class GeneratedImageOutput(FrozenModel):
    drawing: GeneratedLineGraphDrawing
    summary: str = Field(min_length=1, max_length=2000)


class GeneratedImageRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.2.0"] = "workflow-role/1.2.0"
    role: Literal["image"]
    output: GeneratedImageOutput


class GeneratedReviewRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.2.0"] = "workflow-role/1.2.0"
    role: Literal["review"]
    output: KnowledgeReviewOutput


class GeneratedRegistrationRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.2.0"] = "workflow-role/1.2.0"
    role: Literal["item_management"]
    output: KnowledgeRegistrationOutput


class GeneratedItemDraftV4(GeneratedItemDraft):
    """Generated draft whose references are safe to assemble into canonical item content."""

    @model_validator(mode="after")
    def validate_canonical_references(self) -> GeneratedItemDraftV4:
        validate_item_reference_contract(
            block_ids=(
                self.stem.block_id,
                self.data_table.block_id,
                self.image_brief.block_id,
                self.equation.block_id,
                self.prompt.block_id,
                self.statements.block_id,
            ),
            statement_ids=tuple(statement.statement_id for statement in self.statements.statements),
            interaction=self.interaction,
            solution=self.solution,
        )
        return self


class GeneratedAuthoringOutputV4(FrozenModel):
    draft: GeneratedItemDraftV4
    metadata: KnowledgeAuthoringMetadata


class GeneratedAuthoringRoleResultV4(RoleResultBase):
    protocol_version: Literal["workflow-role/1.3.0"] = "workflow-role/1.3.0"
    role: Literal["authoring"]
    output: GeneratedAuthoringOutputV4


class GeneratedImageRoleResultV4(RoleResultBase):
    protocol_version: Literal["workflow-role/1.3.0"] = "workflow-role/1.3.0"
    role: Literal["image"]
    output: GeneratedImageOutput


class GeneratedReviewRoleResultV4(RoleResultBase):
    protocol_version: Literal["workflow-role/1.3.0"] = "workflow-role/1.3.0"
    role: Literal["review"]
    output: KnowledgeReviewOutput


class GeneratedRegistrationRoleResultV4(RoleResultBase):
    protocol_version: Literal["workflow-role/1.3.0"] = "workflow-role/1.3.0"
    role: Literal["item_management"]
    output: KnowledgeRegistrationOutput


class GeneratedLineGraphImageBriefV5(GeneratedImageBrief):
    production_route: Literal["DETERMINISTIC_SVG"] = "DETERMINISTIC_SVG"
    background_style: Literal["WHITE", "GRID", "PAPER"] = "WHITE"


class _GeneratedVectorImageBriefBase(FrozenModel):
    kind: Literal["diagram", "apparatus", "map", "particle_model", "natural_scene", "composite"]
    background_style: Literal["WHITE", "GRID", "PAPER"]
    block_id: Literal["block_image"] = "block_image"
    alt_text: str = Field(min_length=1, max_length=1000)
    scene_description: str = Field(min_length=1, max_length=4000)
    scientific_constraints: tuple[str, ...] = Field(min_length=1, max_length=16)
    required_labels: tuple[str, ...] = Field(max_length=16)

    @field_validator("alt_text", "scene_description", mode="after")
    @classmethod
    def safe_vector_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _is_safe_generated_vector_text(value, allow_layout=True):
            raise ValueError("generated vector text contains unsafe whitespace or controls")
        return value

    @field_validator("scientific_constraints", mode="after")
    @classmethod
    def safe_scientific_constraints(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(values) != len(set(values)):
            raise ValueError("generated vector text values must be unique")
        for value in values:
            if (
                not value
                or len(value) > 500
                or not _is_safe_generated_vector_text(value, allow_layout=False)
            ):
                raise ValueError("generated vector text value is unsafe")
        return values

    @field_validator("required_labels", mode="after")
    @classmethod
    def safe_required_labels(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(values) != len(set(values)):
            raise ValueError("generated vector labels must be unique")
        if any(
            not value
            or len(value) > 64
            or not _is_safe_generated_vector_text(value, allow_layout=False)
            for value in values
        ):
            raise ValueError("generated vector label is unsafe")
        return values


class GeneratedVectorImageBriefV5(_GeneratedVectorImageBriefBase):
    production_route: Literal[
        "DETERMINISTIC_SVG", "LOCAL_GENERATIVE_BACKGROUND", "HUMAN_REVIEWED_BACKGROUND"
    ]
    generation_prompt: str = Field(min_length=1, max_length=4000)
    negative_prompt: str | None = Field(default=None, max_length=2000)

    @field_validator("generation_prompt", "negative_prompt", mode="after")
    @classmethod
    def safe_generation_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _is_safe_generated_vector_text(value, allow_layout=True):
            raise ValueError("generated vector text contains unsafe whitespace or controls")
        return value


def _is_safe_generated_vector_text(value: str, *, allow_layout: bool) -> bool:
    if value != value.strip() or value != unicodedata.normalize("NFC", value):
        return False
    return all(
        (allow_layout and character in "\n\t")
        or not unicodedata.category(character).startswith("C")
        for character in value
    )


GeneratedImageBriefV5 = Annotated[
    GeneratedLineGraphImageBriefV5 | GeneratedVectorImageBriefV5,
    Field(discriminator="kind"),
]


class GeneratedItemDraftV5(FrozenModel):
    schema_version: Literal["1.0"] = "1.0"
    locale: Literal["ko-KR"] = "ko-KR"
    title: str = Field(min_length=1, max_length=20_000)
    stem: ParagraphBlock
    data_table: TableBlock
    image_brief: GeneratedImageBriefV5
    equation: EquationBlock
    prompt: ParagraphBlock
    statements: StatementSetBlock
    interaction: SingleChoiceInteraction
    solution: ItemSolution
    score: ItemScore

    @model_validator(mode="after")
    def validate_template_and_references(self) -> GeneratedItemDraftV5:
        _validate_generated_item_template_contract(
            stem=self.stem,
            data_table=self.data_table,
            equation=self.equation,
            prompt=self.prompt,
            statements=self.statements,
            interaction=self.interaction,
            score=self.score,
        )
        validate_item_reference_contract(
            block_ids=(
                self.stem.block_id,
                self.data_table.block_id,
                self.image_brief.block_id,
                self.equation.block_id,
                self.prompt.block_id,
                self.statements.block_id,
            ),
            statement_ids=tuple(statement.statement_id for statement in self.statements.statements),
            interaction=self.interaction,
            solution=self.solution,
        )
        return self


class GeneratedAuthoringOutputV5(FrozenModel):
    draft: GeneratedItemDraftV5
    metadata: KnowledgeAuthoringMetadata


class GeneratedAuthoringRoleResultV5(RoleResultBase):
    protocol_version: Literal["workflow-role/1.12.0"] = "workflow-role/1.12.0"
    role: Literal["authoring"]
    output: GeneratedAuthoringOutputV5


class GeneratedLineGraphDrawingV5(GeneratedLineGraphImageBriefV5):
    width_px: Literal[800] = 800
    height_px: Literal[500] = 500
    stroke_color: Literal["blue", "green", "orange"]
    point_style: Literal["circle", "square"]


class GeneratedVectorDrawingV5(GeneratedVectorImageBriefV5):
    width_px: Literal[800] = 800
    height_px: Literal[500] = 500
    svg_overlay: str = Field(min_length=64, max_length=65_536)


GeneratedDrawingV5 = Annotated[
    GeneratedLineGraphDrawingV5 | GeneratedVectorDrawingV5,
    Field(discriminator="kind"),
]


class GeneratedImageOutputV5(FrozenModel):
    drawing: GeneratedDrawingV5
    summary: str = Field(min_length=1, max_length=2000)


class GeneratedImageRoleResultV5(RoleResultBase):
    protocol_version: Literal["workflow-role/1.12.0"] = "workflow-role/1.12.0"
    role: Literal["image"]
    output: GeneratedImageOutputV5


class GeneratedReviewRoleResultV5(RoleResultBase):
    protocol_version: Literal["workflow-role/1.12.0"] = "workflow-role/1.12.0"
    role: Literal["review"]
    output: KnowledgeReviewOutput


class GeneratedRegistrationRoleResultV5(RoleResultBase):
    protocol_version: Literal["workflow-role/1.12.0"] = "workflow-role/1.12.0"
    role: Literal["item_management"]
    output: KnowledgeRegistrationOutput


DeterministicImageRouteReason = Literal[
    "DATA_VISUALIZATION",
    "SCIENTIFIC_SCHEMATIC",
    "GEOMETRIC_DIAGRAM",
    "MAP_OR_SPATIAL_DIAGRAM",
]
HybridImageRouteReason = Literal[
    "HUMAN_OR_ANIMAL_REQUIRED",
    "ORGANIC_OBJECT_REQUIRED",
    "REALISTIC_NATURAL_SCENE_REQUIRED",
    "COMPLEX_NATURAL_TEXTURE_REQUIRED",
]
ImageRouteReason = DeterministicImageRouteReason | HybridImageRouteReason

_DETERMINISTIC_IMAGE_ROUTE_REASONS = frozenset(
    {
        "DATA_VISUALIZATION",
        "SCIENTIFIC_SCHEMATIC",
        "GEOMETRIC_DIAGRAM",
        "MAP_OR_SPATIAL_DIAGRAM",
    }
)
_HYBRID_IMAGE_ROUTE_REASONS = frozenset(
    {
        "HUMAN_OR_ANIMAL_REQUIRED",
        "ORGANIC_OBJECT_REQUIRED",
        "REALISTIC_NATURAL_SCENE_REQUIRED",
        "COMPLEX_NATURAL_TEXTURE_REQUIRED",
    }
)


class GeneratedLineGraphImageBriefV6(GeneratedLineGraphImageBriefV5):
    route_reason: Literal["DATA_VISUALIZATION"] = "DATA_VISUALIZATION"


class GeneratedVectorImageBriefV6(_GeneratedVectorImageBriefBase):
    production_route: Literal["DETERMINISTIC_SVG", "HYBRID_LOCAL_GENERATIVE"]
    route_reason: ImageRouteReason
    generation_prompt: str | None = Field(default=None, max_length=4000)
    negative_prompt: str | None = Field(default=None, max_length=2000)

    @field_validator("generation_prompt", "negative_prompt", mode="after")
    @classmethod
    def safe_generation_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _is_safe_generated_vector_text(value, allow_layout=True):
            raise ValueError("generated vector text contains unsafe whitespace or controls")
        return value

    @model_validator(mode="after")
    def validate_route_plan(self) -> GeneratedVectorImageBriefV6:
        if self.production_route == "DETERMINISTIC_SVG":
            if self.route_reason not in _DETERMINISTIC_IMAGE_ROUTE_REASONS:
                raise ValueError("deterministic image route reason is invalid")
            if self.generation_prompt is not None or self.negative_prompt is not None:
                raise ValueError("deterministic image route cannot declare generation prompts")
        else:
            if self.route_reason not in _HYBRID_IMAGE_ROUTE_REASONS:
                raise ValueError("hybrid image route reason is invalid")
            if self.kind not in {"natural_scene", "composite"}:
                raise ValueError("hybrid image route requires a natural scene or composite")
            if self.generation_prompt is None:
                raise ValueError("hybrid image route requires a generation prompt")
        return self


GeneratedImageBriefV6 = Annotated[
    GeneratedLineGraphImageBriefV6 | GeneratedVectorImageBriefV6,
    Field(discriminator="kind"),
]


class GeneratedItemDraftV6(FrozenModel):
    schema_version: Literal["1.0"] = "1.0"
    locale: Literal["ko-KR"] = "ko-KR"
    title: str = Field(min_length=1, max_length=20_000)
    stem: ParagraphBlock
    data_table: TableBlock
    image_brief: GeneratedImageBriefV6
    equation: EquationBlock
    prompt: ParagraphBlock
    statements: StatementSetBlock
    interaction: SingleChoiceInteraction
    solution: ItemSolution
    score: ItemScore

    @model_validator(mode="after")
    def validate_template_and_references(self) -> GeneratedItemDraftV6:
        _validate_generated_item_template_contract(
            stem=self.stem,
            data_table=self.data_table,
            equation=self.equation,
            prompt=self.prompt,
            statements=self.statements,
            interaction=self.interaction,
            score=self.score,
        )
        validate_item_reference_contract(
            block_ids=(
                self.stem.block_id,
                self.data_table.block_id,
                self.image_brief.block_id,
                self.equation.block_id,
                self.prompt.block_id,
                self.statements.block_id,
            ),
            statement_ids=tuple(statement.statement_id for statement in self.statements.statements),
            interaction=self.interaction,
            solution=self.solution,
        )
        return self


class GeneratedAuthoringOutputV6(FrozenModel):
    draft: GeneratedItemDraftV6
    metadata: KnowledgeAuthoringMetadata


class GeneratedAuthoringRoleResultV6(RoleResultBase):
    protocol_version: Literal["workflow-role/1.13.0"] = "workflow-role/1.13.0"
    role: Literal["authoring"]
    output: GeneratedAuthoringOutputV6


class GeneratedLineGraphDrawingV6(GeneratedLineGraphImageBriefV6):
    width_px: Literal[800] = 800
    height_px: Literal[500] = 500
    stroke_color: Literal["blue", "green", "orange"]
    point_style: Literal["circle", "square"]


class GeneratedVectorDrawingV6(GeneratedVectorImageBriefV6):
    width_px: Literal[800] = 800
    height_px: Literal[500] = 500
    svg_overlay: str = Field(min_length=64, max_length=65_536)


GeneratedDrawingV6 = Annotated[
    GeneratedLineGraphDrawingV6 | GeneratedVectorDrawingV6,
    Field(discriminator="kind"),
]


class GeneratedImageOutputV6(FrozenModel):
    drawing: GeneratedDrawingV6
    summary: str = Field(min_length=1, max_length=2000)


class GeneratedImageRoleResultV6(RoleResultBase):
    protocol_version: Literal["workflow-role/1.13.0"] = "workflow-role/1.13.0"
    role: Literal["image"]
    output: GeneratedImageOutputV6


class GeneratedReviewRoleResultV6(RoleResultBase):
    protocol_version: Literal["workflow-role/1.13.0"] = "workflow-role/1.13.0"
    role: Literal["review"]
    output: KnowledgeReviewOutput


class GeneratedRegistrationRoleResultV6(RoleResultBase):
    protocol_version: Literal["workflow-role/1.13.0"] = "workflow-role/1.13.0"
    role: Literal["item_management"]
    output: KnowledgeRegistrationOutput


class ContentTeamAuthoringOutputV7(FrozenModel):
    """No fixed table/image/equation cardinality; the editorial contract owns the shape."""

    draft: AssessmentItemContentV2
    metadata: KnowledgeAuthoringMetadata


class ContentTeamAuthoringRoleResultV7(RoleResultBase):
    protocol_version: Literal["workflow-role/1.15.0"] = "workflow-role/1.15.0"
    role: Literal["authoring"]
    output: ContentTeamAuthoringOutputV7


class ContentTeamReviewRoleResultV7(RoleResultBase):
    protocol_version: Literal["workflow-role/1.15.0"] = "workflow-role/1.15.0"
    role: Literal["review"]
    output: KnowledgeReviewOutput


class ContentTeamRegistrationRoleResultV7(RoleResultBase):
    protocol_version: Literal["workflow-role/1.15.0"] = "workflow-role/1.15.0"
    role: Literal["item_management"]
    output: KnowledgeRegistrationOutput


CONTENT_TEAM_ILLUSTRATION_PROMPT_PREFIX = (
    "아래의 요청사항에 대한 문제의 그림을 그려줘. 내가 소스에 넣어둔 이미지 규칙을 잊지 말고 지켜"
)


class ContentTeamAuthoringRoleResultV8(RoleResultBase):
    protocol_version: Literal["workflow-role/1.17.0"] = "workflow-role/1.17.0"
    role: Literal["authoring"]
    output: ContentTeamAuthoringOutputV7


class ContentTeamIllustrationDrawingV8(FrozenModel):
    visual_ordinal: int = Field(ge=0, le=1)
    label: Literal["", "(가)", "(나)"]
    illustration_prompt: str = Field(min_length=1, max_length=4000)
    drawing: GeneratedDrawingV6

    @field_validator("illustration_prompt", mode="after")
    @classmethod
    def exact_content_team_prefix(cls, value: str) -> str:
        if not value.startswith(CONTENT_TEAM_ILLUSTRATION_PROMPT_PREFIX):
            raise ValueError("content-team illustration prompt prefix is missing")
        if not value.removeprefix(CONTENT_TEAM_ILLUSTRATION_PROMPT_PREFIX).strip():
            raise ValueError("content-team illustration prompt details are missing")
        if not _is_safe_generated_vector_text(value, allow_layout=True):
            raise ValueError("content-team illustration prompt is unsafe")
        return value

    @model_validator(mode="after")
    def bind_hybrid_provider_prompt(self) -> ContentTeamIllustrationDrawingV8:
        if (
            isinstance(self.drawing, GeneratedVectorDrawingV6)
            and self.drawing.production_route == "HYBRID_LOCAL_GENERATIVE"
            and self.drawing.generation_prompt != self.illustration_prompt
        ):
            raise ValueError("hybrid generation prompt differs from the content-team prompt")
        return self


class ContentTeamImageOutputV8(FrozenModel):
    drawings: tuple[ContentTeamIllustrationDrawingV8, ...] = Field(min_length=1, max_length=2)
    summary: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def ordered_unique_slots(self) -> ContentTeamImageOutputV8:
        ordinals = tuple(item.visual_ordinal for item in self.drawings)
        if ordinals != tuple(sorted(set(ordinals))):
            raise ValueError("content-team image slots must be unique and ordered")
        return self


class ContentTeamImageRoleResultV8(RoleResultBase):
    protocol_version: Literal["workflow-role/1.17.0"] = "workflow-role/1.17.0"
    role: Literal["image"]
    output: ContentTeamImageOutputV8


class ContentTeamReviewRoleResultV8(RoleResultBase):
    protocol_version: Literal["workflow-role/1.17.0"] = "workflow-role/1.17.0"
    role: Literal["review"]
    output: KnowledgeReviewOutput


class ContentTeamRegistrationRoleResultV8(RoleResultBase):
    protocol_version: Literal["workflow-role/1.17.0"] = "workflow-role/1.17.0"
    role: Literal["item_management"]
    output: KnowledgeRegistrationOutput


class KnowledgeAuthoringMetadataV2(FrozenModel):
    """Truthful worker provenance for general and Graph-backed generation."""

    subject: str = Field(min_length=1, max_length=80)
    topic: str = Field(min_length=1, max_length=160)
    difficulty: Literal["easy", "medium", "hard"]
    knowledge_source_mode: Literal["general_model_knowledge", "graph_grounded"]


class ContentTeamAuthoringOutputV9(FrozenModel):
    draft: AssessmentItemContentV3
    metadata: KnowledgeAuthoringMetadataV2


class ContentTeamAuthoringRoleResultV9(RoleResultBase):
    protocol_version: Literal["workflow-role/1.19.0"] = "workflow-role/1.19.0"
    role: Literal["authoring"]
    output: ContentTeamAuthoringOutputV9


class GeneratedVectorDrawingV9(GeneratedVectorDrawingV6):
    """Worker-accepted SVG already proven by the renderer's authoritative grammar."""

    svg_overlay: str = Field(
        min_length=64,
        max_length=65_536,
        json_schema_extra={
            "not": {
                "anyOf": [
                    {"pattern": "[Uu][Rr][Ll]\\s*\\("},
                    {"pattern": "<[Ll][Ii][Nn][Ee][Aa][Rr][Gg][Rr][Aa][Dd][Ii][Ee][Nn][Tt]\\b"},
                    {"pattern": "<[Rr][Aa][Dd][Ii][Aa][Ll][Gg][Rr][Aa][Dd][Ii][Ee][Nn][Tt]\\b"},
                    {"pattern": "<[Ss][Cc][Rr][Ii][Pp][Tt]\\b"},
                    {"pattern": "<[Ss][Tt][Yy][Ll][Ee]\\b"},
                    {"pattern": "<[Ff][Oo][Rr][Ee][Ii][Gg][Nn][Oo][Bb][Jj][Ee][Cc][Tt]\\b"},
                    {"pattern": "<[Ii][Mm][Aa][Gg][Ee]\\b"},
                ]
            }
        },
    )

    @model_validator(mode="after")
    def safe_svg_subset(self) -> GeneratedVectorDrawingV9:
        sanitize_svg_overlay(self.svg_overlay, self.required_labels)
        return self


GeneratedDrawingV9 = Annotated[
    GeneratedLineGraphDrawingV6 | GeneratedVectorDrawingV9,
    Field(discriminator="kind"),
]


class ContentTeamIllustrationDrawingV9(ContentTeamIllustrationDrawingV8):
    drawing: GeneratedDrawingV9


class ContentTeamImageOutputV9(FrozenModel):
    drawings: tuple[ContentTeamIllustrationDrawingV9, ...] = Field(min_length=1, max_length=2)
    summary: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def ordered_unique_slots(self) -> ContentTeamImageOutputV9:
        ordinals = tuple(item.visual_ordinal for item in self.drawings)
        if ordinals != tuple(sorted(set(ordinals))):
            raise ValueError("content-team image slots must be unique and ordered")
        return self


class ContentTeamImageRoleResultV9(RoleResultBase):
    protocol_version: Literal["workflow-role/1.19.0"] = "workflow-role/1.19.0"
    role: Literal["image"]
    output: ContentTeamImageOutputV9


class ContentTeamReviewRoleResultV9(RoleResultBase):
    protocol_version: Literal["workflow-role/1.19.0"] = "workflow-role/1.19.0"
    role: Literal["review"]
    output: KnowledgeReviewOutput


class ContentTeamRegistrationRoleResultV9(RoleResultBase):
    protocol_version: Literal["workflow-role/1.19.0"] = "workflow-role/1.19.0"
    role: Literal["item_management"]
    output: KnowledgeRegistrationOutput


DraftJsonPointer = Annotated[
    str,
    Field(
        min_length=1,
        max_length=256,
        pattern=r"^/(?:[^~/]|~0|~1)+(?:/(?:[^~/]|~0|~1)+)*$",
    ),
]
EvidenceItemId = Annotated[str, Field(pattern=r"^evidenceitem_[0-9a-f]{32}$")]


class EvidenceUsageCitationV1(FrozenModel):
    """One manifest entry and the exact authored draft locations it influenced."""

    evidence_id: str = Field(pattern=r"^evidenceitem_[0-9a-f]{32}$")
    anchor_ids: tuple[AnchorId, ...] = Field(min_length=1, max_length=32)
    application: Literal[
        "CONCEPT_GROUNDING",
        "STRUCTURE_PATTERN",
        "AVOID_COPY_CHECK",
    ]
    application_description: str = Field(min_length=1, max_length=2000)
    draft_json_paths: tuple[DraftJsonPointer, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def canonical_members(self) -> EvidenceUsageCitationV1:
        for values, label in (
            (self.anchor_ids, "anchor IDs"),
            (self.draft_json_paths, "draft JSON pointers"),
        ):
            if values != tuple(sorted(set(values))):
                raise ValueError(f"evidence usage {label} must be sorted and unique")
        return self


class EvidenceUsageV1(FrozenModel):
    """Manifest-visible Graph evidence identity and canonical, bounded citations."""

    schema_version: Literal["evidence-usage/1.0"] = "evidence-usage/1.0"
    evidence_bundle_id: str = Field(pattern=r"^evidence_[0-9a-f]{32}$")
    evidence_bundle_revision_id: str = Field(pattern=r"^evidencerev_[0-9a-f]{32}$")
    retrieval_request_id: str = Field(pattern=r"^retrieval_[0-9a-f]{32}$")
    graph_snapshot_revision_id: str = Field(pattern=r"^graphrev_[0-9a-f]{32}$")
    evidence_manifest_sha256: Sha256
    evidence_context_sha256: Sha256
    citations: tuple[EvidenceUsageCitationV1, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def canonical_positive_citation_set(self) -> EvidenceUsageV1:
        evidence_ids = tuple(item.evidence_id for item in self.citations)
        if evidence_ids != tuple(sorted(set(evidence_ids))):
            raise ValueError("evidence usage citations must have sorted unique evidence IDs")
        if not any(
            item.application in {"CONCEPT_GROUNDING", "STRUCTURE_PATTERN"}
            for item in self.citations
        ):
            raise ValueError("Graph-grounded evidence usage requires a positive citation")
        return self


class ContentTeamAuthoringOutputV10(FrozenModel):
    draft: AssessmentItemContentV3
    metadata: KnowledgeAuthoringMetadataV2
    evidence_usage: EvidenceUsageV1 | None

    @model_validator(mode="after")
    def truthful_evidence_mode(self) -> ContentTeamAuthoringOutputV10:
        grounded = self.metadata.knowledge_source_mode == "graph_grounded"
        if grounded != (self.evidence_usage is not None):
            raise ValueError("authoring evidence usage must match knowledge source mode")
        return self


class ContentTeamAuthoringRoleResultV10(RoleResultBase):
    protocol_version: Literal["workflow-role/1.20.0"] = "workflow-role/1.20.0"
    role: Literal["authoring"]
    output: ContentTeamAuthoringOutputV10


class ContentTeamImageRoleResultV10(ContentTeamImageRoleResultV9):
    protocol_version: Literal["workflow-role/1.20.0"] = "workflow-role/1.20.0"  # type: ignore[assignment]


class EvidenceAuthoringArtifactPointerV1(FrozenModel):
    logical_artifact_id: ArtifactId
    revision_id: RevisionId
    content_hash: Sha256
    result_schema: Literal["authoring-result@10.0"] = "authoring-result@10.0"


class EvidenceUsageReviewAttestationV1(FrozenModel):
    schema_version: Literal["evidence-usage-review-attestation/1.0"] = (
        "evidence-usage-review-attestation/1.0"
    )
    decision: Literal["VERIFIED"] = "VERIFIED"
    authoring_artifact: EvidenceAuthoringArtifactPointerV1
    citations: tuple[EvidenceUsageCitationV1, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def canonical_citation_receipt(self) -> EvidenceUsageReviewAttestationV1:
        evidence_ids = tuple(item.evidence_id for item in self.citations)
        if evidence_ids != tuple(sorted(set(evidence_ids))):
            raise ValueError("reviewed citations must have sorted unique evidence IDs")
        return self


class KnowledgeReviewOutputV10(FrozenModel):
    review: KnowledgeReview
    evidence_usage_attestation: EvidenceUsageReviewAttestationV1 | None


class ContentTeamReviewRoleResultV10(RoleResultBase):
    protocol_version: Literal["workflow-role/1.20.0"] = "workflow-role/1.20.0"
    role: Literal["review"]
    output: KnowledgeReviewOutputV10


class ContentTeamRegistrationRoleResultV10(ContentTeamRegistrationRoleResultV9):
    protocol_version: Literal["workflow-role/1.20.0"] = "workflow-role/1.20.0"  # type: ignore[assignment]


ReviewEvidencePurpose = Literal[
    "SCIENTIFIC_VALIDATION",
    "CURRICULUM_SCOPE",
    "ORIGINALITY_CHECK",
    "VISUAL_VALIDATION",
]


class ReviewEvidenceReferenceV1(FrozenModel):
    """One pinned manifest entry independently selected for a review purpose."""

    evidence_id: str = Field(pattern=r"^evidenceitem_[0-9a-f]{32}$")
    anchor_ids: tuple[AnchorId, ...] = Field(min_length=1, max_length=32)
    purposes: tuple[ReviewEvidencePurpose, ...] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def canonical_members(self) -> ReviewEvidenceReferenceV1:
        for values, label in (
            (self.anchor_ids, "anchor IDs"),
            (self.purposes, "purposes"),
        ):
            if values != tuple(sorted(set(values))):
                raise ValueError(f"review evidence {label} must be sorted and unique")
        return self


class ReviewVerificationClaimV1(FrozenModel):
    """Short auditable conclusion; never an unrestricted reasoning transcript."""

    claim_key: str = Field(pattern=r"^claim_[a-z0-9][a-z0-9_]{0,31}$")
    conclusion: str = Field(min_length=1, max_length=2000)
    draft_json_paths: tuple[DraftJsonPointer, ...] = Field(min_length=1, max_length=16)
    evidence_ids: tuple[EvidenceItemId, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def canonical_members(self) -> ReviewVerificationClaimV1:
        for values, label in (
            (self.draft_json_paths, "draft JSON pointers"),
            (self.evidence_ids, "evidence IDs"),
        ):
            if values != tuple(sorted(set(values))):
                raise ValueError(f"review claim {label} must be sorted and unique")
        return self


class IndependentAnswerReviewV1(FrozenModel):
    authored_answer_number: Literal["①", "②", "③", "④", "⑤"]
    derived_answer_number: Literal["①", "②", "③", "④", "⑤"]
    alignment: Literal["MATCH", "MISMATCH"]
    verification_summary: str = Field(min_length=1, max_length=4000)
    claims: tuple[ReviewVerificationClaimV1, ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def exact_alignment_and_claims(self) -> IndependentAnswerReviewV1:
        expected = (
            "MATCH" if self.authored_answer_number == self.derived_answer_number else "MISMATCH"
        )
        if self.alignment != expected:
            raise ValueError("independent answer alignment differs from the two answers")
        claim_keys = tuple(item.claim_key for item in self.claims)
        if claim_keys != tuple(sorted(set(claim_keys))):
            raise ValueError("independent answer claim keys must be sorted and unique")
        return self


class ChoiceDiagnosticV1(FrozenModel):
    number: Literal["①", "②", "③", "④", "⑤"]
    verdict: Literal["CORRECT", "DISTRACTOR"]
    rationale: str = Field(min_length=1, max_length=2000)
    draft_json_paths: tuple[DraftJsonPointer, ...] = Field(min_length=1, max_length=8)
    evidence_ids: tuple[EvidenceItemId, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def canonical_members(self) -> ChoiceDiagnosticV1:
        for values, label in (
            (self.draft_json_paths, "draft JSON pointers"),
            (self.evidence_ids, "evidence IDs"),
        ):
            if values != tuple(sorted(set(values))):
                raise ValueError(f"choice diagnostic {label} must be sorted and unique")
        return self


class StatementDiagnosticV1(FrozenModel):
    label: Literal["ㄱ", "ㄴ", "ㄷ"]
    verdict: Literal["TRUE", "FALSE"]
    rationale: str = Field(min_length=1, max_length=2000)
    draft_json_paths: tuple[DraftJsonPointer, ...] = Field(min_length=1, max_length=8)
    evidence_ids: tuple[EvidenceItemId, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def canonical_members(self) -> StatementDiagnosticV1:
        for values, label in (
            (self.draft_json_paths, "draft JSON pointers"),
            (self.evidence_ids, "evidence IDs"),
        ):
            if values != tuple(sorted(set(values))):
                raise ValueError(f"statement diagnostic {label} must be sorted and unique")
        return self


class ReviewAssessmentBase(FrozenModel):
    rationale: str = Field(min_length=1, max_length=3000)
    draft_json_paths: tuple[DraftJsonPointer, ...] = Field(max_length=16)
    evidence_ids: tuple[EvidenceItemId, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def canonical_members(self) -> ReviewAssessmentBase:
        for values, label in (
            (self.draft_json_paths, "draft JSON pointers"),
            (self.evidence_ids, "evidence IDs"),
        ):
            if values != tuple(sorted(set(values))):
                raise ValueError(f"review assessment {label} must be sorted and unique")
        return self


class ExplanationAssessmentV1(ReviewAssessmentBase):
    status: Literal["PASS", "FAIL"]


class CurriculumAssessmentV1(ReviewAssessmentBase):
    status: Literal["IN_SCOPE", "OUT_OF_SCOPE", "UNCERTAIN"]


class OriginalityAssessmentV1(ReviewAssessmentBase):
    status: Literal["DISTINCT", "TOO_SIMILAR", "INSUFFICIENT_EVIDENCE"]


class VisualAssessmentV1(ReviewAssessmentBase):
    status: Literal["CONSISTENT", "INCONSISTENT", "NOT_APPLICABLE"]


class IndependentReviewReportV1(FrozenModel):
    """Bounded public verification record for one exact authoring draft."""

    schema_version: Literal["independent-item-review/1.0"] = "independent-item-review/1.0"
    evidence_references: tuple[ReviewEvidenceReferenceV1, ...] = Field(max_length=64)
    answer_review: IndependentAnswerReviewV1
    choice_diagnostics: tuple[ChoiceDiagnosticV1, ...] = Field(min_length=5, max_length=5)
    statement_diagnostics: tuple[StatementDiagnosticV1, ...] = Field(max_length=3)
    explanation_assessment: ExplanationAssessmentV1
    curriculum_assessment: CurriculumAssessmentV1
    originality_assessment: OriginalityAssessmentV1
    visual_assessment: VisualAssessmentV1

    @model_validator(mode="after")
    def exact_coverage_and_evidence(self) -> IndependentReviewReportV1:
        references = {item.evidence_id: item for item in self.evidence_references}
        if tuple(references) != tuple(sorted(references)) or len(references) != len(
            self.evidence_references
        ):
            raise ValueError("review evidence references must have sorted unique evidence IDs")
        if tuple(item.number for item in self.choice_diagnostics) != (
            "①",
            "②",
            "③",
            "④",
            "⑤",
        ):
            raise ValueError("choice diagnostics must exactly preserve ① through ⑤ order")
        correct = tuple(
            item.number for item in self.choice_diagnostics if item.verdict == "CORRECT"
        )
        if correct != (self.answer_review.derived_answer_number,):
            raise ValueError("choice diagnostics must mark only the independently derived answer")
        labels = tuple(item.label for item in self.statement_diagnostics)
        if labels not in {(), ("ㄱ", "ㄴ", "ㄷ")}:
            raise ValueError("statement diagnostics must be absent or exactly cover ㄱ/ㄴ/ㄷ")

        scientific_ids: set[str] = set()
        for claim in self.answer_review.claims:
            scientific_ids.update(claim.evidence_ids)
        for choice in self.choice_diagnostics:
            scientific_ids.update(choice.evidence_ids)
        for statement in self.statement_diagnostics:
            scientific_ids.update(statement.evidence_ids)
        axis_ids = {
            "CURRICULUM_SCOPE": set(self.curriculum_assessment.evidence_ids),
            "ORIGINALITY_CHECK": set(self.originality_assessment.evidence_ids),
            "VISUAL_VALIDATION": set(self.visual_assessment.evidence_ids),
        }
        used = scientific_ids.union(*(values for values in axis_ids.values()))
        used.update(self.explanation_assessment.evidence_ids)
        if used != set(references):
            raise ValueError("review evidence references must exactly cover used evidence IDs")
        for evidence_id in scientific_ids.union(self.explanation_assessment.evidence_ids):
            if "SCIENTIFIC_VALIDATION" not in references[evidence_id].purposes:
                raise ValueError("scientific review evidence purpose is missing")
        for purpose, evidence_ids in axis_ids.items():
            for evidence_id in evidence_ids:
                if purpose not in references[evidence_id].purposes:
                    raise ValueError("review axis evidence purpose is missing")
        if self.visual_assessment.status == "NOT_APPLICABLE" and (
            self.visual_assessment.draft_json_paths or self.visual_assessment.evidence_ids
        ):
            raise ValueError("nonvisual review cannot claim visual paths or evidence")
        return self


class EvidenceAuthoringArtifactPointerV2(EvidenceAuthoringArtifactPointerV1):
    result_schema: Literal["authoring-result@11.0"] = "authoring-result@11.0"  # type: ignore[assignment]


class EvidenceUsageReviewAttestationV2(EvidenceUsageReviewAttestationV1):
    schema_version: Literal["evidence-usage-review-attestation/2.0"] = (
        "evidence-usage-review-attestation/2.0"  # type: ignore[assignment]
    )
    authoring_artifact: EvidenceAuthoringArtifactPointerV2


class KnowledgeReviewOutputV11(FrozenModel):
    review: KnowledgeReview
    independent_review_report: IndependentReviewReportV1
    evidence_usage_attestation: EvidenceUsageReviewAttestationV2 | None

    @model_validator(mode="after")
    def findings_match_independent_assessments(self) -> KnowledgeReviewOutputV11:
        blocking_codes = {
            finding.code for finding in self.review.findings if finding.severity == "blocking"
        }
        report = self.independent_review_report
        grounded = self.evidence_usage_attestation is not None
        scientific_ids: set[str] = set()
        for claim in report.answer_review.claims:
            scientific_ids.update(claim.evidence_ids)
        for choice in report.choice_diagnostics:
            scientific_ids.update(choice.evidence_ids)
        for statement in report.statement_diagnostics:
            scientific_ids.update(statement.evidence_ids)
        all_evidence_ids = {
            *scientific_ids,
            *report.explanation_assessment.evidence_ids,
            *report.curriculum_assessment.evidence_ids,
            *report.originality_assessment.evidence_ids,
            *report.visual_assessment.evidence_ids,
        }
        if grounded:
            if (
                not report.evidence_references
                or not scientific_ids
                or not report.curriculum_assessment.evidence_ids
            ):
                raise ValueError(
                    "Graph-grounded review requires scientific and curriculum evidence"
                )
            if report.originality_assessment.status != "INSUFFICIENT_EVIDENCE" and not (
                report.originality_assessment.evidence_ids
            ):
                raise ValueError("conclusive originality review requires comparison evidence")
        elif report.evidence_references or all_evidence_ids:
            raise ValueError("general-knowledge review cannot claim Graph evidence")
        required: dict[str, bool] = {
            "INDEPENDENT_ANSWER_MISMATCH": report.answer_review.alignment == "MISMATCH",
            "EXPLANATION_INCONSISTENT": report.explanation_assessment.status == "FAIL",
            "CURRICULUM_SCOPE_INVALID": report.curriculum_assessment.status
            in {"OUT_OF_SCOPE", "UNCERTAIN"},
            "ORIGINALITY_RISK": report.originality_assessment.status == "TOO_SIMILAR",
            "ORIGINALITY_EVIDENCE_INSUFFICIENT": (
                report.originality_assessment.status == "INSUFFICIENT_EVIDENCE"
            ),
            "VISUAL_CONTENT_INCONSISTENT": report.visual_assessment.status == "INCONSISTENT",
        }
        for code, needed in required.items():
            if needed != (code in blocking_codes):
                raise ValueError(f"review blocking finding {code} differs from its assessment")
        return self


class ContentTeamAuthoringRoleResultV11(ContentTeamAuthoringRoleResultV10):
    protocol_version: Literal["workflow-role/1.23.0"] = "workflow-role/1.23.0"  # type: ignore[assignment]


class ContentTeamImageRoleResultV11(ContentTeamImageRoleResultV10):
    protocol_version: Literal["workflow-role/1.23.0"] = "workflow-role/1.23.0"  # type: ignore[assignment]


class ContentTeamReviewRoleResultV11(RoleResultBase):
    protocol_version: Literal["workflow-role/1.23.0"] = "workflow-role/1.23.0"
    role: Literal["review"]
    output: KnowledgeReviewOutputV11


class ContentTeamRegistrationRoleResultV11(ContentTeamRegistrationRoleResultV10):
    protocol_version: Literal["workflow-role/1.23.0"] = "workflow-role/1.23.0"  # type: ignore[assignment]


ReviewVerificationTargetKind = Literal[
    "SCIENTIFIC_CLAIM",
    "ANSWER_DERIVATION",
    "CHOICE_DIAGNOSTIC",
    "STATEMENT_DIAGNOSTIC",
    "EXPLANATION_CONSISTENCY",
    "CURRICULUM_SCOPE",
    "ORIGINALITY",
    "VISUAL_RELATION",
]


class ReviewVerificationTargetV2(FrozenModel):
    """A bounded, auditable verification target selected before the final verdict."""

    target_id: str = Field(pattern=r"^target_[a-z0-9][a-z0-9_]{0,47}$")
    target_kind: ReviewVerificationTargetKind
    draft_json_paths: tuple[DraftJsonPointer, ...] = Field(min_length=1, max_length=16)
    verification_terms: tuple[
        Annotated[
            str,
            Field(
                min_length=1,
                max_length=100,
                pattern=r"^[^\x00-\x1f\x7f]+$",
            ),
        ],
        ...,
    ] = Field(min_length=1, max_length=8)
    required_source_classes: tuple[
        Literal["CURRICULUM", "TEXTBOOK", "APPROVED_ITEM", "PAST_EXAM", "INTERNAL_GUIDE"],
        ...,
    ] = Field(max_length=5)
    selected_evidence_ids: tuple[EvidenceItemId, ...] = Field(max_length=16)
    evidence_status: Literal["SUPPORTED", "INSUFFICIENT", "NOT_APPLICABLE"]
    conclusion: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def canonical_members_and_status(self) -> ReviewVerificationTargetV2:
        for values, label in (
            (self.draft_json_paths, "draft JSON pointers"),
            (self.verification_terms, "verification terms"),
            (self.required_source_classes, "required source classes"),
            (self.selected_evidence_ids, "selected evidence IDs"),
        ):
            if values != tuple(sorted(set(values))):
                raise ValueError(f"review verification target {label} must be sorted and unique")
        if self.evidence_status == "SUPPORTED" and not self.selected_evidence_ids:
            raise ValueError("supported review target requires selected evidence")
        if self.evidence_status == "NOT_APPLICABLE" and (
            self.required_source_classes or self.selected_evidence_ids
        ):
            raise ValueError("not-applicable review target cannot claim sources or evidence")
        return self


class ReviewCandidateFindingV2(FrozenModel):
    """One suspected issue after explicit confirmation, demotion, or uncertainty."""

    candidate_id: str = Field(pattern=r"^candidate_[a-z0-9][a-z0-9_]{0,47}$")
    finding_code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    axis: Literal[
        "ANSWER",
        "CHOICE",
        "STATEMENT",
        "EXPLANATION",
        "CURRICULUM",
        "ORIGINALITY",
        "VISUAL",
        "MATERIAL",
        "POLICY",
    ]
    draft_json_paths: tuple[DraftJsonPointer, ...] = Field(max_length=16)
    evidence_ids: tuple[EvidenceItemId, ...] = Field(max_length=16)
    initial_observation: str = Field(min_length=1, max_length=2000)
    disposition: Literal["CONFIRMED", "DEMOTED", "UNCERTAIN"]
    conclusion: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def canonical_members(self) -> ReviewCandidateFindingV2:
        for values, label in (
            (self.draft_json_paths, "draft JSON pointers"),
            (self.evidence_ids, "evidence IDs"),
        ):
            if values != tuple(sorted(set(values))):
                raise ValueError(f"review candidate {label} must be sorted and unique")
        return self


class ReviewSourceArtifactPointerV1(FrozenModel):
    logical_artifact_id: ArtifactId
    revision_id: RevisionId
    content_hash: Sha256
    result_schema: Literal["review-result@12.0"] = "review-result@12.0"


class ReviewEscalationAssessmentV1(FrozenModel):
    review_pass: Literal["PRIMARY", "ESCALATED"]
    inspection_order: Literal["VISUAL_FIRST", "CONTENT_FIRST"]
    structural_complexity_score: int = Field(ge=0, le=10)
    reason_codes: tuple[ReviewEscalationReason, ...] = Field(max_length=5)
    decision: Literal["NOT_REQUIRED", "REQUIRED", "COMPLETED"]
    source_review_artifact: ReviewSourceArtifactPointerV1 | None

    @model_validator(mode="after")
    def coherent_pass_and_decision(self) -> ReviewEscalationAssessmentV1:
        if self.reason_codes != tuple(sorted(set(self.reason_codes))):
            raise ValueError("review escalation reasons must be sorted and unique")
        if self.review_pass == "PRIMARY":
            if self.source_review_artifact is not None or self.decision == "COMPLETED":
                raise ValueError("primary review cannot claim an escalation source or completion")
            if (self.decision == "REQUIRED") != bool(self.reason_codes):
                raise ValueError("primary escalation decision differs from its reasons")
        elif (
            self.source_review_artifact is None
            or self.decision != "COMPLETED"
            or not self.reason_codes
        ):
            raise ValueError("escalated review requires its source, reasons, and completion")
        return self


class IndependentReviewReportV2(IndependentReviewReportV1):
    """Verification-planned item review with explicit candidate disposition and escalation."""

    schema_version: Literal["independent-item-review/2.0"] = "independent-item-review/2.0"  # type: ignore[assignment]
    verification_targets: tuple[ReviewVerificationTargetV2, ...] = Field(
        min_length=8, max_length=32
    )
    candidate_findings: tuple[ReviewCandidateFindingV2, ...] = Field(max_length=32)
    escalation_assessment: ReviewEscalationAssessmentV1

    @model_validator(mode="after")
    def exact_plan_candidate_and_escalation_invariants(self) -> IndependentReviewReportV2:
        target_ids = tuple(item.target_id for item in self.verification_targets)
        candidate_ids = tuple(item.candidate_id for item in self.candidate_findings)
        if target_ids != tuple(sorted(set(target_ids))):
            raise ValueError("review verification target IDs must be sorted and unique")
        if candidate_ids != tuple(sorted(set(candidate_ids))):
            raise ValueError("review candidate IDs must be sorted and unique")

        kinds = [item.target_kind for item in self.verification_targets]
        required = {
            "SCIENTIFIC_CLAIM",
            "ANSWER_DERIVATION",
            "CHOICE_DIAGNOSTIC",
            "EXPLANATION_CONSISTENCY",
            "CURRICULUM_SCOPE",
            "ORIGINALITY",
        }
        if not required.issubset(kinds) or kinds.count("CHOICE_DIAGNOSTIC") != 5:
            raise ValueError("review verification plan lacks required target coverage")
        expected_statements = len(self.statement_diagnostics)
        if kinds.count("STATEMENT_DIAGNOSTIC") != expected_statements:
            raise ValueError("statement verification target coverage differs")
        visual = self.visual_assessment.status != "NOT_APPLICABLE"
        if kinds.count("VISUAL_RELATION") != (1 if visual else 0):
            raise ValueError("visual verification target coverage differs")
        assessment = self.escalation_assessment
        if visual:
            if (
                assessment.inspection_order != "VISUAL_FIRST"
                or self.verification_targets[0].target_kind != "VISUAL_RELATION"
            ):
                raise ValueError("visual review must inspect the visual target first")
        elif assessment.inspection_order != "CONTENT_FIRST":
            raise ValueError("nonvisual review must use content-first inspection")

        reference_ids = {item.evidence_id for item in self.evidence_references}
        for target in self.verification_targets:
            if not set(target.selected_evidence_ids).issubset(reference_ids):
                raise ValueError("review target selects evidence outside the review references")
        for candidate in self.candidate_findings:
            if not set(candidate.evidence_ids).issubset(reference_ids):
                raise ValueError("review candidate selects evidence outside the review references")

        if assessment.review_pass == "PRIMARY":
            expected_reasons: set[str] = set()
            if any(
                item.disposition in {"CONFIRMED", "UNCERTAIN"} for item in self.candidate_findings
            ):
                expected_reasons.add("CANDIDATE_FINDING_PRESENT")
            if assessment.structural_complexity_score >= 4:
                expected_reasons.add("COMPLEX_ITEM")
            if any(
                item.evidence_status == "INSUFFICIENT"
                and item.target_kind
                in {"SCIENTIFIC_CLAIM", "ANSWER_DERIVATION", "CURRICULUM_SCOPE"}
                for item in self.verification_targets
            ):
                expected_reasons.add("EVIDENCE_GAP")
            if any(item.disposition == "UNCERTAIN" for item in self.candidate_findings):
                expected_reasons.add("EVIDENCE_UNCERTAINTY")
            if any(
                item.axis == "VISUAL" and item.disposition in {"CONFIRMED", "UNCERTAIN"}
                for item in self.candidate_findings
            ):
                expected_reasons.add("VISUAL_RISK")
            if set(assessment.reason_codes) != expected_reasons:
                raise ValueError("primary review escalation reasons differ from review evidence")
        elif any(item.disposition == "UNCERTAIN" for item in self.candidate_findings):
            raise ValueError("escalated review cannot retain uncertain candidates")
        return self


class EvidenceAuthoringArtifactPointerV3(EvidenceAuthoringArtifactPointerV2):
    result_schema: Literal["authoring-result@12.0"] = "authoring-result@12.0"  # type: ignore[assignment]


class EvidenceUsageReviewAttestationV3(EvidenceUsageReviewAttestationV2):
    schema_version: Literal["evidence-usage-review-attestation/3.0"] = (
        "evidence-usage-review-attestation/3.0"  # type: ignore[assignment]
    )
    authoring_artifact: EvidenceAuthoringArtifactPointerV3


class KnowledgeReviewOutputV12(FrozenModel):
    review: KnowledgeReview
    independent_review_report: IndependentReviewReportV2
    evidence_usage_attestation: EvidenceUsageReviewAttestationV3 | None

    @model_validator(mode="after")
    def exact_findings_grounding_and_candidates(self) -> KnowledgeReviewOutputV12:
        report = self.independent_review_report
        # Preserve all V11 answer, evidence-purpose, grounding, and assessment invariants.
        KnowledgeReviewOutputV11.model_validate(
            {
                "review": self.review.model_dump(mode="json"),
                "independent_review_report": {
                    key: value
                    for key, value in report.model_dump(mode="json").items()
                    if key
                    not in {"verification_targets", "candidate_findings", "escalation_assessment"}
                }
                | {"schema_version": "independent-item-review/1.0"},
                "evidence_usage_attestation": (
                    None
                    if self.evidence_usage_attestation is None
                    else {
                        **self.evidence_usage_attestation.model_dump(mode="json"),
                        "schema_version": "evidence-usage-review-attestation/2.0",
                        "authoring_artifact": {
                            **self.evidence_usage_attestation.authoring_artifact.model_dump(
                                mode="json"
                            ),
                            "result_schema": "authoring-result@11.0",
                        },
                    }
                ),
            }
        )
        blocking_codes = {
            finding.code for finding in self.review.findings if finding.severity == "blocking"
        }
        confirmed_codes = {
            candidate.finding_code
            for candidate in report.candidate_findings
            if candidate.disposition == "CONFIRMED"
        }
        if blocking_codes != confirmed_codes:
            raise ValueError("blocking findings must exactly equal confirmed review candidates")
        return self


class ContentTeamAuthoringRoleResultV12(ContentTeamAuthoringRoleResultV11):
    protocol_version: Literal["workflow-role/1.24.0"] = "workflow-role/1.24.0"  # type: ignore[assignment]


class ContentTeamImageRoleResultV12(ContentTeamImageRoleResultV11):
    protocol_version: Literal["workflow-role/1.24.0"] = "workflow-role/1.24.0"  # type: ignore[assignment]


class ContentTeamReviewRoleResultV12(RoleResultBase):
    protocol_version: Literal["workflow-role/1.24.0"] = "workflow-role/1.24.0"
    role: Literal["review"]
    output: KnowledgeReviewOutputV12


class ContentTeamRegistrationRoleResultV12(ContentTeamRegistrationRoleResultV11):
    protocol_version: Literal["workflow-role/1.24.0"] = "workflow-role/1.24.0"  # type: ignore[assignment]


class KnowledgeAnalysisProposalOutput(FrozenModel):
    proposal: KnowledgeAnalysisWorkerProposal


class KnowledgeAnalysisProposalRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.4.0"] = "workflow-role/1.4.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutput


class KnowledgeAnalysisProposalRoleResultV2(RoleResultBase):
    protocol_version: Literal["workflow-role/1.5.0"] = "workflow-role/1.5.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutput


class KnowledgeAnalysisProposalOutputV2(FrozenModel):
    proposal: KnowledgeAnalysisWorkerProposalV2


class KnowledgeAnalysisProposalRoleResultV3(RoleResultBase):
    protocol_version: Literal["workflow-role/1.6.0"] = "workflow-role/1.6.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV2


class KnowledgeAnalysisProposalOutputV3(FrozenModel):
    proposal: KnowledgeAnalysisWorkerProposalV3


class KnowledgeAnalysisProposalRoleResultV4(RoleResultBase):
    protocol_version: Literal["workflow-role/1.7.0"] = "workflow-role/1.7.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV3


class KnowledgeAnalysisProposalOutputV4(FrozenModel):
    proposal: KnowledgeAnalysisWorkerProposalV4


class KnowledgeAnalysisProposalRoleResultV5(RoleResultBase):
    protocol_version: Literal["workflow-role/1.8.0"] = "workflow-role/1.8.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV4


class KnowledgeAnalysisProposalRoleResultV6(RoleResultBase):
    protocol_version: Literal["workflow-role/1.9.0"] = "workflow-role/1.9.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV4


class KnowledgeAnalysisProposalOutputV5(FrozenModel):
    proposal: KnowledgeAnalysisWorkerProposalV5


class KnowledgeAnalysisProposalRoleResultV7(RoleResultBase):
    protocol_version: Literal["workflow-role/1.10.0"] = "workflow-role/1.10.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV5


class KnowledgeAnalysisProposalOutputV6(FrozenModel):
    proposal: KnowledgeAnalysisWorkerProposalV6


class KnowledgeAnalysisProposalRoleResultV8(RoleResultBase):
    protocol_version: Literal["workflow-role/1.11.0"] = "workflow-role/1.11.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV6


class KnowledgeAnalysisProposalRoleResultV12(RoleResultBase):
    protocol_version: Literal["workflow-role/1.38.0"] = "workflow-role/1.38.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV6


class KnowledgeAnalysisProposalOutputV7(FrozenModel):
    proposal: KnowledgeAnalysisWorkerProposalV7


class KnowledgeAnalysisProposalRoleResultV9(RoleResultBase):
    protocol_version: Literal["workflow-role/1.18.0"] = "workflow-role/1.18.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV7


class KnowledgeAnalysisProposalOutputV8(FrozenModel):
    proposal: KnowledgeAnalysisWorkerProposalV8


class KnowledgeAnalysisProposalRoleResultV10(RoleResultBase):
    protocol_version: Literal["workflow-role/1.21.0"] = "workflow-role/1.21.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV8


class KnowledgeAnalysisProposalRoleResultV11(RoleResultBase):
    protocol_version: Literal["workflow-role/1.35.0"] = "workflow-role/1.35.0"
    role: Literal["support"] = "support"
    output: KnowledgeAnalysisProposalOutputV8


class LegacyItemExtractionOutput(FrozenModel):
    extraction_result: LegacyItemExtractionResult


class LegacyItemExtractionRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.14.0"] = "workflow-role/1.14.0"
    role: Literal["support"] = "support"
    output: LegacyItemExtractionOutput


class ExternalItemLearningOutput(FrozenModel):
    learning_result: ExternalItemLearningResult


class ExternalItemLearningRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.33.0"] = "workflow-role/1.33.0"
    role: Literal["support"] = "support"
    output: ExternalItemLearningOutput


class ExternalItemLearningOutputV2(FrozenModel):
    learning_result: ExternalItemLearningResultV2


class ExternalItemLearningRoleResultV2(RoleResultBase):
    protocol_version: Literal["workflow-role/1.34.0"] = "workflow-role/1.34.0"
    role: Literal["support"] = "support"
    output: ExternalItemLearningOutputV2


class OfficeItemLearningOutput(FrozenModel):
    learning_result: ExternalItemLearningResultV2
    office_visuals: OfficeVisualBindings


class ExternalItemLearningRoleResultV3(RoleResultBase):
    protocol_version: Literal["workflow-role/1.36.0"] = "workflow-role/1.36.0"
    role: Literal["support"] = "support"
    output: OfficeItemLearningOutput


class MaterialLearningOutput(FrozenModel):
    learning_result: MaterialLearningResult


class MaterialLearningRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.37.0"] = "workflow-role/1.37.0"
    role: Literal["support"] = "support"
    output: MaterialLearningOutput


class MaterialLearningOutputV2(FrozenModel):
    learning_result: MaterialLearningResult
    native_visual_coverage: MaterialNativeVisualCoverage | None

    @model_validator(mode="after")
    def coherent_native_coverage(self) -> MaterialLearningOutputV2:
        coverage = self.native_visual_coverage
        if coverage is not None and (
            isinstance(self.learning_result, MaterialDiscoveryResult)
            or coverage.input_sha256 != self.learning_result.input_sha256
        ):
            raise ValueError("MATERIAL_LEARNING_NATIVE_COVERAGE_INPUT_MISMATCH")
        return self


class MaterialLearningRoleResultV2(RoleResultBase):
    protocol_version: Literal["workflow-role/1.39.0"] = "workflow-role/1.39.0"
    role: Literal["support"] = "support"
    output: MaterialLearningOutputV2


class MaterialLearningOutputV3(FrozenModel):
    learning_result: Annotated[
        MaterialDiscoveryResult | MaterialExtractionResultV2, Field(discriminator="schema_version")
    ]
    native_visual_coverage: MaterialNativeVisualCoverage | None

    @model_validator(mode="after")
    def coherent_native_coverage(self) -> MaterialLearningOutputV3:
        coverage = self.native_visual_coverage
        if coverage is not None and (
            isinstance(self.learning_result, MaterialDiscoveryResult)
            or coverage.input_sha256 != self.learning_result.input_sha256
        ):
            raise ValueError("MATERIAL_LEARNING_NATIVE_COVERAGE_INPUT_MISMATCH")
        return self


class MaterialLearningRoleResultV3(RoleResultBase):
    protocol_version: Literal["workflow-role/1.40.0"] = "workflow-role/1.40.0"
    role: Literal["support"] = "support"
    output: MaterialLearningOutputV3


class LegacyItemEditorialCompatibilityOutput(FrozenModel):
    proposal: LegacyItemEditorialCompatibilityProposal


class LegacyItemEditorialCompatibilityRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.16.0"] = "workflow-role/1.16.0"
    role: Literal["support"] = "support"
    output: LegacyItemEditorialCompatibilityOutput


class CustomerSupportAction(FrozenModel):
    title: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    instruction: str = Field(
        min_length=1,
        max_length=1000,
        pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]+$",
    )


class CustomerSupportOutput(FrozenModel):
    classification: Literal[
        "USAGE_GUIDANCE",
        "TRANSIENT_RUNTIME",
        "VALIDATION_ERROR",
        "PERMISSION_OR_SESSION",
        "CONTENT_QUALITY",
        "FEATURE_REQUEST",
        "UNKNOWN",
    ]
    answer_text: str = Field(
        min_length=1,
        max_length=6000,
        pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]+$",
    )
    recommended_actions: tuple[CustomerSupportAction, ...] = Field(max_length=5)
    needs_operator: bool
    operator_summary: str | None = Field(
        default=None,
        min_length=1,
        max_length=2000,
        pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]+$",
    )
    confidence: Literal["HIGH", "MEDIUM", "LOW"]
    mutation_performed: Literal[False] = False

    @model_validator(mode="after")
    def escalation_summary_matches_decision(self) -> CustomerSupportOutput:
        if self.needs_operator != (self.operator_summary is not None):
            raise ValueError("operator summary must be present exactly when escalation is needed")
        return self


class CustomerSupportRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.22.0"] = "workflow-role/1.22.0"
    role: Literal["support"] = "support"
    output: CustomerSupportOutput


class InferenceTransferPairRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.29.0"] = "workflow-role/1.29.0"
    role: Literal["support"] = "support"
    output: PairComparisonResult


class InferenceTransferPairRoleResultV11(RoleResultBase):
    protocol_version: Literal["workflow-role/1.30.0"] = "workflow-role/1.30.0"
    role: Literal["support"] = "support"
    output: PairComparisonResultV11


class PdfDocumentReviewRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.25.0"] = "workflow-role/1.25.0"
    role: Literal["support"] = "support"
    output: PdfDocumentReviewOutput


class PdfDocumentReviewRoleResultV4(PdfDocumentReviewRoleResult):
    protocol_version: Literal["workflow-role/1.28.0"] = "workflow-role/1.28.0"  # type: ignore[assignment]
    output: PdfDocumentReviewOutputV4


class PdfDocumentReviewRoleResultV5(PdfDocumentReviewRoleResultV4):
    protocol_version: Literal["workflow-role/1.31.0"] = "workflow-role/1.31.0"  # type: ignore[assignment]
    output: PdfDocumentReviewOutputV5


class PdfDocumentReviewRoleResultV7(PdfDocumentReviewRoleResultV5):
    protocol_version: Literal["workflow-role/1.44.0"] = "workflow-role/1.44.0"  # type: ignore[assignment]


class PairedDocumentReviewRoleResult(RoleResultBase):
    protocol_version: Literal["workflow-role/1.26.0"] = "workflow-role/1.26.0"
    role: Literal["support"] = "support"
    output: PairedDocumentReviewOutput


class PairedDocumentReviewRoleResultV3(RoleResultBase):
    protocol_version: Literal["workflow-role/1.27.0"] = "workflow-role/1.27.0"
    role: Literal["support"] = "support"
    output: PairedDocumentReviewOutputV3


class PairedDocumentReviewRoleResultV4(RoleResultBase):
    protocol_version: Literal["workflow-role/1.32.0"] = "workflow-role/1.32.0"
    role: Literal["support"] = "support"
    output: PairedDocumentReviewOutputV4


RoleResult = (
    AuthoringRoleResult
    | ImageRoleResult
    | ReviewRoleResult
    | RegistrationRoleResult
    | KnowledgeAuthoringRoleResult
    | KnowledgeImageRoleResult
    | KnowledgeReviewRoleResult
    | KnowledgeRegistrationRoleResult
    | GeneratedAuthoringRoleResult
    | GeneratedImageRoleResult
    | GeneratedReviewRoleResult
    | GeneratedRegistrationRoleResult
    | GeneratedAuthoringRoleResultV4
    | GeneratedImageRoleResultV4
    | GeneratedReviewRoleResultV4
    | GeneratedRegistrationRoleResultV4
    | GeneratedAuthoringRoleResultV5
    | GeneratedImageRoleResultV5
    | GeneratedReviewRoleResultV5
    | GeneratedRegistrationRoleResultV5
    | GeneratedAuthoringRoleResultV6
    | GeneratedImageRoleResultV6
    | GeneratedReviewRoleResultV6
    | GeneratedRegistrationRoleResultV6
    | ContentTeamAuthoringRoleResultV7
    | ContentTeamReviewRoleResultV7
    | ContentTeamRegistrationRoleResultV7
    | ContentTeamAuthoringRoleResultV8
    | ContentTeamImageRoleResultV8
    | ContentTeamReviewRoleResultV8
    | ContentTeamRegistrationRoleResultV8
    | ContentTeamAuthoringRoleResultV9
    | ContentTeamImageRoleResultV9
    | ContentTeamReviewRoleResultV9
    | ContentTeamRegistrationRoleResultV9
    | ContentTeamAuthoringRoleResultV10
    | ContentTeamImageRoleResultV10
    | ContentTeamReviewRoleResultV10
    | ContentTeamRegistrationRoleResultV10
    | ContentTeamAuthoringRoleResultV11
    | ContentTeamImageRoleResultV11
    | ContentTeamReviewRoleResultV11
    | ContentTeamRegistrationRoleResultV11
    | ContentTeamAuthoringRoleResultV12
    | ContentTeamImageRoleResultV12
    | ContentTeamReviewRoleResultV12
    | ContentTeamRegistrationRoleResultV12
    | KnowledgeAnalysisProposalRoleResult
    | KnowledgeAnalysisProposalRoleResultV2
    | KnowledgeAnalysisProposalRoleResultV3
    | KnowledgeAnalysisProposalRoleResultV4
    | KnowledgeAnalysisProposalRoleResultV5
    | KnowledgeAnalysisProposalRoleResultV6
    | KnowledgeAnalysisProposalRoleResultV7
    | KnowledgeAnalysisProposalRoleResultV8
    | KnowledgeAnalysisProposalRoleResultV9
    | KnowledgeAnalysisProposalRoleResultV10
    | KnowledgeAnalysisProposalRoleResultV11
    | KnowledgeAnalysisProposalRoleResultV12
    | LegacyItemExtractionRoleResult
    | ExternalItemLearningRoleResult
    | ExternalItemLearningRoleResultV2
    | ExternalItemLearningRoleResultV3
    | MaterialLearningRoleResult
    | MaterialLearningRoleResultV2
    | MaterialLearningRoleResultV3
    | LegacyItemEditorialCompatibilityRoleResult
    | CustomerSupportRoleResult
    | InferenceTransferPairRoleResult
    | InferenceTransferPairRoleResultV11
    | PdfDocumentReviewRoleResult
    | PdfDocumentReviewRoleResultV4
    | PdfDocumentReviewRoleResultV5
    | PdfDocumentReviewRoleResultV7
    | PairedDocumentReviewRoleResult
    | PairedDocumentReviewRoleResultV3
    | PairedDocumentReviewRoleResultV4
    | KakaoConceptRoleResultHeader
    | KakaoReportRoleResultHeader
    | ItemProductionSettingsRoleResult
)
