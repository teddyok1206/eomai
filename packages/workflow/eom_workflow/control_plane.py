"""Immutable contracts for resolved Codex execution and bounded worker capacity."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Annotated, Literal
from unicodedata import normalize
from urllib.parse import urlsplit

from eom_catalog_contracts import (
    ApprovedItemKnowledgeSourceV2,
    ApprovedPastExamItemKnowledgeSourceV3,
    EducationalDocumentKnowledgeSourceV3,
    EducationalDocumentKnowledgeSourceV4,
    EducationalRetrievalRequirement,
    EducationalRetrievalRequirementV2,
    EducationalRetrievalRequirementV3,
    EvidenceBudget,
    ExternalItemLearningWorkInput,
    KnowledgeAnalysisBaseResultPointer,
    KnowledgeArtifactMemberPointer,
    KnowledgeGraphSnapshotPointer,
    KnowledgeSourceClass,
    LegacyItemEditorialCompatibilityRequest,
    LegacyItemExtractionRequest,
    PdfReviewDocumentPointer,
    RegisteredItemSolutionBasePointer,
    ReviewTextbookEvidence,
)
from eom_catalog_contracts.material_knowledge_analysis import EducationalDocumentKnowledgeSourceV5
from eom_catalog_contracts.material_learning import MaterialLearningWork
from eom_catalog_contracts.material_native_visual_preparation import (
    MaterialNativeQuestionVisualScope,
)
from eom_catalog_contracts.office_item_learning import OfficeItemLearningWorkInput
from eom_catalog_contracts.registered_item_variation_source import RegisteredItemVariationSource
from eom_catalog_contracts.source_score import PrintedSourceScoreV2
from eom_identifiers import content_sha256
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)

from eom_workflow.document_review import PairedReviewDocument
from eom_workflow.material_learning_request import (
    require_material_learning_native_scope,
    require_material_native_printed_score,
)


def _require_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must use UTC")
    return value


def _safe_relative_markdown_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "." in path.parts:
        raise ValueError("materialized path must be a normalized relative path")
    if not value.endswith(".md") or path.parts[0] not in {"instructions", "references"}:
        raise ValueError("materialized path must be an instruction or reference Markdown member")
    return value


def _safe_canonical_member_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "." in path.parts or not path.parts:
        raise ValueError("source member path must be normalized and relative")
    return value


UtcDatetime = Annotated[datetime, AfterValidator(_require_utc)]
Sha256 = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
ArtifactId = Annotated[str, Field(pattern=r"^artifact_[0-9a-f]{32}$")]
ArtifactRevisionId = Annotated[str, Field(pattern=r"^rev_[0-9a-f]{32}$")]
WorkflowId = Annotated[str, Field(pattern=r"^workflow_[0-9a-f]{32}$")]
JobId = Annotated[str, Field(pattern=r"^job_[0-9a-f]{32}$")]
SlotKey = Annotated[str, Field(pattern=r"^slot[0-9]{2}$")]
SafeRelativeMarkdownPath = Annotated[
    str,
    Field(pattern=r"^(instructions|references)/[A-Za-z0-9._/-]+\.md$", max_length=512),
    AfterValidator(_safe_relative_markdown_path),
]
SafeCanonicalMemberPath = Annotated[
    str,
    Field(pattern=r"^[A-Za-z0-9._()가-힣/-]+$", min_length=1, max_length=512),
    AfterValidator(_safe_canonical_member_path),
]


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)


class EvidenceResultArtifactPointer(FrozenModel):
    """Exact structured result revision pinned by an evidence validation receipt."""

    logical_artifact_id: ArtifactId
    revision_id: ArtifactRevisionId
    content_hash: Sha256
    result_schema: Literal["authoring-result@10.0", "review-result@10.0"]


class EvidenceUsageValidationReceiptBase(FrozenModel):
    """Trusted pins shared by authoring and review evidence validation receipts."""

    schema_version: Literal["evidence-usage-validation-receipt/1.0"] = (
        "evidence-usage-validation-receipt/1.0"
    )
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    plan_sha256: Sha256
    evidence_bundle_id: str = Field(pattern=r"^evidence_[0-9a-f]{32}$")
    evidence_bundle_revision_id: str = Field(pattern=r"^evidencerev_[0-9a-f]{32}$")
    retrieval_request_id: str = Field(pattern=r"^retrieval_[0-9a-f]{32}$")
    retrieval_request_sha256: Sha256
    graph_snapshot_revision_id: str = Field(pattern=r"^graphrev_[0-9a-f]{32}$")
    graph_snapshot_sha256: Sha256
    evidence_manifest_artifact: KnowledgeArtifactMemberPointer
    evidence_manifest_sha256: Sha256
    evidence_context_artifact: KnowledgeArtifactMemberPointer
    receipt_sha256: Sha256

    @model_validator(mode="after")
    def exact_materials_and_hash(self) -> EvidenceUsageValidationReceiptBase:
        if (
            self.evidence_manifest_artifact.member_path != "evidence/manifest.json"
            or self.evidence_manifest_artifact.media_type != "application/json"
            or self.evidence_manifest_artifact.schema_ref
            not in {
                "eom://schemas/knowledge/evidence-bundle-manifest/2.0",
                "eom://schemas/knowledge/evidence-bundle-manifest/3.0",
                "eom://schemas/knowledge/evidence-bundle-manifest/4.0",
            }
            or self.evidence_context_artifact.member_path != "evidence/context.md"
            or self.evidence_context_artifact.media_type != "text/markdown"
            or self.evidence_context_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-context/1.0"
        ):
            raise ValueError("evidence validation receipt material pointer is incompatible")
        if (
            content_sha256(self.model_dump(mode="json", exclude={"receipt_sha256"}))
            != self.receipt_sha256
        ):
            raise ValueError("evidence validation receipt hash differs")
        return self


class AuthoringEvidenceUsageValidationReceipt(EvidenceUsageValidationReceiptBase):
    """Receipt for a Graph-grounded authoring result."""

    step_key: Literal["authoring"] = "authoring"
    result_artifact: EvidenceResultArtifactPointer
    authoring_citation_set_sha256: Sha256

    @model_validator(mode="after")
    def exact_authoring_result_family(self) -> AuthoringEvidenceUsageValidationReceipt:
        if self.result_artifact.result_schema != "authoring-result@10.0":
            raise ValueError("authoring evidence receipt result schema differs")
        return self


class ReviewEvidenceUsageValidationReceipt(EvidenceUsageValidationReceiptBase):
    """Receipt for an independent review of exact authoring evidence citations."""

    step_key: Literal["review"] = "review"
    result_artifact: EvidenceResultArtifactPointer
    authoring_artifact: EvidenceResultArtifactPointer
    authoring_citation_set_sha256: Sha256
    review_citation_set_sha256: Sha256
    citation_sets_equal: Literal[True]

    @model_validator(mode="after")
    def exact_review_result_family(self) -> ReviewEvidenceUsageValidationReceipt:
        if (
            self.result_artifact.result_schema != "review-result@10.0"
            or self.authoring_artifact.result_schema != "authoring-result@10.0"
            or self.review_citation_set_sha256 != self.authoring_citation_set_sha256
        ):
            raise ValueError("review evidence receipt fields differ")
        return self


EvidenceUsageValidationReceipt = Annotated[
    AuthoringEvidenceUsageValidationReceipt | ReviewEvidenceUsageValidationReceipt,
    Field(discriminator="step_key"),
]


class EvidenceResultArtifactPointerV2(FrozenModel):
    """Exact V11 result revision pinned by the successor evidence receipt."""

    logical_artifact_id: ArtifactId
    revision_id: ArtifactRevisionId
    content_hash: Sha256
    result_schema: Literal["authoring-result@11.0", "review-result@11.0"]


class EvidenceUsageValidationReceiptBaseV2(FrozenModel):
    """Trusted Graph and Artifact pins for independent-review successors."""

    schema_version: Literal["evidence-usage-validation-receipt/2.0"] = (
        "evidence-usage-validation-receipt/2.0"
    )
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    plan_sha256: Sha256
    evidence_bundle_id: str = Field(pattern=r"^evidence_[0-9a-f]{32}$")
    evidence_bundle_revision_id: str = Field(pattern=r"^evidencerev_[0-9a-f]{32}$")
    retrieval_request_id: str = Field(pattern=r"^retrieval_[0-9a-f]{32}$")
    retrieval_request_sha256: Sha256
    graph_snapshot_revision_id: str = Field(pattern=r"^graphrev_[0-9a-f]{32}$")
    graph_snapshot_sha256: Sha256
    evidence_manifest_artifact: KnowledgeArtifactMemberPointer
    evidence_manifest_sha256: Sha256
    evidence_context_artifact: KnowledgeArtifactMemberPointer
    receipt_sha256: Sha256

    @model_validator(mode="after")
    def exact_materials_and_hash(self) -> EvidenceUsageValidationReceiptBaseV2:
        if (
            self.evidence_manifest_artifact.member_path != "evidence/manifest.json"
            or self.evidence_manifest_artifact.media_type != "application/json"
            or self.evidence_manifest_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-manifest/5.0"
            or self.evidence_context_artifact.member_path != "evidence/context.md"
            or self.evidence_context_artifact.media_type != "text/markdown"
            or self.evidence_context_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-context/1.0"
        ):
            raise ValueError("evidence validation receipt material pointer is incompatible")
        if (
            content_sha256(self.model_dump(mode="json", exclude={"receipt_sha256"}))
            != self.receipt_sha256
        ):
            raise ValueError("evidence validation receipt hash differs")
        return self


class AuthoringEvidenceUsageValidationReceiptV2(EvidenceUsageValidationReceiptBaseV2):
    step_key: Literal["authoring"] = "authoring"
    result_artifact: EvidenceResultArtifactPointerV2
    authoring_citation_set_sha256: Sha256

    @model_validator(mode="after")
    def exact_authoring_result_family(self) -> AuthoringEvidenceUsageValidationReceiptV2:
        if self.result_artifact.result_schema != "authoring-result@11.0":
            raise ValueError("authoring evidence receipt result schema differs")
        return self


class ReviewEvidenceUsageValidationReceiptV2(EvidenceUsageValidationReceiptBaseV2):
    step_key: Literal["review"] = "review"
    result_artifact: EvidenceResultArtifactPointerV2
    authoring_artifact: EvidenceResultArtifactPointerV2
    authoring_citation_set_sha256: Sha256
    review_citation_set_sha256: Sha256
    citation_sets_equal: Literal[True]
    independent_review_report_sha256: Sha256
    review_evidence_set_sha256: Sha256

    @model_validator(mode="after")
    def exact_review_result_family(self) -> ReviewEvidenceUsageValidationReceiptV2:
        if (
            self.result_artifact.result_schema != "review-result@11.0"
            or self.authoring_artifact.result_schema != "authoring-result@11.0"
            or self.review_citation_set_sha256 != self.authoring_citation_set_sha256
        ):
            raise ValueError("review evidence receipt fields differ")
        return self


EvidenceUsageValidationReceiptV2 = Annotated[
    AuthoringEvidenceUsageValidationReceiptV2 | ReviewEvidenceUsageValidationReceiptV2,
    Field(discriminator="step_key"),
]


class EvidenceResultArtifactPointerV3(FrozenModel):
    """Exact V12 result revision pinned by verification-planned review receipts."""

    logical_artifact_id: ArtifactId
    revision_id: ArtifactRevisionId
    content_hash: Sha256
    result_schema: Literal["authoring-result@12.0", "review-result@12.0"]


class EvidenceUsageValidationReceiptBaseV3(EvidenceUsageValidationReceiptBaseV2):
    schema_version: Literal["evidence-usage-validation-receipt/3.0"] = (
        "evidence-usage-validation-receipt/3.0"  # type: ignore[assignment]
    )


class AuthoringEvidenceUsageValidationReceiptV3(EvidenceUsageValidationReceiptBaseV3):
    step_key: Literal["authoring"] = "authoring"
    result_artifact: EvidenceResultArtifactPointerV3
    authoring_citation_set_sha256: Sha256

    @model_validator(mode="after")
    def exact_authoring_result_family(self) -> AuthoringEvidenceUsageValidationReceiptV3:
        if self.result_artifact.result_schema != "authoring-result@12.0":
            raise ValueError("authoring evidence receipt result schema differs")
        return self


class ReviewEvidenceUsageValidationReceiptV3(EvidenceUsageValidationReceiptBaseV3):
    step_key: Literal["review"] = "review"
    result_artifact: EvidenceResultArtifactPointerV3
    authoring_artifact: EvidenceResultArtifactPointerV3
    authoring_citation_set_sha256: Sha256
    review_citation_set_sha256: Sha256
    citation_sets_equal: Literal[True]
    independent_review_report_sha256: Sha256
    review_evidence_set_sha256: Sha256

    @model_validator(mode="after")
    def exact_review_result_family(self) -> ReviewEvidenceUsageValidationReceiptV3:
        if (
            self.result_artifact.result_schema != "review-result@12.0"
            or self.authoring_artifact.result_schema != "authoring-result@12.0"
            or self.review_citation_set_sha256 != self.authoring_citation_set_sha256
        ):
            raise ValueError("review evidence receipt fields differ")
        return self


EvidenceUsageValidationReceiptV3 = Annotated[
    AuthoringEvidenceUsageValidationReceiptV3 | ReviewEvidenceUsageValidationReceiptV3,
    Field(discriminator="step_key"),
]


class ReasoningEffort(StrEnum):
    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"


class WorkerRole(StrEnum):
    AUTHORING = "authoring"
    IMAGE = "image"
    REVIEW = "review"
    ITEM_MANAGEMENT = "item_management"
    SUPPORT = "support"


class RevisionState(StrEnum):
    DRAFT = "DRAFT"
    RELEASED = "RELEASED"
    DEPRECATED = "DEPRECATED"


class ControlArtifactPointer(FrozenModel):
    artifact_id: ArtifactId
    artifact_revision_id: ArtifactRevisionId
    sha256: Sha256
    schema_ref: str = Field(
        pattern=r"^eom(?:\.assess(?:ment)?|://schemas/)[A-Za-z0-9._/@:-]{1,191}$",
        max_length=256,
    )
    media_type: str = Field(pattern=r"^[a-z0-9.+-]+/[A-Za-z0-9.+-]+$", max_length=128)
    logical_name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$")


class BundleRevisionPointer(FrozenModel):
    bundle_id: str = Field(pattern=r"^(?:instrbundle|refbundle)_[0-9a-f]{32}$")
    bundle_revision_id: str = Field(pattern=r"^(?:instrrev|refrev)_[0-9a-f]{32}$")
    manifest_artifact: ControlArtifactPointer
    manifest_sha256: Sha256

    @model_validator(mode="after")
    def matched_bundle_family(self) -> BundleRevisionPointer:
        instruction = self.bundle_id.startswith("instrbundle_")
        if instruction != self.bundle_revision_id.startswith("instrrev_"):
            raise ValueError("bundle logical and revision IDs must use the same family")
        return self


class ModelCandidate(FrozenModel):
    model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    reasoning_effort: ReasoningEffort


class RoleExecutionPolicy(FrozenModel):
    role: WorkerRole
    model_candidates: tuple[ModelCandidate, ...] = Field(min_length=1, max_length=4)
    instruction_bundle: BundleRevisionPointer
    reference_bundle: BundleRevisionPointer | None
    worker_pool_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    timeout_seconds: int = Field(ge=30, le=7200)
    sandbox: Literal["read-only"] = "read-only"
    network: Literal["disabled"] = "disabled"

    @model_validator(mode="after")
    def unique_candidates_and_bundle_types(self) -> RoleExecutionPolicy:
        candidates = [
            (candidate.model, candidate.reasoning_effort) for candidate in self.model_candidates
        ]
        if len(candidates) != len(set(candidates)):
            raise ValueError("model candidates must be unique and ordered")
        if not self.instruction_bundle.bundle_id.startswith("instrbundle_"):
            raise ValueError("instruction policy requires an Instruction Bundle pointer")
        if self.reference_bundle is not None and not self.reference_bundle.bundle_id.startswith(
            "refbundle_"
        ):
            raise ValueError("reference policy requires a Reference Bundle pointer")
        return self


class ExecutionPresetRevision(FrozenModel):
    schema_version: Literal["execution-preset-revision/1.0"] = "execution-preset-revision/1.0"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    revision_number: int = Field(ge=1)
    state: RevisionState
    display_name: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=1000)
    role_policies: tuple[RoleExecutionPolicy, ...] = Field(min_length=1, max_length=5)
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    general_knowledge_policy: Literal["DENY", "ALLOW_WITH_PROVENANCE"]
    compatible_workflow_protocols: tuple[
        Annotated[str, Field(pattern=r"^workflow-role/[0-9]+\.[0-9]+\.[0-9]+$")], ...
    ] = Field(min_length=1, max_length=16)
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def unique_roles_and_protocols(self) -> ExecutionPresetRevision:
        roles = [policy.role for policy in self.role_policies]
        if len(roles) != len(set(roles)):
            raise ValueError("preset role policies must be unique")
        if len(self.compatible_workflow_protocols) != len(set(self.compatible_workflow_protocols)):
            raise ValueError("compatible workflow protocols must be unique")
        return self


class RoleExecutionPolicyV2(RoleExecutionPolicy):
    evidence_access: Literal["NONE", "EVIDENCE_CONTEXT"]


class ExecutionPresetRetrievalPolicy(FrozenModel):
    access_policy_revision_id: str = Field(pattern=r"^accessrev_[0-9a-f]{32}$")
    access_policy_sha256: Sha256
    allowed_corpus_keys: tuple[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")], ...] = (
        Field(min_length=1, max_length=16)
    )
    allowed_query_kinds: tuple[
        Literal["CURRICULUM_COMPONENTS", "APPROVED_ITEM_STRUCTURE", "ITEM_PREPARATION"], ...
    ] = Field(min_length=1, max_length=3)
    allowed_source_classes: tuple[KnowledgeSourceClass, ...] = Field(min_length=1, max_length=5)
    maximum_budget: EvidenceBudget

    @model_validator(mode="after")
    def deterministic_closed_policy(self) -> ExecutionPresetRetrievalPolicy:
        for values, label in (
            (self.allowed_corpus_keys, "corpus keys"),
            (self.allowed_query_kinds, "query kinds"),
            (self.allowed_source_classes, "source classes"),
        ):
            if tuple(sorted(values)) != values or len(values) != len(set(values)):
                raise ValueError(f"preset retrieval {label} must be sorted and unique")
        return self


class ExecutionPresetRevisionV2(FrozenModel):
    """Additive preset contract selecting graph policy and least-needed role evidence."""

    schema_version: Literal["execution-preset-revision/2.0"] = "execution-preset-revision/2.0"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    revision_number: int = Field(ge=1)
    state: RevisionState
    display_name: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=1000)
    role_policies: tuple[RoleExecutionPolicyV2, ...] = Field(min_length=1, max_length=5)
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    general_knowledge_policy: Literal["DENY", "ALLOW_WITH_PROVENANCE"]
    compatible_workflow_protocols: tuple[
        Annotated[str, Field(pattern=r"^workflow-role/[0-9]+\.[0-9]+\.[0-9]+$")], ...
    ] = Field(min_length=1, max_length=16)
    retrieval_policy: ExecutionPresetRetrievalPolicy
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def unique_roles_protocols_and_private_registration(self) -> ExecutionPresetRevisionV2:
        roles = [policy.role for policy in self.role_policies]
        if len(roles) != len(set(roles)):
            raise ValueError("preset role policies must be unique")
        if len(self.compatible_workflow_protocols) != len(set(self.compatible_workflow_protocols)):
            raise ValueError("compatible workflow protocols must be unique")
        if not any(policy.evidence_access == "EVIDENCE_CONTEXT" for policy in self.role_policies):
            raise ValueError("knowledge-backed preset must expose evidence to at least one role")
        item_management = [
            policy for policy in self.role_policies if policy.role == "item_management"
        ]
        if item_management and item_management[0].evidence_access != "NONE":
            raise ValueError("item management must not receive Evidence Bundle context")
        return self


class InstructionComponent(FrozenModel):
    layer: Literal["PLATFORM", "ROLE"]
    relative_path: SafeRelativeMarkdownPath
    artifact: ControlArtifactPointer

    @field_validator("relative_path")
    @classmethod
    def instruction_member_path(cls, value: str) -> str:
        if not value.startswith("instructions/"):
            raise ValueError("instruction component must materialize under instructions/")
        return value


class InstructionBundleManifest(FrozenModel):
    schema_version: Literal["instruction-bundle-manifest/1.0"] = "instruction-bundle-manifest/1.0"
    bundle_id: str = Field(pattern=r"^instrbundle_[0-9a-f]{32}$")
    bundle_revision_id: str = Field(pattern=r"^instrrev_[0-9a-f]{32}$")
    revision_number: int = Field(ge=1)
    state: RevisionState
    components: tuple[InstructionComponent, ...] = Field(min_length=1, max_length=32)
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def unique_component_paths(self) -> InstructionBundleManifest:
        paths = [component.relative_path for component in self.components]
        if len(paths) != len(set(paths)):
            raise ValueError("instruction component paths must be unique")
        return self


class ReferenceEntry(FrozenModel):
    reference_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,127}$")
    source_class: Literal["CURRICULUM", "TEXTBOOK", "APPROVED_ITEM", "PAST_EXAM", "INTERNAL_GUIDE"]
    relative_path: SafeRelativeMarkdownPath
    source_logical_id: str = Field(pattern=r"^[a-z][a-z0-9]*_[0-9a-f]{32}$")
    source_revision_id: str = Field(pattern=r"^[a-z][a-z0-9]*rev_[0-9a-f]{32}$")
    rights_policy_revision_id: str = Field(pattern=r"^rightsrev_[0-9a-f]{32}$")
    artifact: ControlArtifactPointer

    @field_validator("relative_path")
    @classmethod
    def reference_member_path(cls, value: str) -> str:
        if not value.startswith("references/"):
            raise ValueError("reference entry must materialize under references/")
        return value


class ReferenceBundleManifest(FrozenModel):
    schema_version: Literal["reference-bundle-manifest/1.0"] = "reference-bundle-manifest/1.0"
    bundle_id: str = Field(pattern=r"^refbundle_[0-9a-f]{32}$")
    bundle_revision_id: str = Field(pattern=r"^refrev_[0-9a-f]{32}$")
    revision_number: int = Field(ge=1)
    state: RevisionState
    entries: tuple[ReferenceEntry, ...] = Field(min_length=1, max_length=256)
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def unique_entries(self) -> ReferenceBundleManifest:
        keys = [entry.reference_key for entry in self.entries]
        paths = [entry.relative_path for entry in self.entries]
        if len(keys) != len(set(keys)) or len(paths) != len(set(paths)):
            raise ValueError("reference keys and paths must be unique")
        return self


class ResolvedStepExecution(FrozenModel):
    step_key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    role: WorkerRole
    model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    reasoning_effort: ReasoningEffort
    instruction_bundle: BundleRevisionPointer
    reference_bundle: BundleRevisionPointer | None
    worker_pool_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    timeout_seconds: int = Field(ge=30, le=7200)
    sandbox: Literal["read-only"] = "read-only"
    network: Literal["disabled"] = "disabled"
    general_knowledge_mode: Literal["DENIED", "ALLOWED_WITH_PROVENANCE"]

    @model_validator(mode="after")
    def validate_bundle_types(self) -> ResolvedStepExecution:
        if not self.instruction_bundle.bundle_id.startswith("instrbundle_"):
            raise ValueError("resolved instruction pointer has the wrong bundle family")
        if self.reference_bundle is not None and not self.reference_bundle.bundle_id.startswith(
            "refbundle_"
        ):
            raise ValueError("resolved reference pointer has the wrong bundle family")
        return self


class ResolvedExecutionPlan(FrozenModel):
    schema_version: Literal["resolved-execution-plan/1.0"] = "resolved-execution-plan/1.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    content_pack_release_id: str = Field(pattern=r"^packrel_[0-9a-f]{32}$")
    content_pack_sha256: Sha256
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    graph_snapshot_revision_id: str | None = Field(default=None, pattern=r"^graphrev_[0-9a-f]{32}$")
    evidence_bundle_revision_id: str | None = Field(
        default=None, pattern=r"^evidencerev_[0-9a-f]{32}$"
    )
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=64)
    resolver_version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def stable_step_and_evidence_pointers(self) -> ResolvedExecutionPlan:
        keys = [step.step_key for step in self.steps]
        if len(keys) != len(set(keys)):
            raise ValueError("resolved step keys must be unique")
        if self.evidence_bundle_revision_id is not None and self.graph_snapshot_revision_id is None:
            raise ValueError("an Evidence Bundle requires its pinned Graph Snapshot")
        return self


class ResolvedExecutionPlanV2(FrozenModel):
    """Single-support-worker plan for one exact knowledge-analysis request and source."""

    schema_version: Literal["resolved-execution-plan/2.0"] = "resolved-execution-plan/2.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["knowledge-analysis"] = "knowledge-analysis"
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    analysis_request_id: str = Field(pattern=r"^knowledgeanalysis_[0-9a-f]{32}$")
    analysis_request_sha256: Sha256
    source_artifact_id: ArtifactId
    source_artifact_revision_id: ArtifactRevisionId
    source_member_path: SafeCanonicalMemberPath
    source_materialized_path: str = Field(
        pattern=r"^source/[A-Za-z0-9._()가-힣/-]+$", min_length=8, max_length=512
    )
    source_sha256: Sha256
    source_bytes: int = Field(ge=1, le=100 * 1024 * 1024)
    source_media_type: str = Field(pattern=r"^[a-z0-9.+-]+/[A-Za-z0-9.+-]+$", max_length=128)
    source_schema_ref: str | None = Field(default=None, max_length=256)
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def one_support_step_and_exact_hash(self) -> ResolvedExecutionPlanV2:
        step = self.steps[0]
        if step.step_key != "analyze" or step.role != "support":
            raise ValueError("knowledge analysis plan requires the analyze support step")
        if step.worker_pool_key != "support":
            raise ValueError("knowledge analysis plan requires the support worker pool")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("knowledge analysis plan hash does not match canonical content")
        return self


class ResolvedStepExecutionV3(ResolvedStepExecution):
    evidence_access: Literal["NONE", "EVIDENCE_CONTEXT"]


class ResolvedStepExecutionV12(ResolvedStepExecutionV3):
    """One step plus the optional stronger candidate allowed only for item review."""

    escalation_candidate: ModelCandidate | None

    @model_validator(mode="after")
    def review_only_distinct_escalation(self) -> ResolvedStepExecutionV12:
        if self.role == WorkerRole.REVIEW:
            if self.escalation_candidate is None or (
                self.escalation_candidate.model,
                self.escalation_candidate.reasoning_effort,
            ) == (self.model, self.reasoning_effort):
                raise ValueError("review step requires one distinct escalation candidate")
        elif self.escalation_candidate is not None:
            raise ValueError("only the review step may pin an escalation candidate")
        return self


class ResolvedExecutionPlanV3(FrozenModel):
    """One fresh item workflow pinned to an immutable bounded Evidence Bundle."""

    schema_version: Literal["resolved-execution-plan/3.0"] = "resolved-execution-plan/3.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_BACKED_ITEM"] = "KNOWLEDGE_BACKED_ITEM"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    content_pack_release_id: str = Field(pattern=r"^packrel_[0-9a-f]{32}$")
    content_pack_sha256: Sha256
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    retrieval_requirement: EducationalRetrievalRequirement
    retrieval_requirement_sha256: Sha256
    retrieval_request_id: str = Field(pattern=r"^retrieval_[0-9a-f]{32}$")
    retrieval_request_sha256: Sha256
    graph_snapshot: KnowledgeGraphSnapshotPointer
    access_policy_revision_id: str = Field(pattern=r"^accessrev_[0-9a-f]{32}$")
    access_policy_sha256: Sha256
    requester_permissions_sha256: Sha256
    evidence_bundle_id: str = Field(pattern=r"^evidence_[0-9a-f]{32}$")
    evidence_bundle_revision_id: str = Field(pattern=r"^evidencerev_[0-9a-f]{32}$")
    evidence_manifest_artifact: KnowledgeArtifactMemberPointer
    evidence_manifest_sha256: Sha256
    evidence_context_artifact: KnowledgeArtifactMemberPointer
    steps: tuple[ResolvedStepExecutionV3, ...] = Field(min_length=1, max_length=64)
    resolver_version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def exact_evidence_and_plan_hashes(self) -> ResolvedExecutionPlanV3:
        keys = [step.step_key for step in self.steps]
        if len(keys) != len(set(keys)):
            raise ValueError("resolved step keys must be unique")
        if content_sha256(self.retrieval_requirement.model_dump(mode="json")) != (
            self.retrieval_requirement_sha256
        ):
            raise ValueError("educational retrieval requirement hash differs")
        allowed_manifest_schemas = {
            "eom://schemas/knowledge/evidence-bundle-manifest/2.0",
            "eom://schemas/knowledge/evidence-bundle-manifest/3.0",
            "eom://schemas/knowledge/evidence-bundle-manifest/4.0",
        }
        if self.model_dump(mode="json").get("schema_version") in {
            "resolved-execution-plan/11.0",
            "resolved-execution-plan/12.0",
            "resolved-execution-plan/16.0",
            "resolved-execution-plan/17.0",
            "resolved-execution-plan/19.0",
            "resolved-execution-plan/23.0",
            "resolved-execution-plan/24.0",
            "resolved-execution-plan/30.0",
            "resolved-execution-plan/31.0",
            "resolved-execution-plan/35.0",
            "resolved-execution-plan/36.0",
            "resolved-execution-plan/43.0",
        }:
            allowed_manifest_schemas.add("eom://schemas/knowledge/evidence-bundle-manifest/5.0")
        if (
            self.evidence_manifest_artifact.member_path != "evidence/manifest.json"
            or self.evidence_manifest_artifact.media_type != "application/json"
            or self.evidence_manifest_artifact.schema_ref not in allowed_manifest_schemas
            or self.evidence_context_artifact.member_path != "evidence/context.md"
            or self.evidence_context_artifact.media_type != "text/markdown"
            or self.evidence_context_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-context/1.0"
        ):
            raise ValueError("Evidence Bundle material pointers are incompatible")
        item_management = [step for step in self.steps if step.role == "item_management"]
        if item_management and item_management[0].evidence_access != "NONE":
            raise ValueError("item management must not receive Evidence Bundle context")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("knowledge-backed execution plan hash differs")
        return self


class ResolvedExecutionPlanV11(ResolvedExecutionPlanV3):
    """Knowledge-backed item plan accepting solution-enriched Evidence Bundle V5."""

    schema_version: Literal["resolved-execution-plan/11.0"] = "resolved-execution-plan/11.0"  # type: ignore[assignment]


class ResolvedExecutionPlanV12(ResolvedExecutionPlanV3):
    """Item plan pinning primary and bounded escalated candidates for review."""

    schema_version: Literal["resolved-execution-plan/12.0"] = "resolved-execution-plan/12.0"  # type: ignore[assignment]
    steps: tuple[ResolvedStepExecutionV12, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def one_escalatable_review_step(self) -> ResolvedExecutionPlanV12:
        review = tuple(step for step in self.steps if step.role == WorkerRole.REVIEW)
        if len(review) != 1 or review[0].step_key != "review":
            raise ValueError("verification-planned execution requires one review step")
        return self


class ResolvedExecutionPlanV16(ResolvedExecutionPlanV12):
    """One-source past-exam variation plan with exact transformation intent."""

    schema_version: Literal["resolved-execution-plan/16.0"] = "resolved-execution-plan/16.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["1.14.0"] = "1.14.0"
    retrieval_requirement: EducationalRetrievalRequirementV2  # type: ignore[assignment]
    resolver_version: Literal["16.0.0"] = "16.0.0"


class ResolvedExecutionPlanV17(ResolvedExecutionPlanV12):
    """Natural-presentation plan supporting general and exact-source Graph retrieval."""

    schema_version: Literal["resolved-execution-plan/17.0"] = "resolved-execution-plan/17.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["1.15.0"] = "1.15.0"
    retrieval_requirement: (  # type: ignore[assignment]
        EducationalRetrievalRequirement | EducationalRetrievalRequirementV2
    )
    resolver_version: Literal["17.0.0"] = "17.0.0"


class ResolvedExecutionPlanV18(ResolvedExecutionPlan):
    """Ungrounded item plan pinning primary and bounded escalated review candidates."""

    schema_version: Literal["resolved-execution-plan/18.0"] = "resolved-execution-plan/18.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["1.15.0"] = "1.15.0"
    graph_snapshot_revision_id: None = None
    evidence_bundle_revision_id: None = None
    steps: tuple[ResolvedStepExecutionV12, ...] = Field(min_length=1, max_length=64)
    resolver_version: Literal["18.0.0"] = "18.0.0"

    @model_validator(mode="after")
    def one_ungrounded_escalatable_review_step(self) -> ResolvedExecutionPlanV18:
        review = tuple(step for step in self.steps if step.role == WorkerRole.REVIEW)
        if len(review) != 1 or review[0].step_key != "review":
            raise ValueError("ungrounded verification plan requires one review step")
        if any(step.evidence_access != "NONE" for step in self.steps):
            raise ValueError("ungrounded verification plan cannot grant Evidence Bundle access")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("ungrounded verification plan hash differs")
        return self


class ResolvedExecutionPlanV19(ResolvedExecutionPlanV17):
    """Grounded post-registration approval plan."""

    schema_version: Literal["resolved-execution-plan/19.0"] = "resolved-execution-plan/19.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["1.16.0"] = "1.16.0"  # type: ignore[assignment]
    resolver_version: Literal["19.0.0"] = "19.0.0"  # type: ignore[assignment]


class ResolvedExecutionPlanV35(ResolvedExecutionPlanV19):
    """Exact past-exam variation plus textbook grounding; existing 1.16 topology."""

    schema_version: Literal["resolved-execution-plan/35.0"] = "resolved-execution-plan/35.0"  # type: ignore[assignment]
    resolver_version: Literal["35.0.0"] = "35.0.0"  # type: ignore[assignment]
    retrieval_requirement: EducationalRetrievalRequirementV3  # type: ignore[assignment]


RegisteredVariationLevel = Literal["SHALLOW", "DEEP"]
REGISTERED_VARIATION_WORKSPACE_ROOT = "references/registered-variation"


def registered_variation_preset_key(level: RegisteredVariationLevel) -> str:
    """Model and effort belong to distinct configurable presets, not this mapping."""
    return {
        "SHALLOW": "registered-item-variation-shallow",
        "DEEP": "registered-item-variation-deep",
    }[level]


REGISTERED_VARIATION_PRESET_KEYS = frozenset(
    (registered_variation_preset_key("SHALLOW"), registered_variation_preset_key("DEEP"))
)


class RegisteredVariationPlanInput(FrozenModel):
    """An independently authorized Registry original, not a textbook or Graph entry."""

    actor_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    level: RegisteredVariationLevel
    source: RegisteredItemVariationSource
    instruction_version: Literal["registered-variation-instructions/1.0"] = (
        "registered-variation-instructions/1.0"
    )


class ResolvedExecutionPlanV43(ResolvedExecutionPlanV19):
    """Ordinary textbook-grounded authoring plus one exact registered original."""

    schema_version: Literal["resolved-execution-plan/43.0"] = "resolved-execution-plan/43.0"  # type: ignore[assignment]
    resolver_version: Literal["43.0.0"] = "43.0.0"  # type: ignore[assignment]
    retrieval_requirement: EducationalRetrievalRequirement
    registered_variation: RegisteredVariationPlanInput

    @model_validator(mode="after")
    def require_separate_textbook_and_original(self) -> ResolvedExecutionPlanV43:
        roles = {step.role: step.evidence_access for step in self.steps}
        if (
            self.retrieval_requirement.query_kind != "ITEM_PREPARATION"
            or "TEXTBOOK" not in self.retrieval_requirement.source_classes
            or roles.get(WorkerRole.AUTHORING) != "EVIDENCE_CONTEXT"
            or roles.get(WorkerRole.REVIEW) != "EVIDENCE_CONTEXT"
        ):
            raise ValueError("registered variation requires independent textbook grounding")
        return self


class ResolvedExecutionPlanV20(ResolvedExecutionPlanV18):
    """Ungrounded post-registration approval plan."""

    schema_version: Literal["resolved-execution-plan/20.0"] = "resolved-execution-plan/20.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["1.16.0"] = "1.16.0"  # type: ignore[assignment]
    resolver_version: Literal["20.0.0"] = "20.0.0"  # type: ignore[assignment]


class ResolvedExecutionPlanV4(FrozenModel):
    """One document analysis plan with exact bounded Markdown materialization pointers."""

    schema_version: Literal["resolved-execution-plan/4.0"] = "resolved-execution-plan/4.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["knowledge-analysis"] = "knowledge-analysis"
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    analysis_request_id: str = Field(pattern=r"^knowledgeanalysis_[0-9a-f]{32}$")
    analysis_request_sha256: Sha256
    document_source: EducationalDocumentKnowledgeSourceV3
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def one_document_support_step_and_exact_hash(self) -> ResolvedExecutionPlanV4:
        step = self.steps[0]
        if (
            step.step_key != "analyze"
            or step.role != WorkerRole.SUPPORT
            or step.worker_pool_key != "support"
        ):
            raise ValueError("document analysis plan requires the analyze support step")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("document analysis plan hash does not match canonical content")
        return self


class ResolvedExecutionPlanV5(ResolvedExecutionPlanV4):
    """Multimodal document analysis plan with mandatory page-image pointers."""

    schema_version: Literal["resolved-execution-plan/5.0"] = "resolved-execution-plan/5.0"  # type: ignore[assignment]
    document_source: EducationalDocumentKnowledgeSourceV4  # type: ignore[assignment]


class ResolvedExecutionPlanV34(ResolvedExecutionPlanV4):
    """Uploaded documents retain chunk/rights identity while reusing analyze execution."""

    schema_version: Literal["resolved-execution-plan/34.0"] = "resolved-execution-plan/34.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["12.0.0"] = "12.0.0"
    document_source: EducationalDocumentKnowledgeSourceV5  # type: ignore[assignment]
    resolver_version: Literal["34.0.0"] = "34.0.0"

    @model_validator(mode="after")
    def source_only_material_knowledge(self) -> ResolvedExecutionPlanV34:
        step = self.steps[0]
        if (
            step.reference_bundle is not None
            or step.sandbox != "read-only"
            or step.network != "disabled"
            or step.general_knowledge_mode != "DENIED"
        ):
            raise ValueError("material knowledge analysis requires source-only isolated execution")
        return self


class ResolvedExecutionPlanV6(FrozenModel):
    """One exact legacy item extraction request and its closed local materializations."""

    schema_version: Literal["resolved-execution-plan/6.0"] = "resolved-execution-plan/6.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["legacy-item-extraction"] = "legacy-item-extraction"
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    extraction_request: LegacyItemExtractionRequest
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["6.0.0"] = "6.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def one_extraction_support_step_and_exact_hash(self) -> ResolvedExecutionPlanV6:
        step = self.steps[0]
        if (
            step.step_key != "extract"
            or step.role != WorkerRole.SUPPORT
            or step.worker_pool_key != "legacy-extraction"
            or step.reference_bundle is not None
        ):
            raise ValueError("legacy item extraction plan requires its isolated support step")
        if (
            self.preset_id,
            self.preset_revision_id,
            self.preset_sha256,
        ) != (
            self.extraction_request.execution_preset_id,
            self.extraction_request.execution_preset_revision_id,
            self.extraction_request.execution_preset_sha256,
        ):
            raise ValueError("legacy item extraction preset differs from its request")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("legacy item extraction plan hash does not match canonical content")
        return self


class ResolvedExecutionPlanV7(FrozenModel):
    """One exact approved Item and two immutable content-team authorities."""

    schema_version: Literal["resolved-execution-plan/7.0"] = "resolved-execution-plan/7.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["legacy-item-editorial-compatibility"] = (
        "legacy-item-editorial-compatibility"
    )
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    compatibility_request: LegacyItemEditorialCompatibilityRequest
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["7.0.0"] = "7.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def one_compatibility_support_step_and_exact_hash(self) -> ResolvedExecutionPlanV7:
        step = self.steps[0]
        if (
            step.step_key != "assess"
            or step.role != WorkerRole.SUPPORT
            or step.worker_pool_key != "support"
            or step.reference_bundle is not None
            or step.general_knowledge_mode != "DENIED"
        ):
            raise ValueError("editorial compatibility plan requires its source-only support step")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("editorial compatibility plan hash does not match canonical content")
        return self


class _ResolvedItemKnowledgePlanBase(FrozenModel):
    """Shared isolated Item analysis values; each released family closes its own source."""

    schema_version: str
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["knowledge-analysis"] = "knowledge-analysis"
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    analysis_request_id: str = Field(pattern=r"^knowledgeanalysis_[0-9a-f]{32}$")
    analysis_request_sha256: Sha256
    item_source: ApprovedItemKnowledgeSourceV2
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: str
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def one_visual_item_support_step_and_exact_hash(self) -> _ResolvedItemKnowledgePlanBase:
        step = self.steps[0]
        if (
            step.step_key != "analyze"
            or step.role != WorkerRole.SUPPORT
            or step.worker_pool_key != "support"
            or step.reference_bundle is not None
        ):
            raise ValueError("visual Item analysis plan requires one isolated support step")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("visual Item analysis plan hash does not match canonical content")
        return self


class ResolvedExecutionPlanV8(_ResolvedItemKnowledgePlanBase):
    """One past-exam Item analysis pinned to exact Item JSON and selected page PNGs."""

    schema_version: Literal["resolved-execution-plan/8.0"] = "resolved-execution-plan/8.0"
    item_source: ApprovedPastExamItemKnowledgeSourceV3
    resolver_version: Literal["8.0.0"] = "8.0.0"


class ResolvedExecutionPlanV9(ResolvedExecutionPlanV8):
    """One additive solution pass pinned to an exact accepted visual analysis."""

    schema_version: Literal["resolved-execution-plan/9.0"] = "resolved-execution-plan/9.0"  # type: ignore[assignment]
    base_analysis: KnowledgeAnalysisBaseResultPointer
    resolver_version: Literal["9.0.0"] = "9.0.0"  # type: ignore[assignment]


class ResolvedExecutionPlanV29(_ResolvedItemKnowledgePlanBase):
    """A registered Item full report; not an occurrence-backed past-exam plan."""

    schema_version: Literal["resolved-execution-plan/29.0"] = "resolved-execution-plan/29.0"
    resolver_version: Literal["29.0.0"] = "29.0.0"
    base_analysis: RegisteredItemSolutionBasePointer

    @model_validator(mode="after")
    def approved_registered_source(self) -> ResolvedExecutionPlanV29:
        if self.item_source.source_class != "APPROVED_ITEM":
            raise ValueError("registered Item solution plan requires an approved Item source")
        return self


class ResolvedExecutionPlanV10(FrozenModel):
    """One exact in-product customer-support diagnosis pinned to isolated slot 06."""

    schema_version: Literal["resolved-execution-plan/10.0"] = "resolved-execution-plan/10.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["CODEX"] = "CODEX"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["customer-support"] = "customer-support"
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    support_case_sha256: Sha256
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["10.0.0"] = "10.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def one_customer_support_step_and_exact_hash(self) -> ResolvedExecutionPlanV10:
        step = self.steps[0]
        if (
            step.step_key != "diagnose"
            or step.role != WorkerRole.SUPPORT
            or step.model != "gpt-5.6-terra"
            or step.reasoning_effort != "medium"
            or step.worker_pool_key != "customer-support"
            or step.reference_bundle is not None
            or step.timeout_seconds != 900
            or step.sandbox != "read-only"
            or step.network != "disabled"
            or step.general_knowledge_mode != "ALLOWED_WITH_PROVENANCE"
        ):
            raise ValueError("customer support plan requires its isolated support step")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("customer support plan hash does not match canonical content")
        return self


class ResolvedExecutionPlanV13(FrozenModel):
    """One exact immutable PDF review pinned to the serial slot-06 support capacity."""

    schema_version: Literal["resolved-execution-plan/13.0"] = "resolved-execution-plan/13.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["CODEX"] = "CODEX"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["pdf-document-review"] = "pdf-document-review"
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    review_request_sha256: Sha256
    document: PdfReviewDocumentPointer
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["13.0.0"] = "13.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def one_pdf_document_review_step_and_exact_hash(self) -> ResolvedExecutionPlanV13:
        step = self.steps[0]
        if (
            step.step_key != "review_document"
            or step.role != WorkerRole.SUPPORT
            or step.model != "gpt-5.6-terra"
            or step.reasoning_effort != "xhigh"
            or step.worker_pool_key != "customer-support"
            or step.reference_bundle is not None
            or step.timeout_seconds != 3600
            or step.sandbox != "read-only"
            or step.network != "disabled"
            or step.general_knowledge_mode != "ALLOWED_WITH_PROVENANCE"
        ):
            raise ValueError("PDF document review plan requires its isolated support step")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("PDF document review plan hash does not match canonical content")
        return self


class ResolvedExecutionPlanV25(ResolvedExecutionPlanV13):
    """Successor single-document plan pinning the exact textbook publication."""

    schema_version: Literal["resolved-execution-plan/25.0"] = "resolved-execution-plan/25.0"  # type: ignore[assignment]
    textbook_evidence: ReviewTextbookEvidence
    resolver_version: Literal["25.0.0"] = "25.0.0"  # type: ignore[assignment]

    @model_validator(mode="after")
    def exact_review_textbook_binding(self) -> ResolvedExecutionPlanV25:
        if self.textbook_evidence.review_input_sha256 != self.review_request_sha256:
            raise ValueError("document review textbook evidence belongs to another request")
        return self


class ResolvedExecutionPlanV14(FrozenModel):
    """Exact paired document review pinned to two role-addressed revisions."""

    schema_version: Literal["resolved-execution-plan/14.0"] = "resolved-execution-plan/14.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["CODEX"] = "CODEX"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["pdf-document-review"] = "pdf-document-review"
    workflow_definition_version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
    )
    workflow_definition_sha256: Sha256
    review_request_sha256: Sha256
    documents: tuple[PairedReviewDocument, PairedReviewDocument] = Field(min_length=2, max_length=2)
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["14.0.0"] = "14.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def one_paired_document_review_step_and_exact_hash(self) -> ResolvedExecutionPlanV14:
        if tuple(value.role for value in self.documents) != ("QUESTION", "SOLUTION"):
            raise ValueError("paired review plan requires QUESTION then SOLUTION")
        step = self.steps[0]
        if (
            step.step_key != "review_document"
            or step.role != WorkerRole.SUPPORT
            or step.model != "gpt-5.6-terra"
            or step.reasoning_effort != "xhigh"
            or step.worker_pool_key != "customer-support"
            or step.reference_bundle is not None
            or step.timeout_seconds != 3600
            or step.sandbox != "read-only"
            or step.network != "disabled"
            or step.general_knowledge_mode != "ALLOWED_WITH_PROVENANCE"
        ):
            raise ValueError("paired review plan requires its isolated support step")
        body = self.model_dump(mode="json", exclude={"plan_sha256"})
        if content_sha256(body) != self.plan_sha256:
            raise ValueError("paired review plan hash does not match canonical content")
        return self


class ResolvedExecutionPlanV26(ResolvedExecutionPlanV14):
    """Paired review with one textbook-only bundle, independent of past-exam availability."""

    schema_version: Literal["resolved-execution-plan/26.0"] = "resolved-execution-plan/26.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["1.5.0"] = "1.5.0"
    textbook_evidence: ReviewTextbookEvidence
    steps: tuple[ResolvedStepExecutionV3, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["26.0.0"] = "26.0.0"  # type: ignore[assignment]

    @model_validator(mode="after")
    def exact_textbook_boundary(self) -> ResolvedExecutionPlanV26:
        publication = self.textbook_evidence.publication
        if (
            self.textbook_evidence.review_input_sha256 != self.review_request_sha256
            or self.steps[0].evidence_access != "EVIDENCE_CONTEXT"
            or publication.graph_snapshot.graph_snapshot_revision_id == ""
            or publication.evidence_bundle_revision_id == ""
        ):
            raise ValueError("paired textbook plan differs from its pinned request")
        return self


def _validate_creative_support_step(step: ResolvedStepExecution) -> None:
    if (
        step.step_key != "extract"
        or step.role != WorkerRole.SUPPORT
        or step.worker_pool_key != "support"
        or step.reference_bundle is not None
        or step.sandbox != "read-only"
        or step.network != "disabled"
        or step.general_knowledge_mode != "DENIED"
    ):
        raise ValueError("creative learning plan requires its isolated support step")


class ResolvedExecutionPlanV27(FrozenModel):
    """Exact creative-source pages and one isolated support execution; not Item approval."""

    schema_version: Literal["resolved-execution-plan/27.0"] = "resolved-execution-plan/27.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["external-item-learning"] = "external-item-learning"
    workflow_definition_version: Literal["1.0.0"] = "1.0.0"
    workflow_definition_sha256: Sha256
    work_input: ExternalItemLearningWorkInput
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["27.0.0"] = "27.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def exact_creative_support_step_and_hash(self) -> ResolvedExecutionPlanV27:
        _validate_creative_support_step(self.steps[0])
        if self.plan_sha256 != content_sha256(
            self.model_dump(mode="json", exclude={"plan_sha256"})
        ):
            raise ValueError("creative learning plan hash differs")
        return self


class ResolvedExecutionPlanV28(FrozenModel):
    """Source-visual draft successor; V27 execution pins retain their old meaning."""

    schema_version: Literal["resolved-execution-plan/28.0"] = "resolved-execution-plan/28.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["external-item-learning"] = "external-item-learning"
    workflow_definition_version: Literal["2.0.0"] = "2.0.0"
    workflow_definition_sha256: Sha256
    work_input: ExternalItemLearningWorkInput
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["28.0.0"] = "28.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def exact_creative_support_step_and_hash(self) -> ResolvedExecutionPlanV28:
        _validate_creative_support_step(self.steps[0])
        if self.plan_sha256 != content_sha256(
            self.model_dump(mode="json", exclude={"plan_sha256"})
        ):
            raise ValueError("creative learning plan hash differs")
        return self


class ResolvedExecutionPlanV32(FrozenModel):
    """Office-use input successor; V27/V28 keep their exact historical meaning."""

    schema_version: Literal["resolved-execution-plan/32.0"] = "resolved-execution-plan/32.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["external-item-learning"] = "external-item-learning"
    workflow_definition_version: Literal["3.0.0"] = "3.0.0"
    workflow_definition_sha256: Sha256
    work_input: OfficeItemLearningWorkInput
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["32.0.0"] = "32.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def exact_creative_support_step_and_hash(self) -> ResolvedExecutionPlanV32:
        _validate_creative_support_step(self.steps[0])
        if self.plan_sha256 != content_sha256(
            self.model_dump(mode="json", exclude={"plan_sha256"})
        ):
            raise ValueError("Office learning plan hash differs")
        return self


class ResolvedExecutionPlanV33(FrozenModel):
    """One exact material task using the existing knowledge-analysis capacity class."""

    schema_version: Literal["resolved-execution-plan/33.0"] = "resolved-execution-plan/33.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["KNOWLEDGE_ANALYSIS"] = "KNOWLEDGE_ANALYSIS"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["material-learning"] = "material-learning"
    workflow_definition_version: Literal["1.0.0"] = "1.0.0"
    workflow_definition_sha256: Sha256
    work_input: MaterialLearningWork
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecution, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["33.0.0"] = "33.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def exact_material_support_task(self) -> ResolvedExecutionPlanV33:
        step = self.steps[0]
        if (
            step.step_key != "learn"
            or step.role != WorkerRole.SUPPORT
            or step.worker_pool_key != "support"
            or step.reference_bundle is not None
            or step.sandbox != "read-only"
            or step.network != "disabled"
            or step.general_knowledge_mode != "DENIED"
        ):
            raise ValueError("material learning requires its source-only isolated support step")
        if self.plan_sha256 != content_sha256(
            self.model_dump(mode="json", exclude={"plan_sha256"})
        ):
            raise ValueError("material learning plan hash differs")
        return self


class ResolvedExecutionPlanV40(ResolvedExecutionPlanV33):
    """Future material tasks retain Work1 and pin explicit nullable native coverage scope."""

    schema_version: Literal["resolved-execution-plan/40.0"] = "resolved-execution-plan/40.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["2.0.0"] = "2.0.0"  # type: ignore[assignment]
    native_visual_scope: MaterialNativeQuestionVisualScope | None
    resolver_version: Literal["40.0.0"] = "40.0.0"  # type: ignore[assignment]

    @model_validator(mode="after")
    def exact_native_scope(self) -> ResolvedExecutionPlanV40:
        require_material_learning_native_scope(self.work_input, self.native_visual_scope)
        return self


class ResolvedExecutionPlanV41(ResolvedExecutionPlanV40):
    """Same isolated task, with the exact score bound to the existing Native question pin."""

    schema_version: Literal["resolved-execution-plan/41.0"] = "resolved-execution-plan/41.0"  # type: ignore[assignment]
    workflow_definition_version: Literal["3.0.0"] = "3.0.0"  # type: ignore[assignment]
    native_printed_score: PrintedSourceScoreV2 | None
    resolver_version: Literal["41.0.0"] = "41.0.0"  # type: ignore[assignment]

    @model_validator(mode="after")
    def exact_native_score(self) -> ResolvedExecutionPlanV41:
        require_material_native_printed_score(self.native_visual_scope, self.native_printed_score)
        return self


CreativeLearningExecutionPlan = Annotated[
    ResolvedExecutionPlanV27 | ResolvedExecutionPlanV28 | ResolvedExecutionPlanV32,
    Field(discriminator="schema_version"),
]


def parse_creative_learning_execution_plan(
    value: object,
) -> ResolvedExecutionPlanV27 | ResolvedExecutionPlanV28 | ResolvedExecutionPlanV32:
    return TypeAdapter(CreativeLearningExecutionPlan).validate_python(value)


class ResolvedExecutionPlanV15(FrozenModel):
    """Graph-grounded paired review pinned to exact documents and evidence."""

    schema_version: Literal["resolved-execution-plan/15.0"] = "resolved-execution-plan/15.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    workload_class: Literal["CODEX"] = "CODEX"
    preset_id: str = Field(pattern=r"^execpreset_[0-9a-f]{32}$")
    preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    preset_sha256: Sha256
    workflow_definition_key: Literal["pdf-document-review"] = "pdf-document-review"
    workflow_definition_version: Literal["1.2.0"] = "1.2.0"
    workflow_definition_sha256: Sha256
    review_request_sha256: Sha256
    documents: tuple[PairedReviewDocument, PairedReviewDocument] = Field(min_length=2, max_length=2)
    evidence_plan_sha256: Sha256
    retrieval_requirement: EducationalRetrievalRequirement
    retrieval_requirement_sha256: Sha256
    retrieval_request_id: str = Field(pattern=r"^retrieval_[0-9a-f]{32}$")
    retrieval_request_sha256: Sha256
    graph_snapshot: KnowledgeGraphSnapshotPointer
    access_policy_revision_id: str = Field(pattern=r"^accessrev_[0-9a-f]{32}$")
    access_policy_sha256: Sha256
    requester_permissions_sha256: Sha256
    evidence_bundle_id: str = Field(pattern=r"^evidence_[0-9a-f]{32}$")
    evidence_bundle_revision_id: str = Field(pattern=r"^evidencerev_[0-9a-f]{32}$")
    evidence_manifest_artifact: KnowledgeArtifactMemberPointer
    evidence_manifest_sha256: Sha256
    evidence_context_artifact: KnowledgeArtifactMemberPointer
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    steps: tuple[ResolvedStepExecutionV3, ...] = Field(min_length=1, max_length=1)
    resolver_version: Literal["15.0.0"] = "15.0.0"
    resolved_at: UtcDatetime
    plan_sha256: Sha256

    @model_validator(mode="after")
    def exact_grounded_review_plan(self) -> ResolvedExecutionPlanV15:
        if tuple(value.role for value in self.documents) != ("QUESTION", "SOLUTION"):
            raise ValueError("grounded paired review plan requires QUESTION then SOLUTION")
        expected = tuple(
            (
                value.role,
                value.document.document_id,
                value.document.document_revision_id,
                value.document.source_pdf.sha256,
            )
            for value in self.documents
        )
        step = self.steps[0]
        if len(set(expected)) != 2:
            raise ValueError("grounded paired review plan sources must be distinct")
        if content_sha256(self.retrieval_requirement.model_dump(mode="json")) != (
            self.retrieval_requirement_sha256
        ):
            raise ValueError("grounded paired review retrieval requirement hash differs")
        if (
            self.evidence_manifest_artifact.member_path != "evidence/manifest.json"
            or self.evidence_manifest_artifact.media_type != "application/json"
            or self.evidence_manifest_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-manifest/5.0"
            or self.evidence_context_artifact.member_path != "evidence/context.md"
            or self.evidence_context_artifact.media_type != "text/markdown"
            or self.evidence_context_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-context/1.0"
        ):
            raise ValueError("grounded paired review evidence members are incompatible")
        if (
            step.step_key != "review_document"
            or step.role != WorkerRole.SUPPORT
            or step.model != "gpt-5.6-terra"
            or step.reasoning_effort != "xhigh"
            or step.worker_pool_key != "customer-support"
            or step.reference_bundle is not None
            or step.timeout_seconds != 3600
            or step.sandbox != "read-only"
            or step.network != "disabled"
            or step.general_knowledge_mode != "ALLOWED_WITH_PROVENANCE"
            or step.evidence_access != "EVIDENCE_CONTEXT"
        ):
            raise ValueError("grounded paired review plan requires its evidence support step")
        if content_sha256(self.model_dump(mode="json", exclude={"plan_sha256"})) != (
            self.plan_sha256
        ):
            raise ValueError("grounded paired review plan hash differs")
        return self


class DocumentReviewEvidenceValidationReceipt(FrozenModel):
    """Orchestrator attestation for a V3 review's exact Graph evidence usage."""

    schema_version: Literal["document-review-evidence-validation-receipt/1.0"] = (
        "document-review-evidence-validation-receipt/1.0"
    )
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    plan_sha256: Sha256
    workflow_id: WorkflowId
    step_run_id: str = Field(pattern=r"^steprun_[0-9a-f]{32}$")
    job_id: JobId
    attempt: int = Field(ge=1, le=10)
    review_request_sha256: Sha256
    evidence_plan_sha256: Sha256
    retrieval_request_id: str = Field(pattern=r"^retrieval_[0-9a-f]{32}$")
    graph_snapshot_revision_id: str = Field(pattern=r"^graphrev_[0-9a-f]{32}$")
    evidence_bundle_id: str = Field(pattern=r"^evidence_[0-9a-f]{32}$")
    evidence_bundle_revision_id: str = Field(pattern=r"^evidencerev_[0-9a-f]{32}$")
    evidence_manifest_artifact: KnowledgeArtifactMemberPointer
    evidence_manifest_sha256: Sha256
    evidence_context_artifact: KnowledgeArtifactMemberPointer
    result_artifact_id: ArtifactId
    result_artifact_revision_id: ArtifactRevisionId
    result_content_sha256: Sha256
    citation_set_sha256: Sha256
    receipt_sha256: Sha256

    @model_validator(mode="after")
    def exact_members_and_hash(self) -> DocumentReviewEvidenceValidationReceipt:
        if (
            self.evidence_manifest_artifact.member_path != "evidence/manifest.json"
            or self.evidence_manifest_artifact.media_type != "application/json"
            or self.evidence_manifest_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-manifest/5.0"
            or self.evidence_context_artifact.member_path != "evidence/context.md"
            or self.evidence_context_artifact.media_type != "text/markdown"
            or self.evidence_context_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-context/1.0"
        ):
            raise ValueError("document review receipt evidence members are incompatible")
        if content_sha256(self.model_dump(mode="json", exclude={"receipt_sha256"})) != (
            self.receipt_sha256
        ):
            raise ValueError("document review evidence receipt hash differs")
        return self


class ReviewTextbookValidationReceipt(FrozenModel):
    """Trusted exact-plan textbook citation receipt emitted before result commit."""

    schema_version: Literal["review-textbook-validation-receipt/1.0"] = (
        "review-textbook-validation-receipt/1.0"
    )
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    plan_sha256: Sha256
    workflow_id: WorkflowId
    step_run_id: str = Field(pattern=r"^steprun_[0-9a-f]{32}$")
    job_id: JobId
    attempt: int = Field(ge=1, le=10)
    review_input_sha256: Sha256
    binding_sha256: Sha256
    graph_snapshot_revision_id: str = Field(pattern=r"^graphrev_[0-9a-f]{32}$")
    evidence_bundle_revision_id: str = Field(pattern=r"^evidencerev_[0-9a-f]{32}$")
    evidence_manifest_artifact: KnowledgeArtifactMemberPointer
    evidence_manifest_sha256: Sha256
    evidence_context_artifact: KnowledgeArtifactMemberPointer
    usage_sha256: Sha256
    result_artifact_id: ArtifactId
    result_artifact_revision_id: ArtifactRevisionId
    result_content_sha256: Sha256
    receipt_sha256: Sha256

    @model_validator(mode="after")
    def exact_members_and_hash(self) -> ReviewTextbookValidationReceipt:
        if (
            self.evidence_manifest_artifact.member_path != "evidence/manifest.json"
            or self.evidence_manifest_artifact.media_type != "application/json"
            or self.evidence_manifest_artifact.schema_ref
            not in {
                "eom://schemas/knowledge/evidence-bundle-manifest/3.0",
                "eom://schemas/knowledge/evidence-bundle-manifest/4.0",
            }
            or self.evidence_context_artifact.member_path != "evidence/context.md"
            or self.evidence_context_artifact.media_type != "text/markdown"
            or self.evidence_context_artifact.schema_ref
            != "eom://schemas/knowledge/evidence-bundle-context/1.0"
            or content_sha256(self.model_dump(mode="json", exclude={"receipt_sha256"}))
            != self.receipt_sha256
        ):
            raise ValueError("textbook review receipt pointers or hash differ")
        return self


class CodexInvocation(FrozenModel):
    """Bounded job-local CLI selection derived from one resolved plan step."""

    schema_version: Literal["codex-invocation/1.0"] = "codex-invocation/1.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    step_key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    reasoning_effort: ReasoningEffort
    invocation_sha256: Sha256

    @model_validator(mode="after")
    def exact_invocation_hash(self) -> CodexInvocation:
        body = self.model_dump(mode="json", exclude={"invocation_sha256"})
        if content_sha256(body) != self.invocation_sha256:
            raise ValueError("Codex invocation hash does not match its canonical content")
        return self


class CodexImageInput(FrozenModel):
    """One bounded, hash-pinned page image attached to a Codex invocation."""

    physical_page: int = Field(ge=1, le=100000)
    relative_path: str = Field(
        pattern=r"^source/document/images/page-[0-9]{6}\.png$", max_length=64
    )
    media_type: Literal["image/png"] = "image/png"
    sha256: Sha256
    bytes: int = Field(ge=1, le=16 * 1024 * 1024)
    width_pixels: int = Field(ge=1, le=10000)
    height_pixels: int = Field(ge=1, le=10000)

    @model_validator(mode="after")
    def path_matches_physical_page(self) -> CodexImageInput:
        if self.relative_path != (f"source/document/images/page-{self.physical_page:06d}.png"):
            raise ValueError("Codex image-input path must match its physical page")
        return self


class CodexImageInputManifest(FrozenModel):
    """Exact ordered PNG set crossing the worker's multimodal input boundary."""

    schema_version: Literal["codex-image-input-manifest/1.0"] = "codex-image-input-manifest/1.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    images: tuple[CodexImageInput, ...] = Field(min_length=1, max_length=32)
    manifest_sha256: Sha256

    @model_validator(mode="after")
    def exact_order_coverage_and_hash(self) -> CodexImageInputManifest:
        pages = tuple(image.physical_page for image in self.images)
        if pages != tuple(range(pages[0], pages[-1] + 1)):
            raise ValueError("Codex image inputs must be unique, contiguous, and ordered")
        body = self.model_dump(mode="json", exclude={"manifest_sha256"})
        if content_sha256(body) != self.manifest_sha256:
            raise ValueError("Codex image-input manifest hash does not match canonical content")
        return self


class CodexAssessmentImageInput(FrozenModel):
    """One extraction image keyed by immutable page-input identity and source role."""

    page_input_id: str = Field(pattern=r"^assessmentpage_[0-9a-f]{32}$")
    source_role: Literal["PROBLEM_DOCUMENT", "ANSWER_EXPLANATION_DOCUMENT"]
    physical_page: int = Field(ge=1, le=100000)
    relative_path: str = Field(
        pattern=r"^source/pages/assessmentpage_[0-9a-f]{32}\.png$", max_length=64
    )
    media_type: Literal["image/png"] = "image/png"
    sha256: Sha256
    bytes: int = Field(ge=1, le=16 * 1024 * 1024)
    width_pixels: int = Field(ge=1, le=20000)
    height_pixels: int = Field(ge=1, le=20000)

    @model_validator(mode="after")
    def path_matches_page_input(self) -> CodexAssessmentImageInput:
        if self.relative_path != f"source/pages/{self.page_input_id}.png":
            raise ValueError("assessment image-input path must match its page input ID")
        if self.width_pixels * self.height_pixels > 64_000_000:
            raise ValueError("assessment image input exceeds the decoded-pixel limit")
        return self


class CodexAssessmentImageInputManifest(FrozenModel):
    """Exact ordered assessment PNG set crossing the worker invocation boundary."""

    schema_version: Literal["codex-image-input-manifest/2.0"] = "codex-image-input-manifest/2.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    images: tuple[CodexAssessmentImageInput, ...] = Field(min_length=1, max_length=64)
    manifest_sha256: Sha256

    @model_validator(mode="after")
    def exact_order_identity_and_hash(self) -> CodexAssessmentImageInputManifest:
        identities = tuple(image.page_input_id for image in self.images)
        source_positions = tuple((image.source_role, image.physical_page) for image in self.images)
        if len(identities) != len(set(identities)) or len(source_positions) != len(
            set(source_positions)
        ):
            raise ValueError("assessment image inputs must be unique and ordered by request")
        if sum(image.width_pixels * image.height_pixels for image in self.images) > 256_000_000:
            raise ValueError("assessment image inputs exceed the aggregate decoded-pixel limit")
        body = self.model_dump(mode="json", exclude={"manifest_sha256"})
        if content_sha256(body) != self.manifest_sha256:
            raise ValueError("assessment image-input manifest hash differs")
        return self


class CodexPairedReviewImageInput(FrozenModel):
    """One role-addressed page image from a paired document review."""

    document_role: Literal["QUESTION", "SOLUTION"]
    physical_page: int = Field(ge=1, le=2000)
    relative_path: str = Field(
        pattern=r"^source/(question|solution)/images/page-[0-9]{6}\.png$",
        max_length=72,
    )
    media_type: Literal["image/png"] = "image/png"
    sha256: Sha256
    bytes: int = Field(ge=1, le=16 * 1024 * 1024)
    width_pixels: int = Field(ge=1, le=16384)
    height_pixels: int = Field(ge=1, le=16384)

    @model_validator(mode="after")
    def path_matches_role_and_page(self) -> CodexPairedReviewImageInput:
        role_path = self.document_role.lower()
        expected = f"source/{role_path}/images/page-{self.physical_page:06d}.png"
        if self.relative_path != expected:
            raise ValueError("paired review image path differs from its role and page")
        return self


class CodexPairedReviewImageInputManifest(FrozenModel):
    """Exact ordered page set for both role-addressed review documents."""

    schema_version: Literal["codex-image-input-manifest/3.0"] = "codex-image-input-manifest/3.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    images: tuple[CodexPairedReviewImageInput, ...] = Field(min_length=2, max_length=128)
    manifest_sha256: Sha256

    @model_validator(mode="after")
    def exact_role_order_and_hash(self) -> CodexPairedReviewImageInputManifest:
        positions = tuple((image.document_role, image.physical_page) for image in self.images)
        expected = tuple(
            sorted(
                positions, key=lambda value: ({"QUESTION": 0, "SOLUTION": 1}[value[0]], value[1])
            )
        )
        if positions != expected or len(positions) != len(set(positions)):
            raise ValueError("paired review image inputs must be unique and role-page ordered")
        if {image.document_role for image in self.images} != {"QUESTION", "SOLUTION"}:
            raise ValueError("paired review image inputs must cover both document roles")
        if any(image.width_pixels * image.height_pixels > 64_000_000 for image in self.images):
            raise ValueError("paired review image input exceeds the decoded-pixel limit")
        if sum(image.width_pixels * image.height_pixels for image in self.images) > 512_000_000:
            raise ValueError("paired review image inputs exceed the aggregate decoded-pixel limit")
        body = self.model_dump(mode="json", exclude={"manifest_sha256"})
        if content_sha256(body) != self.manifest_sha256:
            raise ValueError("paired review image-input manifest hash differs")
        return self


class CodexCreativeImageInput(FrozenModel):
    """One exact published creative-learning page, never the source Office/PDF file."""

    physical_page: int = Field(strict=True, ge=1, le=32)
    relative_path: str = Field(pattern=r"^source/pages/page-[0-9]{4}\.png$", max_length=32)
    media_type: Literal["image/png"] = "image/png"
    sha256: Sha256
    bytes: int = Field(strict=True, ge=24, le=16 * 1024 * 1024)
    width_pixels: int = Field(strict=True, ge=64, le=2400)
    height_pixels: int = Field(strict=True, ge=64, le=2400)

    @model_validator(mode="after")
    def exact_page_path(self) -> CodexCreativeImageInput:
        if self.relative_path != f"source/pages/page-{self.physical_page:04d}.png":
            raise ValueError("creative image-input path differs from its physical page")
        return self


class CodexCreativeImageInputManifest(FrozenModel):
    """Bounded ordered page set for an isolated creative-learning invocation."""

    schema_version: Literal["codex-image-input-manifest/4.0"] = "codex-image-input-manifest/4.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    images: tuple[CodexCreativeImageInput, ...] = Field(min_length=1, max_length=32)
    manifest_sha256: Sha256

    @model_validator(mode="after")
    def exact_order_and_hash(self) -> CodexCreativeImageInputManifest:
        if tuple(image.physical_page for image in self.images) != tuple(
            range(1, len(self.images) + 1)
        ):
            raise ValueError("creative image inputs must cover ordered, contiguous pages")
        if sum(image.bytes for image in self.images) > 128 * 1024 * 1024:
            raise ValueError("creative image inputs exceed the worker byte limit")
        body = self.model_dump(mode="json", exclude={"manifest_sha256"})
        if content_sha256(body) != self.manifest_sha256:
            raise ValueError("creative image-input manifest hash differs")
        return self


class CodexAuthHealthView(FrozenModel):
    schema_version: Literal["codex-auth-health-view/1.0"] = "codex-auth-health-view/1.0"
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    slot_key: SlotKey
    account_label: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    state: Literal["READY", "STALE", "AUTH_REQUIRED", "DEGRADED", "DRAINING", "DISABLED"]
    reason_code: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    codex_cli_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    observed_at: UtcDatetime
    valid_until: UtcDatetime

    @model_validator(mode="after")
    def coherent_health_window(self) -> CodexAuthHealthView:
        if self.valid_until <= self.observed_at:
            raise ValueError("authentication observation must expire after it was observed")
        if self.state == "READY" and self.reason_code is not None:
            raise ValueError("READY authentication health cannot include a failure reason")
        if self.state != "READY" and self.reason_code is None:
            raise ValueError("non-READY authentication health requires a reason code")
        return self


class CodexAuthEnrollmentRequest(FrozenModel):
    """Credential-free request for one fixed-slot ChatGPT device login."""

    schema_version: Literal["codex-auth-enrollment-request/1.0"] = (
        "codex-auth-enrollment-request/1.0"
    )
    enrollment_id: str = Field(pattern=r"^authflow_[0-9a-f]{32}$")
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    expected_binding_resource_version: int = Field(ge=1)
    slot_key: str = Field(pattern=r"^slot0[1-5]$")
    requested_account_label: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    requested_by_operator_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    requested_by_api_session_id: str = Field(pattern=r"^apisession_[0-9a-f]{32}$")
    requested_at: UtcDatetime
    expires_at: UtcDatetime
    request_sha256: Sha256

    @field_validator("requested_account_label")
    @classmethod
    def safe_account_label(cls, value: str) -> str:
        if value != value.strip() or value != normalize("NFC", value):
            raise ValueError("account label must be trimmed NFC text")
        return value

    @model_validator(mode="after")
    def bounded_enrollment_window(self) -> CodexAuthEnrollmentRequest:
        duration = self.expires_at - self.requested_at
        if not timedelta(minutes=5) <= duration <= timedelta(minutes=15):
            raise ValueError("auth enrollment window must be between five and fifteen minutes")
        return self


class CodexAuthEnrollmentStatus(FrozenModel):
    """Durable sanitized enrollment projection; never contains a device code."""

    schema_version: Literal["codex-auth-enrollment-status/1.0"] = "codex-auth-enrollment-status/1.0"
    enrollment_id: str = Field(pattern=r"^authflow_[0-9a-f]{32}$")
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    slot_key: str = Field(pattern=r"^slot0[1-5]$")
    requested_account_label: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    state: Literal[
        "REQUESTED",
        "DRAINING",
        "READY_FOR_LOGIN",
        "WAITING_FOR_USER",
        "VERIFYING",
        "SUCCEEDED",
        "FAILED",
        "CANCELLED",
        "EXPIRED",
    ]
    challenge_available: bool
    challenge_revealed_at: UtcDatetime | None
    assignment_revision_id: str | None = Field(
        default=None, pattern=r"^authassignrev_[0-9a-f]{32}$"
    )
    error_code: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    requested_at: UtcDatetime
    started_at: UtcDatetime | None
    expires_at: UtcDatetime
    completed_at: UtcDatetime | None
    resource_version: int = Field(ge=1)

    @model_validator(mode="after")
    def coherent_enrollment_projection(self) -> CodexAuthEnrollmentStatus:
        terminal = self.state in {"SUCCEEDED", "FAILED", "CANCELLED", "EXPIRED"}
        failed = self.state in {"FAILED", "CANCELLED", "EXPIRED"}
        if terminal != (self.completed_at is not None):
            raise ValueError("terminal enrollment state must match completion timestamp")
        if failed != (self.error_code is not None):
            raise ValueError("failed enrollment state must match stable error code")
        if (self.state == "SUCCEEDED") != (self.assignment_revision_id is not None):
            raise ValueError("only successful enrollment may identify an assignment revision")
        if self.challenge_available and self.state != "WAITING_FOR_USER":
            raise ValueError("device challenge is available only while waiting for the user")
        if self.challenge_available and self.challenge_revealed_at is not None:
            raise ValueError("revealed device challenge cannot remain available")
        if self.started_at is not None and self.started_at < self.requested_at:
            raise ValueError("enrollment cannot start before it was requested")
        if self.completed_at is not None and self.completed_at < self.requested_at:
            raise ValueError("enrollment cannot complete before it was requested")
        return self


class CodexDeviceChallenge(FrozenModel):
    """One-time ephemeral challenge; forbidden from durable persistence and logs."""

    schema_version: Literal["codex-device-challenge/1.0"] = "codex-device-challenge/1.0"
    enrollment_id: str = Field(pattern=r"^authflow_[0-9a-f]{32}$")
    slot_key: str = Field(pattern=r"^slot0[1-5]$")
    verification_uri: str = Field(max_length=512)
    user_code: str = Field(pattern=r"^[A-Z0-9]{3,12}(?:-[A-Z0-9]{3,12})?$")
    issued_at: UtcDatetime
    expires_at: UtcDatetime

    @field_validator("verification_uri")
    @classmethod
    def exact_openai_verification_origin(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "auth.openai.com"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in {None, 443}
            or parsed.fragment
        ):
            raise ValueError("device verification URI must use the reviewed OpenAI HTTPS origin")
        return value

    @model_validator(mode="after")
    def bounded_challenge_window(self) -> CodexDeviceChallenge:
        duration = self.expires_at - self.issued_at
        if not timedelta(seconds=30) <= duration <= timedelta(minutes=15):
            raise ValueError("device challenge window is outside the reviewed bound")
        return self


class CodexDeviceLoginStatus(FrozenModel):
    schema_version: Literal["codex-device-login-status/1.0"] = "codex-device-login-status/1.0"
    enrollment_id: str = Field(pattern=r"^authflow_[0-9a-f]{32}$")
    slot_key: str = Field(pattern=r"^slot0[1-5]$")
    state: Literal["STARTING", "WAITING_FOR_USER", "SUCCEEDED", "FAILED", "EXPIRED"]
    reason_code: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    updated_at: UtcDatetime

    @model_validator(mode="after")
    def coherent_login_status(self) -> CodexDeviceLoginStatus:
        failed = self.state in {"FAILED", "EXPIRED"}
        if failed != (self.reason_code is not None):
            raise ValueError("failed login status must match stable reason code")
        return self


class CodexAuthBrokerRequest(FrozenModel):
    schema_version: Literal["codex-auth-broker-request/1.0"] = "codex-auth-broker-request/1.0"
    action: Literal["STATUS", "REVEAL"]
    enrollment_id: str = Field(pattern=r"^authflow_[0-9a-f]{32}$")
    slot_key: str = Field(pattern=r"^slot0[1-5]$")


class CodexAuthBrokerResponse(FrozenModel):
    schema_version: Literal["codex-auth-broker-response/1.0"] = "codex-auth-broker-response/1.0"
    outcome: Literal["OK", "FAILED"]
    status: CodexDeviceLoginStatus | None
    challenge: CodexDeviceChallenge | None
    error_code: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")

    @model_validator(mode="after")
    def coherent_broker_response(self) -> CodexAuthBrokerResponse:
        success = self.outcome == "OK"
        if success != (self.status is not None):
            raise ValueError("successful broker response requires sanitized status")
        if success != (self.error_code is None):
            raise ValueError("failed broker response requires stable error code")
        if self.challenge is not None and (
            self.status is None
            or self.status.state != "WAITING_FOR_USER"
            or self.challenge.enrollment_id != self.status.enrollment_id
            or self.challenge.slot_key != self.status.slot_key
        ):
            raise ValueError("device challenge does not match waiting broker status")
        return self


class CodexAuthEnrollmentRequestV2(CodexAuthEnrollmentRequest):
    """Additive enrollment request for the six-slot inventory."""

    schema_version: Literal["codex-auth-enrollment-request/1.1"] = (
        "codex-auth-enrollment-request/1.1"  # type: ignore[assignment]
    )
    slot_key: str = Field(pattern=r"^slot0[1-6]$")


class CodexAuthEnrollmentStatusV2(CodexAuthEnrollmentStatus):
    schema_version: Literal["codex-auth-enrollment-status/1.1"] = "codex-auth-enrollment-status/1.1"  # type: ignore[assignment]
    slot_key: str = Field(pattern=r"^slot0[1-6]$")


class CodexDeviceChallengeV2(CodexDeviceChallenge):
    schema_version: Literal["codex-device-challenge/1.1"] = "codex-device-challenge/1.1"  # type: ignore[assignment]
    slot_key: str = Field(pattern=r"^slot0[1-6]$")


class CodexDeviceLoginStatusV2(CodexDeviceLoginStatus):
    schema_version: Literal["codex-device-login-status/1.1"] = "codex-device-login-status/1.1"  # type: ignore[assignment]
    slot_key: str = Field(pattern=r"^slot0[1-6]$")


class CodexAuthBrokerRequestV2(CodexAuthBrokerRequest):
    schema_version: Literal["codex-auth-broker-request/1.1"] = "codex-auth-broker-request/1.1"  # type: ignore[assignment]
    slot_key: str = Field(pattern=r"^slot0[1-6]$")


class CodexAuthBrokerResponseV2(FrozenModel):
    schema_version: Literal["codex-auth-broker-response/1.1"] = "codex-auth-broker-response/1.1"
    outcome: Literal["OK", "FAILED"]
    status: CodexDeviceLoginStatusV2 | None
    challenge: CodexDeviceChallengeV2 | None
    error_code: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")

    @model_validator(mode="after")
    def coherent_broker_response(self) -> CodexAuthBrokerResponseV2:
        success = self.outcome == "OK"
        if success != (self.status is not None):
            raise ValueError("successful broker response requires sanitized status")
        if success != (self.error_code is None):
            raise ValueError("failed broker response requires stable error code")
        if self.challenge is not None and (
            self.status is None
            or self.status.state != "WAITING_FOR_USER"
            or self.challenge.enrollment_id != self.status.enrollment_id
            or self.challenge.slot_key != self.status.slot_key
        ):
            raise ValueError("device challenge does not match waiting broker status")
        return self


class CodexControlCommand(FrozenModel):
    """Credential-free command consumed only by the orchestrator-owned runner."""

    schema_version: Literal["codex-control-command/1.0"] = "codex-control-command/1.0"
    command_id: str = Field(pattern=r"^codexcmd_[0-9a-f]{32}$")
    command_type: Literal["OBSERVE", "ENABLE", "DRAIN", "DISABLE"]
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    expected_resource_version: int = Field(ge=1)
    requested_by_operator_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    requested_at: UtcDatetime
    reason_code: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    request_sha256: Sha256

    @model_validator(mode="after")
    def bounded_reason(self) -> CodexControlCommand:
        operational = self.command_type in {"DRAIN", "DISABLE"}
        if operational != (self.reason_code is not None):
            raise ValueError("drain/disable require a reason and observe/enable forbid one")
        return self


class CodexControlCommandResult(FrozenModel):
    """Sanitized terminal result; never contains authentication output or credentials."""

    schema_version: Literal["codex-control-command-result/1.0"] = "codex-control-command-result/1.0"
    command_id: str = Field(pattern=r"^codexcmd_[0-9a-f]{32}$")
    command_type: Literal["OBSERVE", "ENABLE", "DRAIN", "DISABLE"]
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    outcome: Literal["SUCCEEDED", "FAILED"]
    result_resource_version: int | None = Field(default=None, ge=1)
    binding_state: (
        Literal["READY", "STALE", "AUTH_REQUIRED", "DEGRADED", "DRAINING", "DISABLED"] | None
    )
    reason_code: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    processed_at: UtcDatetime
    result_sha256: Sha256

    @model_validator(mode="after")
    def coherent_result(self) -> CodexControlCommandResult:
        success = self.outcome == "SUCCEEDED"
        if success and (self.result_resource_version is None or self.binding_state is None):
            raise ValueError("successful control command requires resulting binding state")
        if success != (self.reason_code is None):
            raise ValueError("failed control command requires a reason and success forbids one")
        if not success and (
            self.result_resource_version is not None or self.binding_state is not None
        ):
            raise ValueError("failed control command cannot claim a resulting binding state")
        return self


class CodexUsageWindow(FrozenModel):
    """One sanitized App Server rate-limit window for a fixed Codex slot."""

    limit_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    limit_name: str | None = Field(default=None, min_length=1, max_length=128)
    window_kind: Literal["PRIMARY", "SECONDARY"]
    used_percent: int = Field(ge=0, le=100)
    window_duration_minutes: int | None = Field(default=None, ge=1, le=525_600)
    resets_at: UtcDatetime | None


class CodexUsageObservation(FrozenModel):
    """Credential-free, immutable projection of one explicit usage refresh."""

    schema_version: Literal["codex-usage-observation/1.0"] = "codex-usage-observation/1.0"
    command_id: str = Field(pattern=r"^codexcmd_[0-9a-f]{32}$")
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    slot_key: str = Field(pattern=r"^slot0[1-6]$")
    account_type: Literal["chatgpt"] = "chatgpt"
    plan_type: Literal[
        "free",
        "go",
        "plus",
        "pro",
        "prolite",
        "team",
        "self_serve_business_prolite",
        "self_serve_business_usage_based",
        "business",
        "ent26",
        "enterprise_cbp_automation",
        "enterprise_cbp_usage_based",
        "enterprise",
        "edu",
        "unknown",
    ]
    windows: tuple[CodexUsageWindow, ...] = Field(min_length=1, max_length=32)
    observed_at: UtcDatetime
    observation_sha256: Sha256

    @model_validator(mode="after")
    def ordered_unique_windows(self) -> CodexUsageObservation:
        keys = tuple((window.limit_id, window.window_kind) for window in self.windows)
        if keys != tuple(sorted(keys)) or len(keys) != len(set(keys)):
            raise ValueError("Codex usage windows must be sorted and unique")
        return self


class CodexControlCommandResultV2(FrozenModel):
    """Successful OBSERVE result carrying a sanitized App Server usage snapshot."""

    schema_version: Literal["codex-control-command-result/1.1"] = "codex-control-command-result/1.1"
    command_id: str = Field(pattern=r"^codexcmd_[0-9a-f]{32}$")
    command_type: Literal["OBSERVE"] = "OBSERVE"
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    outcome: Literal["SUCCEEDED"] = "SUCCEEDED"
    result_resource_version: int = Field(ge=1)
    binding_state: Literal["READY"] = "READY"
    reason_code: None = None
    processed_at: UtcDatetime
    usage_observation: CodexUsageObservation
    result_sha256: Sha256

    @model_validator(mode="after")
    def exact_usage_observation_binding(self) -> CodexControlCommandResultV2:
        if self.command_type != "OBSERVE" or self.outcome != "SUCCEEDED":
            raise ValueError("usage observation belongs to a successful OBSERVE command")
        if (
            self.usage_observation.command_id != self.command_id
            or self.usage_observation.binding_id != self.binding_id
            or self.usage_observation.observed_at > self.processed_at
        ):
            raise ValueError("usage observation differs from its control command")
        return self


class CodexNativeModelMetadata(FrozenModel):
    """Provider catalog metadata, not execution admission or compatibility evidence."""

    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    display_name: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$")
    hidden: bool
    is_default: bool
    default_reasoning_effort: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    supported_reasoning_efforts: tuple[
        Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")], ...
    ] = Field(min_length=1, max_length=16)
    input_modalities: tuple[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")], ...] = Field(
        min_length=1, max_length=8
    )

    @model_validator(mode="after")
    def unique_metadata_values(self) -> CodexNativeModelMetadata:
        if (
            len(set(self.supported_reasoning_efforts)) != len(self.supported_reasoning_efforts)
            or len(set(self.input_modalities)) != len(self.input_modalities)
            or self.default_reasoning_effort not in self.supported_reasoning_efforts
        ):
            raise ValueError("native model catalog values are inconsistent")
        return self


class CodexModelCatalogSnapshot(FrozenModel):
    """Bounded, hashed native observation kept separate from reviewed capabilities."""

    source: Literal["APP_SERVER_MODEL_LIST"] = "APP_SERVER_MODEL_LIST"
    codex_cli_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=32)
    state: Literal["OBSERVED", "UNAVAILABLE"]
    reason_code: (
        Literal[
            "CODEX_MODEL_CATALOG_UNAVAILABLE",
            "CODEX_MODEL_CATALOG_INVALID",
            "CODEX_MODEL_CATALOG_TIMEOUT",
        ]
        | None
    )
    models: tuple[CodexNativeModelMetadata, ...] = Field(max_length=64)
    observed_at: UtcDatetime
    valid_until: UtcDatetime
    catalog_sha256: Sha256

    @model_validator(mode="after")
    def coherent_catalog(self) -> CodexModelCatalogSnapshot:
        if self.state == "OBSERVED":
            if self.reason_code is not None:
                raise ValueError("observed native catalog cannot claim a failure")
        elif self.reason_code is None or self.models:
            raise ValueError("unavailable native catalog cannot expose partial models")
        ids = tuple(model.id for model in self.models)
        if ids != tuple(sorted(ids)) or len(ids) != len(set(ids)):
            raise ValueError("native model catalog IDs must be sorted and unique")
        if not timedelta(0) < self.valid_until - self.observed_at <= timedelta(hours=1):
            raise ValueError("native catalog validity must be positive and at most one hour")
        if self.catalog_sha256 != content_sha256(
            self.model_dump(mode="json", exclude={"catalog_sha256"})
        ):
            raise ValueError("native model catalog hash differs")
        return self


class CodexUsageObservationV2(CodexUsageObservation):
    """Usage and native model metadata from the same fixed-slot read observation."""

    schema_version: Literal["codex-usage-observation/1.1"] = "codex-usage-observation/1.1"  # type: ignore[assignment]
    model_catalog: CodexModelCatalogSnapshot

    @model_validator(mode="after")
    def exact_catalog_observation_time(self) -> CodexUsageObservationV2:
        if self.model_catalog.observed_at > self.observed_at:
            raise ValueError("native model catalog was observed after its enclosing observation")
        return self


class CodexControlCommandResultV3(CodexControlCommandResultV2):
    """Successful OBSERVE result carrying the additive native catalog observation."""

    schema_version: Literal["codex-control-command-result/1.2"] = "codex-control-command-result/1.2"  # type: ignore[assignment]
    usage_observation: CodexUsageObservationV2


class CodexControlCommandResultV4(CodexControlCommandResultV3):
    """Authenticated usage refresh while capability verification remains degraded."""

    schema_version: Literal["codex-control-command-result/1.3"] = "codex-control-command-result/1.3"  # type: ignore[assignment]
    binding_state: Literal["DEGRADED"] = "DEGRADED"  # type: ignore[assignment]


class ExecutionPresetEvaluationReport(FrozenModel):
    """Bounded report metadata; detailed evidence remains an Artifact Revision."""

    schema_version: Literal["execution-preset-evaluation-report/1.0"] = (
        "execution-preset-evaluation-report/1.0"
    )
    evaluated_preset_revision_id: str = Field(pattern=r"^execpresetrev_[0-9a-f]{32}$")
    evaluated_policy_sha256: Sha256
    scope: Literal["STATIC", "NON_LIVE", "LIVE_ONE_SHOT"]
    outcome: Literal["PASS", "FAIL"]
    summary_code: Literal["CONTRACT_VALIDATION", "FAKE_ADAPTER_ACCEPTANCE", "LIVE_ITEM_ACCEPTANCE"]
    cases_total: int = Field(ge=1, le=10000)
    cases_passed: int = Field(ge=0, le=10000)
    quality_score_permille: int | None = Field(default=None, ge=0, le=1000)
    completed_at: UtcDatetime
    report_sha256: Sha256

    @model_validator(mode="after")
    def coherent_evaluation(self) -> ExecutionPresetEvaluationReport:
        if self.cases_passed > self.cases_total:
            raise ValueError("passed evaluation cases cannot exceed total cases")
        if (self.outcome == "PASS") != (self.cases_passed == self.cases_total):
            raise ValueError("PASS requires every evaluation case to pass")
        if self.scope == "STATIC" and self.quality_score_permille is not None:
            raise ValueError("static contract validation cannot claim a quality score")
        if self.scope == "LIVE_ONE_SHOT" and self.summary_code != "LIVE_ITEM_ACCEPTANCE":
            raise ValueError("live evaluation requires the live acceptance summary")
        return self


class ModelCapability(FrozenModel):
    model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    reasoning_efforts: tuple[ReasoningEffort, ...] = Field(min_length=1, max_length=5)
    state: Literal["AVAILABLE", "UNAVAILABLE", "UNKNOWN"]

    @model_validator(mode="after")
    def unique_efforts(self) -> ModelCapability:
        if len(self.reasoning_efforts) != len(set(self.reasoning_efforts)):
            raise ValueError("capability reasoning efforts must be unique")
        return self


class CodexCapabilitySnapshot(FrozenModel):
    schema_version: Literal["codex-capability-snapshot/1.0"] = "codex-capability-snapshot/1.0"
    capability_snapshot_id: str = Field(pattern=r"^capsnap_[0-9a-f]{32}$")
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    codex_cli_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    source: Literal["LOCAL_OBSERVATION", "OPERATOR_ASSERTED"]
    capabilities: tuple[ModelCapability, ...] = Field(min_length=1, max_length=64)
    observed_at: UtcDatetime
    valid_until: UtcDatetime
    snapshot_sha256: Sha256

    @model_validator(mode="after")
    def coherent_capability_snapshot(self) -> CodexCapabilitySnapshot:
        models = [capability.model for capability in self.capabilities]
        if len(models) != len(set(models)):
            raise ValueError("capability models must be unique")
        if self.valid_until <= self.observed_at:
            raise ValueError("capability snapshot must expire after it was observed")
        return self


class WorkerCapacityPool(FrozenModel):
    pool_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    roles: tuple[WorkerRole, ...] = Field(min_length=1, max_length=5)
    slot_keys: tuple[SlotKey, ...] = Field(min_length=1, max_length=5)
    max_active: int = Field(ge=1, le=3)

    @model_validator(mode="after")
    def bounded_unique_pool(self) -> WorkerCapacityPool:
        if len(self.roles) != len(set(self.roles)) or len(self.slot_keys) != len(
            set(self.slot_keys)
        ):
            raise ValueError("capacity pool roles and slots must be unique")
        if self.max_active > len(self.slot_keys):
            raise ValueError("capacity pool cannot activate more workers than configured slots")
        return self


class WorkerCapacityPolicy(FrozenModel):
    schema_version: Literal["worker-capacity-policy/1.0"] = "worker-capacity-policy/1.0"
    capacity_policy_id: str = Field(pattern=r"^capacity_[0-9a-f]{32}$")
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    revision_number: int = Field(ge=1)
    state: RevisionState
    max_configured_slots: int = Field(ge=1, le=5)
    max_active_codex: int = Field(ge=1, le=3)
    max_active_per_slot: Literal[1] = 1
    max_active_gpu: Literal[1] = 1
    max_active_knowledge_analysis: Literal[1] = 1
    pools: tuple[WorkerCapacityPool, ...] = Field(min_length=1, max_length=5)
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def coherent_capacity_limits(self) -> WorkerCapacityPolicy:
        if self.max_active_codex > self.max_configured_slots:
            raise ValueError("global active limit cannot exceed configured slots")
        pool_keys = [pool.pool_key for pool in self.pools]
        if len(pool_keys) != len(set(pool_keys)):
            raise ValueError("capacity pool keys must be unique")
        all_slots = {slot for pool in self.pools for slot in pool.slot_keys}
        if len(all_slots) > self.max_configured_slots:
            raise ValueError("capacity pools reference too many configured slots")
        if any(pool.max_active > self.max_active_codex for pool in self.pools):
            raise ValueError("pool active limit cannot exceed global active limit")
        return self


class WorkerCapacityPoolV2(FrozenModel):
    """Pool contract for the six-slot fixed-host inventory."""

    pool_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    roles: tuple[WorkerRole, ...] = Field(min_length=1, max_length=5)
    slot_keys: tuple[SlotKey, ...] = Field(min_length=1, max_length=6)
    max_active: int = Field(ge=1, le=3)

    @model_validator(mode="after")
    def bounded_unique_pool(self) -> WorkerCapacityPoolV2:
        if len(self.roles) != len(set(self.roles)) or len(self.slot_keys) != len(
            set(self.slot_keys)
        ):
            raise ValueError("capacity pool roles and slots must be unique")
        if self.max_active > len(self.slot_keys):
            raise ValueError("capacity pool cannot activate more workers than configured slots")
        if any(
            slot_key not in {f"slot{index:02d}" for index in range(1, 7)}
            for slot_key in self.slot_keys
        ):
            raise ValueError("capacity V2 pool references an unsupported fixed slot")
        return self


class WorkerCapacityPolicyV2(FrozenModel):
    """Additive fixed-host capacity revision with two support workers."""

    schema_version: Literal["worker-capacity-policy/1.1"] = "worker-capacity-policy/1.1"
    capacity_policy_id: str = Field(pattern=r"^capacity_[0-9a-f]{32}$")
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    revision_number: Literal[2] = 2
    state: RevisionState
    max_configured_slots: Literal[6] = 6
    max_active_codex: Literal[3] = 3
    max_active_per_slot: Literal[1] = 1
    max_active_gpu: Literal[1] = 1
    max_active_knowledge_analysis: Literal[2] = 2
    pools: tuple[WorkerCapacityPoolV2, ...] = Field(min_length=5, max_length=5)
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def coherent_capacity_limits(self) -> WorkerCapacityPolicyV2:
        pool_keys = [pool.pool_key for pool in self.pools]
        if len(pool_keys) != len(set(pool_keys)):
            raise ValueError("capacity pool keys must be unique")
        all_slots = {slot for pool in self.pools for slot in pool.slot_keys}
        if len(all_slots) > self.max_configured_slots:
            raise ValueError("capacity pools reference too many configured slots")
        if any(pool.max_active > self.max_active_codex for pool in self.pools):
            raise ValueError("pool active limit cannot exceed global active limit")
        reviewed = {
            "authoring": (("authoring",), ("slot01",), 1),
            "review": (("review",), ("slot02",), 1),
            "image": (("image",), ("slot03",), 1),
            "item-management": (("item_management",), ("slot04",), 1),
            "support": (("support",), ("slot05", "slot06"), 2),
        }
        actual = {
            pool.pool_key: (pool.roles, pool.slot_keys, pool.max_active) for pool in self.pools
        }
        if actual != reviewed:
            raise ValueError("capacity V2 differs from the reviewed fixed-host pools")
        return self


class WorkerCapacityPolicyV3(FrozenModel):
    """Six-slot policy isolating textbook analysis from legacy item extraction."""

    schema_version: Literal["worker-capacity-policy/1.2"] = "worker-capacity-policy/1.2"
    capacity_policy_id: str = Field(pattern=r"^capacity_[0-9a-f]{32}$")
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    revision_number: Literal[3] = 3
    state: RevisionState
    max_configured_slots: Literal[6] = 6
    max_active_codex: Literal[3] = 3
    max_active_per_slot: Literal[1] = 1
    max_active_gpu: Literal[1] = 1
    max_active_knowledge_analysis: Literal[2] = 2
    pools: tuple[WorkerCapacityPoolV2, ...] = Field(min_length=6, max_length=6)
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def coherent_isolated_capacity(self) -> WorkerCapacityPolicyV3:
        actual = {
            pool.pool_key: (pool.roles, pool.slot_keys, pool.max_active) for pool in self.pools
        }
        reviewed = {
            "authoring": (("authoring",), ("slot01",), 1),
            "review": (("review",), ("slot02",), 1),
            "image": (("image",), ("slot03",), 1),
            "item-management": (("item_management",), ("slot04",), 1),
            "support": (("support",), ("slot05",), 1),
            "legacy-extraction": (("support",), ("slot06",), 1),
        }
        if actual != reviewed or len(actual) != len(self.pools):
            raise ValueError("capacity V3 differs from the reviewed isolated pools")
        return self


class WorkerCapacityPolicyV4(FrozenModel):
    """Six-slot policy reserving slot 06 for bounded customer-support diagnosis."""

    schema_version: Literal["worker-capacity-policy/1.3"] = "worker-capacity-policy/1.3"
    capacity_policy_id: str = Field(pattern=r"^capacity_[0-9a-f]{32}$")
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    revision_number: Literal[4] = 4
    state: RevisionState
    max_configured_slots: Literal[6] = 6
    max_active_codex: Literal[3] = 3
    max_active_per_slot: Literal[1] = 1
    max_active_gpu: Literal[1] = 1
    max_active_knowledge_analysis: Literal[2] = 2
    pools: tuple[WorkerCapacityPoolV2, ...] = Field(min_length=6, max_length=6)
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def coherent_customer_support_capacity(self) -> WorkerCapacityPolicyV4:
        actual = {
            pool.pool_key: (pool.roles, pool.slot_keys, pool.max_active) for pool in self.pools
        }
        reviewed = {
            "authoring": (("authoring",), ("slot01",), 1),
            "review": (("review",), ("slot02",), 1),
            "image": (("image",), ("slot03",), 1),
            "item-management": (("item_management",), ("slot04",), 1),
            "support": (("support",), ("slot05",), 1),
            "customer-support": (("support",), ("slot06",), 1),
        }
        if actual != reviewed or len(actual) != len(self.pools):
            raise ValueError("capacity V4 differs from the reviewed customer-support pools")
        return self


class CreativeReportSlotRoleDelegation(FrozenModel):
    """One reviewed execution purpose; the physical default role is unchanged."""

    pool_key: Literal["support"]
    slot_key: Literal["slot04"]
    native_role: Literal["item_management"]
    execution_role: Literal["support"]


class WorkerCapacityPolicyV5(FrozenModel):
    """Independent creative-report capacity, not a mutation of fixed-host V4."""

    schema_version: Literal["worker-capacity-policy/1.4"] = "worker-capacity-policy/1.4"
    capacity_policy_id: str = Field(pattern=r"^capacity_[0-9a-f]{32}$")
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    revision_number: Literal[1] = 1
    state: RevisionState
    purpose: Literal["CREATIVE_REPORT_BACKFILL"] = "CREATIVE_REPORT_BACKFILL"
    max_configured_slots: Literal[6] = 6
    max_active_codex: Literal[3] = 3
    max_active_per_slot: Literal[1] = 1
    max_active_gpu: Literal[1] = 1
    max_active_knowledge_analysis: Literal[3] = 3
    pools: tuple[WorkerCapacityPoolV2, ...] = Field(min_length=1, max_length=1)
    delegated_slot_roles: tuple[CreativeReportSlotRoleDelegation, ...] = Field(
        min_length=1, max_length=1
    )
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def exact_creative_report_purpose(self) -> WorkerCapacityPolicyV5:
        pool = self.pools[0]
        if (pool.pool_key, pool.roles, pool.slot_keys, pool.max_active) != (
            "support",
            ("support",),
            ("slot04", "slot05", "slot06"),
            3,
        ):
            raise ValueError("creative report capacity differs from its reviewed purpose")
        return self

    def execution_role_for_slot(self, *, pool_key: str, slot_key: str, native_role: str) -> str:
        grant = self.delegated_slot_roles[0]
        if pool_key == grant.pool_key and slot_key == grant.slot_key:
            if native_role != grant.native_role:
                raise ValueError("delegated physical slot default role differs")
            return grant.execution_role
        return native_role


class OfficeReportSlotRoleDelegation(FrozenModel):
    pool_key: Literal["support"]
    slot_key: Literal["slot03", "slot04"]
    native_role: Literal["image", "item_management"]
    execution_role: Literal["support"]


class OfficeReportCapacityPool(FrozenModel):
    pool_key: Literal["support"]
    roles: tuple[Literal["support"]]
    slot_keys: tuple[Literal["slot03"], Literal["slot04"], Literal["slot05"], Literal["slot06"]]
    max_active: Literal[4]


class WorkerCapacityPolicyV6(FrozenModel):
    """Four reports for native Office intake; predecessor host policies stay unchanged."""

    schema_version: Literal["worker-capacity-policy/1.5"] = "worker-capacity-policy/1.5"
    capacity_policy_id: str = Field(pattern=r"^capacity_[0-9a-f]{32}$")
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    revision_number: Literal[1] = 1
    state: RevisionState
    purpose: Literal["OFFICE_CREATIVE_REPORT_BACKFILL"] = "OFFICE_CREATIVE_REPORT_BACKFILL"
    max_configured_slots: Literal[6] = 6
    max_active_codex: Literal[4] = 4
    max_active_per_slot: Literal[1] = 1
    max_active_gpu: Literal[1] = 1
    max_active_knowledge_analysis: Literal[4] = 4
    pools: tuple[OfficeReportCapacityPool]
    delegated_slot_roles: tuple[OfficeReportSlotRoleDelegation, ...] = Field(
        min_length=2, max_length=2
    )
    content_sha256: Sha256
    created_at: UtcDatetime

    @model_validator(mode="after")
    def exact_office_report_purpose(self) -> WorkerCapacityPolicyV6:
        pool = self.pools[0]
        if (pool.pool_key, pool.roles, pool.slot_keys, pool.max_active) != (
            "support",
            ("support",),
            ("slot03", "slot04", "slot05", "slot06"),
            4,
        ) or tuple((grant.slot_key, grant.native_role) for grant in self.delegated_slot_roles) != (
            ("slot03", "image"),
            ("slot04", "item_management"),
        ):
            raise ValueError("Office report capacity differs from its reviewed purpose")
        return self

    def execution_role_for_slot(self, *, pool_key: str, slot_key: str, native_role: str) -> str:
        for grant in self.delegated_slot_roles:
            if pool_key == grant.pool_key and slot_key == grant.slot_key:
                if native_role != grant.native_role:
                    raise ValueError("delegated physical slot default role differs")
                return grant.execution_role
        return native_role


class WorkerCapacityPolicyV7(WorkerCapacityPolicyV6):
    """Same shared host ceiling, explicit uploaded-material purpose and one app AI lane."""

    schema_version: Literal["worker-capacity-policy/1.6"] = "worker-capacity-policy/1.6"  # type: ignore[assignment]
    purpose: Literal["UPLOADED_MATERIAL_LEARNING"] = "UPLOADED_MATERIAL_LEARNING"  # type: ignore[assignment]


class WorkerLeaseView(FrozenModel):
    schema_version: Literal["worker-lease-view/1.0"] = "worker-lease-view/1.0"
    lease_id: str = Field(pattern=r"^workerlease_[0-9a-f]{32}$")
    capacity_policy_revision_id: str = Field(pattern=r"^capacityrev_[0-9a-f]{32}$")
    pool_key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    slot_key: SlotKey
    binding_id: str = Field(pattern=r"^authbinding_[0-9a-f]{32}$")
    workflow_id: WorkflowId
    job_id: JobId
    attempt: int = Field(ge=1, le=10)
    state: Literal["ACTIVE", "RELEASED", "EXPIRED", "RECONCILING"]
    acquired_at: UtcDatetime
    expires_at: UtcDatetime
    released_at: UtcDatetime | None
    release_reason: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{2,63}$")

    @model_validator(mode="after")
    def coherent_lease_window(self) -> WorkerLeaseView:
        if self.expires_at <= self.acquired_at:
            raise ValueError("worker lease must expire after acquisition")
        released = self.state in {"RELEASED", "EXPIRED"}
        if released != (self.released_at is not None and self.release_reason is not None):
            raise ValueError("terminal lease state requires release time and reason")
        if self.released_at is not None and self.released_at < self.acquired_at:
            raise ValueError("lease release cannot predate acquisition")
        return self
