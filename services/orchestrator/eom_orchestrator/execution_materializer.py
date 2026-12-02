"""Fail-closed immutable-bundle materialization into one worker workspace."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from eom_catalog_contracts import (
    ApprovedItemKnowledgeSourceV2,
    AssessmentItemContent,
    AssessmentItemContentV2,
    AssessmentItemContentV3,
    AssessmentLayoutObservation,
    EducationalRetrievalRequirementV2,
    EvidenceBundleManifestV2,
    EvidenceBundleManifestV3,
    EvidenceBundleManifestV4,
    EvidenceBundleManifestV5,
    KnowledgeAnalysisProposalReceipt,
    KnowledgeAnalysisProposalReceiptV8,
    KnowledgeAnalysisResultV2,
    KnowledgeAnalysisResultV9,
    KnowledgeAnalysisSourceArtifactMemberV2,
    KnowledgeArtifactMemberPointer,
    KnowledgeProposalArtifactMember,
    OriginArtifactMemberPointer,
    PdfReviewArtifactMemberPointer,
    PdfReviewDocumentPointer,
    ReviewTextbookEvidence,
)
from eom_catalog_contracts import validate_contract as validate_catalog_contract
from eom_catalog_contracts.creative_source_visuals import CREATIVE_SOURCE_VISUAL_IMAGE_REF
from eom_catalog_contracts.external_item_learning_pages import (
    EXTERNAL_ITEM_LEARNING_PAGE_IMAGE_SCHEMA_REF,
    EXTERNAL_ITEM_LEARNING_PAGE_SET_SCHEMA,
    EXTERNAL_ITEM_LEARNING_PAGE_SET_SCHEMA_REF,
    ExternalItemLearningPageSet,
)
from eom_catalog_contracts.external_item_learning_work import ExternalItemLearningWorkInput
from eom_catalog_contracts.material_learning import MaterialArtifactMember, MaterialLearningWork
from eom_catalog_contracts.office_item_learning import OfficeItemLearningWorkInput
from eom_identifiers import canonical_json_bytes, content_sha256, sha256_bytes
from eom_image_contracts.office_embedded_images import OfficeEmbeddedImage
from eom_image_contracts.office_picture_uses import OfficePictureUseCatalog, OfficePictureView
from eom_protocol.artifact_members import ArtifactMemberPointer
from eom_workflow import (
    CodexAssessmentImageInputManifest,
    CodexCreativeImageInputManifest,
    CodexImageInputManifest,
    CodexInvocation,
    CodexPairedReviewImageInputManifest,
    InstructionBundleManifest,
    ReferenceBundleManifest,
    ResolvedExecutionPlan,
    ResolvedExecutionPlanV2,
    ResolvedExecutionPlanV3,
    ResolvedExecutionPlanV4,
    ResolvedExecutionPlanV5,
    ResolvedExecutionPlanV6,
    ResolvedExecutionPlanV7,
    ResolvedExecutionPlanV8,
    ResolvedExecutionPlanV9,
    ResolvedExecutionPlanV10,
    ResolvedExecutionPlanV11,
    ResolvedExecutionPlanV12,
    ResolvedExecutionPlanV13,
    ResolvedExecutionPlanV14,
    ResolvedExecutionPlanV15,
    ResolvedExecutionPlanV16,
    ResolvedExecutionPlanV17,
    ResolvedExecutionPlanV18,
    ResolvedExecutionPlanV19,
    ResolvedExecutionPlanV20,
    ResolvedExecutionPlanV25,
    ResolvedExecutionPlanV26,
    ResolvedExecutionPlanV27,
    ResolvedExecutionPlanV28,
    ResolvedExecutionPlanV29,
    ResolvedExecutionPlanV32,
    ResolvedStepExecutionV3,
    ResolvedStepExecutionV12,
    parse_creative_learning_execution_plan,
    single_document_review_contract_for_definition,
    validate_control_contract,
)
from eom_workflow.control_plane import (
    REGISTERED_VARIATION_WORKSPACE_ROOT,
    BundleRevisionPointer,
    ControlArtifactPointer,
    ResolvedExecutionPlanV33,
    ResolvedExecutionPlanV34,
    ResolvedExecutionPlanV40,
    ResolvedExecutionPlanV41,
    ResolvedExecutionPlanV43,
    ResolvedStepExecution,
)
from eom_workflow.inference_transfer_control import (
    ResolvedExecutionPlanV21,
    validate_inference_transfer_rubric_instruction,
)
from eom_workflow.inference_transfer_materialization import (
    InferenceTransferMaterializationContext,
    InferenceTransferMaterializationContextV11,
    validate_inference_transfer_materialization_plan,
    validate_inference_transfer_materialization_plan_v11,
)
from eom_workflow.item_production_settings import (
    SETTINGS_DEFINITION_KEY,
    ItemProductionSettingsWork,
)
from eom_workflow.kakao_concept_images import concept_image_manifest, concept_image_path
from eom_workflow.kakao_concept_plan import KakaoConceptExecutionPlan
from eom_workflow.kakao_concept_request import (
    KakaoConceptWork,
    validate_kakao_concept_request_bytes,
)
from eom_workflow.kakao_report_images import (
    ReportCodexImageInput,
    report_photo_image,
    report_photo_manifest,
)
from eom_workflow.kakao_report_plan import KakaoReportExecutionPlan
from eom_workflow.kakao_report_request import REPORT_WORKER_INPUT_PATH
from eom_workflow.material_learning_images import material_image_manifest, material_page_path
from eom_workflow.models import RoleWorkerInput
from eom_workflow.public_similarity_control import (
    PUBLIC_SIMILARITY_PLAN_SCHEMAS,
    SupportedPublicSimilarityExecutionPlan,
    select_public_similarity_evidence_source,
)
from eom_workflow.schemas import validate_role_input
from eom_workflow.shared_model_execution_plans import (
    SharedCustomerSupportPlan,
    SharedPairedReviewPlan,
    SharedSingleReviewPlan,
)
from eom_workflow.similarity_control import (
    POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS,
    SIMILARITY_EXECUTION_PLAN_SCHEMAS,
    ResolvedExecutionPlanV24,
    SupportedSimilarityExecutionPlan,
    parse_post_registration_grounded_plan,
    select_similarity_evidence_source,
)
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError
from sqlalchemy.orm import Session

from eom_orchestrator.control_models import (
    ExecutionBundleRevisionRecord,
    ResolvedExecutionPlanRecord,
)
from eom_orchestrator.control_service import (
    ControlPlaneError,
    compute_control_document_hash,
    resolve_control_artifact_pointer,
    resolve_released_instruction_bundle,
)
from eom_orchestrator.external_item_learning_page_publication import (
    read_external_item_learning_page_artifact,
)
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.kakao_report_execution import KakaoReportExecutionContext
from eom_orchestrator.models import ArtifactRecord, ArtifactRevisionRecord
from eom_orchestrator.office_picture_use_publication import read_office_picture_catalog
from eom_orchestrator.public_similarity_materialization import (
    PUBLIC_SIMILARITY_ROLE_CONTRACT,
    PublicSimilarityMaterializationContext,
    require_public_similarity_materialization_context,
    resolve_public_similarity_materials,
)
from eom_orchestrator.registered_variation_materials import RegisteredVariationWorkspaceReader
from eom_orchestrator.similarity_materialization import (
    ORDINARY_SIMILARITY_ROLE_CONTRACT,
    SIMILARITY_MATERIALS_WORKSPACE_ALIAS,
    SIMILARITY_ROLE_CONTRACT,
    SIMILARITY_WORKSPACE_ALIAS,
    SimilarityMaterializationContext,
    require_similarity_materialization_context,
    resolve_similarity_materials,
)

MAX_MARKDOWN_MEMBER_BYTES = 2 * 1024 * 1024
MAX_MATERIALIZED_BYTES = 32 * 1024 * 1024
MAX_ANALYSIS_MATERIALIZED_BYTES = 132 * 1024 * 1024
MAX_ASSESSMENT_MEMBER_BYTES = 64 * 1024 * 1024
COPY_BUFFER_BYTES = 1024 * 1024
WORKSPACE_MODE = 0o2770
MATERIALIZED_DIRECTORY_MODE = 0o750
MATERIALIZED_FILE_MODE = 0o640


@dataclass(frozen=True)
class MaterializedExecution:
    """Sanitized evidence and local paths for one prepared fixed-worker invocation."""

    plan_id: str
    plan_sha256: str
    step_key: str
    model: str
    reasoning_effort: str
    instruction_bundle_revision_id: str
    instruction_manifest_sha256: str
    reference_bundle_revision_id: str | None
    reference_manifest_sha256: str | None
    agents_sha256: str
    invocation_sha256: str
    image_input_manifest_sha256: str | None
    materialized_member_count: int
    materialized_bytes: int
    invocation_path: Path
    source_artifact_revision_id: str | None = None
    source_sha256: str | None = None
    evidence_bundle_revision_id: str | None = None
    evidence_manifest_sha256: str | None = None
    evidence_context_sha256: str | None = None

    def event_data(self) -> dict[str, str | int | None]:
        """Return the bounded path-free projection safe for an append-only job event."""

        return {
            "plan_id": self.plan_id,
            "plan_sha256": self.plan_sha256,
            "step_key": self.step_key,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "instruction_bundle_revision_id": self.instruction_bundle_revision_id,
            "instruction_manifest_sha256": self.instruction_manifest_sha256,
            "reference_bundle_revision_id": self.reference_bundle_revision_id,
            "reference_manifest_sha256": self.reference_manifest_sha256,
            "agents_sha256": self.agents_sha256,
            "invocation_sha256": self.invocation_sha256,
            "image_input_manifest_sha256": self.image_input_manifest_sha256,
            "materialized_member_count": self.materialized_member_count,
            "materialized_bytes": self.materialized_bytes,
            "source_artifact_revision_id": self.source_artifact_revision_id,
            "source_sha256": self.source_sha256,
            "evidence_bundle_revision_id": self.evidence_bundle_revision_id,
            "evidence_manifest_sha256": self.evidence_manifest_sha256,
            "evidence_context_sha256": self.evidence_context_sha256,
        }


@dataclass(frozen=True)
class ResolvedEvidenceMaterials:
    """Exact, fully validated Evidence Bundle members safe to stage or inspect."""

    manifest: (
        EvidenceBundleManifestV2
        | EvidenceBundleManifestV3
        | EvidenceBundleManifestV4
        | EvidenceBundleManifestV5
    )
    manifest_payload: bytes
    context_payload: bytes
    variation_request_payload: bytes | None = None
    variation_source_payload: bytes | None = None


def materialize_execution_step(
    session: Session,
    *,
    plan_id: str,
    step_key: str,
    workspace: Path,
    canonical_artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
    execution_tier: Literal["PRIMARY", "ESCALATED"] = "PRIMARY",
    inference_transfer_context: InferenceTransferMaterializationContext | None = None,
    similarity_context: SimilarityMaterializationContext
    | PublicSimilarityMaterializationContext
    | None = None,
    creative_page_publisher: ControlFileSetPublisher | None = None,
    kakao_concept_authorize: Callable[[KakaoConceptWork], None] | None = None,
    kakao_report: KakaoReportExecutionContext | None = None,
    registered_variation_reader: RegisteredVariationWorkspaceReader | None = None,
    item_settings: ItemProductionSettingsWork | None = None,
) -> MaterializedExecution:
    """Materialize one exact plan step without resolving any mutable current pointer."""

    _require_directory(workspace, group_id=worker_group_id, mode=WORKSPACE_MODE)
    artifact_root = _canonical_root(canonical_artifact_root)
    plan_record = session.get(ResolvedExecutionPlanRecord, plan_id)
    if plan_record is None:
        raise ControlPlaneError("CONTROL_PLAN_MISSING", "resolved execution plan is missing")
    plan_schema_version = plan_record.canonical_document.get("schema_version")
    is_analysis = plan_schema_version in {
        "resolved-execution-plan/2.0",
        "resolved-execution-plan/4.0",
        "resolved-execution-plan/5.0",
        "resolved-execution-plan/6.0",
        "resolved-execution-plan/7.0",
        "resolved-execution-plan/8.0",
        "resolved-execution-plan/9.0",
        "resolved-execution-plan/29.0",
        "resolved-execution-plan/13.0",
        "resolved-execution-plan/25.0",
        "resolved-execution-plan/38.0",
        "resolved-execution-plan/39.0",
        "resolved-execution-plan/26.0",
        "resolved-execution-plan/27.0",
        "resolved-execution-plan/28.0",
        "resolved-execution-plan/32.0",
        "resolved-execution-plan/33.0",
        "resolved-execution-plan/40.0",
        "resolved-execution-plan/41.0",
        "resolved-execution-plan/42.0",
        "resolved-execution-plan/44.0",
        "resolved-execution-plan/34.0",
        "resolved-execution-plan/14.0",
        "resolved-execution-plan/15.0",
    }
    plan: (
        ResolvedExecutionPlan
        | ResolvedExecutionPlanV2
        | ResolvedExecutionPlanV3
        | ResolvedExecutionPlanV4
        | ResolvedExecutionPlanV5
        | ResolvedExecutionPlanV6
        | ResolvedExecutionPlanV7
        | ResolvedExecutionPlanV8
        | ResolvedExecutionPlanV9
        | ResolvedExecutionPlanV29
        | ResolvedExecutionPlanV10
        | ResolvedExecutionPlanV11
        | ResolvedExecutionPlanV12
        | ResolvedExecutionPlanV13
        | ResolvedExecutionPlanV25
        | ResolvedExecutionPlanV26
        | ResolvedExecutionPlanV27
        | ResolvedExecutionPlanV28
        | ResolvedExecutionPlanV32
        | ResolvedExecutionPlanV33
        | ResolvedExecutionPlanV34
        | ResolvedExecutionPlanV14
        | ResolvedExecutionPlanV15
        | ResolvedExecutionPlanV16
        | ResolvedExecutionPlanV17
        | ResolvedExecutionPlanV19
        | ResolvedExecutionPlanV18
        | ResolvedExecutionPlanV20
        | ResolvedExecutionPlanV21
        | SupportedSimilarityExecutionPlan
        | KakaoConceptExecutionPlan
        | KakaoReportExecutionPlan
    )
    if plan_schema_version == "resolved-execution-plan/2.0":
        plan = ResolvedExecutionPlanV2.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/3.0":
        plan = ResolvedExecutionPlanV3.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/4.0":
        plan = ResolvedExecutionPlanV4.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/5.0":
        plan = ResolvedExecutionPlanV5.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/6.0":
        plan = ResolvedExecutionPlanV6.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/7.0":
        plan = ResolvedExecutionPlanV7.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/8.0":
        plan = ResolvedExecutionPlanV8.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/9.0":
        plan = ResolvedExecutionPlanV9.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/29.0":
        plan = ResolvedExecutionPlanV29.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/10.0":
        plan = ResolvedExecutionPlanV10.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/37.0":
        plan = SharedCustomerSupportPlan.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/38.0":
        plan = SharedSingleReviewPlan.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/39.0":
        plan = SharedPairedReviewPlan.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/11.0":
        plan = ResolvedExecutionPlanV11.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/12.0":
        plan = ResolvedExecutionPlanV12.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/13.0":
        plan = ResolvedExecutionPlanV13.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/25.0":
        plan = ResolvedExecutionPlanV25.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/26.0":
        plan = ResolvedExecutionPlanV26.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/42.0":
        plan = KakaoConceptExecutionPlan.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/44.0":
        plan = KakaoReportExecutionPlan.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/41.0":
        plan = ResolvedExecutionPlanV41.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/40.0":
        plan = ResolvedExecutionPlanV40.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/33.0":
        plan = ResolvedExecutionPlanV33.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/34.0":
        plan = ResolvedExecutionPlanV34.model_validate(plan_record.canonical_document)
    elif plan_schema_version in {
        "resolved-execution-plan/27.0",
        "resolved-execution-plan/28.0",
        "resolved-execution-plan/32.0",
    }:
        plan = parse_creative_learning_execution_plan(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/14.0":
        plan = ResolvedExecutionPlanV14.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/15.0":
        plan = ResolvedExecutionPlanV15.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/16.0":
        plan = ResolvedExecutionPlanV16.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/17.0":
        plan = ResolvedExecutionPlanV17.model_validate(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/18.0":
        plan = ResolvedExecutionPlanV18.model_validate(plan_record.canonical_document)
    elif plan_schema_version in POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS:
        plan = parse_post_registration_grounded_plan(plan_record.canonical_document)
    elif plan_schema_version == "resolved-execution-plan/20.0":
        plan = ResolvedExecutionPlanV20.model_validate(plan_record.canonical_document)
    elif plan_schema_version in {"resolved-execution-plan/21.0", "resolved-execution-plan/22.0"}:
        plan = _validated_transfer_materialization_plan(
            plan_record.canonical_document,
            context=inference_transfer_context,
            step_key=step_key,
        )
    else:
        plan = ResolvedExecutionPlan.model_validate(plan_record.canonical_document)
    if plan.plan_sha256 != plan_record.plan_sha256:
        raise ControlPlaneError("CONTROL_PLAN_HASH_MISMATCH", "resolved plan record is stale")
    if (plan.workflow_definition_key == SETTINGS_DEFINITION_KEY) != (item_settings is not None):
        raise ControlPlaneError("CONTROL_ITEM_SETTINGS_OWNER_MISMATCH", "settings context differs")
    matching = [step for step in plan.steps if step.step_key == step_key]
    if len(matching) != 1:
        raise ControlPlaneError("CONTROL_PLAN_STEP_MISSING", "resolved execution step is missing")
    step = matching[0]
    if isinstance(plan, KakaoConceptExecutionPlan):
        if kakao_concept_authorize is None:
            raise ControlPlaneError(
                "CONTROL_KAKAO_CONCEPT_AUTHORITY_REQUIRED", "concept source owner is unavailable"
            )
        kakao_concept_authorize(plan.work_input)
    if isinstance(plan, KakaoReportExecutionPlan) != (kakao_report is not None):
        raise ControlPlaneError("CONTROL_KAKAO_REPORT_AUTHORITY_REQUIRED", "report context differs")
    report_images: tuple[ReportCodexImageInput, ...] = ()
    if (
        isinstance(
            plan, (ResolvedExecutionPlanV27, ResolvedExecutionPlanV28, ResolvedExecutionPlanV32)
        )
        and creative_page_publisher is None
    ):
        raise ControlPlaneError(
            "CONTROL_CREATIVE_PAGE_OWNER_REQUIRED",
            "creative page materialization requires its pinned publication owner",
        )
    if (
        isinstance(
            plan, (ResolvedExecutionPlanV27, ResolvedExecutionPlanV28, ResolvedExecutionPlanV32)
        )
        and sum(page.content_length for page in plan.work_input.page_set.pages) > 128 * 1024 * 1024
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_SIZE_INVALID",
            "creative page images exceed the worker input limit",
        )
    if isinstance(plan, SupportedPublicSimilarityExecutionPlan) and step.role in {
        "authoring",
        "review",
    }:
        require_public_similarity_materialization_context(
            plan,
            step_key=step_key,
            context=similarity_context
            if isinstance(similarity_context, PublicSimilarityMaterializationContext)
            else None,
        )
    elif isinstance(plan, SupportedSimilarityExecutionPlan) and step.role in {
        "authoring",
        "review",
    }:
        require_similarity_materialization_context(
            plan,
            step_key=step_key,
            context=similarity_context
            if isinstance(similarity_context, SimilarityMaterializationContext)
            else None,
        )
    if isinstance(plan, ResolvedExecutionPlanV21):
        assert inference_transfer_context is not None
        _validate_transfer_workspace_inputs(
            workspace, context=inference_transfer_context, group_id=worker_group_id
        )
    execution_model = step.model
    execution_reasoning_effort = step.reasoning_effort
    if execution_tier == "ESCALATED":
        if (
            not isinstance(plan, (ResolvedExecutionPlanV12, ResolvedExecutionPlanV18))
            or not isinstance(step, ResolvedStepExecutionV12)
            or step.role != "review"
            or step.escalation_candidate is None
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_ESCALATION_INVALID",
                "resolved execution step does not authorize escalation",
            )
        execution_model = step.escalation_candidate.model
        execution_reasoning_effort = step.escalation_candidate.reasoning_effort

    if isinstance(plan, ResolvedExecutionPlanV21):
        instruction = _resolved_transfer_instruction(
            session, plan, authorized=authorized_artifact_revision_ids
        )
        _validate_transfer_instruction_bytes(
            session, plan, instruction=instruction, artifact_root=artifact_root
        )
    else:
        instruction = _instruction_manifest(
            session,
            step,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
    reference = _reference_manifest(
        session,
        step,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
    )
    instruction_docs: list[tuple[str, str, bytes]] = []
    total_bytes = 0
    member_count = 0
    for component in sorted(
        instruction.components,
        key=lambda item: (0 if item.layer == "PLATFORM" else 1, item.relative_path),
    ):
        payload = _materialize_member(
            session,
            pointer=component.artifact,
            relative_path=component.relative_path,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += len(payload)
        member_count += 1
        _require_total_size(total_bytes, analysis=is_analysis)
        instruction_docs.append((component.layer, component.relative_path, payload))
    layers = {layer for layer, _, _ in instruction_docs}
    if layers != {"PLATFORM", "ROLE"}:
        raise ControlPlaneError(
            "CONTROL_INSTRUCTION_LAYERS_INVALID",
            "instruction bundle requires platform and role components",
        )

    if reference is not None:
        for entry in sorted(reference.entries, key=lambda item: item.relative_path):
            payload = _materialize_member(
                session,
                pointer=entry.artifact,
                relative_path=entry.relative_path,
                workspace=workspace,
                artifact_root=artifact_root,
                worker_group_id=worker_group_id,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
            total_bytes += len(payload)
            member_count += 1
            _require_total_size(total_bytes, analysis=is_analysis)

    source_artifact_revision_id: str | None = None
    source_sha256: str | None = None
    evidence_bundle_revision_id: str | None = None
    evidence_manifest_sha256: str | None = None
    evidence_context_sha256: str | None = None
    if isinstance(plan, ResolvedExecutionPlanV2):
        payload = _materialize_analysis_source(
            session,
            plan=plan,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += len(payload)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id = plan.source_artifact_revision_id
        source_sha256 = plan.source_sha256
    elif isinstance(
        plan, (ResolvedExecutionPlanV4, ResolvedExecutionPlanV5, ResolvedExecutionPlanV34)
    ):
        document_bytes, document_members = _materialize_analysis_document_source(
            session,
            plan=plan,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += document_bytes
        member_count += document_members
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id = plan.document_source.artifact_member.artifact_revision_id
        source_sha256 = plan.document_source.artifact_member.sha256
    elif isinstance(plan, ResolvedExecutionPlanV3):
        assert isinstance(step, ResolvedStepExecutionV3)
        if step.evidence_access == "EVIDENCE_CONTEXT":
            evidence_materials = _materialize_evidence_context(
                session,
                plan=plan,
                workspace=workspace,
                artifact_root=artifact_root,
                worker_group_id=worker_group_id,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
            total_bytes += len(evidence_materials.context_payload)
            member_count += 1
            if plan_stages_evidence_manifest(plan):
                total_bytes += len(evidence_materials.manifest_payload)
                member_count += 1
            if evidence_materials.variation_request_payload is not None:
                assert evidence_materials.variation_source_payload is not None
                total_bytes += len(evidence_materials.variation_request_payload)
                total_bytes += len(evidence_materials.variation_source_payload)
                member_count += 2
            if isinstance(
                plan, SupportedSimilarityExecutionPlan | SupportedPublicSimilarityExecutionPlan
            ) and step.role in {
                "authoring",
                "review",
            }:
                try:
                    reference_sources = tuple(
                        entry.source
                        for entry in evidence_materials.manifest.entries
                        if isinstance(entry.source, ApprovedItemKnowledgeSourceV2)
                    )
                    original_source = (
                        select_public_similarity_evidence_source(plan, reference_sources)
                        if isinstance(plan, SupportedPublicSimilarityExecutionPlan)
                        else select_similarity_evidence_source(plan, reference_sources)
                    )
                except ValueError:
                    raise ControlPlaneError(
                        "CONTROL_SIMILARITY_SOURCE_MISMATCH",
                        "exact reference is not uniquely present in official Evidence",
                    ) from None
                if isinstance(plan, SupportedPublicSimilarityExecutionPlan):
                    similarity_materials = resolve_public_similarity_materials(
                        session,
                        plan=plan,
                        step_key=step_key,
                        context=similarity_context
                        if isinstance(similarity_context, PublicSimilarityMaterializationContext)
                        else None,
                        original_source=original_source,
                        canonical_artifact_root=artifact_root,
                        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
                    )
                else:
                    similarity_materials = resolve_similarity_materials(
                        session,
                        plan=plan,
                        step_key=step_key,
                        context=similarity_context
                        if isinstance(similarity_context, SimilarityMaterializationContext)
                        else None,
                        original_source=original_source,
                        canonical_artifact_root=artifact_root,
                        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
                    )
                for alias, payload in (
                    (SIMILARITY_WORKSPACE_ALIAS, similarity_materials.context_payload),
                    (SIMILARITY_MATERIALS_WORKSPACE_ALIAS, similarity_materials.references_payload),
                ):
                    similarity_path = workspace / alias
                    _ensure_parent(
                        similarity_path.parent, workspace=workspace, group_id=worker_group_id
                    )
                    _write_exclusive(similarity_path, payload, group_id=worker_group_id)
                    total_bytes += len(payload)
                    member_count += 1
            if isinstance(plan, ResolvedExecutionPlanV43) and step.role in {
                "authoring",
                "review",
            }:
                if registered_variation_reader is None:
                    raise ControlPlaneError(
                        "CONTROL_VARIATION_SOURCE_OWNER_REQUIRED",
                        "registered variation requires its Registry owner",
                    )
                registered_inputs = registered_variation_reader.read(
                    session, plan=plan, maximum_bytes=MAX_MATERIALIZED_BYTES - total_bytes
                )
                root = workspace / REGISTERED_VARIATION_WORKSPACE_ROOT
                _ensure_parent(root, workspace=workspace, group_id=worker_group_id)
                _write_exclusive(
                    root / "source-item.json", registered_inputs.content, group_id=worker_group_id
                )
                total_bytes += len(registered_inputs.content)
                member_count += 1
                if registered_inputs.images:
                    stimuli = root / "stimuli"
                    _ensure_parent(stimuli, workspace=workspace, group_id=worker_group_id)
                    for image in registered_inputs.images:
                        suffix = "png" if image.media_type == "image/png" else "jpg"
                        _write_exclusive(
                            stimuli / f"{image.source_ordinal}.{suffix}",
                            image.payload,
                            group_id=worker_group_id,
                        )
                        member_count += 1
                        total_bytes += len(image.payload)
                source_artifact_revision_id = (
                    plan.registered_variation.source.content.artifact_revision_id
                )
                source_sha256 = plan.registered_variation.source.content.sha256
            _require_total_size(total_bytes, analysis=False)
            evidence_bundle_revision_id = plan.evidence_bundle_revision_id
            evidence_manifest_sha256 = plan.evidence_manifest_sha256
            evidence_context_sha256 = plan.evidence_context_artifact.sha256
    elif isinstance(plan, ResolvedExecutionPlanV6):
        extraction_bytes, extraction_members = _materialize_legacy_extraction_source(
            session,
            plan=plan,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += extraction_bytes
        member_count += extraction_members
        _require_total_size(total_bytes, analysis=True)
    elif isinstance(plan, ResolvedExecutionPlanV7):
        compatibility_bytes, compatibility_members = (
            _materialize_legacy_editorial_compatibility_source(
                session,
                plan=plan,
                workspace=workspace,
                artifact_root=artifact_root,
                worker_group_id=worker_group_id,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
        )
        total_bytes += compatibility_bytes
        member_count += compatibility_members
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id = (
            plan.compatibility_request.source.item_content.artifact_revision_id
        )
        source_sha256 = plan.compatibility_request.source.item_content.sha256
    elif isinstance(plan, ResolvedExecutionPlanV29):
        source = plan.item_source.artifact_member
        if source.schema_ref is None or source.media_type != "application/json":
            raise ControlPlaneError(
                "CONTROL_POINTER_MANIFEST_MISMATCH", "registered Item requires typed JSON content"
            )
        original = _materialize_assessment_member(
            session,
            pointer=source,
            relative_path=source.materialized_path,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=16 * 1024 * 1024,
        )
        if len(original) != source.bytes:
            raise ControlPlaneError("CONTROL_POINTER_MANIFEST_MISMATCH", "Item source size differs")
        base_bytes, base_members = _materialize_base_analysis(
            session,
            plan=plan,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += len(original) + base_bytes
        member_count += 1 + base_members
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id, source_sha256 = source.artifact_revision_id, source.sha256
    elif isinstance(plan, ResolvedExecutionPlanV8):
        visual_item_bytes, visual_item_members = _materialize_past_exam_item_source(
            session,
            plan=plan,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += visual_item_bytes
        member_count += visual_item_members
        if isinstance(plan, ResolvedExecutionPlanV9):
            base_bytes, base_members = _materialize_base_analysis(
                session,
                plan=plan,
                workspace=workspace,
                artifact_root=artifact_root,
                worker_group_id=worker_group_id,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
            total_bytes += base_bytes
            member_count += base_members
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id = plan.item_source.artifact_member.artifact_revision_id
        source_sha256 = plan.item_source.artifact_member.sha256
    elif isinstance(plan, KakaoConceptExecutionPlan):
        assert kakao_concept_authorize is not None
        source_bytes, source_members = materialize_kakao_concept_sources(
            session,
            work=plan.work_input,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            authorize=kakao_concept_authorize,
        )
        total_bytes += source_bytes
        member_count += source_members
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id = plan.work_input.request_member.artifact_revision_id
        source_sha256 = plan.work_input.request_member.sha256
    elif isinstance(plan, KakaoReportExecutionPlan):
        assert kakao_report is not None
        source_bytes, report_images = _materialize_kakao_report_sources(
            session,
            plan=plan,
            context=kakao_report,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += source_bytes
        member_count += 1 + len(report_images)
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id = plan.work_input.input_member.artifact_revision_id
        source_sha256 = plan.work_input.input_member.sha256
    elif isinstance(plan, ResolvedExecutionPlanV33):
        source_bytes, source_members = materialize_material_learning_sources(
            session,
            work=plan.work_input,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += source_bytes
        member_count += source_members
        _require_total_size(total_bytes, analysis=True)
    elif isinstance(
        plan, (ResolvedExecutionPlanV27, ResolvedExecutionPlanV28, ResolvedExecutionPlanV32)
    ):
        assert creative_page_publisher is not None
        page_bytes, page_members = materialize_external_item_learning_pages(
            session,
            work=plan.work_input,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            publisher=creative_page_publisher,
        )
        total_bytes += page_bytes
        member_count += page_members
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id = plan.work_input.source.preview_artifact_revision_id
        source_sha256 = plan.work_input.source.preview_manifest.pdf_sha256
    elif isinstance(plan, ResolvedExecutionPlanV13):
        document_bytes, document_members = _materialize_pdf_review_document(
            session,
            document=plan.document,
            document_role=None,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        total_bytes += document_bytes
        member_count += document_members
        if isinstance(plan, ResolvedExecutionPlanV25):
            textbook_materials = resolve_textbook_review_materials(
                session,
                binding=plan.textbook_evidence,
                canonical_artifact_root=artifact_root,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
            evidence_root = workspace / "references" / "evidence"
            _ensure_parent(evidence_root, workspace=workspace, group_id=worker_group_id)
            _write_exclusive(
                evidence_root / "manifest.json",
                textbook_materials.manifest_payload,
                group_id=worker_group_id,
            )
            _write_exclusive(
                evidence_root / "context.md",
                textbook_materials.context_payload,
                group_id=worker_group_id,
            )
            total_bytes += len(textbook_materials.manifest_payload)
            total_bytes += len(textbook_materials.context_payload)
            member_count += 2
            evidence_bundle_revision_id = (
                plan.textbook_evidence.publication.evidence_bundle_revision_id
            )
            evidence_manifest_sha256 = plan.textbook_evidence.publication.manifest_sha256
            evidence_context_sha256 = plan.textbook_evidence.publication.context_artifact.sha256
        _require_total_size(total_bytes, analysis=True)
        source_artifact_revision_id = plan.document.source_pdf.artifact_revision_id
        source_sha256 = plan.document.source_pdf.sha256
    elif isinstance(
        plan, (ResolvedExecutionPlanV14, ResolvedExecutionPlanV15, ResolvedExecutionPlanV26)
    ):
        for review_document in plan.documents:
            document_bytes, document_members = _materialize_pdf_review_document(
                session,
                document=review_document.document,
                document_role=review_document.role,
                workspace=workspace,
                artifact_root=artifact_root,
                worker_group_id=worker_group_id,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
            total_bytes += document_bytes
            member_count += document_members
        if isinstance(plan, ResolvedExecutionPlanV15):
            evidence_materials = _materialize_evidence_context(
                session,
                plan=plan,
                workspace=workspace,
                artifact_root=artifact_root,
                worker_group_id=worker_group_id,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
            total_bytes += len(evidence_materials.context_payload)
            total_bytes += len(evidence_materials.manifest_payload)
            member_count += 2
            evidence_bundle_revision_id = plan.evidence_bundle_revision_id
            evidence_manifest_sha256 = plan.evidence_manifest_sha256
            evidence_context_sha256 = plan.evidence_context_artifact.sha256
        elif isinstance(plan, ResolvedExecutionPlanV26):
            textbook_materials = resolve_textbook_review_materials(
                session,
                binding=plan.textbook_evidence,
                canonical_artifact_root=artifact_root,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
            evidence_root = workspace / "references" / "evidence"
            _ensure_parent(evidence_root, workspace=workspace, group_id=worker_group_id)
            _write_exclusive(
                evidence_root / "manifest.json",
                textbook_materials.manifest_payload,
                group_id=worker_group_id,
            )
            _write_exclusive(
                evidence_root / "context.md",
                textbook_materials.context_payload,
                group_id=worker_group_id,
            )
            total_bytes += len(textbook_materials.manifest_payload)
            total_bytes += len(textbook_materials.context_payload)
            member_count += 2
            evidence_bundle_revision_id = (
                plan.textbook_evidence.publication.evidence_bundle_revision_id
            )
            evidence_manifest_sha256 = plan.textbook_evidence.publication.manifest_sha256
            evidence_context_sha256 = plan.textbook_evidence.publication.context_artifact.sha256
        _require_total_size(total_bytes, analysis=True)

    if item_settings is not None:
        if registered_variation_reader is None:
            raise ControlPlaneError(
                "CONTROL_ITEM_SETTINGS_OWNER_MISMATCH", "settings source owner is unavailable"
            )
        registered_variation_reader.authorize_settings(
            session, workflow_id=plan.workflow_id, work=item_settings
        )
        for ordinal, payload in registered_variation_reader.iter_settings_originals(
            session, work=item_settings, maximum_bytes=MAX_MATERIALIZED_BYTES - total_bytes
        ):
            target = workspace / "references" / "item-settings" / f"{ordinal:02d}.json"
            _ensure_parent(target.parent, workspace=workspace, group_id=worker_group_id)
            _write_exclusive(target, payload, group_id=worker_group_id)
            total_bytes += len(payload)
            member_count += 1
            _require_total_size(total_bytes, analysis=False)

    agents_bytes = _agents_document(instruction_docs)
    if isinstance(plan, SupportedPublicSimilarityExecutionPlan) and step.role in {
        "authoring",
        "review",
    }:
        agents_bytes += PUBLIC_SIMILARITY_ROLE_CONTRACT
    elif isinstance(plan, SupportedSimilarityExecutionPlan) and step.role in {
        "authoring",
        "review",
    }:
        agents_bytes += (
            ORDINARY_SIMILARITY_ROLE_CONTRACT
            if isinstance(plan, ResolvedExecutionPlanV24)
            else SIMILARITY_ROLE_CONTRACT
        )
    if isinstance(
        plan, (ResolvedExecutionPlanV13, ResolvedExecutionPlanV14, ResolvedExecutionPlanV26)
    ):
        agents_bytes += _admitted_document_review_contract(plan)
    total_bytes += len(agents_bytes)
    _require_total_size(total_bytes, analysis=is_analysis)
    agents_path = workspace / "AGENTS.md"
    _write_exclusive(agents_path, agents_bytes, group_id=worker_group_id)

    image_input_manifest_sha256: str | None = None
    if isinstance(plan, (ResolvedExecutionPlanV5, ResolvedExecutionPlanV34)):
        image_manifest_document: dict[str, object] = {
            "schema_version": "codex-image-input-manifest/1.0",
            "plan_id": plan.plan_id,
            "images": [
                {
                    "physical_page": member.physical_page,
                    "relative_path": member.materialized_path,
                    "media_type": "image/png",
                    "sha256": member.sha256,
                    "bytes": member.bytes,
                    "width_pixels": member.width_pixels,
                    "height_pixels": member.height_pixels,
                }
                for member in plan.document_source.materialization_members
                if member.member_kind == "PAGE_IMAGE"
            ],
            "manifest_sha256": "sha256:" + "0" * 64,
        }
        image_manifest_document["manifest_sha256"] = content_sha256(
            {
                key: value
                for key, value in image_manifest_document.items()
                if key != "manifest_sha256"
            }
        )
        validate_control_contract("codex-image-input-manifest", image_manifest_document)
        image_manifest = CodexImageInputManifest.model_validate(image_manifest_document)
        image_manifest_bytes = canonical_json_bytes(image_manifest) + b"\n"
        total_bytes += len(image_manifest_bytes)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
        _write_exclusive(
            workspace / "codex-image-inputs.json",
            image_manifest_bytes,
            group_id=worker_group_id,
        )
        image_input_manifest_sha256 = image_manifest.manifest_sha256
    elif isinstance(plan, KakaoConceptExecutionPlan):
        concept_images = concept_image_manifest(plan.plan_id, plan.work_input)
        if concept_images is not None:
            image_manifest_bytes = canonical_json_bytes(concept_images) + b"\n"
            total_bytes += len(image_manifest_bytes)
            member_count += 1
            _require_total_size(total_bytes, analysis=True)
            _write_exclusive(
                workspace / "codex-image-inputs.json",
                image_manifest_bytes,
                group_id=worker_group_id,
            )
            image_input_manifest_sha256 = concept_images.manifest_sha256
    elif isinstance(plan, KakaoReportExecutionPlan) and report_images:
        photo_manifest = report_photo_manifest(plan.plan_id, report_images)
        image_manifest_bytes = canonical_json_bytes(photo_manifest) + b"\n"
        total_bytes += len(image_manifest_bytes)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
        _write_exclusive(
            workspace / "codex-image-inputs.json", image_manifest_bytes, group_id=worker_group_id
        )
        image_input_manifest_sha256 = photo_manifest.manifest_sha256
    elif isinstance(plan, ResolvedExecutionPlanV33):
        material_images = material_image_manifest(plan.plan_id, plan.work_input)
        image_manifest_bytes = canonical_json_bytes(material_images) + b"\n"
        total_bytes += len(image_manifest_bytes)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
        _write_exclusive(
            workspace / "codex-image-inputs.json",
            image_manifest_bytes,
            group_id=worker_group_id,
        )
        image_input_manifest_sha256 = material_images.manifest_sha256
    elif isinstance(
        plan, (ResolvedExecutionPlanV27, ResolvedExecutionPlanV28, ResolvedExecutionPlanV32)
    ):
        image_manifest_document = {
            "schema_version": "codex-image-input-manifest/4.0",
            "plan_id": plan.plan_id,
            "images": [
                {
                    "physical_page": page.physical_page,
                    "relative_path": f"source/{page.member_path}",
                    "media_type": "image/png",
                    "sha256": page.sha256,
                    "bytes": page.content_length,
                    "width_pixels": page.width_px,
                    "height_pixels": page.height_px,
                }
                for page in plan.work_input.page_set.pages
            ],
            "manifest_sha256": "sha256:" + "0" * 64,
        }
        image_manifest_document["manifest_sha256"] = content_sha256(
            {
                key: value
                for key, value in image_manifest_document.items()
                if key != "manifest_sha256"
            }
        )
        validate_control_contract("codex-image-input-manifest-v4", image_manifest_document)
        creative_image_manifest = CodexCreativeImageInputManifest.model_validate(
            image_manifest_document
        )
        image_manifest_bytes = canonical_json_bytes(creative_image_manifest) + b"\n"
        total_bytes += len(image_manifest_bytes)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
        _write_exclusive(
            workspace / "codex-image-inputs.json",
            image_manifest_bytes,
            group_id=worker_group_id,
        )
        image_input_manifest_sha256 = creative_image_manifest.manifest_sha256
    elif isinstance(plan, (ResolvedExecutionPlanV6, ResolvedExecutionPlanV8)):
        image_entries: list[dict[str, object]] = []
        pages = (
            plan.extraction_request.page_inputs
            if isinstance(plan, ResolvedExecutionPlanV6)
            else plan.item_source.page_inputs
        )
        for page in pages:
            expected_bytes = _assessment_member_expected_bytes(
                session,
                pointer=page.image,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            )
            image_entries.append(
                {
                    "page_input_id": page.page_input_id,
                    "source_role": page.source_role,
                    "physical_page": page.physical_page,
                    "relative_path": page.workspace_relative_path,
                    "media_type": "image/png",
                    "sha256": page.image.sha256,
                    "bytes": expected_bytes,
                    "width_pixels": page.width_px,
                    "height_pixels": page.height_px,
                }
            )
        image_manifest_document = {
            "schema_version": "codex-image-input-manifest/2.0",
            "plan_id": plan.plan_id,
            "images": image_entries,
            "manifest_sha256": "sha256:" + "0" * 64,
        }
        image_manifest_document["manifest_sha256"] = content_sha256(
            {
                key: value
                for key, value in image_manifest_document.items()
                if key != "manifest_sha256"
            }
        )
        validate_control_contract("codex-image-input-manifest-v2", image_manifest_document)
        assessment_image_manifest = CodexAssessmentImageInputManifest.model_validate(
            image_manifest_document
        )
        image_manifest_bytes = canonical_json_bytes(assessment_image_manifest) + b"\n"
        total_bytes += len(image_manifest_bytes)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
        _write_exclusive(
            workspace / "codex-image-inputs.json",
            image_manifest_bytes,
            group_id=worker_group_id,
        )
        image_input_manifest_sha256 = assessment_image_manifest.manifest_sha256
    elif isinstance(plan, ResolvedExecutionPlanV13):
        image_manifest_document = {
            "schema_version": "codex-image-input-manifest/1.0",
            "plan_id": plan.plan_id,
            "images": [
                {
                    "physical_page": page.page_number,
                    "relative_path": (f"source/document/images/page-{page.page_number:06d}.png"),
                    "media_type": "image/png",
                    "sha256": page.page_image.sha256,
                    "bytes": page.page_image.content_length,
                    "width_pixels": page.width_px,
                    "height_pixels": page.height_px,
                }
                for page in plan.document.pages
            ],
            "manifest_sha256": "sha256:" + "0" * 64,
        }
        image_manifest_document["manifest_sha256"] = content_sha256(
            {
                key: value
                for key, value in image_manifest_document.items()
                if key != "manifest_sha256"
            }
        )
        validate_control_contract("codex-image-input-manifest", image_manifest_document)
        image_manifest = CodexImageInputManifest.model_validate(image_manifest_document)
        image_manifest_bytes = canonical_json_bytes(image_manifest) + b"\n"
        total_bytes += len(image_manifest_bytes)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
        _write_exclusive(
            workspace / "codex-image-inputs.json",
            image_manifest_bytes,
            group_id=worker_group_id,
        )
        image_input_manifest_sha256 = image_manifest.manifest_sha256
    elif isinstance(
        plan, (ResolvedExecutionPlanV14, ResolvedExecutionPlanV15, ResolvedExecutionPlanV26)
    ):
        image_manifest_document = {
            "schema_version": "codex-image-input-manifest/3.0",
            "plan_id": plan.plan_id,
            "images": [
                {
                    "document_role": review_document.role,
                    "physical_page": page.page_number,
                    "relative_path": (
                        f"source/{review_document.role.lower()}/images/"
                        f"page-{page.page_number:06d}.png"
                    ),
                    "media_type": "image/png",
                    "sha256": page.page_image.sha256,
                    "bytes": page.page_image.content_length,
                    "width_pixels": page.width_px,
                    "height_pixels": page.height_px,
                }
                for review_document in plan.documents
                for page in review_document.document.pages
            ],
            "manifest_sha256": "sha256:" + "0" * 64,
        }
        image_manifest_document["manifest_sha256"] = content_sha256(
            {
                key: value
                for key, value in image_manifest_document.items()
                if key != "manifest_sha256"
            }
        )
        validate_control_contract("codex-image-input-manifest-v3", image_manifest_document)
        paired_image_manifest = CodexPairedReviewImageInputManifest.model_validate(
            image_manifest_document
        )
        image_manifest_bytes = canonical_json_bytes(paired_image_manifest) + b"\n"
        total_bytes += len(image_manifest_bytes)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
        _write_exclusive(
            workspace / "codex-image-inputs.json",
            image_manifest_bytes,
            group_id=worker_group_id,
        )
        image_input_manifest_sha256 = paired_image_manifest.manifest_sha256

    invocation_document: dict[str, object] = {
        "schema_version": "codex-invocation/1.0",
        "plan_id": plan.plan_id,
        "step_key": step.step_key,
        "model": execution_model,
        "reasoning_effort": execution_reasoning_effort,
        "invocation_sha256": "sha256:" + "0" * 64,
    }
    invocation_document["invocation_sha256"] = content_sha256(
        {key: value for key, value in invocation_document.items() if key != "invocation_sha256"}
    )
    validate_control_contract("codex-invocation", invocation_document)
    invocation = CodexInvocation.model_validate(invocation_document)
    invocation_path = workspace / "codex-invocation.json"
    invocation_bytes = canonical_json_bytes(invocation) + b"\n"
    total_bytes += len(invocation_bytes)
    _require_total_size(total_bytes, analysis=is_analysis)
    _write_exclusive(
        invocation_path,
        invocation_bytes,
        group_id=worker_group_id,
    )
    if isinstance(plan, KakaoConceptExecutionPlan):
        assert kakao_concept_authorize is not None
        kakao_concept_authorize(plan.work_input)
    if isinstance(plan, KakaoReportExecutionPlan):
        assert kakao_report is not None
        kakao_report.authorize_work(plan.work_input)
    return MaterializedExecution(
        plan_id=plan.plan_id,
        plan_sha256=plan.plan_sha256,
        step_key=step.step_key,
        model=execution_model,
        reasoning_effort=str(execution_reasoning_effort),
        instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
        instruction_manifest_sha256=step.instruction_bundle.manifest_sha256,
        reference_bundle_revision_id=(
            step.reference_bundle.bundle_revision_id if step.reference_bundle is not None else None
        ),
        reference_manifest_sha256=(
            step.reference_bundle.manifest_sha256 if step.reference_bundle is not None else None
        ),
        agents_sha256=sha256_bytes(agents_bytes),
        invocation_sha256=invocation.invocation_sha256,
        image_input_manifest_sha256=image_input_manifest_sha256,
        materialized_member_count=member_count,
        materialized_bytes=total_bytes,
        invocation_path=invocation_path,
        source_artifact_revision_id=source_artifact_revision_id,
        source_sha256=source_sha256,
        evidence_bundle_revision_id=evidence_bundle_revision_id,
        evidence_manifest_sha256=evidence_manifest_sha256,
        evidence_context_sha256=evidence_context_sha256,
    )


def authorized_execution_artifact_revisions(
    session: Session,
    *,
    plan_id: str,
    step_key: str,
    inference_transfer_context: InferenceTransferMaterializationContext | None = None,
    similarity_context: SimilarityMaterializationContext
    | PublicSimilarityMaterializationContext
    | None = None,
    kakao_concept_authorize: Callable[[KakaoConceptWork], None] | None = None,
    kakao_report: KakaoReportExecutionContext | None = None,
) -> frozenset[str]:
    """Derive the exact materialization allowlist from one immutable plan and its manifests."""

    plan_record = session.get(ResolvedExecutionPlanRecord, plan_id)
    if plan_record is None:
        raise ControlPlaneError("CONTROL_PLAN_MISSING", "resolved execution plan is missing")
    if plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/2.0":
        plan: (
            ResolvedExecutionPlan
            | ResolvedExecutionPlanV2
            | ResolvedExecutionPlanV3
            | ResolvedExecutionPlanV4
            | ResolvedExecutionPlanV5
            | ResolvedExecutionPlanV6
            | ResolvedExecutionPlanV7
            | ResolvedExecutionPlanV8
            | ResolvedExecutionPlanV9
            | ResolvedExecutionPlanV29
            | ResolvedExecutionPlanV10
            | ResolvedExecutionPlanV11
            | ResolvedExecutionPlanV12
            | ResolvedExecutionPlanV13
            | ResolvedExecutionPlanV25
            | ResolvedExecutionPlanV26
            | ResolvedExecutionPlanV27
            | ResolvedExecutionPlanV28
            | ResolvedExecutionPlanV32
            | ResolvedExecutionPlanV33
            | ResolvedExecutionPlanV34
            | ResolvedExecutionPlanV14
            | ResolvedExecutionPlanV15
            | ResolvedExecutionPlanV16
            | ResolvedExecutionPlanV17
            | ResolvedExecutionPlanV18
            | ResolvedExecutionPlanV19
            | ResolvedExecutionPlanV20
            | ResolvedExecutionPlanV21
            | SupportedSimilarityExecutionPlan
            | KakaoConceptExecutionPlan
            | KakaoReportExecutionPlan
        ) = ResolvedExecutionPlanV2.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/3.0":
        plan = ResolvedExecutionPlanV3.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/4.0":
        plan = ResolvedExecutionPlanV4.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/5.0":
        plan = ResolvedExecutionPlanV5.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/6.0":
        plan = ResolvedExecutionPlanV6.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/7.0":
        plan = ResolvedExecutionPlanV7.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/8.0":
        plan = ResolvedExecutionPlanV8.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/9.0":
        plan = ResolvedExecutionPlanV9.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/29.0":
        plan = ResolvedExecutionPlanV29.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/10.0":
        plan = ResolvedExecutionPlanV10.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/37.0":
        plan = SharedCustomerSupportPlan.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/38.0":
        plan = SharedSingleReviewPlan.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/39.0":
        plan = SharedPairedReviewPlan.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/11.0":
        plan = ResolvedExecutionPlanV11.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/12.0":
        plan = ResolvedExecutionPlanV12.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/13.0":
        plan = ResolvedExecutionPlanV13.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/25.0":
        plan = ResolvedExecutionPlanV25.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/26.0":
        plan = ResolvedExecutionPlanV26.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/42.0":
        plan = KakaoConceptExecutionPlan.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/44.0":
        plan = KakaoReportExecutionPlan.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/41.0":
        plan = ResolvedExecutionPlanV41.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/40.0":
        plan = ResolvedExecutionPlanV40.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/33.0":
        plan = ResolvedExecutionPlanV33.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/34.0":
        plan = ResolvedExecutionPlanV34.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") in {
        "resolved-execution-plan/27.0",
        "resolved-execution-plan/28.0",
        "resolved-execution-plan/32.0",
    }:
        plan = parse_creative_learning_execution_plan(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/14.0":
        plan = ResolvedExecutionPlanV14.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/15.0":
        plan = ResolvedExecutionPlanV15.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/16.0":
        plan = ResolvedExecutionPlanV16.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/17.0":
        plan = ResolvedExecutionPlanV17.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/18.0":
        plan = ResolvedExecutionPlanV18.model_validate(plan_record.canonical_document)
    elif (
        plan_record.canonical_document.get("schema_version")
        in POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS
    ):
        plan = parse_post_registration_grounded_plan(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") == "resolved-execution-plan/20.0":
        plan = ResolvedExecutionPlanV20.model_validate(plan_record.canonical_document)
    elif plan_record.canonical_document.get("schema_version") in {
        "resolved-execution-plan/21.0",
        "resolved-execution-plan/22.0",
    }:
        plan = _validated_transfer_materialization_plan(
            plan_record.canonical_document,
            context=inference_transfer_context,
            step_key=step_key,
        )
    else:
        plan = ResolvedExecutionPlan.model_validate(plan_record.canonical_document)
    if (
        plan.plan_sha256 != plan_record.plan_sha256
        or compute_control_document_hash(plan_record.canonical_document, "plan_sha256")
        != plan.plan_sha256
    ):
        raise ControlPlaneError("CONTROL_PLAN_HASH_MISMATCH", "resolved plan record is stale")
    matches = [step for step in plan.steps if step.step_key == step_key]
    if len(matches) != 1:
        raise ControlPlaneError("CONTROL_PLAN_STEP_MISSING", "resolved execution step is missing")
    step = matches[0]
    if isinstance(plan, ResolvedExecutionPlanV21):
        return _authorized_transfer_control_revisions(session, plan)
    revision_ids: set[str] = set()
    if isinstance(plan, SupportedPublicSimilarityExecutionPlan) and step.role in {
        "authoring",
        "review",
    }:
        require_public_similarity_materialization_context(
            plan,
            step_key=step_key,
            context=similarity_context
            if isinstance(similarity_context, PublicSimilarityMaterializationContext)
            else None,
        )
        revision_ids.add(plan.similarity_delivery.context_member.artifact_revision_id)
    elif isinstance(plan, SupportedSimilarityExecutionPlan) and step.role in {
        "authoring",
        "review",
    }:
        require_similarity_materialization_context(
            plan,
            step_key=step_key,
            context=similarity_context
            if isinstance(similarity_context, SimilarityMaterializationContext)
            else None,
        )
        revision_ids.add(plan.similarity_delivery.context_member.artifact_revision_id)
    if isinstance(plan, ResolvedExecutionPlanV2):
        revision_ids.add(plan.source_artifact_revision_id)
    elif isinstance(
        plan, (ResolvedExecutionPlanV4, ResolvedExecutionPlanV5, ResolvedExecutionPlanV34)
    ):
        # The original PDF, bundle manifest, and rights attestation are pinned
        # provenance. Only the selected Markdown members cross the explicit
        # materialization boundary into the worker workspace. V5 also carries
        # every selected immutable page PNG through this same allowlist.
        revision_ids.update(
            member.artifact_revision_id for member in plan.document_source.materialization_members
        )
    elif isinstance(plan, ResolvedExecutionPlanV3):
        assert isinstance(step, ResolvedStepExecutionV3)
        if step.evidence_access == "EVIDENCE_CONTEXT":
            revision_ids.update(
                {
                    plan.evidence_manifest_artifact.artifact_revision_id,
                    plan.evidence_context_artifact.artifact_revision_id,
                }
            )
    elif isinstance(plan, ResolvedExecutionPlanV6):
        request = plan.extraction_request
        revision_ids.add(request.layout_observation.artifact.artifact_revision_id)
        revision_ids.update(page.source.artifact_revision_id for page in request.page_inputs)
        revision_ids.update(page.image.artifact_revision_id for page in request.page_inputs)
        revision_ids.update(
            material.source.artifact_revision_id for material in request.source_materializations
        )
    elif isinstance(plan, ResolvedExecutionPlanV7):
        compatibility_request = plan.compatibility_request
        revision_ids.add(compatibility_request.source.item_content.artifact_revision_id)
        revision_ids.update(
            authority.artifact_member.artifact_revision_id
            for authority in compatibility_request.authorities
        )
    elif isinstance(plan, ResolvedExecutionPlanV29):
        registered_base = plan.base_analysis
        revision_ids.update(
            {
                plan.item_source.artifact_member.artifact_revision_id,
                registered_base.accepted_result_artifact.artifact_revision_id,
                registered_base.proposal_receipt.artifact_revision_id,
                *(
                    getattr(registered_base.base_members, name).artifact_revision_id
                    for name in type(registered_base.base_members).model_fields
                ),
            }
        )
    elif isinstance(plan, ResolvedExecutionPlanV8):
        source = plan.item_source
        revision_ids.update(
            {
                source.artifact_member.artifact_revision_id,
                source.extraction_acceptance_artifact.artifact_revision_id,
                source.extraction_result_artifact.artifact_revision_id,
                source.layout_observation.artifact.artifact_revision_id,
            }
        )
        revision_ids.update(page.source.artifact_revision_id for page in source.page_inputs)
        revision_ids.update(page.image.artifact_revision_id for page in source.page_inputs)
        if isinstance(plan, ResolvedExecutionPlanV9):
            base = plan.base_analysis
            revision_ids.update(
                {
                    base.accepted_result_artifact.artifact_revision_id,
                    base.proposal_receipt.artifact_revision_id,
                    *(
                        getattr(base.base_members, name).artifact_revision_id
                        for name in base.base_members.__class__.model_fields
                    ),
                }
            )
    elif isinstance(plan, ResolvedExecutionPlanV13):
        revision_ids.add(plan.document.source_pdf.artifact_revision_id)
        if isinstance(plan, ResolvedExecutionPlanV25):
            revision_ids.update(
                {
                    plan.textbook_evidence.publication.manifest_artifact.artifact_revision_id,
                    plan.textbook_evidence.publication.context_artifact.artifact_revision_id,
                }
            )
    elif isinstance(plan, ResolvedExecutionPlanV26):
        revision_ids.update(
            value.document.source_pdf.artifact_revision_id for value in plan.documents
        )
        revision_ids.update(
            {
                plan.textbook_evidence.publication.manifest_artifact.artifact_revision_id,
                plan.textbook_evidence.publication.context_artifact.artifact_revision_id,
            }
        )
    elif isinstance(plan, KakaoConceptExecutionPlan):
        if kakao_concept_authorize is None:
            raise ControlPlaneError(
                "CONTROL_KAKAO_CONCEPT_AUTHORITY_REQUIRED", "concept source owner is unavailable"
            )
        kakao_concept_authorize(plan.work_input)
        revision_ids.update(
            {
                plan.work_input.question_manifest.artifact_revision_id,
                plan.work_input.request_member.artifact_revision_id,
            }
        )
        revision_ids.update(file.source.artifact_revision_id for file in plan.work_input.files)
    elif isinstance(plan, KakaoReportExecutionPlan):
        if kakao_report is None:
            raise ControlPlaneError(
                "CONTROL_KAKAO_REPORT_AUTHORITY_REQUIRED", "report source owner is unavailable"
            )
        work = plan.work_input
        kakao_report.authorize_work(work)
        revision_ids.update(
            (
                work.evidence_member.artifact_revision_id,
                work.input_member.artifact_revision_id,
                *(photo.source.artifact_revision_id for photo in work.photos),
            )
        )
    elif isinstance(plan, ResolvedExecutionPlanV33):
        revision_ids.update(page.image.artifact_revision_id for page in plan.work_input.pages)
        revision_ids.update(
            page.text.artifact_revision_id
            for page in plan.work_input.pages
            if page.text is not None
        )
        if plan.work_input.task_kind == "EXTRACT_ITEM":
            target_roles = {anchor.source_role for anchor in plan.work_input.question.anchors}
            revision_ids.update(
                source.office_catalog.artifact_revision_id
                for source in plan.work_input.sources
                if source.source_role in target_roles and source.office_catalog is not None
            )
    elif isinstance(
        plan, (ResolvedExecutionPlanV27, ResolvedExecutionPlanV28, ResolvedExecutionPlanV32)
    ):
        revision_ids.add(plan.work_input.page_artifact.artifact_revision_id)
        if isinstance(plan, ResolvedExecutionPlanV32):
            revision_ids.add(plan.work_input.office_artifact.artifact_revision_id)
    elif isinstance(plan, ResolvedExecutionPlanV14):
        revision_ids.update(
            value.document.source_pdf.artifact_revision_id for value in plan.documents
        )
    elif isinstance(plan, ResolvedExecutionPlanV15):
        revision_ids.update(
            value.document.source_pdf.artifact_revision_id for value in plan.documents
        )
        revision_ids.update(
            {
                plan.evidence_manifest_artifact.artifact_revision_id,
                plan.evidence_context_artifact.artifact_revision_id,
            }
        )
    revision_ids.update(_authorized_step_bundle_revisions(session, step))
    if isinstance(plan, KakaoConceptExecutionPlan):
        assert kakao_concept_authorize is not None
        kakao_concept_authorize(plan.work_input)
    return frozenset(revision_ids)


def authorized_evidence_artifact_revisions(
    session: Session, *, plan_id: str, step_key: str
) -> frozenset[str]:
    """Exact Evidence/control pins only; never an auxiliary source/materialization grant."""
    record = session.get(ResolvedExecutionPlanRecord, plan_id)
    if record is None:
        raise ControlPlaneError("CONTROL_PLAN_MISSING", "resolved execution plan is missing")
    if record.canonical_document.get("schema_version") not in (
        SIMILARITY_EXECUTION_PLAN_SCHEMAS | PUBLIC_SIMILARITY_PLAN_SCHEMAS
    ):
        return authorized_execution_artifact_revisions(session, plan_id=plan_id, step_key=step_key)
    plan = parse_post_registration_grounded_plan(record.canonical_document)
    if (
        plan.plan_id != plan_id
        or plan.workflow_id != record.workflow_id
        or plan.plan_sha256 != record.plan_sha256
    ):
        raise ControlPlaneError("CONTROL_PLAN_HASH_MISMATCH", "resolved plan record is stale")
    matches = tuple(step for step in plan.steps if step.step_key == step_key)
    if len(matches) != 1 or matches[0].role not in {"authoring", "review"}:
        raise ControlPlaneError("CONTROL_PLAN_STEP_MISSING", "Evidence validation step differs")
    step = matches[0]
    if step.evidence_access != "EVIDENCE_CONTEXT":
        raise ControlPlaneError(
            "CONTROL_PLAN_INVALID", "Evidence validation requires Graph context"
        )
    return frozenset(
        {
            plan.evidence_manifest_artifact.artifact_revision_id,
            plan.evidence_context_artifact.artifact_revision_id,
        }
    ) | _authorized_step_bundle_revisions(session, step)


def _authorized_step_bundle_revisions(
    session: Session, step: ResolvedStepExecution
) -> frozenset[str]:
    """One shared exact released-bundle check for execution and Evidence-only reads."""
    revision_ids: set[str] = set()
    bundles: list[tuple[BundleRevisionPointer, str]] = [(step.instruction_bundle, "INSTRUCTION")]
    if step.reference_bundle is not None:
        bundles.append((step.reference_bundle, "REFERENCE"))
    for pointer, expected_kind in bundles:
        record = session.get(ExecutionBundleRevisionRecord, pointer.bundle_revision_id)
        if (
            record is None
            or record.bundle_id != pointer.bundle_id
            or record.bundle_kind != expected_kind
            or record.state != "RELEASED"
            or record.manifest_sha256 != pointer.manifest_sha256
            or record.manifest_artifact_revision_id
            != pointer.manifest_artifact.artifact_revision_id
        ):
            raise ControlPlaneError(
                "CONTROL_BUNDLE_POINTER_INVALID", "resolved bundle pointer is stale"
            )
        revision_ids.add(pointer.manifest_artifact.artifact_revision_id)
        if expected_kind == "INSTRUCTION":
            instruction_manifest = InstructionBundleManifest.model_validate(
                record.canonical_document
            )
            revision_ids.update(
                component.artifact.artifact_revision_id
                for component in instruction_manifest.components
            )
        else:
            reference_manifest = ReferenceBundleManifest.model_validate(record.canonical_document)
            revision_ids.update(
                entry.artifact.artifact_revision_id for entry in reference_manifest.entries
            )
    return frozenset(revision_ids)


def preflight_inference_transfer_materialization(
    session: Session,
    *,
    plan_id: str,
    step_key: str,
    context: InferenceTransferMaterializationContext,
) -> frozenset[str]:
    """Check exact controls before claiming capacity; this grants no Item permission."""

    record = session.get(ResolvedExecutionPlanRecord, plan_id)
    if record is None:
        raise ControlPlaneError("CONTROL_PLAN_MISSING", "resolved execution plan is missing")
    expected_version = (
        "resolved-execution-plan/22.0"
        if isinstance(context, InferenceTransferMaterializationContextV11)
        else "resolved-execution-plan/21.0"
    )
    if record.canonical_document.get("schema_version") != expected_version:
        raise ControlPlaneError(
            "CONTROL_TRANSFER_PLAN_UNAVAILABLE",
            "comparison materialization requires its exact purpose plan",
        )
    return authorized_execution_artifact_revisions(
        session,
        plan_id=plan_id,
        step_key=step_key,
        inference_transfer_context=context,
    )


def _validated_transfer_materialization_plan(
    document: object,
    *,
    context: InferenceTransferMaterializationContext | None,
    step_key: str,
) -> ResolvedExecutionPlanV21:
    if context is None:
        raise ControlPlaneError(
            "CONTROL_TRANSFER_CONTEXT_REQUIRED", "comparison materialization context is missing"
        )
    try:
        plan: ResolvedExecutionPlanV21
        if isinstance(context, InferenceTransferMaterializationContextV11):
            validate_control_contract("resolved-execution-plan-v22", document)
            plan = validate_inference_transfer_materialization_plan_v11(document, context=context)
        else:
            validate_control_contract("resolved-execution-plan-v21", document)
            plan = validate_inference_transfer_materialization_plan(document, context=context)
        if context.step_key != step_key:
            raise ValueError("comparison materialization step differs")
    except (ValueError, JsonSchemaValidationError) as exc:
        raise ControlPlaneError(
            "CONTROL_TRANSFER_CONTEXT_INVALID", "comparison materialization pins differ"
        ) from exc
    return plan


def _validate_transfer_instruction(
    plan: ResolvedExecutionPlanV21, instruction: InstructionBundleManifest
) -> None:
    try:
        validate_inference_transfer_rubric_instruction(plan, instruction)
    except ValueError as exc:
        raise ControlPlaneError(
            "CONTROL_TRANSFER_RUBRIC_INVALID", "comparison rubric membership differs"
        ) from exc


def _resolved_transfer_instruction(
    session: Session, plan: ResolvedExecutionPlanV21, *, authorized: frozenset[str]
) -> InstructionBundleManifest:
    if plan.steps[0].instruction_bundle.manifest_artifact.artifact_revision_id not in authorized:
        raise ControlPlaneError(
            "CONTROL_POINTER_PERMISSION_DENIED", "instruction manifest is not authorized"
        )
    instruction = resolve_released_instruction_bundle(session, plan.steps[0].instruction_bundle)
    _validate_transfer_instruction(plan, instruction)
    return instruction


def _authorized_transfer_control_revisions(
    session: Session, plan: ResolvedExecutionPlanV21
) -> frozenset[str]:
    pointer = plan.steps[0].instruction_bundle
    record = session.get(ExecutionBundleRevisionRecord, pointer.bundle_revision_id)
    if (
        record is None
        or record.manifest_artifact_revision_id != pointer.manifest_artifact.artifact_revision_id
    ):
        raise ControlPlaneError(
            "CONTROL_BUNDLE_POINTER_INVALID", "resolved instruction manifest revision is stale"
        )
    revision_ids = {pointer.manifest_artifact.artifact_revision_id}
    instruction = _resolved_transfer_instruction(session, plan, authorized=frozenset(revision_ids))
    # Permission comes from released membership, not the rubric pointer itself.
    for component in instruction.components:
        resolve_control_artifact_pointer(
            session, component.artifact, expected_media_type="text/markdown"
        )
        revision_ids.add(component.artifact.artifact_revision_id)
    return frozenset(revision_ids)


def _validate_transfer_instruction_bytes(
    session: Session,
    plan: ResolvedExecutionPlanV21,
    *,
    instruction: InstructionBundleManifest,
    artifact_root: Path,
) -> None:
    """Bind the protected manifest document to actual immutable member bytes once."""

    pointer = plan.steps[0].instruction_bundle.manifest_artifact
    revision = resolve_control_artifact_pointer(
        session,
        pointer,
        expected_schema_ref="eom://schemas/workflow/instruction-bundle-manifest/1.0",
        expected_media_type="application/json",
    )
    stored_root = Path(revision.nas_path)
    if stored_root != artifact_root / pointer.artifact_id / pointer.artifact_revision_id:
        raise ControlPlaneError(
            "CONTROL_POINTER_STORAGE_MISMATCH", "instruction manifest storage is not canonical"
        )
    entry = _manifest_entry(revision.manifest, pointer.logical_name)
    size = entry.get("bytes")
    if type(size) is not int or not 0 < size <= MAX_MARKDOWN_MEMBER_BYTES:
        raise ControlPlaneError(
            "CONTROL_POINTER_SIZE_INVALID", "instruction manifest size is invalid"
        )
    payload = _read_verified_source(
        stored_root / pointer.logical_name,
        canonical_root=artifact_root,
        expected_sha256=pointer.sha256,
        expected_bytes=size,
    )
    try:
        document = json.loads(payload, object_pairs_hook=_unique_transfer_json_members)
        validate_control_contract("instruction-bundle-manifest", document)
        if document != instruction.model_dump(mode="json"):
            raise ValueError("instruction manifest bytes differ from the protected document")
    except (ValueError, JsonSchemaValidationError, UnicodeError) as exc:
        raise ControlPlaneError(
            "CONTROL_TRANSFER_RUBRIC_INVALID", "comparison instruction manifest bytes differ"
        ) from exc


def _unique_transfer_json_members(values: list[tuple[str, object]]) -> dict[str, object]:
    members: dict[str, object] = {}
    for key, value in values:
        if key in members:
            raise ValueError("comparison staging JSON contains duplicate members")
        members[key] = value
    return members


def _validate_transfer_workspace_inputs(
    workspace: Path, *, context: InferenceTransferMaterializationContext, group_id: int
) -> None:
    try:
        model = (
            InferenceTransferMaterializationContextV11
            if isinstance(context, InferenceTransferMaterializationContextV11)
            else InferenceTransferMaterializationContext
        )
        checked = model.model_validate(context.model_dump(mode="json"))
        payload = _read_transfer_workspace_file(workspace, "worker-input.json", group_id=group_id)
        document = json.loads(payload, object_pairs_hook=_unique_transfer_json_members)
        validate_role_input(document, "support", checked.worker_input.protocol_version)
        staged = RoleWorkerInput.model_validate(document)
        if staged != checked.worker_input or document != checked.worker_input.model_dump(
            mode="json"
        ):
            raise ValueError("comparison staged worker input differs")
        prompt = _read_transfer_workspace_file(workspace, "prompt.txt", group_id=group_id)
        prompt.decode("utf-8")
        if sha256_bytes(prompt) != checked.prompt_sha256:
            raise ValueError("comparison staged prompt bytes differ")
    except (ValueError, JsonSchemaValidationError, UnicodeError) as exc:
        raise ControlPlaneError(
            "CONTROL_TRANSFER_STAGED_INPUT_INVALID", "comparison staged inputs differ"
        ) from exc


def _read_transfer_workspace_file(workspace: Path, name: str, *, group_id: int) -> bytes:
    """Read one adapter-owned regular input under the existing private workspace boundary."""

    directory_descriptor: int | None = None
    file_descriptor: int | None = None
    try:
        _canonical_root(workspace)
        directory_descriptor = os.open(
            workspace,
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0),
        )
        directory = os.fstat(directory_descriptor)
        if (
            not stat.S_ISDIR(directory.st_mode)
            or directory.st_uid != os.geteuid()
            or directory.st_gid != group_id
            or stat.S_IMODE(directory.st_mode) != WORKSPACE_MODE
        ):
            raise ValueError("comparison workspace owner or mode differs")
        file_descriptor = os.open(
            name,
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0),
            dir_fd=directory_descriptor,
        )
        before = os.fstat(file_descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or before.st_uid != os.geteuid()
            or before.st_gid != group_id
            or stat.S_IMODE(before.st_mode) != MATERIALIZED_FILE_MODE
            or not 0 < before.st_size <= MAX_MARKDOWN_MEMBER_BYTES
        ):
            raise ValueError("comparison staged file metadata differs")
        chunks: list[bytes] = []
        total = 0
        while chunk := os.read(file_descriptor, min(COPY_BUFFER_BYTES, before.st_size + 1 - total)):
            total += len(chunk)
            if total > before.st_size:
                raise ValueError("comparison staged file grew while reading")
            chunks.append(chunk)
        after = os.fstat(file_descriptor)
        named_file = os.stat(name, dir_fd=directory_descriptor, follow_symlinks=False)
        final_directory = workspace.lstat()
        if (
            total != before.st_size
            or (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            )
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            or (after.st_dev, after.st_ino) != (named_file.st_dev, named_file.st_ino)
            or (directory.st_dev, directory.st_ino)
            != (final_directory.st_dev, final_directory.st_ino)
            or final_directory.st_uid != os.geteuid()
            or final_directory.st_gid != group_id
            or stat.S_IMODE(final_directory.st_mode) != WORKSPACE_MODE
        ):
            raise ValueError("comparison staged file changed while reading")
        return b"".join(chunks)
    except (OSError, ValueError) as exc:
        raise ControlPlaneError(
            "CONTROL_TRANSFER_STAGED_INPUT_INVALID",
            "comparison staged file is unsafe or unreadable",
        ) from exc
    finally:
        if file_descriptor is not None:
            os.close(file_descriptor)
        if directory_descriptor is not None:
            os.close(directory_descriptor)


def _instruction_manifest(
    session: Session,
    step: ResolvedStepExecution,
    *,
    authorized_artifact_revision_ids: frozenset[str],
) -> InstructionBundleManifest:
    record = session.get(ExecutionBundleRevisionRecord, step.instruction_bundle.bundle_revision_id)
    if (
        record is None
        or record.bundle_id != step.instruction_bundle.bundle_id
        or record.bundle_kind != "INSTRUCTION"
        or record.state != "RELEASED"
        or record.manifest_sha256 != step.instruction_bundle.manifest_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_INSTRUCTION_POINTER_INVALID", "instruction bundle revision is stale"
        )
    if (
        step.instruction_bundle.manifest_artifact.artifact_revision_id
        not in authorized_artifact_revision_ids
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_PERMISSION_DENIED", "instruction manifest is not authorized"
        )
    resolve_control_artifact_pointer(session, step.instruction_bundle.manifest_artifact)
    manifest = InstructionBundleManifest.model_validate(record.canonical_document)
    if (
        record.content_sha256 != manifest.content_sha256
        or compute_control_document_hash(record.canonical_document, "content_sha256")
        != manifest.content_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_INSTRUCTION_HASH_MISMATCH", "instruction bundle document hash differs"
        )
    return manifest


def _reference_manifest(
    session: Session,
    step: ResolvedStepExecution,
    *,
    authorized_artifact_revision_ids: frozenset[str],
) -> ReferenceBundleManifest | None:
    if step.reference_bundle is None:
        return None
    record = session.get(ExecutionBundleRevisionRecord, step.reference_bundle.bundle_revision_id)
    if (
        record is None
        or record.bundle_id != step.reference_bundle.bundle_id
        or record.bundle_kind != "REFERENCE"
        or record.state != "RELEASED"
        or record.manifest_sha256 != step.reference_bundle.manifest_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_REFERENCE_POINTER_INVALID", "reference bundle revision is stale"
        )
    if (
        step.reference_bundle.manifest_artifact.artifact_revision_id
        not in authorized_artifact_revision_ids
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_PERMISSION_DENIED", "reference manifest is not authorized"
        )
    resolve_control_artifact_pointer(session, step.reference_bundle.manifest_artifact)
    manifest = ReferenceBundleManifest.model_validate(record.canonical_document)
    if (
        record.content_sha256 != manifest.content_sha256
        or compute_control_document_hash(record.canonical_document, "content_sha256")
        != manifest.content_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_REFERENCE_HASH_MISMATCH", "reference bundle document hash differs"
        )
    return manifest


def _materialize_member(
    session: Session,
    *,
    pointer: ControlArtifactPointer,
    relative_path: str,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> bytes:
    if pointer.artifact_revision_id not in authorized_artifact_revision_ids:
        raise ControlPlaneError(
            "CONTROL_POINTER_PERMISSION_DENIED", "artifact revision is not authorized"
        )
    if pointer.media_type != "text/markdown" or not relative_path.endswith(".md"):
        raise ControlPlaneError(
            "CONTROL_POINTER_MEDIA_MISMATCH", "materialized member is not Markdown"
        )
    relative = PurePosixPath(relative_path)
    if relative.is_absolute() or ".." in relative.parts or "." in relative.parts:
        raise ControlPlaneError("CONTROL_POINTER_UNSAFE", "materialized path is unsafe")
    revision = resolve_control_artifact_pointer(
        session, pointer, expected_media_type="text/markdown"
    )
    expected_revision_root = artifact_root / pointer.artifact_id / pointer.artifact_revision_id
    stored_root = Path(revision.nas_path)
    if stored_root != expected_revision_root:
        raise ControlPlaneError(
            "CONTROL_POINTER_STORAGE_MISMATCH", "artifact storage location is not canonical"
        )
    source = stored_root / PurePosixPath(pointer.logical_name)
    entry = _manifest_entry(revision.manifest, pointer.logical_name)
    expected_bytes = entry.get("bytes")
    if not isinstance(expected_bytes, int) or not 0 < expected_bytes <= MAX_MARKDOWN_MEMBER_BYTES:
        raise ControlPlaneError("CONTROL_POINTER_SIZE_INVALID", "Markdown member size is invalid")
    payload = _read_verified_source(
        source,
        canonical_root=artifact_root,
        expected_sha256=pointer.sha256,
        expected_bytes=expected_bytes,
    )
    try:
        payload.decode("utf-8")
    except UnicodeError as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_ENCODING_INVALID", "Markdown member is not UTF-8"
        ) from exc
    destination = workspace.joinpath(*relative.parts)
    _ensure_parent(destination.parent, workspace=workspace, group_id=worker_group_id)
    _write_exclusive(destination, payload, group_id=worker_group_id)
    return payload


def _manifest_entry(manifest: dict[str, object], logical_name: str) -> dict[str, object]:
    files = manifest.get("files")
    matches = (
        [item for item in files if isinstance(item, dict) and item.get("file_name") == logical_name]
        if isinstance(files, list)
        else []
    )
    if len(matches) != 1:
        raise ControlPlaneError("CONTROL_POINTER_MANIFEST_MISMATCH", "artifact member is missing")
    return matches[0]


def _materialize_analysis_source(
    session: Session,
    *,
    plan: ResolvedExecutionPlanV2,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> bytes:
    if plan.source_artifact_revision_id not in authorized_artifact_revision_ids:
        raise ControlPlaneError(
            "CONTROL_POINTER_PERMISSION_DENIED", "analysis source revision is not authorized"
        )
    logical = session.get(ArtifactRecord, plan.source_artifact_id)
    revision = session.get(ArtifactRevisionRecord, plan.source_artifact_revision_id)
    if (
        logical is None
        or revision is None
        or not logical.approved
        or not revision.approved
        or revision.logical_artifact_id != plan.source_artifact_id
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_REVISION_INVALID", "analysis source Artifact pointer is stale"
        )
    expected_root = artifact_root / plan.source_artifact_id / plan.source_artifact_revision_id
    stored_root = Path(revision.nas_path)
    if stored_root != expected_root:
        raise ControlPlaneError(
            "CONTROL_POINTER_STORAGE_MISMATCH", "analysis source storage is not canonical"
        )
    entry = _manifest_entry(revision.manifest, plan.source_member_path)
    if (
        entry.get("sha256") != plan.source_sha256
        or entry.get("bytes") != plan.source_bytes
        or entry.get("media_type") != plan.source_media_type
        or entry.get("schema_ref") != plan.source_schema_ref
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_MANIFEST_MISMATCH", "analysis source manifest differs from plan"
        )
    payload = _read_verified_source(
        stored_root / PurePosixPath(plan.source_member_path),
        canonical_root=artifact_root,
        expected_sha256=plan.source_sha256,
        expected_bytes=plan.source_bytes,
    )
    relative = PurePosixPath(plan.source_materialized_path)
    if (
        relative.is_absolute()
        or not relative.parts
        or relative.parts[0] != "source"
        or ".." in relative.parts
        or "." in relative.parts
    ):
        raise ControlPlaneError("CONTROL_POINTER_UNSAFE", "analysis source path is unsafe")
    destination = workspace.joinpath(*relative.parts)
    _ensure_parent(destination.parent, workspace=workspace, group_id=worker_group_id)
    _write_exclusive(destination, payload, group_id=worker_group_id)
    return payload


def _materialize_analysis_document_source(
    session: Session,
    *,
    plan: ResolvedExecutionPlanV4 | ResolvedExecutionPlanV5 | ResolvedExecutionPlanV34,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> tuple[int, int]:
    """Materialize only the exact analysis index/pages; the original PDF stays canonical."""

    source = plan.document_source
    total_bytes = 0
    for member in source.materialization_members:
        if member.artifact_revision_id not in authorized_artifact_revision_ids:
            raise ControlPlaneError(
                "CONTROL_POINTER_PERMISSION_DENIED",
                "document analysis member revision is not authorized",
            )
        logical = session.get(ArtifactRecord, member.artifact_id)
        revision = session.get(ArtifactRevisionRecord, member.artifact_revision_id)
        if (
            logical is None
            or revision is None
            or not logical.approved
            or not revision.approved
            or revision.logical_artifact_id != member.artifact_id
        ):
            raise ControlPlaneError(
                "CONTROL_POINTER_REVISION_INVALID",
                "document analysis member Artifact pointer is stale",
            )
        expected_root = artifact_root / member.artifact_id / member.artifact_revision_id
        stored_root = Path(revision.nas_path)
        if stored_root != expected_root:
            raise ControlPlaneError(
                "CONTROL_POINTER_STORAGE_MISMATCH",
                "document analysis member storage is not canonical",
            )
        entry = _manifest_entry(revision.manifest, member.member_path)
        if (
            entry.get("sha256") != member.sha256
            or entry.get("bytes") != member.bytes
            or entry.get("media_type") != member.media_type
            or entry.get("schema_ref") != member.schema_ref
        ):
            raise ControlPlaneError(
                "CONTROL_POINTER_MANIFEST_MISMATCH",
                "document analysis member manifest differs from the plan",
            )
        payload = _read_verified_source(
            stored_root / PurePosixPath(member.member_path),
            canonical_root=artifact_root,
            expected_sha256=member.sha256,
            expected_bytes=member.bytes,
        )
        if member.media_type == "image/png":
            _validate_png_payload(
                payload,
                expected_width=member.width_pixels,
                expected_height=member.height_pixels,
            )
        else:
            try:
                payload.decode("utf-8")
            except UnicodeError as exc:
                raise ControlPlaneError(
                    "CONTROL_POINTER_ENCODING_INVALID",
                    "document analysis member is not UTF-8 Markdown",
                ) from exc
        relative = PurePosixPath(member.materialized_path)
        if (
            relative.is_absolute()
            or relative.parts[:2] != ("source", "document")
            or ".." in relative.parts
            or "." in relative.parts
        ):
            raise ControlPlaneError(
                "CONTROL_POINTER_UNSAFE", "document analysis materialized path is unsafe"
            )
        destination = workspace.joinpath(*relative.parts)
        _ensure_parent(destination.parent, workspace=workspace, group_id=worker_group_id)
        _write_exclusive(destination, payload, group_id=worker_group_id)
        total_bytes += len(payload)
    if total_bytes != source.materialization_bytes:
        raise ControlPlaneError(
            "CONTROL_POINTER_SIZE_INVALID",
            "document analysis materialized byte count differs from the plan",
        )
    return total_bytes, len(source.materialization_members)


def materialize_kakao_concept_sources(
    session: Session,
    *,
    work: KakaoConceptWork,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
    authorize: Callable[[KakaoConceptWork], None],
) -> tuple[int, int]:
    """Stage only the exact request closure after current source-owner authorization."""
    _require_directory(workspace, group_id=worker_group_id, mode=WORKSPACE_MODE)
    artifact_root = _canonical_root(artifact_root)
    authorize(work)
    _validate_assessment_member_pointer(
        session,
        pointer=work.question_manifest,
        artifact_root=artifact_root,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
    )
    payload = _materialize_assessment_member(
        session,
        pointer=work.request_member,
        relative_path="source/concepts/request.json",
        workspace=workspace,
        artifact_root=artifact_root,
        worker_group_id=worker_group_id,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        maximum_bytes=262144,
    )
    try:
        validate_kakao_concept_request_bytes(work, payload)
    except (ValueError, JsonSchemaValidationError) as exc:
        raise ControlPlaneError(
            "CONTROL_KAKAO_CONCEPT_INPUT_INVALID", "concept request differs from its pinned closure"
        ) from exc
    total = len(payload)
    for file in work.files:
        image = _materialize_assessment_member(
            session,
            pointer=file.source,
            relative_path=concept_image_path(file.relative_path),
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=file.size_bytes,
        )
        if len(image) != file.size_bytes:
            raise ControlPlaneError(
                "CONTROL_POINTER_MANIFEST_MISMATCH", "concept image length differs"
            )
        _validate_concept_image_payload(
            image,
            media_type=file.source.media_type,
            width=file.width_pixels,
            height=file.height_pixels,
        )
        total += len(image)
    authorize(work)
    return total, 1 + len(work.files)


def _materialize_kakao_report_sources(
    session: Session,
    *,
    plan: KakaoReportExecutionPlan,
    context: KakaoReportExecutionContext,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> tuple[int, tuple[ReportCodexImageInput, ...]]:
    work = plan.work_input
    context.authorize_work(work)
    for pointer in (work.evidence_member, work.input_member):
        _validate_assessment_member_pointer(
            session,
            pointer=pointer,
            artifact_root=artifact_root,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
    if _assessment_member_expected_bytes(
        session,
        pointer=work.input_member,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
    ) != len(context.payload):
        raise ControlPlaneError("CONTROL_KAKAO_REPORT_INPUT_CHANGED", "report input size differs")
    destination = workspace / REPORT_WORKER_INPUT_PATH
    _ensure_parent(destination.parent, workspace=workspace, group_id=worker_group_id)
    _write_exclusive(destination, context.payload, group_id=worker_group_id)
    total = len(context.payload)
    total_pixels = 0
    photos: list[ReportCodexImageInput] = []
    for index, photo in enumerate(work.photos, 1):
        payload = _materialize_assessment_member(
            session,
            pointer=photo.source,
            relative_path=photo.local_path,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=photo.byte_count,
        )
        if len(payload) != photo.byte_count:
            raise ControlPlaneError(
                "CONTROL_POINTER_MANIFEST_MISMATCH", "report photo size differs"
            )
        width, height = _static_kakao_image_dimensions(
            payload,
            media_type=photo.source.media_type,
            pixel_limit=50_000_000,
        )
        total_pixels += width * height
        if total_pixels > 256_000_000:
            raise ControlPlaneError("CONTROL_POINTER_SIZE_INVALID", "report photo pixel limit")
        photos.append(report_photo_image(photo, index=index, width=width, height=height))
        total += len(payload)
    return total, tuple(photos)


def _validate_concept_image_payload(
    payload: bytes, *, media_type: str, width: int, height: int
) -> None:
    _static_kakao_image_dimensions(
        payload, media_type=media_type, pixel_limit=64_000_000, concept_size=(width, height)
    )


def _static_kakao_image_dimensions(
    payload: bytes,
    *,
    media_type: str,
    pixel_limit: int,
    concept_size: tuple[int, int] | None = None,
) -> tuple[int, int]:
    """Bound pixels before full decoding; standalone root code needs only header verification."""
    import io
    import warnings

    from PIL import Image

    expected_format = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}[media_type]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(payload), formats=(expected_format,)) as image:
                width, height = image.size
                if (
                    image.format != expected_format
                    or (concept_size is not None and image.size != concept_size)
                    or not 0 < width <= 30_000
                    or not 0 < height <= 30_000
                    or width * height > pixel_limit
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise ValueError("image format, dimensions or frames differ")
                image.verify()
            # verify must precede getexif/load on a fresh PNG handle.
            with Image.open(io.BytesIO(payload), formats=(expected_format,)) as image:
                if concept_size is not None and image.getexif().get(274, 1) != 1:
                    raise ValueError("oriented image requires explicit source handling")
                image.load()
    except (
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_MEDIA_MISMATCH", "Kakao image is not a validated static original"
        ) from exc
    return width, height


def materialize_material_learning_sources(
    session: Session,
    *,
    work: MaterialLearningWork,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> tuple[int, int]:
    """Only selected page bytes and main-question native uses cross this boundary."""
    total_bytes, members = 0, 0

    def copy(pointer: MaterialArtifactMember, destination: str, maximum: int) -> bytes:
        nonlocal total_bytes, members
        payload = _materialize_assessment_member(
            session,
            pointer=pointer,
            relative_path=destination,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=maximum,
        )
        if len(payload) != pointer.bytes:
            raise ControlPlaneError("CONTROL_POINTER_SIZE_INVALID", "material member size differs")
        total_bytes += len(payload)
        members += 1
        _require_total_size(total_bytes, analysis=True)
        return payload

    for page in work.pages:
        payload = copy(
            page.image, material_page_path(page.source_role, page.physical_page), 16 * 1024 * 1024
        )
        _validate_png_payload(
            payload, expected_width=page.width_pixels, expected_height=page.height_pixels
        )
        if page.text is not None:
            text = copy(
                page.text,
                material_page_path(page.source_role, page.physical_page, suffix="md"),
                2 * 1024 * 1024,
            )
            try:
                text.decode("utf-8")
            except UnicodeError as error:
                raise ControlPlaneError(
                    "CONTROL_POINTER_ENCODING_INVALID", "material text is not UTF-8"
                ) from error
    if work.task_kind == "EXTRACT_ITEM":
        target_roles = {anchor.source_role for anchor in work.question.anchors}
        for source in work.sources:
            if source.source_role not in target_roles or source.office_catalog is None:
                continue
            pointer = source.office_catalog
            root = f"source/material/{source.source_role.lower()}/office/"
            payload = copy(pointer, root + "picture-use-catalog.json", 8 * 1024 * 1024)
            try:
                catalog = OfficePictureUseCatalog.model_validate_json(payload)
                if catalog.embedded_images.source_sha256 != source.original.sha256:
                    raise ValueError("Office source differs")
            except ValueError as error:
                raise ControlPlaneError(
                    "CONTROL_POINTER_MANIFEST_MISMATCH", "material Office catalog differs"
                ) from error
            images: dict[str, OfficeEmbeddedImage | OfficePictureView] = {
                image.member_path: image for image in catalog.embedded_images.images
            }
            images.update({view.member_path: view for view in catalog.rendered_uses})
            # One source-local catalog, not duplicate original files or guessed page crops.
            for name, image in images.items():
                image_pointer = MaterialArtifactMember(
                    artifact_id=pointer.artifact_id,
                    artifact_revision_id=pointer.artifact_revision_id,
                    member_path=name,
                    schema_ref=CREATIVE_SOURCE_VISUAL_IMAGE_REF,
                    media_type="image/png",
                    sha256=image.sha256,
                    bytes=image.content_length,
                )
                image_payload = copy(image_pointer, root + name, 64 * 1024 * 1024)
                _validate_png_payload(
                    image_payload, expected_width=image.width_px, expected_height=image.height_px
                )
    return total_bytes, members


def materialize_external_item_learning_pages(
    session: Session,
    *,
    work: ExternalItemLearningWorkInput | OfficeItemLearningWorkInput,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
    publisher: ControlFileSetPublisher,
) -> tuple[int, int]:
    """Stage only the exact approved page set for a claim; never stage its source PDF."""

    artifact = work.page_artifact
    if artifact.artifact_revision_id not in authorized_artifact_revision_ids:
        raise ControlPlaneError(
            "CONTROL_POINTER_PERMISSION_DENIED", "creative page Artifact is not authorized"
        )
    root = _canonical_root(artifact_root)
    if publisher.settings.nas_artifact_root != root:
        raise ControlPlaneError(
            "CONTROL_POINTER_STORAGE_MISMATCH", "creative page Artifact root differs"
        )
    read_external_item_learning_page_artifact(publisher, artifact)
    manifest_pointer = OriginArtifactMemberPointer(
        artifact_id=artifact.artifact_id,
        artifact_revision_id=artifact.artifact_revision_id,
        member_path=artifact.member_path,
        schema_ref=EXTERNAL_ITEM_LEARNING_PAGE_SET_SCHEMA_REF,
        media_type=artifact.media_type,
        sha256=artifact.sha256,
    )
    manifest_payload = _materialize_assessment_member(
        session,
        pointer=manifest_pointer,
        relative_path="source/page-set-manifest.json",
        workspace=workspace,
        artifact_root=root,
        worker_group_id=worker_group_id,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        maximum_bytes=128 * 1024,
    )
    try:
        manifest_value = _json_object(manifest_payload, "creative page set")
        validate_catalog_contract(EXTERNAL_ITEM_LEARNING_PAGE_SET_SCHEMA, manifest_value)
        actual = ExternalItemLearningPageSet.model_validate(manifest_value)
    except (ValueError, JsonSchemaValidationError) as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_MANIFEST_MISMATCH", "creative page set is invalid"
        ) from exc
    if actual != work.page_set:
        raise ControlPlaneError(
            "CONTROL_POINTER_MANIFEST_MISMATCH", "creative page set differs from work"
        )
    total_bytes = len(manifest_payload)
    for page in work.page_set.pages:
        pointer = OriginArtifactMemberPointer(
            artifact_id=artifact.artifact_id,
            artifact_revision_id=artifact.artifact_revision_id,
            member_path=page.member_path,
            schema_ref=EXTERNAL_ITEM_LEARNING_PAGE_IMAGE_SCHEMA_REF,
            media_type="image/png",
            sha256=page.sha256,
        )
        payload = _materialize_assessment_member(
            session,
            pointer=pointer,
            relative_path=f"source/{page.member_path}",
            workspace=workspace,
            artifact_root=root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=16 * 1024 * 1024,
        )
        if len(payload) != page.content_length:
            raise ControlPlaneError(
                "CONTROL_POINTER_MANIFEST_MISMATCH", "creative page size differs"
            )
        _validate_png_payload(
            payload,
            expected_width=page.width_px,
            expected_height=page.height_px,
        )
        total_bytes += len(payload)
        if total_bytes > 256 * 1024 * 1024 + 128 * 1024:
            raise ControlPlaneError(
                "CONTROL_POINTER_SIZE_INVALID", "creative page set exceeds its byte bound"
            )
    member_count = len(work.page_set.pages) + 1
    if isinstance(work, OfficeItemLearningWorkInput):
        office_artifact = work.office_artifact
        if office_artifact.artifact_revision_id not in authorized_artifact_revision_ids:
            raise ControlPlaneError(
                "CONTROL_POINTER_PERMISSION_DENIED", "Office catalog is not authorized"
            )
        catalog = read_office_picture_catalog(
            publisher,
            office_artifact,
            expected_source_sha256=work.source.preview_manifest.source_sha256,
        )
        manifest_pointer = OriginArtifactMemberPointer(
            artifact_id=office_artifact.artifact_id,
            artifact_revision_id=office_artifact.artifact_revision_id,
            member_path=office_artifact.member_path,
            schema_ref=office_artifact.schema_ref,
            media_type="application/json",
            sha256=office_artifact.sha256,
        )
        payload = _materialize_assessment_member(
            session,
            pointer=manifest_pointer,
            relative_path="source/office/picture-use-catalog.json",
            workspace=workspace,
            artifact_root=root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=8 * 1024 * 1024,
        )
        total_bytes += len(payload)
        member_count += 1
        images: dict[str, OfficeEmbeddedImage | OfficePictureView] = {
            image.member_path: image for image in catalog.embedded_images.images
        }
        images.update({view.member_path: view for view in catalog.rendered_uses})
        for name, image in images.items():
            pointer = OriginArtifactMemberPointer(
                artifact_id=office_artifact.artifact_id,
                artifact_revision_id=office_artifact.artifact_revision_id,
                member_path=name,
                schema_ref=CREATIVE_SOURCE_VISUAL_IMAGE_REF,
                media_type="image/png",
                sha256=image.sha256,
            )
            payload = _materialize_assessment_member(
                session,
                pointer=pointer,
                relative_path="source/office/" + name,
                workspace=workspace,
                artifact_root=root,
                worker_group_id=worker_group_id,
                authorized_artifact_revision_ids=authorized_artifact_revision_ids,
                maximum_bytes=64 * 1024 * 1024,
            )
            if len(payload) != image.content_length:
                raise ControlPlaneError(
                    "CONTROL_POINTER_SIZE_INVALID", "Office picture size differs"
                )
            _validate_png_payload(
                payload, expected_width=image.width_px, expected_height=image.height_px
            )
            total_bytes += len(payload)
            member_count += 1
            _require_total_size(total_bytes, analysis=True)
    return total_bytes, member_count


def _materialize_legacy_extraction_source(
    session: Session,
    *,
    plan: ResolvedExecutionPlanV6,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> tuple[int, int]:
    """Materialize only reviewed extraction inputs; original source documents stay canonical."""

    request = plan.extraction_request
    total_bytes = 0
    member_count = 0
    layout_payload = _materialize_assessment_member(
        session,
        pointer=request.layout_observation.artifact,
        relative_path=request.layout_observation.workspace_relative_path,
        workspace=workspace,
        artifact_root=artifact_root,
        worker_group_id=worker_group_id,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        maximum_bytes=2 * 1024 * 1024,
    )
    try:
        layout_value = json.loads(layout_payload.decode("utf-8"))
        if not isinstance(layout_value, dict):
            raise ValueError("layout observation is not an object")
        validate_catalog_contract("assessment-layout-observation", layout_value)
        layout = AssessmentLayoutObservation.model_validate(layout_value)
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ControlPlaneError(
            "CONTROL_ASSESSMENT_LAYOUT_INVALID",
            "assessment layout observation is invalid",
        ) from exc
    layout_pages = {page.page.page_input_id: page.page for page in layout.pages}
    request_pages = {page.page_input_id: page for page in request.page_inputs}
    layout_boundaries = {boundary.item_number: boundary for boundary in layout.item_boundaries}
    if (
        layout.assessment_layout_observation_id
        != request.layout_observation.assessment_layout_observation_id
        or layout.observation_sha256 != request.layout_observation.observation_sha256
        or layout.bundle != request.bundle
        or any(layout_pages.get(page_id) != page for page_id, page in request_pages.items())
        or any(
            item_number not in layout_boundaries for item_number in request.expected_item_numbers
        )
        or any(
            segment.page_input_id not in request_pages
            for item_number in request.expected_item_numbers
            for segment in layout_boundaries[item_number].segments
        )
    ):
        raise ControlPlaneError(
            "CONTROL_ASSESSMENT_LAYOUT_MISMATCH",
            "assessment layout differs from the resolved extraction request",
        )
    total_bytes += len(layout_payload)
    member_count += 1

    for page in request.page_inputs:
        _validate_assessment_member_pointer(
            session,
            pointer=page.source,
            artifact_root=artifact_root,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        payload = _materialize_assessment_member(
            session,
            pointer=page.image,
            relative_path=page.workspace_relative_path,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=16 * 1024 * 1024,
        )
        _validate_png_payload(
            payload,
            expected_width=page.width_px,
            expected_height=page.height_px,
        )
        total_bytes += len(payload)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)

    for material in request.source_materializations:
        payload = _materialize_assessment_member(
            session,
            pointer=material.source,
            relative_path=material.workspace_relative_path,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=MAX_ASSESSMENT_MEMBER_BYTES,
        )
        total_bytes += len(payload)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
    return total_bytes, member_count


def _materialize_legacy_editorial_compatibility_source(
    session: Session,
    *,
    plan: ResolvedExecutionPlanV7,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> tuple[int, int]:
    """Materialize one approved Item plus exactly the two request-pinned team authorities."""

    request = plan.compatibility_request
    materials = (
        (
            request.source.item_content,
            "source/item/item-content.json",
            16 * 1024 * 1024,
        ),
        (
            request.authorities[0].artifact_member,
            "source/authorities/content-team-integrated-science-authoring-v05.md",
            MAX_MARKDOWN_MEMBER_BYTES,
        ),
        (
            request.authorities[1].artifact_member,
            "source/authorities/content-team-hwp-question-editor-handoff-v1.md",
            MAX_MARKDOWN_MEMBER_BYTES,
        ),
    )
    total_bytes = 0
    for pointer, relative_path, maximum_bytes in materials:
        payload = _materialize_assessment_member(
            session,
            pointer=pointer,
            relative_path=relative_path,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=maximum_bytes,
        )
        if pointer.media_type == "text/markdown":
            try:
                payload.decode("utf-8")
            except UnicodeError as exc:
                raise ControlPlaneError(
                    "CONTROL_POINTER_ENCODING_INVALID",
                    "content-team authority is not UTF-8 Markdown",
                ) from exc
        elif pointer.media_type == "application/json":
            try:
                value = json.loads(payload)
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise ControlPlaneError(
                    "CONTROL_POINTER_ENCODING_INVALID",
                    "approved Item content is not UTF-8 JSON",
                ) from exc
            if not isinstance(value, dict):
                raise ControlPlaneError(
                    "CONTROL_POINTER_MEDIA_MISMATCH",
                    "approved Item content is not an object",
                )
        else:
            raise ControlPlaneError(
                "CONTROL_POINTER_MEDIA_MISMATCH",
                "editorial compatibility material has an unexpected media type",
            )
        total_bytes += len(payload)

    request_bytes = canonical_json_bytes(request) + b"\n"
    request_path = workspace / "source" / "compatibility-request.json"
    _ensure_parent(request_path.parent, workspace=workspace, group_id=worker_group_id)
    _write_exclusive(request_path, request_bytes, group_id=worker_group_id)
    return total_bytes + len(request_bytes), len(materials) + 1


def _materialize_past_exam_item_source(
    session: Session,
    *,
    plan: ResolvedExecutionPlanV8,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> tuple[int, int]:
    """Materialize one immutable Item, its review evidence, and exact selected page PNGs."""

    source = plan.item_source
    if source.artifact_member.schema_ref is None:
        raise ControlPlaneError(
            "CONTROL_POINTER_SCHEMA_MISMATCH",
            "past-exam Item content has no schema reference",
        )
    materials: tuple[
        tuple[OriginArtifactMemberPointer | KnowledgeAnalysisSourceArtifactMemberV2, str, int], ...
    ] = (
        (source.artifact_member, source.artifact_member.materialized_path, 16 * 1024 * 1024),
        (
            source.extraction_acceptance_artifact,
            "source/extraction-acceptance.json",
            4 * 1024 * 1024,
        ),
        (
            source.extraction_result_artifact,
            "source/extraction-result.json",
            16 * 1024 * 1024,
        ),
        (
            source.layout_observation.artifact,
            source.layout_observation.workspace_relative_path,
            4 * 1024 * 1024,
        ),
    )
    total_bytes = 0
    member_count = 0
    for pointer, relative_path, maximum_bytes in materials:
        payload = _materialize_assessment_member(
            session,
            pointer=pointer,
            relative_path=relative_path,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=maximum_bytes,
        )
        try:
            value = json.loads(payload)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ControlPlaneError(
                "CONTROL_POINTER_ENCODING_INVALID",
                "past-exam Item evidence is not UTF-8 JSON",
            ) from exc
        if not isinstance(value, dict):
            raise ControlPlaneError(
                "CONTROL_POINTER_MEDIA_MISMATCH",
                "past-exam Item evidence is not an object",
            )
        total_bytes += len(payload)
        member_count += 1

    for page in source.page_inputs:
        _validate_assessment_member_pointer(
            session,
            pointer=page.source,
            artifact_root=artifact_root,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
        )
        payload = _materialize_assessment_member(
            session,
            pointer=page.image,
            relative_path=page.workspace_relative_path,
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=16 * 1024 * 1024,
        )
        _validate_png_payload(
            payload,
            expected_width=page.width_px,
            expected_height=page.height_px,
        )
        total_bytes += len(payload)
        member_count += 1
        _require_total_size(total_bytes, analysis=True)
    return total_bytes, member_count


def _materialize_base_analysis(
    session: Session,
    *,
    plan: ResolvedExecutionPlanV9 | ResolvedExecutionPlanV29,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> tuple[int, int]:
    """Stage one accepted base analysis without copying it into a new canonical Artifact."""

    base = plan.base_analysis
    members: tuple[tuple[str, KnowledgeProposalArtifactMember], ...] = (
        ("accepted-result.json", base.accepted_result_artifact),
        ("proposal-receipt.json", base.proposal_receipt),
        *(
            (pointer.member_path.removeprefix("normalized/"), pointer)
            for pointer in (
                getattr(base.base_members, name) for name in type(base.base_members).model_fields
            )
        ),
    )
    payloads: dict[str, bytes] = {}
    for relative_name, pointer in members:
        payload = _materialize_assessment_member(
            session,
            pointer=OriginArtifactMemberPointer(
                artifact_id=pointer.artifact_id,
                artifact_revision_id=pointer.artifact_revision_id,
                member_path=pointer.member_path,
                schema_ref=pointer.schema_ref,
                media_type=pointer.media_type,
                sha256=pointer.sha256,
            ),
            relative_path=f"source/base-analysis/{relative_name}",
            workspace=workspace,
            artifact_root=artifact_root,
            worker_group_id=worker_group_id,
            authorized_artifact_revision_ids=authorized_artifact_revision_ids,
            maximum_bytes=2 * 1024 * 1024,
            allow_empty=(
                (
                    isinstance(plan, ResolvedExecutionPlanV29)
                    and relative_name
                    in {"edges.jsonl", "claims.jsonl", "components.jsonl", "ambiguities.jsonl"}
                    and pointer.bytes == 0
                )
                or (
                    relative_name == "ambiguities.jsonl"
                    and pointer.member_path == "normalized/ambiguities.jsonl"
                    and pointer.schema_ref == "eom://schemas/knowledge/ambiguity/3.0"
                    and pointer.media_type == "application/x-ndjson"
                )
            ),
        )
        if len(payload) != pointer.bytes:
            raise ControlPlaneError(
                "CONTROL_POINTER_MANIFEST_MISMATCH",
                "base analysis member byte count differs from its pointer",
            )
        payloads[relative_name] = payload

    accepted_value = _json_object(payloads["accepted-result.json"], "accepted base result")
    receipt_value = _json_object(payloads["proposal-receipt.json"], "base proposal receipt")
    accepted: KnowledgeAnalysisResultV2 | KnowledgeAnalysisResultV9
    receipt: KnowledgeAnalysisProposalReceipt | KnowledgeAnalysisProposalReceiptV8
    try:
        if isinstance(plan, ResolvedExecutionPlanV29):
            validate_catalog_contract("knowledge-analysis-result-v2", accepted_value)
            validate_catalog_contract("knowledge-analysis-proposal-receipt", receipt_value)
            accepted = KnowledgeAnalysisResultV2.model_validate(accepted_value)
            receipt = KnowledgeAnalysisProposalReceipt.model_validate(receipt_value)
        else:
            validate_catalog_contract("knowledge-analysis-result-v9", accepted_value)
            validate_catalog_contract("knowledge-analysis-proposal-receipt-v8", receipt_value)
            accepted = KnowledgeAnalysisResultV9.model_validate(accepted_value)
            receipt = KnowledgeAnalysisProposalReceiptV8.model_validate(receipt_value)
    except (JsonSchemaValidationError, ValueError) as exc:
        raise ControlPlaneError(
            "CONTROL_BASE_ANALYSIS_INVALID",
            "base analysis accepted result or proposal receipt is invalid",
        ) from exc
    if (
        accepted.analysis_result_id != base.analysis_result_id
        or accepted.analysis_request_id != base.analysis_request_id
        or accepted.result_sha256 != base.accepted_result_sha256
        or accepted.proposal_receipt != base.proposal_receipt
        or accepted.proposal_content_set_sha256 != base.proposal_content_set_sha256
        or accepted.counts != base.base_counts
        or accepted.source != plan.item_source
        or receipt.analysis_request_id != base.analysis_request_id
        or receipt.source != plan.item_source
        or receipt.members != base.base_members
        or receipt.counts != base.base_counts
        or receipt.content_set_sha256 != base.proposal_content_set_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_BASE_ANALYSIS_POINTER_MISMATCH",
            "base analysis content differs from the pinned execution plan",
        )

    try:
        markdown = payloads["document.md"].decode("utf-8")
    except UnicodeError as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_ENCODING_INVALID",
            "base analysis Markdown is not UTF-8",
        ) from exc
    if not markdown.strip():
        raise ControlPlaneError("CONTROL_BASE_ANALYSIS_INVALID", "base analysis Markdown is empty")
    expected_counts = {
        "anchors.jsonl": base.base_counts.anchors,
        "nodes.jsonl": base.base_counts.nodes,
        "edges.jsonl": base.base_counts.edges,
        "claims.jsonl": base.base_counts.claims,
        "components.jsonl": base.base_counts.component_observations,
        "ambiguities.jsonl": base.base_counts.ambiguities,
    }
    if isinstance(plan, ResolvedExecutionPlanV9):
        expected_counts["page-images.jsonl"] = (
            plan.base_analysis.base_counts.page_image_observations
        )
    for name, expected_count in expected_counts.items():
        if _jsonl_object_count(payloads[name], name) != expected_count:
            raise ControlPlaneError(
                "CONTROL_BASE_ANALYSIS_COUNT_MISMATCH",
                "base analysis member count differs from its accepted result",
            )
    return sum(len(payload) for payload in payloads.values()), len(payloads)


def _materialize_pdf_review_document(
    session: Session,
    *,
    document: PdfReviewDocumentPointer,
    document_role: str | None,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> tuple[int, int]:
    """Stage exact reviewed page images and optional text without exposing NAS."""

    role_path = "document" if document_role is None else document_role.lower()
    revision = _assessment_artifact_revision(
        session,
        artifact_id=document.source_pdf.artifact_id,
        revision_id=document.source_pdf.artifact_revision_id,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
    )
    files = revision.manifest.get("files")
    members: dict[str, dict[str, object]] = {}
    if isinstance(files, list):
        for entry in files:
            if not isinstance(entry, dict) or not isinstance(name := entry.get("file_name"), str):
                continue
            if name in members:
                raise ControlPlaneError(
                    "CONTROL_POINTER_MANIFEST_MISMATCH", "artifact member is not unique"
                )
            members[name] = entry

    def stage(
        pointer: PdfReviewArtifactMemberPointer, relative_path: str, maximum_bytes: int
    ) -> bytes:
        if (
            pointer.artifact_id != revision.logical_artifact_id
            or pointer.artifact_revision_id != revision.revision_id
        ):
            raise ControlPlaneError(
                "CONTROL_POINTER_REVISION_INVALID", "review page differs from its source revision"
            )
        return _stage_assessment_member(
            pointer=pointer,
            entry=members.get(pointer.member_path, {}),
            relative_path=relative_path,
            workspace=workspace,
            artifact_root=artifact_root,
            stored_root=Path(revision.nas_path),
            worker_group_id=worker_group_id,
            maximum_bytes=maximum_bytes,
        )

    total_bytes = 0
    member_count = 0
    for page in document.pages:
        image = stage(
            page.page_image,
            f"source/{role_path}/images/page-{page.page_number:06d}.png",
            16 * 1024 * 1024,
        )
        if len(image) != page.page_image.content_length:
            raise ControlPlaneError(
                "CONTROL_POINTER_MANIFEST_MISMATCH",
                "PDF review page byte count differs from its pointer",
            )
        _validate_png_payload(
            image,
            expected_width=page.width_px,
            expected_height=page.height_px,
        )
        total_bytes += len(image)
        member_count += 1

        if page.text_layer is not None:
            text_payload = stage(
                page.text_layer,
                f"source/{role_path}/text/page-{page.page_number:06d}.json",
                2 * 1024 * 1024,
            )
            if len(text_payload) != page.text_layer.content_length:
                raise ControlPlaneError(
                    "CONTROL_POINTER_MANIFEST_MISMATCH",
                    "PDF review text byte count differs from its pointer",
                )
            _json_object(text_payload, "PDF review page text")
            total_bytes += len(text_payload)
            member_count += 1
    return total_bytes, member_count


def _json_object(payload: bytes, label: str) -> dict[str, object]:
    try:
        value: object = json.loads(payload)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_ENCODING_INVALID", f"{label} is not UTF-8 JSON"
        ) from exc
    if not isinstance(value, dict):
        raise ControlPlaneError("CONTROL_POINTER_MEDIA_MISMATCH", f"{label} is not an object")
    return value


def _jsonl_object_count(payload: bytes, label: str) -> int:
    try:
        lines = payload.decode("utf-8").splitlines()
        values = [json.loads(line) for line in lines if line.strip()]
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_ENCODING_INVALID", f"base analysis {label} is not UTF-8 JSONL"
        ) from exc
    if any(not isinstance(value, dict) for value in values):
        raise ControlPlaneError(
            "CONTROL_POINTER_MEDIA_MISMATCH", f"base analysis {label} has a non-object row"
        )
    return len(values)


def _assessment_member_expected_bytes(
    session: Session,
    *,
    pointer: OriginArtifactMemberPointer
    | KnowledgeAnalysisSourceArtifactMemberV2
    | ArtifactMemberPointer,
    authorized_artifact_revision_ids: frozenset[str],
    allow_empty: bool = False,
) -> int:
    """Return the pinned manifest size after validating immutable pointer identity."""

    revision = _assessment_artifact_revision(
        session,
        artifact_id=pointer.artifact_id,
        revision_id=pointer.artifact_revision_id,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
    )
    return _assessment_entry_expected_bytes(
        pointer, _manifest_entry(revision.manifest, pointer.member_path), allow_empty=allow_empty
    )


def _assessment_artifact_revision(
    session: Session,
    *,
    artifact_id: str,
    revision_id: str,
    authorized_artifact_revision_ids: frozenset[str],
) -> ArtifactRevisionRecord:
    if revision_id not in authorized_artifact_revision_ids:
        raise ControlPlaneError(
            "CONTROL_POINTER_PERMISSION_DENIED",
            "assessment Artifact revision is not authorized",
        )
    logical = session.get(ArtifactRecord, artifact_id)
    revision = session.get(ArtifactRevisionRecord, revision_id)
    if (
        logical is None
        or revision is None
        or not logical.approved
        or not revision.approved
        or revision.logical_artifact_id != artifact_id
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_REVISION_INVALID",
            "assessment Artifact pointer is stale",
        )
    return revision


def _assessment_entry_expected_bytes(
    pointer: OriginArtifactMemberPointer
    | KnowledgeAnalysisSourceArtifactMemberV2
    | ArtifactMemberPointer
    | PdfReviewArtifactMemberPointer,
    entry: dict[str, object],
    *,
    allow_empty: bool,
) -> int:
    expected_bytes = entry.get("bytes")
    if (
        pointer.schema_ref is None
        or entry.get("sha256") != pointer.sha256
        or entry.get("media_type") != pointer.media_type
        or entry.get("schema_ref") != pointer.schema_ref
        or not isinstance(expected_bytes, int)
        or expected_bytes < (0 if allow_empty else 1)
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_MANIFEST_MISMATCH",
            "assessment Artifact manifest differs from its pointer",
        )
    return expected_bytes


def _validate_assessment_member_pointer(
    session: Session,
    *,
    pointer: OriginArtifactMemberPointer | ArtifactMemberPointer,
    artifact_root: Path,
    authorized_artifact_revision_ids: frozenset[str],
) -> None:
    """Validate one provenance-only source pointer without copying its bytes to a worker."""

    _assessment_member_expected_bytes(
        session,
        pointer=pointer,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
    )
    revision = session.get(ArtifactRevisionRecord, pointer.artifact_revision_id)
    assert revision is not None
    if (
        Path(revision.nas_path)
        != artifact_root / pointer.artifact_id / pointer.artifact_revision_id
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_STORAGE_MISMATCH",
            "assessment Artifact storage is not canonical",
        )


def _materialize_assessment_member(
    session: Session,
    *,
    pointer: OriginArtifactMemberPointer
    | KnowledgeAnalysisSourceArtifactMemberV2
    | ArtifactMemberPointer,
    relative_path: str,
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
    maximum_bytes: int,
    allow_empty: bool = False,
) -> bytes:
    revision = _assessment_artifact_revision(
        session,
        artifact_id=pointer.artifact_id,
        revision_id=pointer.artifact_revision_id,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
    )
    return _stage_assessment_member(
        pointer=pointer,
        entry=_manifest_entry(revision.manifest, pointer.member_path),
        relative_path=relative_path,
        workspace=workspace,
        artifact_root=artifact_root,
        stored_root=Path(revision.nas_path),
        worker_group_id=worker_group_id,
        maximum_bytes=maximum_bytes,
        allow_empty=allow_empty,
    )


def _stage_assessment_member(
    *,
    pointer: OriginArtifactMemberPointer
    | KnowledgeAnalysisSourceArtifactMemberV2
    | ArtifactMemberPointer
    | PdfReviewArtifactMemberPointer,
    entry: dict[str, object],
    relative_path: str,
    workspace: Path,
    artifact_root: Path,
    stored_root: Path,
    worker_group_id: int,
    maximum_bytes: int,
    allow_empty: bool = False,
) -> bytes:
    expected_bytes = _assessment_entry_expected_bytes(pointer, entry, allow_empty=allow_empty)
    if expected_bytes > maximum_bytes:
        raise ControlPlaneError(
            "CONTROL_POINTER_SIZE_INVALID",
            "assessment Artifact member exceeds its materialization limit",
        )
    if stored_root != artifact_root / pointer.artifact_id / pointer.artifact_revision_id:
        raise ControlPlaneError(
            "CONTROL_POINTER_STORAGE_MISMATCH",
            "assessment Artifact storage is not canonical",
        )
    relative = PurePosixPath(relative_path)
    if (
        relative.is_absolute()
        or not relative.parts
        or relative.parts[0] != "source"
        or ".." in relative.parts
        or "." in relative.parts
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_UNSAFE",
            "assessment materialization path is unsafe",
        )
    payload = _read_verified_source(
        stored_root / PurePosixPath(pointer.member_path),
        canonical_root=artifact_root,
        expected_sha256=pointer.sha256,
        expected_bytes=expected_bytes,
    )
    destination = workspace.joinpath(*relative.parts)
    _ensure_parent(destination.parent, workspace=workspace, group_id=worker_group_id)
    _write_exclusive(destination, payload, group_id=worker_group_id)
    return payload


def _validate_png_payload(
    payload: bytes,
    *,
    expected_width: int | None,
    expected_height: int | None,
) -> None:
    if (
        len(payload) < 24
        or payload[:8] != b"\x89PNG\r\n\x1a\n"
        or payload[12:16] != b"IHDR"
        or expected_width is None
        or expected_height is None
        or int.from_bytes(payload[16:20], "big") != expected_width
        or int.from_bytes(payload[20:24], "big") != expected_height
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_MEDIA_MISMATCH",
            "document analysis page image is not the pinned PNG",
        )


def _materialize_evidence_context(
    session: Session,
    *,
    plan: (
        ResolvedExecutionPlanV3
        | ResolvedExecutionPlanV15
        | ResolvedExecutionPlanV16
        | ResolvedExecutionPlanV17
    ),
    workspace: Path,
    artifact_root: Path,
    worker_group_id: int,
    authorized_artifact_revision_ids: frozenset[str],
) -> ResolvedEvidenceMaterials:
    """Validate both immutable Evidence Bundle members before staging either one."""

    materials = resolve_evidence_materials(
        session,
        plan=plan,
        canonical_artifact_root=artifact_root,
        authorized_artifact_revision_ids=authorized_artifact_revision_ids,
    )
    destination_root = workspace / "references" / "evidence"
    _ensure_parent(destination_root, workspace=workspace, group_id=worker_group_id)
    if plan_stages_evidence_manifest(plan):
        _write_exclusive(
            destination_root / "manifest.json",
            materials.manifest_payload,
            group_id=worker_group_id,
        )
    _write_exclusive(
        destination_root / "context.md",
        materials.context_payload,
        group_id=worker_group_id,
    )
    if materials.variation_request_payload is not None:
        assert materials.variation_source_payload is not None
        variation_root = workspace / "references" / "variation"
        _ensure_parent(variation_root, workspace=workspace, group_id=worker_group_id)
        _write_exclusive(
            variation_root / "request.json",
            materials.variation_request_payload,
            group_id=worker_group_id,
        )
        _write_exclusive(
            variation_root / "source-item.json",
            materials.variation_source_payload,
            group_id=worker_group_id,
        )
    return materials


def plan_stages_evidence_manifest(
    plan: (
        ResolvedExecutionPlanV3
        | ResolvedExecutionPlanV15
        | ResolvedExecutionPlanV16
        | ResolvedExecutionPlanV17
    ),
) -> bool:
    """Keep historical 1.9 workspaces stable; explicit-RAG successors expose IDs."""

    return isinstance(plan, ResolvedExecutionPlanV15) or (
        plan.workflow_definition_key == "generic-item-development"
        and plan.workflow_definition_version
        in {"1.10.0", "1.11.0", "1.12.0", "1.13.0", "1.14.0", "1.15.0", "1.16.0"}
    )


def resolve_textbook_review_materials(
    session: Session,
    *,
    binding: ReviewTextbookEvidence,
    canonical_artifact_root: Path,
    authorized_artifact_revision_ids: frozenset[str],
) -> ResolvedEvidenceMaterials:
    """Reopen exactly the Catalog-published textbook manifest and context."""

    publication = binding.publication
    if publication.manifest_artifact.schema_ref not in {
        "eom://schemas/knowledge/evidence-bundle-manifest/3.0",
        "eom://schemas/knowledge/evidence-bundle-manifest/4.0",
    }:
        raise ControlPlaneError(
            "CONTROL_REVIEW_TEXTBOOK_MANIFEST_INVALID",
            "textbook review manifest schema is unsupported",
        )
    for pointer in (publication.manifest_artifact, publication.context_artifact):
        if pointer.artifact_revision_id not in authorized_artifact_revision_ids:
            raise ControlPlaneError(
                "CONTROL_POINTER_PERMISSION_DENIED",
                "textbook review material is not authorized by the execution plan",
            )
    artifact_root = _canonical_root(canonical_artifact_root)
    manifest_payload = _knowledge_member_payload(
        session,
        pointer=publication.manifest_artifact,
        artifact_root=artifact_root,
        maximum_bytes=8 * 1024 * 1024,
    )
    try:
        value = json.loads(manifest_payload.decode("utf-8"))
        schema_name = (
            "evidence-bundle-manifest-v4"
            if publication.manifest_artifact.schema_ref
            == "eom://schemas/knowledge/evidence-bundle-manifest/4.0"
            else "evidence-bundle-manifest-v3"
        )
        validate_catalog_contract(schema_name, value)
        manifest = (
            EvidenceBundleManifestV4.model_validate(value)
            if schema_name.endswith("v4")
            else EvidenceBundleManifestV3.model_validate(value)
        )
        binding.verify_manifest(manifest)
    except (UnicodeError, json.JSONDecodeError, ValueError, JsonSchemaValidationError) as exc:
        raise ControlPlaneError(
            "CONTROL_REVIEW_TEXTBOOK_MANIFEST_INVALID",
            "pinned textbook review manifest is invalid",
        ) from exc
    context_payload = _knowledge_member_payload(
        session,
        pointer=publication.context_artifact,
        artifact_root=artifact_root,
        maximum_bytes=MAX_MARKDOWN_MEMBER_BYTES,
    )
    try:
        context_payload.decode("utf-8")
    except UnicodeError as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_ENCODING_INVALID", "textbook context is not UTF-8"
        ) from exc
    return ResolvedEvidenceMaterials(
        manifest=manifest,
        manifest_payload=manifest_payload,
        context_payload=context_payload,
    )


def resolve_evidence_materials(
    session: Session,
    *,
    plan: (
        ResolvedExecutionPlanV3
        | ResolvedExecutionPlanV15
        | ResolvedExecutionPlanV16
        | ResolvedExecutionPlanV17
    ),
    canonical_artifact_root: Path,
    authorized_artifact_revision_ids: frozenset[str],
) -> ResolvedEvidenceMaterials:
    """Resolve the exact plan-pinned manifest and context without materializing them."""

    artifact_root = _canonical_root(canonical_artifact_root)
    for pointer in (plan.evidence_manifest_artifact, plan.evidence_context_artifact):
        if pointer.artifact_revision_id not in authorized_artifact_revision_ids:
            raise ControlPlaneError(
                "CONTROL_POINTER_PERMISSION_DENIED", "Evidence Bundle material is not authorized"
            )
    manifest_payload = _knowledge_member_payload(
        session,
        pointer=plan.evidence_manifest_artifact,
        artifact_root=artifact_root,
        maximum_bytes=2 * 1024 * 1024,
    )
    try:
        manifest_value = json.loads(manifest_payload.decode("utf-8"))
        if not isinstance(manifest_value, dict):
            raise ValueError("manifest root is not an object")
        manifest_schema_ref = plan.evidence_manifest_artifact.schema_ref
        manifest: (
            EvidenceBundleManifestV2
            | EvidenceBundleManifestV3
            | EvidenceBundleManifestV4
            | EvidenceBundleManifestV5
        )
        if manifest_schema_ref == "eom://schemas/knowledge/evidence-bundle-manifest/5.0":
            validate_catalog_contract("evidence-bundle-manifest-v5", manifest_value)
            manifest = EvidenceBundleManifestV5.model_validate(manifest_value)
        elif manifest_schema_ref == "eom://schemas/knowledge/evidence-bundle-manifest/4.0":
            validate_catalog_contract("evidence-bundle-manifest-v4", manifest_value)
            manifest = EvidenceBundleManifestV4.model_validate(manifest_value)
        elif manifest_schema_ref == "eom://schemas/knowledge/evidence-bundle-manifest/3.0":
            validate_catalog_contract("evidence-bundle-manifest-v3", manifest_value)
            manifest = EvidenceBundleManifestV3.model_validate(manifest_value)
        else:
            validate_catalog_contract("evidence-bundle-manifest-v2", manifest_value)
            manifest = EvidenceBundleManifestV2.model_validate(manifest_value)
    except (UnicodeError, json.JSONDecodeError, ValueError, JsonSchemaValidationError) as exc:
        raise ControlPlaneError(
            "CONTROL_EVIDENCE_MANIFEST_INVALID", "Evidence Bundle manifest is invalid"
        ) from exc
    if (
        manifest.evidence_bundle_id != plan.evidence_bundle_id
        or manifest.evidence_bundle_revision_id != plan.evidence_bundle_revision_id
        or manifest.retrieval_request_id != plan.retrieval_request_id
        or manifest.retrieval_request_sha256 != plan.retrieval_request_sha256
        or manifest.graph_snapshot != plan.graph_snapshot
        or manifest.access_policy_revision_id != plan.access_policy_revision_id
        or manifest.access_policy_sha256 != plan.access_policy_sha256
        or manifest.requester_permissions_sha256 != plan.requester_permissions_sha256
        or manifest.materials.context_markdown != plan.evidence_context_artifact
        or manifest.manifest_sha256 != plan.evidence_manifest_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_EVIDENCE_POINTER_MISMATCH", "Evidence Bundle manifest differs from plan"
        )
    context_payload = _knowledge_member_payload(
        session,
        pointer=plan.evidence_context_artifact,
        artifact_root=artifact_root,
        maximum_bytes=MAX_MARKDOWN_MEMBER_BYTES,
    )
    try:
        context_payload.decode("utf-8")
    except UnicodeError as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_ENCODING_INVALID", "Evidence context is not UTF-8"
        ) from exc
    variation_request_payload: bytes | None = None
    variation_source_payload: bytes | None = None
    if isinstance(plan, ResolvedExecutionPlanV16 | ResolvedExecutionPlanV17) and isinstance(
        plan.retrieval_requirement, EducationalRetrievalRequirementV2
    ):
        target_revision_id = plan.retrieval_requirement.past_exam_variation.source_item_revision_id
        matching_sources = {
            entry.source.artifact_member
            for entry in manifest.entries
            if isinstance(entry.source, ApprovedItemKnowledgeSourceV2)
            and entry.source.source_class == "PAST_EXAM"
            and entry.source.item_revision_id == target_revision_id
        }
        if len(matching_sources) != 1:
            raise ControlPlaneError(
                "CONTROL_VARIATION_SOURCE_MISSING",
                "Evidence Bundle does not contain the exact past-exam source Item Revision",
            )
        source = next(iter(matching_sources))
        if (
            source.materialized_path != "source/item-content.json"
            or source.logical_name != "item-content.json"
            or source.media_type != "application/json"
        ):
            raise ControlPlaneError(
                "CONTROL_VARIATION_SOURCE_INVALID",
                "past-exam variation source pointer is incompatible",
            )
        source_pointer = source
        variation_source_payload = _knowledge_member_payload(
            session,
            pointer=source_pointer,
            artifact_root=artifact_root,
            maximum_bytes=2 * 1024 * 1024,
        )
        try:
            source_value = json.loads(variation_source_payload.decode("utf-8"))
            if not isinstance(source_value, dict):
                raise ValueError("source Item root is not an object")
            source_schema = source_pointer.schema_ref
            if source_schema is None:
                raise ValueError("source Item schema is missing")
            if source_schema.endswith("assessment-item-content/3.0") or source_schema.endswith(
                "assessment-item-content-v3"
            ):
                validate_catalog_contract("assessment-item-content-v3", source_value)
                AssessmentItemContentV3.model_validate(source_value)
            elif source_schema.endswith("assessment-item-content/2.0") or source_schema.endswith(
                "assessment-item-content-v2"
            ):
                validate_catalog_contract("assessment-item-content-v2", source_value)
                AssessmentItemContentV2.model_validate(source_value)
            else:
                validate_catalog_contract("assessment-item-content", source_value)
                AssessmentItemContent.model_validate(source_value)
        except (UnicodeError, json.JSONDecodeError, ValueError, JsonSchemaValidationError) as exc:
            raise ControlPlaneError(
                "CONTROL_VARIATION_SOURCE_INVALID",
                "past-exam variation source Item content is invalid",
            ) from exc
        variation_request_payload = (
            canonical_json_bytes(plan.retrieval_requirement.past_exam_variation) + b"\n"
        )
    return ResolvedEvidenceMaterials(
        manifest=manifest,
        manifest_payload=manifest_payload,
        context_payload=context_payload,
        variation_request_payload=variation_request_payload,
        variation_source_payload=variation_source_payload,
    )


def _knowledge_member_payload(
    session: Session,
    *,
    pointer: KnowledgeArtifactMemberPointer | KnowledgeAnalysisSourceArtifactMemberV2,
    artifact_root: Path,
    maximum_bytes: int,
) -> bytes:
    logical = session.get(ArtifactRecord, pointer.artifact_id)
    revision = session.get(ArtifactRevisionRecord, pointer.artifact_revision_id)
    if (
        logical is None
        or revision is None
        or not logical.approved
        or not revision.approved
        or revision.logical_artifact_id != pointer.artifact_id
        or revision.content_hash != pointer.sha256
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_REVISION_INVALID", "Evidence Artifact pointer is stale"
        )
    stored_root = Path(revision.nas_path)
    expected_root = artifact_root / pointer.artifact_id / pointer.artifact_revision_id
    if stored_root != expected_root:
        raise ControlPlaneError(
            "CONTROL_POINTER_STORAGE_MISMATCH", "Evidence Artifact storage is not canonical"
        )
    entry = _manifest_entry(revision.manifest, pointer.member_path)
    expected_bytes = entry.get("bytes")
    if (
        entry.get("sha256") != pointer.sha256
        or entry.get("media_type") != pointer.media_type
        or entry.get("schema_ref") != pointer.schema_ref
        or not isinstance(expected_bytes, int)
        or not 0 < expected_bytes <= maximum_bytes
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_MANIFEST_MISMATCH", "Evidence member manifest differs"
        )
    return _read_verified_source(
        stored_root / PurePosixPath(pointer.member_path),
        canonical_root=artifact_root,
        expected_sha256=pointer.sha256,
        expected_bytes=expected_bytes,
    )


def _canonical_root(path: Path) -> Path:
    try:
        metadata = path.lstat()
        if (
            path.is_symlink()
            or not stat.S_ISDIR(metadata.st_mode)
            or not path.is_absolute()
            or path.resolve(strict=True) != path
        ):
            raise ValueError("artifact root is unsafe")
    except (OSError, ValueError) as exc:
        raise ControlPlaneError(
            "CONTROL_ARTIFACT_ROOT_UNAVAILABLE", "canonical artifact root is unavailable"
        ) from exc
    return path


def _read_verified_source(
    path: Path,
    *,
    canonical_root: Path,
    expected_sha256: str,
    expected_bytes: int,
) -> bytes:
    try:
        relative = path.relative_to(canonical_root)
        current = canonical_root
        for component in relative.parts[:-1]:
            current = current / component
            metadata = current.lstat()
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                raise ValueError("artifact parent is unsafe")
        descriptor = os.open(
            path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_nlink != 1
                or metadata.st_size != expected_bytes
            ):
                raise ValueError("artifact member metadata differs")
            digest = hashlib.sha256()
            chunks: list[bytes] = []
            while chunk := os.read(descriptor, COPY_BUFFER_BYTES):
                digest.update(chunk)
                chunks.append(chunk)
            payload = b"".join(chunks)
        finally:
            os.close(descriptor)
    except (OSError, ValueError) as exc:
        raise ControlPlaneError(
            "CONTROL_POINTER_FILE_INVALID", "artifact member is unsafe or unreadable"
        ) from exc
    if "sha256:" + digest.hexdigest() != expected_sha256:
        raise ControlPlaneError("CONTROL_POINTER_HASH_MISMATCH", "artifact member hash differs")
    return payload


def _ensure_parent(path: Path, *, workspace: Path, group_id: int) -> None:
    try:
        relative = path.relative_to(workspace)
    except ValueError as exc:
        raise ControlPlaneError("CONTROL_POINTER_UNSAFE", "materialized parent escaped") from exc
    current = workspace
    for component in relative.parts:
        current = current / component
        if current.exists() or current.is_symlink():
            _require_directory(current, group_id=group_id, mode=MATERIALIZED_DIRECTORY_MODE)
            continue
        current.mkdir(mode=MATERIALIZED_DIRECTORY_MODE)
        os.chown(current, -1, group_id)
        current.chmod(MATERIALIZED_DIRECTORY_MODE)
        _require_directory(current, group_id=group_id, mode=MATERIALIZED_DIRECTORY_MODE)


def _require_directory(path: Path, *, group_id: int, mode: int) -> None:
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise ControlPlaneError(
            "CONTROL_WORKSPACE_INVALID", "workspace directory is unavailable"
        ) from exc
    if (
        path.is_symlink()
        or not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_gid != group_id
        or stat.S_IMODE(metadata.st_mode) != mode
    ):
        raise ControlPlaneError("CONTROL_WORKSPACE_INVALID", "workspace directory is unsafe")


def _write_exclusive(path: Path, payload: bytes, *, group_id: int) -> None:
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        descriptor = os.open(path, flags, MATERIALIZED_FILE_MODE)
        try:
            offset = 0
            while offset < len(payload):
                offset += os.write(descriptor, payload[offset:])
            os.fchown(descriptor, -1, group_id)
            os.fchmod(descriptor, MATERIALIZED_FILE_MODE)
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_gid != group_id
                or stat.S_IMODE(metadata.st_mode) != MATERIALIZED_FILE_MODE
                or metadata.st_size != len(payload)
            ):
                raise ValueError("materialized file metadata differs")
        finally:
            os.close(descriptor)
    except (OSError, ValueError) as exc:
        raise ControlPlaneError(
            "CONTROL_MATERIALIZATION_FAILED", "job-local materialization failed"
        ) from exc


def _admitted_document_review_contract(
    plan: (
        ResolvedExecutionPlanV13
        | ResolvedExecutionPlanV25
        | ResolvedExecutionPlanV14
        | ResolvedExecutionPlanV26
    ),
) -> bytes:
    """Bind shared role instructions to the exact admitted predecessor contract."""

    if isinstance(plan, ResolvedExecutionPlanV26):
        return (
            b"\n## Actual admitted textbook-grounded paired-review contract\n\n"
            b"Review QUESTION and SOLUTION together under workflow-role/1.32.0, "
            b"pdf-document-review-result@6.0. Read every staged page and "
            b"references/evidence/manifest.json and context.md. Use exact TEXTBOOK "
            b"evidence IDs and anchors for scientific accuracy and curriculum scope, "
            b"and record the examined source in textbook_usage and evidence_usage. "
            b"Cite a non-empty science conclusion path and keep its exact source binding. "
            b"Textbook evidence does not replace missing past-exam solution or originality "
            b"evidence: mark those checks INSUFFICIENT and set NEEDS_HUMAN_DECISION. "
            b"Do not invent supporting evidence or modify source documents. "
            b"worker-input.json and worker-result.schema.json are the exact contract. "
            b"Return only the permitted JSON.\n"
        )
    if isinstance(plan, ResolvedExecutionPlanV25):
        admitted = single_document_review_contract_for_definition(plan.workflow_definition_version)
        coverage = (
            b"For each check, report the pages actually examined; together the ten page "
            b"lists must cover every assigned page. Inspect the rendered pages "
            b"in source/document in order. "
            if admitted.protocol_version == "workflow-role/1.44.0"
            else b""
        )
        return (
            b"\n## Actual admitted textbook-grounded document-review contract\n\n"
            b"This is SINGLE-DOCUMENT review: PDF_DOCUMENT_REVIEW_REQUEST, "
            + f"{admitted.protocol_version}, {admitted.result_schema}. ".encode()
            + coverage
            + b"Read every staged page and references/evidence/manifest.json plus context.md. "
            b"The manifest must contain exact TEXTBOOK grounding evidence IDs and anchors. "
            b"Check scientific accuracy and curriculum scope against that textbook evidence; "
            b"cite the exact evidence IDs, anchors and scalar conclusion paths in textbook_usage. "
            b"When the textbook does not support a conclusion, mark the axis INSUFFICIENT rather "
            b"than claiming verification. Do not treat optional past-exam or model memory as a "
            b"substitute. Include all ten verification axes, with target IDs and anchors sorted "
            b"as required by worker-result.schema.json. Set review_status to "
            b"NEEDS_HUMAN_DECISION if any target is FAILED or INSUFFICIENT, or any candidate "
            b"is UNCERTAIN; otherwise COMPLETE. Do not modify the PDF. "
            b"worker-input.json and worker-result.schema.json are the exact contract. "
            b"Return only the permitted JSON.\n"
        )
    if isinstance(plan, ResolvedExecutionPlanV13):
        admitted = single_document_review_contract_for_definition(plan.workflow_definition_version)
        contract = (
            "This is SINGLE-DOCUMENT review: PDF_DOCUMENT_REVIEW_REQUEST, "
            f"{admitted.protocol_version}, {admitted.result_schema}. "
            "Read every page of source/document and the exact preset and additional guidance "
            "in worker-input.json. Do not require a separate QUESTION/SOLUTION pair, "
            "document_role, cross_document_checks, item_reviews, or evidence_usage fields. "
            "Before submitting JSON, sort verification_targets by target_id and "
            "candidate_findings by candidate_id, with no duplicate IDs. Sort every target's "
            "page_numbers in ascending numeric order with no duplicates. In every target, "
            "candidate and finding, sort anchors by anchor_id in lexicographic ascending "
            "order, not page or region order, with no duplicate anchor IDs. Keep each "
            "anchor's location and content attached to its ID. Emit findings only for "
            "CONFIRMED candidates, exactly once each in candidate_id order, with contiguous "
            "ordinals starting at 1 and unique finding IDs. Each finding must preserve its "
            "candidate's exact ordered anchors, finding_code, category, severity and title. "
        )
        if admitted.result_schema in {
            "pdf-document-review-result@4.0",
            "pdf-document-review-result@5.0",
        }:
            contract += (
                "Include each of the ten verification axes exactly once. Set review_status "
                "to NEEDS_HUMAN_DECISION if any target is FAILED or INSUFFICIENT, or any "
                "candidate is UNCERTAIN; otherwise set it to COMPLETE. Confirmed findings "
                "remain findings and must not be demoted to force a status. Do not mark "
                "unverified targets VERIFIED just to complete the review. "
            )
        else:
            contract += (
                "For this legacy V1 contract only, review_status is NEEDS_HUMAN_DECISION if "
                "any candidate is UNCERTAIN; otherwise it is COMPLETE. COMPLETE here records "
                "review execution, not scientific correctness or publication approval. "
                "Preserve each target's actual FAILED/INSUFFICIENT status and confirmed findings. "
            )
    else:
        contract = (
            "This is predecessor PAIRED review: workflow-role/1.26.0, "
            "pdf-document-review-result@2.0. Read every supplied QUESTION and SOLUTION page "
            "and perform the required cross-document checks. Do not require V3 item_reviews "
            "or evidence_usage fields. "
        )
    return (
        "\n## Actual admitted document-review contract\n\n"
        + contract
        + "worker-input.json and worker-result.schema.json define the exact input and output "
        "for this job and take precedence over incompatible newer role requirements. "
        "No Graph evidence files are staged or authorized by this plan. Do not look for "
        "references/evidence, invent citations, or claim a Graph-grounded validation receipt. "
        "Apply all applicable scientific, editorial, typography, and preset checks to the "
        "supplied document(s); mark unverifiable conclusions as insufficient. Preserve all "
        "platform safety rules. Return only the JSON allowed by worker-result.schema.json.\n"
    ).encode("utf-8")


def _agents_document(instruction_docs: list[tuple[str, str, bytes]]) -> bytes:
    sections = [
        b"# EOM Job Instructions\n\n",
        b"This file is a deterministic job-local view of pinned instruction revisions.\n",
    ]
    for layer, relative_path, payload in instruction_docs:
        sections.extend(
            (
                f"\n## {layer}: {relative_path}\n\n".encode(),
                payload.rstrip(b"\n"),
                b"\n",
            )
        )
    return b"".join(sections)


def _require_total_size(value: int, *, analysis: bool) -> None:
    limit = MAX_ANALYSIS_MATERIALIZED_BYTES if analysis else MAX_MATERIALIZED_BYTES
    if value > limit:
        raise ControlPlaneError(
            "CONTROL_MATERIALIZATION_TOO_LARGE", "job-local materialization exceeds size limit"
        )
