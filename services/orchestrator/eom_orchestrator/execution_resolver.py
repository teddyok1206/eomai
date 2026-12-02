"""Deterministic released-preset resolution into one immutable execution plan."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from eom_catalog_contracts import (
    EducationalDocumentKnowledgeSourceV3,
    EducationalDocumentKnowledgeSourceV4,
    EducationalRetrievalRequirement,
    EducationalRetrievalRequirementV2,
    EducationalRetrievalRequirementV3,
    EvidenceBundlePublicationResultV2,
    EvidenceBundlePublicationResultV3,
    EvidenceBundlePublicationResultV4,
    EvidenceBundlePublicationResultV5,
    ExternalItemLearningWorkInput,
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
    LegacyItemEditorialCompatibilityRequest,
    LegacyItemExtractionRequest,
    ReviewTextbookEvidence,
)
from eom_catalog_contracts.material_knowledge_analysis import KnowledgeAnalysisRequestV12
from eom_catalog_contracts.office_item_learning import OfficeItemLearningWorkInput
from eom_identifiers import content_sha256, new_execution_plan_id
from eom_workflow.control_plane import (
    ExecutionPresetRevision,
    ExecutionPresetRevisionV2,
    RegisteredVariationPlanInput,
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
    ResolvedExecutionPlanV34,
    ResolvedExecutionPlanV35,
    ResolvedExecutionPlanV43,
    ResolvedStepExecution,
    ResolvedStepExecutionV3,
    ResolvedStepExecutionV12,
    WorkerRole,
    parse_creative_learning_execution_plan,
    registered_variation_preset_key,
)
from eom_workflow.control_schemas import validate_control_contract
from eom_workflow.creative_learning_profile import (
    creative_learning_profile_for_preset,
    creative_learning_profile_for_protocol,
)
from eom_workflow.document_review import (
    PairedDocumentReviewRequest,
    PairedDocumentReviewRequestV2,
    PdfDocumentReviewRequest,
    PdfDocumentReviewRequestV2,
)
from eom_workflow.item_production_settings import SETTINGS_DEFINITION_KEY, SETTINGS_ROLE_PROTOCOL
from eom_workflow.models import CustomerSupportCase, ExpectedWorkflowResolution
from eom_workflow.public_similarity_control import (
    PreparedPublicSimilarityPlan,
    SupportedPublicSimilarityExecutionPlan,
    bind_public_similarity_execution_plan,
    validate_public_similarity_plan_context,
)
from eom_workflow.shared_model_execution_plans import (
    SharedCustomerSupportPlan,
    SharedPairedReviewPlan,
    SharedSingleReviewPlan,
)
from eom_workflow.similarity_control import (
    POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS,
    PreparedSimilarityPlan,
    SupportedSimilarityExecutionPlan,
    bind_authoring_similarity_execution_plan,
    bind_similarity_execution_plan,
    parse_post_registration_grounded_plan,
    validate_similarity_plan_context,
)
from eom_workflow.single_document_review_contract import (
    EXTENDED_SINGLE_DOCUMENT_REVIEW,
    single_document_review_contract_for_definition,
)
from jsonschema import ValidationError as JsonSchemaValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from eom_orchestrator.control_models import (
    ExecutionPresetRecord,
    ExecutionPresetRevisionRecord,
    ResolvedExecutionPlanRecord,
    ResolvedExecutionPlanStepRecord,
)
from eom_orchestrator.control_service import (
    ControlPlaneError,
    ResolvedPlanDependencyEvidence,
    compute_control_document_hash,
    record_knowledge_backed_execution_plan,
    record_resolved_execution_plan,
)
from eom_orchestrator.preset_model_selection import uses_shared_ordinary_slots

RESOLVER_VERSION = "1.0.0"
KNOWLEDGE_BACKED_RESOLVER_VERSION = "3.0.0"
GRAPH_REVIEW_RESOLVER_VERSION = "4.0.0"
VERIFICATION_PLANNED_REVIEW_RESOLVER_VERSION = "5.0.0"
PAST_EXAM_VARIATION_RESOLVER_VERSION = "16.0.0"
NATURAL_PRESENTATION_RESOLVER_VERSION = "17.0.0"
UNGROUNDED_REVIEW_RESOLVER_VERSION = "18.0.0"
POST_REGISTRATION_GROUNDED_RESOLVER_VERSION = "19.0.0"
POST_REGISTRATION_UNGROUNDED_RESOLVER_VERSION = "20.0.0"


@dataclass(frozen=True)
class ExecutionStepRequirement:
    """Workflow-owned step identity and role, in deterministic execution-plan order."""

    step_key: str
    role: WorkerRole


def lock_current_execution_preset(
    session: Session,
    *,
    preset_key: str,
    workflow_role_schema_version: str,
) -> ExecutionPresetRevision:
    """Select the standard current pin and hold it stable through workflow admission."""
    return _current_execution_preset(
        session,
        preset_key=preset_key,
        workflow_role_schema_version=workflow_role_schema_version,
        lock=True,
    )


def read_current_execution_preset(
    session: Session,
    *,
    preset_key: str,
    workflow_role_schema_version: str,
) -> ExecutionPresetRevision:
    """Pin the released value at this read without granting a source owner preset-update rights."""
    return _current_execution_preset(
        session,
        preset_key=preset_key,
        workflow_role_schema_version=workflow_role_schema_version,
        lock=False,
    )


def _current_execution_preset(
    session: Session,
    *,
    preset_key: str,
    workflow_role_schema_version: str,
    lock: bool,
) -> ExecutionPresetRevision:
    query = (
        select(ExecutionPresetRecord)
        .where(ExecutionPresetRecord.preset_key == preset_key)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update()

    logical = session.scalar(query)
    if logical is None or logical.state != "ACTIVE" or logical.current_revision_id is None:
        raise ControlPlaneError(
            "CONTROL_PRESET_NOT_PUBLISHED", "execution preset has no published revision"
        )
    revision = session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
    if (
        revision is None
        or revision.preset_id != logical.preset_id
        or revision.state != "RELEASED"
        or workflow_role_schema_version not in revision.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID", "published execution preset is stale"
        )
    try:
        preset = ExecutionPresetRevision.model_validate(revision.canonical_document)
    except ValueError as exc:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "standard request requires a V1 preset"
        ) from exc
    if (
        preset.preset_id != logical.preset_id
        or preset.preset_revision_id != logical.current_revision_id
        or preset.content_sha256 != revision.content_sha256
        or preset.content_sha256
        != compute_control_document_hash(revision.canonical_document, "content_sha256")
        or preset.state != "RELEASED"
        or workflow_role_schema_version not in preset.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID", "published preset document differs from its record"
        )
    return preset


def current_knowledge_backed_preset(
    session: Session,
    *,
    preset_key: str,
    workflow_role_schema_version: str,
) -> ExecutionPresetRevisionV2:
    """Resolve one published V2 preset before Catalog evidence creation."""

    logical = session.scalar(
        select(ExecutionPresetRecord).where(ExecutionPresetRecord.preset_key == preset_key)
    )
    revision = (
        session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
        if logical is not None and logical.current_revision_id is not None
        else None
    )
    if (
        logical is None
        or logical.state != "ACTIVE"
        or revision is None
        or revision.preset_id != logical.preset_id
        or revision.state != "RELEASED"
        or workflow_role_schema_version not in revision.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_NOT_PUBLISHED", "knowledge-backed preset is not published"
        )
    try:
        return ExecutionPresetRevisionV2.model_validate(revision.canonical_document)
    except ValueError as exc:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "knowledge-backed request requires a V2 preset"
        ) from exc


def pinned_knowledge_backed_preset(
    session: Session,
    *,
    preset_id: str,
    preset_revision_id: str,
    preset_key: str,
    preset_content_sha256: str,
    workflow_role_schema_version: str,
) -> ExecutionPresetRevisionV2:
    """Resolve one exact released V2 preset without consulting its mutable current pointer."""

    logical = session.get(ExecutionPresetRecord, preset_id)
    revision = session.get(ExecutionPresetRevisionRecord, preset_revision_id)
    if (
        logical is None
        or logical.preset_key != preset_key
        or logical.state != "ACTIVE"
        or revision is None
        or revision.preset_id != logical.preset_id
        or revision.state != "RELEASED"
        or revision.content_sha256 != preset_content_sha256
        or workflow_role_schema_version not in revision.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID", "expected knowledge-backed preset is stale"
        )
    try:
        resolved = ExecutionPresetRevisionV2.model_validate(revision.canonical_document)
    except ValueError as exc:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "knowledge-backed request requires a V2 preset"
        ) from exc
    if (
        resolved.preset_id != preset_id
        or resolved.preset_revision_id != preset_revision_id
        or resolved.content_sha256 != preset_content_sha256
        or resolved.state != "RELEASED"
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID", "expected preset document differs from its record"
        )
    return resolved


def validate_educational_retrieval_policy(
    preset: ExecutionPresetRevisionV2,
    requirement: EducationalRetrievalRequirementV2 | EducationalRetrievalRequirement,
) -> None:
    """Fail before Catalog or workflow creation when educational intent exceeds preset bounds."""

    policy = preset.retrieval_policy
    if (
        requirement.corpus_key not in policy.allowed_corpus_keys
        or requirement.query_kind not in policy.allowed_query_kinds
        or not set(requirement.source_classes).issubset(policy.allowed_source_classes)
    ):
        raise ControlPlaneError(
            "CONTROL_RETRIEVAL_POLICY_DENIED", "educational retrieval exceeds preset policy"
        )


def resolve_knowledge_backed_execution_plan(
    session: Session,
    *,
    preset_revision_id: str,
    requirement: EducationalRetrievalRequirementV2 | EducationalRetrievalRequirement,
    evidence: (
        EvidenceBundlePublicationResultV2
        | EvidenceBundlePublicationResultV3
        | EvidenceBundlePublicationResultV4
        | EvidenceBundlePublicationResultV5
    ),
    dependencies: ResolvedPlanDependencyEvidence,
    steps: tuple[ExecutionStepRequirement, ...],
    resolved_at: datetime | None = None,
    similarity: PreparedSimilarityPlan | PreparedPublicSimilarityPlan | None = None,
    registered_variation: RegisteredVariationPlanInput | None = None,
) -> (
    ResolvedExecutionPlanV3
    | ResolvedExecutionPlanV16
    | ResolvedExecutionPlanV17
    | ResolvedExecutionPlanV19
):
    """Pin an exact preset and Catalog-produced Evidence Bundle to one fresh workflow."""

    if not steps:
        raise ControlPlaneError("CONTROL_PLAN_STEPS_MISSING", "execution plan has no steps")
    if registered_variation is not None and (
        similarity is not None
        or not isinstance(requirement, EducationalRetrievalRequirement)
        or dependencies.workflow_definition_version != "1.16.0"
        or "TEXTBOOK" not in requirement.source_classes
    ):
        raise ControlPlaneError(
            "CONTROL_VARIATION_PROTOCOL_MISMATCH",
            "registered variation requires ordinary textbook-grounded 1.16 authoring",
        )
    if similarity is not None:
        try:
            if not isinstance(similarity, PreparedSimilarityPlan | PreparedPublicSimilarityPlan):
                raise ValueError("SIMILARITY_PLAN_PREPARATION_INVALID")
            similarity.__post_init__()
        except (ValueError, TypeError, JsonSchemaValidationError):
            raise ControlPlaneError(
                "CONTROL_SIMILARITY_CONTEXT_INVALID", "similarity preparation is invalid"
            ) from None
    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == dependencies.workflow_id
        )
    )
    if existing is not None:
        try:
            if (
                existing.canonical_document.get("schema_version")
                in POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS
            ):
                replay = parse_post_registration_grounded_plan(existing.canonical_document)
                prior_variation = (
                    replay.registered_variation
                    if isinstance(replay, ResolvedExecutionPlanV43)
                    else None
                )
                if prior_variation != registered_variation:
                    raise ControlPlaneError(
                        "CONTROL_PLAN_CONFLICT",
                        "existing plan pins another registered variation",
                    )
                if isinstance(replay, ResolvedExecutionPlanV43) and (
                    replay.plan_id != existing.plan_id
                    or replay.workflow_id != existing.workflow_id
                    or replay.workflow_id != dependencies.workflow_id
                    or replay.plan_sha256 != existing.plan_sha256
                    or replay.preset_revision_id != preset_revision_id
                    or replay.retrieval_requirement != requirement
                    or replay.evidence_bundle_revision_id != evidence.evidence_bundle_revision_id
                ):
                    raise ControlPlaneError(
                        "CONTROL_PLAN_CONFLICT", "registered variation replay differs from its plan"
                    )
                if isinstance(
                    replay,
                    SupportedSimilarityExecutionPlan | SupportedPublicSimilarityExecutionPlan,
                ):
                    if (
                        replay.plan_id != existing.plan_id
                        or replay.workflow_id != existing.workflow_id
                        or replay.workflow_id != dependencies.workflow_id
                        or replay.plan_sha256 != existing.plan_sha256
                    ):
                        raise ValueError("stored similarity plan identity is stale")
                    if similarity is not None:
                        if replay.similarity_delivery != similarity.delivery:
                            raise ControlPlaneError(
                                "CONTROL_PLAN_CONFLICT",
                                "existing plan pins another reference context",
                            )
                        if isinstance(replay, SupportedPublicSimilarityExecutionPlan):
                            if not isinstance(similarity, PreparedPublicSimilarityPlan):
                                raise ControlPlaneError(
                                    "CONTROL_PLAN_CONFLICT",
                                    "stored plan uses public reference materials",
                                )
                            validate_public_similarity_plan_context(replay, similarity.context)
                        else:
                            if not isinstance(similarity, PreparedSimilarityPlan):
                                raise ControlPlaneError(
                                    "CONTROL_PLAN_CONFLICT",
                                    "stored plan uses legacy reference materials",
                                )
                            validate_similarity_plan_context(replay, similarity.context)
                elif similarity is not None:
                    raise ControlPlaneError(
                        "CONTROL_PLAN_CONFLICT",
                        "existing plan cannot acquire a new reference context",
                    )
                return replay
            if similarity is not None or registered_variation is not None:
                raise ControlPlaneError(
                    "CONTROL_PLAN_CONFLICT", "existing plan cannot acquire a new reference context"
                )
            if existing.canonical_document.get("schema_version") == "resolved-execution-plan/17.0":
                return ResolvedExecutionPlanV17.model_validate(existing.canonical_document)
            if existing.canonical_document.get("schema_version") == "resolved-execution-plan/16.0":
                return ResolvedExecutionPlanV16.model_validate(existing.canonical_document)
            if existing.canonical_document.get("schema_version") == "resolved-execution-plan/12.0":
                return ResolvedExecutionPlanV12.model_validate(existing.canonical_document)
            if existing.canonical_document.get("schema_version") == "resolved-execution-plan/11.0":
                return ResolvedExecutionPlanV11.model_validate(existing.canonical_document)
            return ResolvedExecutionPlanV3.model_validate(existing.canonical_document)
        except ValueError as exc:
            raise ControlPlaneError(
                "CONTROL_PLAN_INVALID", "stored knowledge-backed execution plan is invalid"
            ) from exc
    preset_record = session.get(ExecutionPresetRevisionRecord, preset_revision_id)
    if preset_record is None or preset_record.state != "RELEASED":
        raise ControlPlaneError("CONTROL_PRESET_POINTER_INVALID", "pinned preset is stale")
    try:
        preset = ExecutionPresetRevisionV2.model_validate(preset_record.canonical_document)
    except ValueError as exc:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "knowledge-backed request requires a V2 preset"
        ) from exc
    validate_educational_retrieval_policy(preset, requirement)
    if registered_variation is not None:
        logical_preset = session.get(ExecutionPresetRecord, preset.preset_id)
        if logical_preset is None or logical_preset.preset_key != registered_variation_preset_key(
            registered_variation.level
        ):
            raise ControlPlaneError(
                "CONTROL_VARIATION_PRESET_MISMATCH", "variation level differs from its preset"
            )
    variation_successor = isinstance(requirement, EducationalRetrievalRequirementV2)
    textbook_variation = isinstance(requirement, EducationalRetrievalRequirementV3)
    post_registration_successor = dependencies.workflow_definition_version == "1.16.0"
    if textbook_variation and not post_registration_successor:
        raise ControlPlaneError(
            "CONTROL_VARIATION_PROTOCOL_MISMATCH",
            "textbook-grounded variation requires workflow definition 1.16",
        )
    natural_presentation_successor = dependencies.workflow_definition_version in {
        "1.15.0",
        "1.16.0",
    }
    if (dependencies.workflow_definition_version == "1.14.0") != (
        variation_successor and not natural_presentation_successor
    ) or (
        variation_successor
        and dependencies.workflow_definition_version not in {"1.14.0", "1.15.0", "1.16.0"}
    ):
        raise ControlPlaneError(
            "CONTROL_VARIATION_PROTOCOL_MISMATCH",
            "past-exam variation requires workflow definition 1.14-1.16 "
            "and retrieval requirement V2",
        )
    verification_review_successor = dependencies.workflow_definition_version in {
        "1.13.0",
        "1.14.0",
        "1.15.0",
        "1.16.0",
    }
    verification_role_successor = (
        dependencies.workflow_role_schema_version == "workflow-role/1.24.0"
    )
    graph_review_successor = dependencies.workflow_definition_version in {"1.11.0", "1.12.0"}
    role_is_successor = dependencies.workflow_role_schema_version == "workflow-role/1.23.0"
    evidence_is_successor = isinstance(evidence, EvidenceBundlePublicationResultV5)
    verification_inputs = (
        verification_review_successor
        and verification_role_successor
        and evidence_is_successor
        and evidence.manifest_artifact.schema_ref
        == "eom://schemas/knowledge/evidence-bundle-manifest/5.0"
    )
    graph_inputs = (
        graph_review_successor
        and role_is_successor
        and evidence_is_successor
        and evidence.manifest_artifact.schema_ref
        == "eom://schemas/knowledge/evidence-bundle-manifest/5.0"
    )
    if (verification_review_successor or verification_role_successor) and not verification_inputs:
        raise ControlPlaneError(
            "CONTROL_GRAPH_REVIEW_PROTOCOL_MISMATCH",
            "verification review requires workflow 1.13, role 1.24, and Evidence Bundle V5",
        )
    if (
        not verification_inputs
        and not graph_inputs
        and (graph_review_successor or role_is_successor or evidence_is_successor)
    ):
        raise ControlPlaneError(
            "CONTROL_GRAPH_REVIEW_PROTOCOL_MISMATCH",
            "graph-review successor requires workflow 1.11/1.12, role 1.23, and Evidence Bundle V5",
        )
    policy = preset.retrieval_policy
    if (
        evidence.access_policy_revision_id != policy.access_policy_revision_id
        or evidence.access_policy_sha256 != policy.access_policy_sha256
        or dependencies.graph_snapshot_revision_id
        != evidence.graph_snapshot.graph_snapshot_revision_id
        or dependencies.evidence_bundle_revision_id != evidence.evidence_bundle_revision_id
    ):
        raise ControlPlaneError(
            "CONTROL_PLAN_DEPENDENCY_MISMATCH", "Evidence Bundle pointer differs from policy"
        )
    policies = {item.role: item for item in preset.role_policies}
    resolved_steps: list[ResolvedStepExecutionV3 | ResolvedStepExecutionV12] = []
    seen_keys: set[str] = set()
    for required in steps:
        if required.step_key in seen_keys:
            raise ControlPlaneError("CONTROL_PLAN_STEP_DUPLICATE", "execution step is duplicated")
        seen_keys.add(required.step_key)
        role_policy = policies.get(required.role)
        if role_policy is None:
            raise ControlPlaneError(
                "CONTROL_PRESET_ROLE_MISSING", "execution preset lacks a required role"
            )
        candidates = role_policy.model_candidates
        if verification_inputs:
            expected_count = 2 if required.role == WorkerRole.REVIEW else 1
            if len(candidates) != expected_count:
                raise ControlPlaneError(
                    "CONTROL_PRESET_POLICY_INVALID",
                    "verification review preset candidate cardinality differs",
                )
        candidate = candidates[0]
        step_values: dict[str, object] = {
            "step_key": required.step_key,
            "role": required.role,
            "model": candidate.model,
            "reasoning_effort": candidate.reasoning_effort,
            "instruction_bundle": role_policy.instruction_bundle,
            "reference_bundle": role_policy.reference_bundle,
            "worker_pool_key": role_policy.worker_pool_key,
            "timeout_seconds": role_policy.timeout_seconds,
            "sandbox": role_policy.sandbox,
            "network": role_policy.network,
            "general_knowledge_mode": (
                "DENIED" if preset.general_knowledge_policy == "DENY" else "ALLOWED_WITH_PROVENANCE"
            ),
            "evidence_access": role_policy.evidence_access,
        }
        if verification_inputs:
            step_values["escalation_candidate"] = (
                candidates[1].model_dump(mode="json")
                if required.role == WorkerRole.REVIEW
                else None
            )
            resolved_steps.append(ResolvedStepExecutionV12.model_validate(step_values))
        else:
            resolved_steps.append(ResolvedStepExecutionV3.model_validate(step_values))
    actual_resolved_at = resolved_at or datetime.now(UTC)
    document: dict[str, object] = {
        "schema_version": (
            "resolved-execution-plan/35.0"
            if textbook_variation
            else "resolved-execution-plan/19.0"
            if post_registration_successor
            else (
                "resolved-execution-plan/17.0"
                if natural_presentation_successor
                else (
                    "resolved-execution-plan/16.0"
                    if variation_successor
                    else (
                        "resolved-execution-plan/12.0"
                        if verification_inputs
                        else (
                            "resolved-execution-plan/11.0"
                            if graph_review_successor
                            else "resolved-execution-plan/3.0"
                        )
                    )
                )
            )
        ),
        "plan_id": new_execution_plan_id(),
        "workflow_id": dependencies.workflow_id,
        "workload_class": "KNOWLEDGE_BACKED_ITEM",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": dependencies.workflow_definition_key,
        "workflow_definition_version": dependencies.workflow_definition_version,
        "workflow_definition_sha256": dependencies.workflow_definition_sha256,
        "content_pack_release_id": dependencies.content_pack_release_id,
        "content_pack_sha256": dependencies.content_pack_sha256,
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "retrieval_requirement": requirement.model_dump(mode="json"),
        "retrieval_requirement_sha256": content_sha256(requirement.model_dump(mode="json")),
        "retrieval_request_id": evidence.retrieval_request_id,
        "retrieval_request_sha256": evidence.retrieval_request_sha256,
        "graph_snapshot": evidence.graph_snapshot.model_dump(mode="json"),
        "access_policy_revision_id": evidence.access_policy_revision_id,
        "access_policy_sha256": evidence.access_policy_sha256,
        "requester_permissions_sha256": evidence.requester_permissions_sha256,
        "evidence_bundle_id": evidence.evidence_bundle_id,
        "evidence_bundle_revision_id": evidence.evidence_bundle_revision_id,
        "evidence_manifest_artifact": evidence.manifest_artifact.model_dump(mode="json"),
        "evidence_manifest_sha256": evidence.manifest_sha256,
        "evidence_context_artifact": evidence.context_artifact.model_dump(mode="json"),
        "steps": [step.model_dump(mode="json") for step in resolved_steps],
        "resolver_version": (
            "35.0.0"
            if textbook_variation
            else POST_REGISTRATION_GROUNDED_RESOLVER_VERSION
            if post_registration_successor
            else (
                NATURAL_PRESENTATION_RESOLVER_VERSION
                if natural_presentation_successor
                else (
                    PAST_EXAM_VARIATION_RESOLVER_VERSION
                    if variation_successor
                    else (
                        VERIFICATION_PLANNED_REVIEW_RESOLVER_VERSION
                        if verification_inputs
                        else (
                            GRAPH_REVIEW_RESOLVER_VERSION
                            if graph_review_successor
                            else KNOWLEDGE_BACKED_RESOLVER_VERSION
                        )
                    )
                )
            )
        ),
        "resolved_at": actual_resolved_at.isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    if registered_variation is not None:
        document.update(
            schema_version="resolved-execution-plan/43.0",
            resolver_version="43.0.0",
            registered_variation=registered_variation.model_dump(mode="json"),
        )
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    model: (
        ResolvedExecutionPlanV3
        | ResolvedExecutionPlanV11
        | ResolvedExecutionPlanV12
        | ResolvedExecutionPlanV16
        | ResolvedExecutionPlanV17
        | ResolvedExecutionPlanV19
    )
    try:
        if registered_variation is not None:
            validate_control_contract("resolved-execution-plan-v43", document)
            model = ResolvedExecutionPlanV43.model_validate(document)
        elif textbook_variation:
            validate_control_contract("resolved-execution-plan-v35", document)
            model = ResolvedExecutionPlanV35.model_validate(document)
        elif post_registration_successor:
            validate_control_contract("resolved-execution-plan-v19", document)
            model = ResolvedExecutionPlanV19.model_validate(document)
        elif natural_presentation_successor:
            validate_control_contract("resolved-execution-plan-v17", document)
            model = ResolvedExecutionPlanV17.model_validate(document)
        elif variation_successor:
            validate_control_contract("resolved-execution-plan-v16", document)
            model = ResolvedExecutionPlanV16.model_validate(document)
        elif verification_inputs:
            model = ResolvedExecutionPlanV12.model_validate(document)
        elif graph_review_successor:
            model = ResolvedExecutionPlanV11.model_validate(document)
        else:
            model = ResolvedExecutionPlanV3.model_validate(document)
    except (JsonSchemaValidationError, ValueError) as exc:
        raise ControlPlaneError(
            "CONTROL_PLAN_INVALID", "resolved knowledge-backed execution plan is invalid"
        ) from exc
    if similarity is not None:
        if not isinstance(model, ResolvedExecutionPlanV19):
            raise ControlPlaneError(
                "CONTROL_SIMILARITY_PLAN_UNSUPPORTED", "similarity requires the grounded 1.16 plan"
            )
        try:
            if isinstance(similarity, PreparedPublicSimilarityPlan):
                model = bind_public_similarity_execution_plan(
                    model, similarity.delivery, similarity.context
                )
            elif similarity.context.request.consumer_purpose == "ITEM_AUTHORING":
                model = bind_authoring_similarity_execution_plan(
                    model, similarity.delivery, similarity.context
                )
            else:
                model = bind_similarity_execution_plan(
                    model, similarity.delivery, similarity.context
                )
        except (ValueError, TypeError, JsonSchemaValidationError):
            raise ControlPlaneError(
                "CONTROL_SIMILARITY_CONTEXT_INVALID", "similarity differs from the resolved plan"
            ) from None
    record = record_knowledge_backed_execution_plan(
        session,
        document=model.model_dump(mode="json"),
        dependencies=dependencies,
    )
    if post_registration_successor:
        return parse_post_registration_grounded_plan(record.canonical_document)
    if natural_presentation_successor:
        return ResolvedExecutionPlanV17.model_validate(record.canonical_document)
    if variation_successor:
        return ResolvedExecutionPlanV16.model_validate(record.canonical_document)
    if verification_inputs:
        return ResolvedExecutionPlanV12.model_validate(record.canonical_document)
    if graph_review_successor:
        return ResolvedExecutionPlanV11.model_validate(record.canonical_document)
    return ResolvedExecutionPlanV3.model_validate(record.canonical_document)


def resolve_execution_plan(
    session: Session,
    *,
    preset_key: str,
    dependencies: ResolvedPlanDependencyEvidence,
    steps: tuple[ExecutionStepRequirement, ...],
    resolved_at: datetime | None = None,
) -> ResolvedExecutionPlan | ResolvedExecutionPlanV18 | ResolvedExecutionPlanV20:
    """Resolve the currently published preset once for one exact workflow.

    Existing workflow plans are returned byte-for-byte. No current pointer is consulted during a
    replay after the first plan has been persisted.
    """

    if not steps:
        raise ControlPlaneError("CONTROL_PLAN_STEPS_MISSING", "execution plan has no steps")
    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == dependencies.workflow_id
        )
    )
    if existing is not None:
        if existing.canonical_document.get("schema_version") == "resolved-execution-plan/20.0":
            return ResolvedExecutionPlanV20.model_validate(existing.canonical_document)
        if existing.canonical_document.get("schema_version") == "resolved-execution-plan/18.0":
            return ResolvedExecutionPlanV18.model_validate(existing.canonical_document)
        return ResolvedExecutionPlan.model_validate(existing.canonical_document)

    preset = lock_current_execution_preset(
        session,
        preset_key=preset_key,
        workflow_role_schema_version=dependencies.workflow_role_schema_version,
    )
    policies = {policy.role: policy for policy in preset.role_policies}
    if len(policies) != len(preset.role_policies):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "execution preset has duplicate role policies"
        )

    post_registration_successor = dependencies.workflow_definition_version == "1.16.0"
    verification_successor = dependencies.workflow_definition_version in {"1.15.0", "1.16.0"}
    if verification_successor != (
        dependencies.workflow_role_schema_version == "workflow-role/1.24.0"
    ):
        raise ControlPlaneError(
            "CONTROL_WORKFLOW_PROTOCOL_INVALID",
            "ungrounded verification requires workflow 1.15/1.16 and role protocol 1.24",
        )

    resolved_steps: list[ResolvedStepExecution | ResolvedStepExecutionV12] = []
    seen_keys: set[str] = set()
    for required in steps:
        if required.step_key in seen_keys:
            raise ControlPlaneError("CONTROL_PLAN_STEP_DUPLICATE", "execution step is duplicated")
        seen_keys.add(required.step_key)
        policy = policies.get(required.role)
        if policy is None:
            raise ControlPlaneError(
                "CONTROL_PRESET_ROLE_MISSING", "execution preset does not define a required role"
            )
        candidates = policy.model_candidates
        expected_count = 2 if verification_successor and required.role == WorkerRole.REVIEW else 1
        if verification_successor and len(candidates) != expected_count:
            raise ControlPlaneError(
                "CONTROL_PRESET_POLICY_INVALID",
                "ungrounded verification preset candidate cardinality differs",
            )
        candidate = candidates[0]
        step_values = {
            "step_key": required.step_key,
            "role": required.role,
            "model": candidate.model,
            "reasoning_effort": candidate.reasoning_effort,
            "instruction_bundle": policy.instruction_bundle,
            "reference_bundle": policy.reference_bundle,
            "worker_pool_key": policy.worker_pool_key,
            "timeout_seconds": policy.timeout_seconds,
            "sandbox": policy.sandbox,
            "network": policy.network,
            "general_knowledge_mode": (
                "DENIED" if preset.general_knowledge_policy == "DENY" else "ALLOWED_WITH_PROVENANCE"
            ),
        }
        if verification_successor:
            step_values["evidence_access"] = "NONE"
            step_values["escalation_candidate"] = (
                candidates[1].model_dump(mode="json")
                if required.role == WorkerRole.REVIEW
                else None
            )
            resolved_steps.append(ResolvedStepExecutionV12.model_validate(step_values))
        else:
            resolved_steps.append(ResolvedStepExecution.model_validate(step_values))

    actual_resolved_at = resolved_at or datetime.now(UTC)
    if actual_resolved_at.tzinfo is None or actual_resolved_at.utcoffset() is None:
        raise ControlPlaneError("CONTROL_TIMESTAMP_INVALID", "resolution timestamp is not UTC")
    document = {
        "schema_version": (
            "resolved-execution-plan/20.0"
            if post_registration_successor
            else (
                "resolved-execution-plan/18.0"
                if verification_successor
                else "resolved-execution-plan/1.0"
            )
        ),
        "plan_id": new_execution_plan_id(),
        "workflow_id": dependencies.workflow_id,
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": dependencies.workflow_definition_key,
        "workflow_definition_version": dependencies.workflow_definition_version,
        "workflow_definition_sha256": dependencies.workflow_definition_sha256,
        "content_pack_release_id": dependencies.content_pack_release_id,
        "content_pack_sha256": dependencies.content_pack_sha256,
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "graph_snapshot_revision_id": dependencies.graph_snapshot_revision_id,
        "evidence_bundle_revision_id": dependencies.evidence_bundle_revision_id,
        "steps": [step.model_dump(mode="json") for step in resolved_steps],
        "resolver_version": (
            POST_REGISTRATION_UNGROUNDED_RESOLVER_VERSION
            if post_registration_successor
            else (
                UNGROUNDED_REVIEW_RESOLVER_VERSION if verification_successor else RESOLVER_VERSION
            )
        ),
        "resolved_at": actual_resolved_at.isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    model_type = (
        ResolvedExecutionPlanV20
        if post_registration_successor
        else ResolvedExecutionPlanV18
        if verification_successor
        else ResolvedExecutionPlan
    )
    if verification_successor:
        document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
        normalized = model_type.model_validate(document).model_dump(mode="json")
    else:
        normalized = ResolvedExecutionPlan.model_validate(document).model_dump(mode="json")
        normalized["plan_sha256"] = compute_control_document_hash(normalized, "plan_sha256")
    model = model_type.model_validate(normalized)
    if post_registration_successor:
        validate_control_contract("resolved-execution-plan-v20", normalized)
    elif verification_successor:
        validate_control_contract("resolved-execution-plan-v18", normalized)
    record = record_resolved_execution_plan(
        session,
        document=model.model_dump(mode="json"),
        dependencies=dependencies,
    )
    return model_type.model_validate(record.canonical_document)


def resolve_item_production_settings_plan(
    session: Session,
    *,
    workflow_id: str,
    definition_sha256: str,
    authoring: ExpectedWorkflowResolution,
) -> ResolvedExecutionPlan:
    """Pin the same preset candidate and capacity as authoring without creating an Item."""
    preset = pinned_knowledge_backed_preset(
        session,
        preset_id=authoring.execution_preset_id,
        preset_revision_id=authoring.execution_preset_revision_id,
        preset_key=authoring.execution_preset_key,
        preset_content_sha256=authoring.execution_preset_content_sha256,
        workflow_role_schema_version="workflow-role/1.24.0",
    )
    policy = next(
        (role for role in preset.role_policies if role.role == WorkerRole.AUTHORING), None
    )
    if policy is None or not uses_shared_ordinary_slots(session, preset):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "settings use the released shared authoring role"
        )
    candidate = policy.model_candidates[0]
    step = ResolvedStepExecution(
        step_key="prepare",
        role=WorkerRole.AUTHORING,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=policy.reference_bundle,
        worker_pool_key=policy.worker_pool_key,
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="DENIED",
    )
    dependencies = ResolvedPlanDependencyEvidence(
        workflow_id=workflow_id,
        workflow_definition_key=SETTINGS_DEFINITION_KEY,
        workflow_definition_version="1.0.0",
        workflow_definition_sha256=definition_sha256,
        workflow_role_schema_version=SETTINGS_ROLE_PROTOCOL,
        content_pack_release_id=authoring.content_pack_release_id,
        content_pack_sha256=authoring.content_pack_bundle_sha256,
    )
    plan = ResolvedExecutionPlan(
        plan_id=new_execution_plan_id(),
        workflow_id=workflow_id,
        preset_id=preset.preset_id,
        preset_revision_id=preset.preset_revision_id,
        preset_sha256=preset.content_sha256,
        workflow_definition_key=dependencies.workflow_definition_key,
        workflow_definition_version=dependencies.workflow_definition_version,
        workflow_definition_sha256=definition_sha256,
        content_pack_release_id=dependencies.content_pack_release_id,
        content_pack_sha256=dependencies.content_pack_sha256,
        capacity_policy_revision_id=preset.capacity_policy_revision_id,
        steps=(step,),
        resolver_version=RESOLVER_VERSION,
        resolved_at=datetime.now(UTC),
        plan_sha256="sha256:" + "0" * 64,
    )
    document = plan.model_dump(mode="json")
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    record = record_resolved_execution_plan(session, document=document, dependencies=dependencies)
    return ResolvedExecutionPlan.model_validate(record.canonical_document)


def resolve_customer_support_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    support_case: CustomerSupportCase,
    resolved_at: datetime | None = None,
) -> ResolvedExecutionPlanV10:
    """Resolve one immutable read-only support diagnosis onto the slot-06 pool."""

    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        try:
            kind = (
                SharedCustomerSupportPlan
                if existing.canonical_document.get("schema_version")
                == "resolved-execution-plan/37.0"
                else ResolvedExecutionPlanV10
            )
            existing_plan = kind.model_validate(existing.canonical_document)
        except ValueError as exc:
            raise ControlPlaneError(
                "CONTROL_PLAN_INVALID",
                "stored customer support plan is invalid",
            ) from exc
        expected_case_hash = content_sha256(support_case.model_dump(mode="json"))
        if (
            existing.plan_sha256 != existing_plan.plan_sha256
            or existing_plan.workflow_id != workflow_id
            or existing_plan.workflow_definition_version != workflow_definition_version
            or existing_plan.workflow_definition_sha256 != workflow_definition_sha256
            or existing_plan.support_case_sha256 != expected_case_hash
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_BINDING_MISMATCH",
                "stored customer support plan differs from its Workflow",
            )
        return existing_plan

    if workflow_role_schema_version != "workflow-role/1.22.0":
        raise ControlPlaneError(
            "CONTROL_WORKFLOW_PROTOCOL_INVALID",
            "customer support requires workflow-role/1.22.0",
        )

    logical = session.scalar(
        select(ExecutionPresetRecord).where(ExecutionPresetRecord.preset_key == "customer-support")
    )
    revision = (
        session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
        if logical is not None and logical.current_revision_id is not None
        else None
    )
    if (
        logical is None
        or logical.state != "ACTIVE"
        or revision is None
        or revision.preset_id != logical.preset_id
        or revision.state != "RELEASED"
        or workflow_role_schema_version not in revision.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_NOT_PUBLISHED", "customer support preset is not published"
        )
    preset = ExecutionPresetRevision.model_validate(revision.canonical_document)
    if (
        preset.content_sha256 != revision.content_sha256
        or compute_control_document_hash(revision.canonical_document, "content_sha256")
        != preset.content_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_HASH_MISMATCH", "customer support preset content is stale"
        )
    support_policies = [policy for policy in preset.role_policies if policy.role == "support"]
    if len(support_policies) != 1:
        raise ControlPlaneError(
            "CONTROL_PRESET_ROLE_MISSING", "customer support preset needs one support policy"
        )
    policy = support_policies[0]
    if (
        len(preset.role_policies) != 1
        or policy.worker_pool_key != "customer-support"
        or policy.reference_bundle is not None
        or preset.general_knowledge_policy != "ALLOW_WITH_PROVENANCE"
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "customer support policy must use its isolated read-only pool",
        )
    if len(policy.model_candidates) != 1:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "customer support requires exactly one model candidate",
        )
    candidate = policy.model_candidates[0]
    shared = uses_shared_ordinary_slots(session, preset)
    if not shared and (
        candidate.model != "gpt-5.6-terra" or candidate.reasoning_effort != "medium"
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "customer support requires the reviewed model policy",
        )
    step = ResolvedStepExecution(
        step_key="diagnose",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key="customer-support",
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="ALLOWED_WITH_PROVENANCE",
    )
    actual_resolved_at = resolved_at or datetime.now(UTC)
    if actual_resolved_at.tzinfo is None or actual_resolved_at.utcoffset() != timedelta(0):
        raise ControlPlaneError("CONTROL_TIMESTAMP_INVALID", "resolution timestamp is not UTC")
    document: dict[str, object] = {
        "schema_version": "resolved-execution-plan/37.0"
        if shared
        else "resolved-execution-plan/10.0",
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "CODEX",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "customer-support",
        "workflow_definition_version": workflow_definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "support_case_sha256": content_sha256(support_case.model_dump(mode="json")),
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolver_version": "37.0.0" if shared else "10.0.0",
        "resolved_at": actual_resolved_at.isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    validate_control_contract(
        "resolved-execution-plan-v37" if shared else "resolved-execution-plan-v10", document
    )
    model = (SharedCustomerSupportPlan if shared else ResolvedExecutionPlanV10).model_validate(
        document
    )
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=model.plan_id,
            workflow_id=model.workflow_id,
            preset_id=model.preset_id,
            preset_revision_id=model.preset_revision_id,
            capacity_policy_revision_id=model.capacity_policy_revision_id,
            graph_snapshot_revision_id=None,
            evidence_bundle_revision_id=None,
            plan_sha256=model.plan_sha256,
            resolver_version=model.resolver_version,
            canonical_document=model.model_dump(mode="json"),
            resolved_at=model.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=model.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return model


def _document_review_preset(
    revision: ExecutionPresetRevisionRecord,
    *,
    workflow_role_schema_version: str,
) -> ExecutionPresetRevision | ExecutionPresetRevisionV2:
    """Decode the exact compatible revision; never substitute another preset."""

    document = revision.canonical_document
    version = document.get("schema_version")
    try:
        if version == "execution-preset-revision/1.0":
            validate_control_contract("execution-preset-revision", document)
            preset: ExecutionPresetRevision | ExecutionPresetRevisionV2 = (
                ExecutionPresetRevision.model_validate(document)
            )
        elif version == "execution-preset-revision/2.0":
            validate_control_contract("execution-preset-revision-v2", document)
            preset = ExecutionPresetRevisionV2.model_validate(document)
        else:
            raise ControlPlaneError(
                "CONTROL_PRESET_POLICY_INVALID", "document review preset schema is unsupported"
            )
    except (ValueError, JsonSchemaValidationError) as exc:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "document review preset document is invalid"
        ) from exc
    if (
        preset.preset_id != revision.preset_id
        or preset.preset_revision_id != revision.preset_revision_id
        or preset.state != revision.state
        or tuple(preset.compatible_workflow_protocols)
        != tuple(revision.compatible_workflow_protocols)
        or workflow_role_schema_version not in preset.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID", "document review preset record differs"
        )
    if (
        preset.content_sha256 != revision.content_sha256
        or compute_control_document_hash(document, "content_sha256") != preset.content_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_HASH_MISMATCH", "document review preset content is stale"
        )
    return preset


def resolve_pdf_document_review_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    review_request: PdfDocumentReviewRequest,
    textbook_evidence: ReviewTextbookEvidence | None = None,
    resolved_at: datetime | None = None,
) -> ResolvedExecutionPlanV13 | ResolvedExecutionPlanV25:
    """Resolve one immutable PDF review onto the serial slot-06 support capacity."""

    try:
        review_contract = single_document_review_contract_for_definition(
            workflow_definition_version
        )
    except ValueError as exc:
        raise ControlPlaneError("CONTROL_WORKFLOW_PROTOCOL_INVALID", str(exc)) from exc
    if workflow_role_schema_version != review_contract.protocol_version or isinstance(
        review_request, PdfDocumentReviewRequestV2
    ) != (review_contract == EXTENDED_SINGLE_DOCUMENT_REVIEW):
        raise ControlPlaneError(
            "CONTROL_WORKFLOW_PROTOCOL_INVALID",
            "single document review protocol differs from its pinned definition",
        )
    textbook_successor = review_contract.textbook_grounded
    preset_protocol = review_contract.preset_protocol_version
    if textbook_successor != (textbook_evidence is not None) or (
        textbook_evidence is not None
        and textbook_evidence.review_input_sha256 != review_request.request_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_REVIEW_TEXTBOOK_BINDING_INVALID",
            "single document review requires its exact textbook evidence binding",
        )

    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        try:
            plan_model = (
                SharedSingleReviewPlan
                if existing.canonical_document.get("schema_version")
                == "resolved-execution-plan/38.0"
                else ResolvedExecutionPlanV25
                if textbook_successor
                else ResolvedExecutionPlanV13
            )
            existing_plan = plan_model.model_validate(existing.canonical_document)
        except ValueError as exc:
            raise ControlPlaneError(
                "CONTROL_PLAN_INVALID",
                "stored PDF document review plan is invalid",
            ) from exc
        if (
            existing.plan_sha256 != existing_plan.plan_sha256
            or existing_plan.workflow_id != workflow_id
            or existing_plan.workflow_definition_version != workflow_definition_version
            or existing_plan.workflow_definition_sha256 != workflow_definition_sha256
            or existing_plan.review_request_sha256 != review_request.request_sha256
            or existing_plan.document != review_request.document
            or (
                textbook_successor
                and (
                    not isinstance(existing_plan, ResolvedExecutionPlanV25)
                    or existing_plan.textbook_evidence != textbook_evidence
                )
            )
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_BINDING_MISMATCH",
                "stored PDF document review plan differs from its Workflow",
            )
        return existing_plan

    logical = session.scalar(
        select(ExecutionPresetRecord).where(
            ExecutionPresetRecord.preset_key == "pdf-document-review"
        )
    )
    revision = (
        session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
        if logical is not None and logical.current_revision_id is not None
        else None
    )
    if (
        logical is None
        or logical.state != "ACTIVE"
        or revision is None
        or revision.preset_id != logical.preset_id
        or revision.state != "RELEASED"
        or preset_protocol not in revision.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_NOT_PUBLISHED",
            "PDF document review preset is not published",
        )
    preset = _document_review_preset(revision, workflow_role_schema_version=preset_protocol)
    if textbook_evidence is not None:
        retrieval_policy = (
            preset.retrieval_policy if isinstance(preset, ExecutionPresetRevisionV2) else None
        )
        if (
            retrieval_policy is None
            or "TEXTBOOK" not in retrieval_policy.allowed_source_classes
            or textbook_evidence.requirement.corpus_key not in retrieval_policy.allowed_corpus_keys
            or textbook_evidence.publication.access_policy_revision_id
            != retrieval_policy.access_policy_revision_id
            or textbook_evidence.publication.access_policy_sha256
            != retrieval_policy.access_policy_sha256
        ):
            raise ControlPlaneError(
                "CONTROL_REVIEW_TEXTBOOK_POLICY_INVALID",
                "textbook review evidence differs from the released execution policy",
            )
    support_policies = [policy for policy in preset.role_policies if policy.role == "support"]
    if len(support_policies) != 1 or len(preset.role_policies) != 1:
        raise ControlPlaneError(
            "CONTROL_PRESET_ROLE_MISSING",
            "PDF document review preset needs one support policy",
        )
    policy = support_policies[0]
    if (
        policy.worker_pool_key != "customer-support"
        or policy.reference_bundle is not None
        or policy.timeout_seconds != 3600
        or policy.sandbox != "read-only"
        or policy.network != "disabled"
        or preset.general_knowledge_policy != "ALLOW_WITH_PROVENANCE"
        or len(policy.model_candidates) != 1
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "PDF document review policy differs from its isolated reviewed policy",
        )
    candidate = policy.model_candidates[0]
    shared = textbook_successor and uses_shared_ordinary_slots(session, preset)
    if not shared and (candidate.model != "gpt-5.6-terra" or candidate.reasoning_effort != "xhigh"):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "PDF document review requires its reviewed model policy",
        )
    step = ResolvedStepExecution(
        step_key="review_document",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key="customer-support",
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="ALLOWED_WITH_PROVENANCE",
    )
    actual_resolved_at = resolved_at or datetime.now(UTC)
    if actual_resolved_at.tzinfo is None or actual_resolved_at.utcoffset() != timedelta(0):
        raise ControlPlaneError("CONTROL_TIMESTAMP_INVALID", "resolution timestamp is not UTC")
    document: dict[str, object] = {
        "schema_version": (
            "resolved-execution-plan/38.0"
            if shared
            else "resolved-execution-plan/25.0"
            if textbook_successor
            else "resolved-execution-plan/13.0"
        ),
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "CODEX",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "pdf-document-review",
        "workflow_definition_version": workflow_definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "review_request_sha256": review_request.request_sha256,
        "document": review_request.document.model_dump(mode="json"),
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolver_version": "38.0.0" if shared else "25.0.0" if textbook_successor else "13.0.0",
        "resolved_at": actual_resolved_at.isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    if textbook_evidence is not None:
        document["textbook_evidence"] = textbook_evidence.model_dump(mode="json")
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    validate_control_contract(
        "resolved-execution-plan-v38"
        if shared
        else "resolved-execution-plan-v25"
        if textbook_successor
        else "resolved-execution-plan-v13",
        document,
    )
    model = (
        (SharedSingleReviewPlan if shared else ResolvedExecutionPlanV25).model_validate(document)
        if textbook_successor
        else ResolvedExecutionPlanV13.model_validate(document)
    )
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=model.plan_id,
            workflow_id=model.workflow_id,
            preset_id=model.preset_id,
            preset_revision_id=model.preset_revision_id,
            capacity_policy_revision_id=model.capacity_policy_revision_id,
            graph_snapshot_revision_id=(
                textbook_evidence.publication.graph_snapshot.graph_snapshot_revision_id
                if textbook_evidence is not None
                else None
            ),
            evidence_bundle_revision_id=(
                textbook_evidence.publication.evidence_bundle_revision_id
                if textbook_evidence is not None
                else None
            ),
            plan_sha256=model.plan_sha256,
            resolver_version=model.resolver_version,
            canonical_document=model.model_dump(mode="json"),
            resolved_at=model.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=model.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return model


def resolve_paired_document_review_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    review_request: PairedDocumentReviewRequestV2 | PairedDocumentReviewRequest,
    textbook_evidence: ReviewTextbookEvidence | None = None,
    resolved_at: datetime | None = None,
) -> ResolvedExecutionPlanV26 | ResolvedExecutionPlanV15 | ResolvedExecutionPlanV14:
    if textbook_evidence is not None:
        if isinstance(review_request, PairedDocumentReviewRequestV2):
            raise ControlPlaneError(
                "CONTROL_REVIEW_TEXTBOOK_BINDING_INVALID",
                "paired textbook review cannot reuse the past-exam-only request successor",
            )
        return _resolve_textbook_paired_document_review_plan(
            session,
            workflow_id=workflow_id,
            workflow_definition_version=workflow_definition_version,
            workflow_definition_sha256=workflow_definition_sha256,
            workflow_role_schema_version=workflow_role_schema_version,
            review_request=review_request,
            textbook_evidence=textbook_evidence,
            resolved_at=resolved_at,
        )
    if isinstance(review_request, PairedDocumentReviewRequestV2):
        return _resolve_grounded_paired_document_review_plan(
            session,
            workflow_id=workflow_id,
            workflow_definition_version=workflow_definition_version,
            workflow_definition_sha256=workflow_definition_sha256,
            workflow_role_schema_version=workflow_role_schema_version,
            review_request=review_request,
            resolved_at=resolved_at,
        )
    return _resolve_paired_document_review_plan_v14(
        session,
        workflow_id=workflow_id,
        workflow_definition_version=workflow_definition_version,
        workflow_definition_sha256=workflow_definition_sha256,
        workflow_role_schema_version=workflow_role_schema_version,
        review_request=review_request,
        resolved_at=resolved_at,
    )


def _resolve_textbook_paired_document_review_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    review_request: PairedDocumentReviewRequest,
    textbook_evidence: ReviewTextbookEvidence,
    resolved_at: datetime | None,
) -> ResolvedExecutionPlanV26:
    if (
        workflow_definition_version != "1.5.0"
        or workflow_role_schema_version != "workflow-role/1.32.0"
        or textbook_evidence.review_input_sha256 != review_request.request_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_REVIEW_TEXTBOOK_BINDING_INVALID",
            "paired textbook review protocol or request binding differs",
        )
    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        try:
            kind = (
                SharedPairedReviewPlan
                if existing.canonical_document.get("schema_version")
                == "resolved-execution-plan/39.0"
                else ResolvedExecutionPlanV26
            )
            plan = kind.model_validate(existing.canonical_document)
        except ValueError as exc:
            raise ControlPlaneError(
                "CONTROL_PLAN_INVALID", "stored paired plan is invalid"
            ) from exc
        if (
            existing.plan_sha256 != plan.plan_sha256
            or plan.workflow_definition_sha256 != workflow_definition_sha256
            or plan.review_request_sha256 != review_request.request_sha256
            or plan.documents != review_request.documents
            or plan.textbook_evidence != textbook_evidence
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_BINDING_MISMATCH", "stored paired textbook plan differs"
            )
        return plan
    preset = current_knowledge_backed_preset(
        session,
        preset_key="pdf-document-review",
        workflow_role_schema_version=workflow_role_schema_version,
    )
    if (
        preset.content_sha256
        != compute_control_document_hash(preset.model_dump(mode="json"), "content_sha256")
        or len(preset.role_policies) != 1
    ):
        raise ControlPlaneError("CONTROL_PRESET_HASH_MISMATCH", "paired preset differs")
    policy = preset.role_policies[0]
    publication = textbook_evidence.publication
    retrieval_policy = preset.retrieval_policy
    if (
        policy.role != WorkerRole.SUPPORT
        or policy.worker_pool_key != "customer-support"
        or policy.reference_bundle is not None
        or policy.timeout_seconds != 3600
        or policy.sandbox != "read-only"
        or policy.network != "disabled"
        or policy.evidence_access != "EVIDENCE_CONTEXT"
        or preset.general_knowledge_policy != "ALLOW_WITH_PROVENANCE"
        or len(policy.model_candidates) != 1
        or textbook_evidence.requirement.corpus_key not in retrieval_policy.allowed_corpus_keys
        or publication.access_policy_revision_id != retrieval_policy.access_policy_revision_id
        or publication.access_policy_sha256 != retrieval_policy.access_policy_sha256
        or publication.budget.document_count > retrieval_policy.maximum_budget.max_documents
        or publication.budget.graph_node_count > retrieval_policy.maximum_budget.max_graph_nodes
        or publication.budget.claim_count > retrieval_policy.maximum_budget.max_claims
        or publication.budget.estimated_context_tokens
        > retrieval_policy.maximum_budget.max_context_tokens
    ):
        raise ControlPlaneError(
            "CONTROL_REVIEW_TEXTBOOK_POLICY_INVALID", "paired textbook policy differs"
        )
    candidate = policy.model_candidates[0]
    shared = uses_shared_ordinary_slots(session, preset)
    if not shared and (candidate.model != "gpt-5.6-terra" or candidate.reasoning_effort != "xhigh"):
        raise ControlPlaneError("CONTROL_PRESET_POLICY_INVALID", "paired model policy differs")
    step = ResolvedStepExecutionV3(
        step_key="review_document",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key=policy.worker_pool_key,
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="ALLOWED_WITH_PROVENANCE",
        evidence_access="EVIDENCE_CONTEXT",
    )
    timestamp = resolved_at or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() != timedelta(0):
        raise ControlPlaneError("CONTROL_TIMESTAMP_INVALID", "resolution timestamp is not UTC")
    document: dict[str, object] = {
        "schema_version": "resolved-execution-plan/39.0"
        if shared
        else "resolved-execution-plan/26.0",
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "CODEX",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "pdf-document-review",
        "workflow_definition_version": workflow_definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "review_request_sha256": review_request.request_sha256,
        "documents": [value.model_dump(mode="json") for value in review_request.documents],
        "textbook_evidence": textbook_evidence.model_dump(mode="json"),
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolver_version": "39.0.0" if shared else "26.0.0",
        "resolved_at": timestamp.isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    validate_control_contract(
        "resolved-execution-plan-v39" if shared else "resolved-execution-plan-v26", document
    )
    plan = (SharedPairedReviewPlan if shared else ResolvedExecutionPlanV26).model_validate(document)
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=plan.plan_id,
            workflow_id=plan.workflow_id,
            preset_id=plan.preset_id,
            preset_revision_id=plan.preset_revision_id,
            capacity_policy_revision_id=plan.capacity_policy_revision_id,
            graph_snapshot_revision_id=publication.graph_snapshot.graph_snapshot_revision_id,
            evidence_bundle_revision_id=publication.evidence_bundle_revision_id,
            plan_sha256=plan.plan_sha256,
            resolver_version=plan.resolver_version,
            canonical_document=plan.model_dump(mode="json"),
            resolved_at=plan.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=plan.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return plan


def _resolve_paired_document_review_plan_v14(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    review_request: PairedDocumentReviewRequest,
    resolved_at: datetime | None = None,
) -> ResolvedExecutionPlanV14:
    """Resolve one immutable problem/solution pair onto isolated slot-06 capacity."""

    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        try:
            existing_plan = ResolvedExecutionPlanV14.model_validate(existing.canonical_document)
        except ValueError as exc:
            raise ControlPlaneError(
                "CONTROL_PLAN_INVALID",
                "stored paired document review plan is invalid",
            ) from exc
        if (
            existing.plan_sha256 != existing_plan.plan_sha256
            or existing_plan.workflow_id != workflow_id
            or existing_plan.workflow_definition_version != workflow_definition_version
            or existing_plan.workflow_definition_sha256 != workflow_definition_sha256
            or existing_plan.review_request_sha256 != review_request.request_sha256
            or existing_plan.documents != review_request.documents
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_BINDING_MISMATCH",
                "stored paired document review plan differs from its Workflow",
            )
        return existing_plan

    if workflow_role_schema_version != "workflow-role/1.26.0":
        raise ControlPlaneError(
            "CONTROL_WORKFLOW_PROTOCOL_INVALID",
            "paired document review requires workflow-role/1.26.0",
        )
    logical = session.scalar(
        select(ExecutionPresetRecord).where(
            ExecutionPresetRecord.preset_key == "pdf-document-review"
        )
    )
    revision = (
        session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
        if logical is not None and logical.current_revision_id is not None
        else None
    )
    if (
        logical is None
        or logical.state != "ACTIVE"
        or revision is None
        or revision.preset_id != logical.preset_id
        or revision.state != "RELEASED"
        or workflow_role_schema_version not in revision.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_NOT_PUBLISHED",
            "paired document review preset is not published",
        )
    preset = _document_review_preset(
        revision, workflow_role_schema_version=workflow_role_schema_version
    )
    support_policies = [policy for policy in preset.role_policies if policy.role == "support"]
    if len(support_policies) != 1 or len(preset.role_policies) != 1:
        raise ControlPlaneError(
            "CONTROL_PRESET_ROLE_MISSING",
            "paired document review preset needs one support policy",
        )
    policy = support_policies[0]
    if (
        policy.worker_pool_key != "customer-support"
        or policy.reference_bundle is not None
        or policy.timeout_seconds != 3600
        or policy.sandbox != "read-only"
        or policy.network != "disabled"
        or preset.general_knowledge_policy != "ALLOW_WITH_PROVENANCE"
        or len(policy.model_candidates) != 1
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "paired document review policy differs from its isolated policy",
        )
    candidate = policy.model_candidates[0]
    if candidate.model != "gpt-5.6-terra" or candidate.reasoning_effort != "xhigh":
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "paired document review requires its reviewed model policy",
        )
    step = ResolvedStepExecution(
        step_key="review_document",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key="customer-support",
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="ALLOWED_WITH_PROVENANCE",
    )
    actual_resolved_at = resolved_at or datetime.now(UTC)
    if actual_resolved_at.tzinfo is None or actual_resolved_at.utcoffset() != timedelta(0):
        raise ControlPlaneError("CONTROL_TIMESTAMP_INVALID", "resolution timestamp is not UTC")
    document: dict[str, object] = {
        "schema_version": "resolved-execution-plan/14.0",
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "CODEX",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "pdf-document-review",
        "workflow_definition_version": workflow_definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "review_request_sha256": review_request.request_sha256,
        "documents": [value.model_dump(mode="json") for value in review_request.documents],
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolver_version": "14.0.0",
        "resolved_at": actual_resolved_at.isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    validate_control_contract("resolved-execution-plan-v14", document)
    model = ResolvedExecutionPlanV14.model_validate(document)
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=model.plan_id,
            workflow_id=model.workflow_id,
            preset_id=model.preset_id,
            preset_revision_id=model.preset_revision_id,
            capacity_policy_revision_id=model.capacity_policy_revision_id,
            graph_snapshot_revision_id=None,
            evidence_bundle_revision_id=None,
            plan_sha256=model.plan_sha256,
            resolver_version=model.resolver_version,
            canonical_document=model.model_dump(mode="json"),
            resolved_at=model.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=model.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return model


def _resolve_grounded_paired_document_review_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    review_request: PairedDocumentReviewRequestV2,
    resolved_at: datetime | None = None,
) -> ResolvedExecutionPlanV15:
    """Pin exhaustive paired review to one released V2 policy and Evidence Bundle V5."""

    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        try:
            existing_plan = ResolvedExecutionPlanV15.model_validate(existing.canonical_document)
        except ValueError as exc:
            raise ControlPlaneError(
                "CONTROL_PLAN_INVALID",
                "stored Graph-grounded paired review plan is invalid",
            ) from exc
        if (
            existing.plan_sha256 != existing_plan.plan_sha256
            or existing_plan.workflow_id != workflow_id
            or existing_plan.workflow_definition_version != workflow_definition_version
            or existing_plan.workflow_definition_sha256 != workflow_definition_sha256
            or existing_plan.review_request_sha256 != review_request.request_sha256
            or existing_plan.documents != review_request.documents
            or existing_plan.evidence_plan_sha256 != review_request.evidence_plan.plan_sha256
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_BINDING_MISMATCH",
                "stored Graph-grounded paired review plan differs from its Workflow",
            )
        return existing_plan
    if (
        workflow_definition_version != "1.2.0"
        or workflow_role_schema_version != "workflow-role/1.27.0"
    ):
        raise ControlPlaneError(
            "CONTROL_WORKFLOW_PROTOCOL_INVALID",
            "Graph-grounded paired review requires workflow 1.2 and role 1.27",
        )
    preset = current_knowledge_backed_preset(
        session,
        preset_key="pdf-document-review",
        workflow_role_schema_version=workflow_role_schema_version,
    )
    if (
        preset.content_sha256
        != compute_control_document_hash(preset.model_dump(mode="json"), "content_sha256")
        or len(preset.role_policies) != 1
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_HASH_MISMATCH",
            "Graph-grounded paired review preset differs",
        )
    policy = preset.role_policies[0]
    if (
        policy.role != WorkerRole.SUPPORT
        or policy.worker_pool_key != "customer-support"
        or policy.reference_bundle is not None
        or policy.timeout_seconds != 3600
        or policy.sandbox != "read-only"
        or policy.network != "disabled"
        or policy.evidence_access != "EVIDENCE_CONTEXT"
        or preset.general_knowledge_policy != "ALLOW_WITH_PROVENANCE"
        or len(policy.model_candidates) != 1
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "Graph-grounded paired review policy differs",
        )
    candidate = policy.model_candidates[0]
    if candidate.model != "gpt-5.6-terra" or candidate.reasoning_effort != "xhigh":
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "Graph-grounded paired review model policy differs",
        )
    evidence = review_request.evidence_plan
    publication = evidence.publication
    retrieval_policy = preset.retrieval_policy
    if (
        evidence.requirement.corpus_key not in retrieval_policy.allowed_corpus_keys
        or evidence.requirement.query_kind not in retrieval_policy.allowed_query_kinds
        or not set(evidence.requirement.source_classes).issubset(
            retrieval_policy.allowed_source_classes
        )
        or publication.access_policy_revision_id != retrieval_policy.access_policy_revision_id
        or publication.access_policy_sha256 != retrieval_policy.access_policy_sha256
        or publication.budget.document_count > retrieval_policy.maximum_budget.max_documents
        or publication.budget.item_revision_count
        > retrieval_policy.maximum_budget.max_item_revisions
        or publication.budget.graph_node_count > retrieval_policy.maximum_budget.max_graph_nodes
        or publication.budget.claim_count > retrieval_policy.maximum_budget.max_claims
        or publication.budget.estimated_context_tokens
        > retrieval_policy.maximum_budget.max_context_tokens
    ):
        raise ControlPlaneError(
            "CONTROL_EVIDENCE_POLICY_MISMATCH",
            "document review Evidence Plan exceeds the released retrieval policy",
        )
    step = ResolvedStepExecutionV3(
        step_key="review_document",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key=policy.worker_pool_key,
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="ALLOWED_WITH_PROVENANCE",
        evidence_access="EVIDENCE_CONTEXT",
    )
    actual_resolved_at = resolved_at or datetime.now(UTC)
    if actual_resolved_at.tzinfo is None or actual_resolved_at.utcoffset() != timedelta(0):
        raise ControlPlaneError("CONTROL_TIMESTAMP_INVALID", "resolution timestamp is not UTC")
    document: dict[str, object] = {
        "schema_version": "resolved-execution-plan/15.0",
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "CODEX",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "pdf-document-review",
        "workflow_definition_version": workflow_definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "review_request_sha256": review_request.request_sha256,
        "documents": [value.model_dump(mode="json") for value in review_request.documents],
        "evidence_plan_sha256": evidence.plan_sha256,
        "retrieval_requirement": evidence.requirement.model_dump(mode="json"),
        "retrieval_requirement_sha256": content_sha256(
            evidence.requirement.model_dump(mode="json")
        ),
        "retrieval_request_id": publication.retrieval_request_id,
        "retrieval_request_sha256": publication.retrieval_request_sha256,
        "graph_snapshot": publication.graph_snapshot.model_dump(mode="json"),
        "access_policy_revision_id": publication.access_policy_revision_id,
        "access_policy_sha256": publication.access_policy_sha256,
        "requester_permissions_sha256": publication.requester_permissions_sha256,
        "evidence_bundle_id": publication.evidence_bundle_id,
        "evidence_bundle_revision_id": publication.evidence_bundle_revision_id,
        "evidence_manifest_artifact": publication.manifest_artifact.model_dump(mode="json"),
        "evidence_manifest_sha256": publication.manifest_sha256,
        "evidence_context_artifact": publication.context_artifact.model_dump(mode="json"),
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolver_version": "15.0.0",
        "resolved_at": actual_resolved_at.isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    validate_control_contract("resolved-execution-plan-v15", document)
    model = ResolvedExecutionPlanV15.model_validate(document)
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=model.plan_id,
            workflow_id=model.workflow_id,
            preset_id=model.preset_id,
            preset_revision_id=model.preset_revision_id,
            capacity_policy_revision_id=model.capacity_policy_revision_id,
            graph_snapshot_revision_id=model.graph_snapshot.graph_snapshot_revision_id,
            evidence_bundle_revision_id=model.evidence_bundle_revision_id,
            plan_sha256=model.plan_sha256,
            resolver_version=model.resolver_version,
            canonical_document=model.model_dump(mode="json"),
            resolved_at=model.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=model.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return model


def resolve_knowledge_analysis_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    request: (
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
    ),
    resolved_at: datetime | None = None,
) -> (
    ResolvedExecutionPlanV2
    | ResolvedExecutionPlanV4
    | ResolvedExecutionPlanV5
    | ResolvedExecutionPlanV8
    | ResolvedExecutionPlanV9
    | ResolvedExecutionPlanV29
    | ResolvedExecutionPlanV34
):
    """Resolve one exact released support policy without consulting a mutable latest pointer."""

    if isinstance(request, KnowledgeAnalysisRequestV12) and (
        workflow_definition_version != "12.0.0"
        or workflow_role_schema_version != "workflow-role/1.38.0"
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_INCOMPATIBLE",
            "uploaded document requires its exact definition/protocol",
        )

    if isinstance(request, KnowledgeAnalysisRequestV11) and (
        workflow_definition_version != "11.0.0"
        or workflow_role_schema_version != "workflow-role/1.35.0"
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_INCOMPATIBLE",
            "registered Item full solution requires its exact admitted definition/protocol",
        )
    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        if isinstance(request, KnowledgeAnalysisRequestV12):
            recovered_material = ResolvedExecutionPlanV34.model_validate(
                existing.canonical_document
            )
            if (
                recovered_material.workflow_id != workflow_id
                or recovered_material.preset_id != request.execution_preset_id
                or recovered_material.preset_revision_id != request.execution_preset_revision_id
                or recovered_material.preset_sha256 != request.execution_preset_sha256
                or recovered_material.analysis_request_id != request.analysis_request_id
                or recovered_material.analysis_request_sha256 != request.request_sha256
                or recovered_material.document_source != request.source
                or recovered_material.workflow_definition_sha256 != workflow_definition_sha256
            ):
                raise ControlPlaneError(
                    "CONTROL_PRESET_INCOMPATIBLE", "stored uploaded document plan differs"
                )
            return recovered_material
        if isinstance(request, KnowledgeAnalysisRequestV11):
            recovered = ResolvedExecutionPlanV29.model_validate(existing.canonical_document)
            if (
                recovered.workflow_id != workflow_id
                or recovered.preset_id != request.execution_preset_id
                or recovered.preset_revision_id != request.execution_preset_revision_id
                or recovered.preset_sha256 != request.execution_preset_sha256
                or recovered.analysis_request_id != request.analysis_request_id
                or recovered.analysis_request_sha256 != request.request_sha256
                or recovered.item_source != request.source
                or recovered.base_analysis != request.base_analysis
                or recovered.workflow_definition_version != workflow_definition_version
                or recovered.workflow_definition_sha256 != workflow_definition_sha256
            ):
                raise ControlPlaneError(
                    "CONTROL_PRESET_INCOMPATIBLE", "stored registered solution plan differs"
                )
            return recovered
        if isinstance(request, KnowledgeAnalysisRequestV10):
            return ResolvedExecutionPlanV9.model_validate(existing.canonical_document)
        if isinstance(request, KnowledgeAnalysisRequestV9):
            return ResolvedExecutionPlanV8.model_validate(existing.canonical_document)
        if isinstance(request.source, EducationalDocumentKnowledgeSourceV4):
            return ResolvedExecutionPlanV5.model_validate(existing.canonical_document)
        if isinstance(request.source, EducationalDocumentKnowledgeSourceV3):
            return ResolvedExecutionPlanV4.model_validate(existing.canonical_document)
        return ResolvedExecutionPlanV2.model_validate(existing.canonical_document)
    preset_record = session.get(ExecutionPresetRevisionRecord, request.execution_preset_revision_id)
    logical = session.get(ExecutionPresetRecord, request.execution_preset_id)
    if (
        preset_record is None
        or logical is None
        or preset_record.preset_id != logical.preset_id
        or preset_record.state != "RELEASED"
        or preset_record.content_sha256 != request.execution_preset_sha256
        or workflow_role_schema_version not in preset_record.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID", "knowledge analysis preset pointer is stale"
        )
    preset = ExecutionPresetRevision.model_validate(preset_record.canonical_document)
    if isinstance(request, KnowledgeAnalysisRequestV11) and (
        preset.preset_id != request.execution_preset_id
        or preset.preset_revision_id != request.execution_preset_revision_id
        or preset.content_sha256 != request.execution_preset_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID", "registered solution preset document differs"
        )
    support_policies = [policy for policy in preset.role_policies if policy.role == "support"]
    if len(support_policies) != 1:
        raise ControlPlaneError(
            "CONTROL_PRESET_ROLE_MISSING", "knowledge analysis preset needs one support policy"
        )
    policy = support_policies[0]
    if policy.worker_pool_key != "support" or policy.reference_bundle is not None:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "knowledge analysis support policy has an incompatible worker or reference bundle",
        )
    knowledge_allowed = request.general_knowledge_mode == "AUXILIARY_UNATTRIBUTED"
    if knowledge_allowed and preset.general_knowledge_policy == "DENY":
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "preset denies requested general knowledge mode"
        )
    candidate = policy.model_candidates[0]
    step = ResolvedStepExecution(
        step_key="analyze",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key="support",
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode=("ALLOWED_WITH_PROVENANCE" if knowledge_allowed else "DENIED"),
    )
    actual_resolved_at = resolved_at or datetime.now(UTC)
    document: dict[str, object] = {
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "KNOWLEDGE_ANALYSIS",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "knowledge-analysis",
        "workflow_definition_version": workflow_definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "analysis_request_id": request.analysis_request_id,
        "analysis_request_sha256": request.request_sha256,
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolved_at": actual_resolved_at.isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    if isinstance(request, KnowledgeAnalysisRequestV12):
        document.update(
            {
                "schema_version": "resolved-execution-plan/34.0",
                "document_source": request.source.model_dump(mode="json"),
                "resolver_version": "34.0.0",
            }
        )
    elif isinstance(request, KnowledgeAnalysisRequestV11):
        document.update(
            {
                "schema_version": "resolved-execution-plan/29.0",
                "item_source": request.source.model_dump(mode="json"),
                "base_analysis": request.base_analysis.model_dump(mode="json"),
                "resolver_version": "29.0.0",
            }
        )
    elif isinstance(request, KnowledgeAnalysisRequestV10):
        document.update(
            {
                "schema_version": "resolved-execution-plan/9.0",
                "item_source": request.source.model_dump(mode="json"),
                "base_analysis": request.base_analysis.model_dump(mode="json"),
                "resolver_version": "9.0.0",
            }
        )
    elif isinstance(request, KnowledgeAnalysisRequestV9):
        document.update(
            {
                "schema_version": "resolved-execution-plan/8.0",
                "item_source": request.source.model_dump(mode="json"),
                "resolver_version": "8.0.0",
            }
        )
    elif isinstance(request.source, EducationalDocumentKnowledgeSourceV4):
        document.update(
            {
                "schema_version": "resolved-execution-plan/5.0",
                "document_source": request.source.model_dump(mode="json"),
                "resolver_version": "5.0.0",
            }
        )
    elif isinstance(request.source, EducationalDocumentKnowledgeSourceV3):
        document.update(
            {
                "schema_version": "resolved-execution-plan/4.0",
                "document_source": request.source.model_dump(mode="json"),
                "resolver_version": "4.0.0",
            }
        )
    else:
        source = request.source.artifact_member
        document.update(
            {
                "schema_version": "resolved-execution-plan/2.0",
                "source_artifact_id": source.artifact_id,
                "source_artifact_revision_id": source.artifact_revision_id,
                "source_member_path": source.member_path,
                "source_materialized_path": source.materialized_path,
                "source_sha256": source.sha256,
                "source_bytes": source.bytes,
                "source_media_type": source.media_type,
                "source_schema_ref": source.schema_ref,
                "resolver_version": "2.0.0",
            }
        )
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    model: (
        ResolvedExecutionPlanV2
        | ResolvedExecutionPlanV4
        | ResolvedExecutionPlanV5
        | ResolvedExecutionPlanV8
        | ResolvedExecutionPlanV9
        | ResolvedExecutionPlanV29
        | ResolvedExecutionPlanV34
    )
    if document["schema_version"] == "resolved-execution-plan/34.0":
        validate_control_contract("resolved-execution-plan-v34", document)
        model = ResolvedExecutionPlanV34.model_validate(document)
    elif document["schema_version"] == "resolved-execution-plan/29.0":
        validate_control_contract("resolved-execution-plan-v29", document)
        model = ResolvedExecutionPlanV29.model_validate(document)
    elif document["schema_version"] == "resolved-execution-plan/9.0":
        validate_control_contract("resolved-execution-plan-v9", document)
        model = ResolvedExecutionPlanV9.model_validate(document)
    elif document["schema_version"] == "resolved-execution-plan/8.0":
        validate_control_contract("resolved-execution-plan-v8", document)
        model = ResolvedExecutionPlanV8.model_validate(document)
    elif document["schema_version"] == "resolved-execution-plan/5.0":
        validate_control_contract("resolved-execution-plan-v5", document)
        model = ResolvedExecutionPlanV5.model_validate(document)
    elif document["schema_version"] == "resolved-execution-plan/4.0":
        validate_control_contract("resolved-execution-plan-v4", document)
        model = ResolvedExecutionPlanV4.model_validate(document)
    else:
        model = ResolvedExecutionPlanV2.model_validate(document)
    record = ResolvedExecutionPlanRecord(
        plan_id=model.plan_id,
        workflow_id=model.workflow_id,
        preset_id=model.preset_id,
        preset_revision_id=model.preset_revision_id,
        capacity_policy_revision_id=model.capacity_policy_revision_id,
        graph_snapshot_revision_id=None,
        evidence_bundle_revision_id=None,
        plan_sha256=model.plan_sha256,
        resolver_version=model.resolver_version,
        canonical_document=model.model_dump(mode="json"),
        resolved_at=model.resolved_at,
    )
    session.add(record)
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=model.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return model


def resolve_legacy_item_extraction_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    request: LegacyItemExtractionRequest,
    resolved_at: datetime | None = None,
) -> ResolvedExecutionPlanV6:
    """Resolve one released private support policy for one exact extraction request."""

    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        return ResolvedExecutionPlanV6.model_validate(existing.canonical_document)
    preset_record = session.get(ExecutionPresetRevisionRecord, request.execution_preset_revision_id)
    logical = session.get(ExecutionPresetRecord, request.execution_preset_id)
    if (
        preset_record is None
        or logical is None
        or preset_record.preset_id != logical.preset_id
        or preset_record.state != "RELEASED"
        or preset_record.content_sha256 != request.execution_preset_sha256
        or workflow_role_schema_version not in preset_record.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID",
            "legacy item extraction preset pointer is stale",
        )
    preset = ExecutionPresetRevision.model_validate(preset_record.canonical_document)
    support_policies = [policy for policy in preset.role_policies if policy.role == "support"]
    if len(support_policies) != 1:
        raise ControlPlaneError(
            "CONTROL_PRESET_ROLE_MISSING",
            "legacy item extraction preset needs one support policy",
        )
    policy = support_policies[0]
    if (
        policy.worker_pool_key != "legacy-extraction"
        or policy.reference_bundle is not None
        or preset.general_knowledge_policy != "DENY"
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "legacy item extraction policy must be source-only private support",
        )
    candidate = policy.model_candidates[0]
    step = ResolvedStepExecution(
        step_key="extract",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key="legacy-extraction",
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="DENIED",
    )
    document: dict[str, object] = {
        "schema_version": "resolved-execution-plan/6.0",
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "KNOWLEDGE_ANALYSIS",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "legacy-item-extraction",
        "workflow_definition_version": workflow_definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "extraction_request": request.model_dump(mode="json"),
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolver_version": "6.0.0",
        "resolved_at": (resolved_at or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    validate_control_contract("resolved-execution-plan-v6", document)
    model = ResolvedExecutionPlanV6.model_validate(document)
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=model.plan_id,
            workflow_id=model.workflow_id,
            preset_id=model.preset_id,
            preset_revision_id=model.preset_revision_id,
            capacity_policy_revision_id=model.capacity_policy_revision_id,
            graph_snapshot_revision_id=None,
            evidence_bundle_revision_id=None,
            plan_sha256=model.plan_sha256,
            resolver_version=model.resolver_version,
            canonical_document=model.model_dump(mode="json"),
            resolved_at=model.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=model.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return model


def resolve_external_item_learning_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    work: ExternalItemLearningWorkInput | OfficeItemLearningWorkInput,
    resolved_at: datetime | None = None,
    expected_preset: ExecutionPresetRevision | None = None,
    execution_preset_key: str | None = None,
) -> ResolvedExecutionPlanV27 | ResolvedExecutionPlanV28 | ResolvedExecutionPlanV32:
    """Pin creative source instructions to the existing bounded support pool.

    This resolver only records policy and input identity. Its caller must reauthorize
    the current Catalog source and page Artifact before a claim or worker staging.
    """

    profile = creative_learning_profile_for_protocol(workflow_role_schema_version)
    if execution_preset_key is not None and execution_preset_key != profile.preset_key:
        profile = creative_learning_profile_for_preset(
            profile.definition_version, execution_preset_key
        )
        if expected_preset is None:
            raise ControlPlaneError("CONTROL_PRESET_POINTER_INVALID", "exact purpose pin required")
    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        plan = parse_creative_learning_execution_plan(existing.canonical_document)
        if (
            plan.plan_sha256 != existing.plan_sha256
            or plan.schema_version != profile.plan_schema_version
            or plan.workflow_definition_version != profile.definition_version
            or plan.work_input != work
            or plan.workflow_definition_sha256 != workflow_definition_sha256
            or (
                expected_preset is not None
                and (plan.preset_id, plan.preset_revision_id, plan.preset_sha256)
                != (
                    expected_preset.preset_id,
                    expected_preset.preset_revision_id,
                    expected_preset.content_sha256,
                )
            )
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_CONFLICT", "creative workflow already has different pinned inputs"
            )
        return plan

    preset = lock_current_execution_preset(
        session,
        preset_key=profile.preset_key,
        workflow_role_schema_version=workflow_role_schema_version,
    )
    if expected_preset is not None and (
        preset.preset_id,
        preset.preset_revision_id,
        preset.content_sha256,
    ) != (
        expected_preset.preset_id,
        expected_preset.preset_revision_id,
        expected_preset.content_sha256,
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_STALE", "creative preset changed before pin"
        )
    if (
        len(preset.role_policies) != 1
        or preset.general_knowledge_policy != "DENY"
        or preset.role_policies[0].role != WorkerRole.SUPPORT
        or preset.role_policies[0].worker_pool_key != "support"
        or preset.role_policies[0].reference_bundle is not None
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "creative learning requires one bounded support role"
        )
    policy = preset.role_policies[0]
    candidate = policy.model_candidates[0]
    step = ResolvedStepExecution(
        step_key="extract",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key="support",
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="DENIED",
    )
    document: dict[str, object] = {
        "schema_version": profile.plan_schema_version,
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "KNOWLEDGE_ANALYSIS",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "external-item-learning",
        "workflow_definition_version": profile.definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "work_input": work.model_dump(mode="json"),
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolver_version": profile.resolver_version,
        "resolved_at": (resolved_at or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    validate_control_contract(profile.plan_contract, document)
    plan = parse_creative_learning_execution_plan(document)
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=plan.plan_id,
            workflow_id=plan.workflow_id,
            preset_id=plan.preset_id,
            preset_revision_id=plan.preset_revision_id,
            capacity_policy_revision_id=plan.capacity_policy_revision_id,
            graph_snapshot_revision_id=None,
            evidence_bundle_revision_id=None,
            plan_sha256=plan.plan_sha256,
            resolver_version=plan.resolver_version,
            canonical_document=plan.model_dump(mode="json"),
            resolved_at=plan.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=plan.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return plan


def resolve_legacy_item_editorial_compatibility_plan(
    session: Session,
    *,
    workflow_id: str,
    workflow_definition_version: str,
    workflow_definition_sha256: str,
    workflow_role_schema_version: str,
    request: LegacyItemEditorialCompatibilityRequest,
    resolved_at: datetime | None = None,
) -> ResolvedExecutionPlanV7:
    """Resolve one source-only support plan over an approved Item and exact team authorities."""

    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == workflow_id
        )
    )
    if existing is not None:
        return ResolvedExecutionPlanV7.model_validate(existing.canonical_document)
    logical = session.scalar(
        select(ExecutionPresetRecord).where(
            ExecutionPresetRecord.preset_key == "legacy-item-editorial-compatibility"
        )
    )
    preset_record = (
        session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
        if logical is not None and logical.current_revision_id is not None
        else None
    )
    if (
        logical is None
        or logical.state != "ACTIVE"
        or preset_record is None
        or preset_record.preset_id != logical.preset_id
        or preset_record.state != "RELEASED"
        or workflow_role_schema_version not in preset_record.compatible_workflow_protocols
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POINTER_INVALID",
            "editorial compatibility preset is not published",
        )
    preset = ExecutionPresetRevision.model_validate(preset_record.canonical_document)
    support_policies = [policy for policy in preset.role_policies if policy.role == "support"]
    if len(support_policies) != 1:
        raise ControlPlaneError(
            "CONTROL_PRESET_ROLE_MISSING",
            "editorial compatibility preset needs one support policy",
        )
    policy = support_policies[0]
    if (
        policy.worker_pool_key != "support"
        or policy.reference_bundle is not None
        or preset.general_knowledge_policy != "DENY"
        or policy.sandbox != "read-only"
        or policy.network != "disabled"
    ):
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID",
            "editorial compatibility must use a source-only support policy",
        )
    candidate = policy.model_candidates[0]
    step = ResolvedStepExecution(
        step_key="assess",
        role=WorkerRole.SUPPORT,
        model=candidate.model,
        reasoning_effort=candidate.reasoning_effort,
        instruction_bundle=policy.instruction_bundle,
        reference_bundle=None,
        worker_pool_key="support",
        timeout_seconds=policy.timeout_seconds,
        sandbox=policy.sandbox,
        network=policy.network,
        general_knowledge_mode="DENIED",
    )
    document: dict[str, object] = {
        "schema_version": "resolved-execution-plan/7.0",
        "plan_id": new_execution_plan_id(),
        "workflow_id": workflow_id,
        "workload_class": "KNOWLEDGE_ANALYSIS",
        "preset_id": preset.preset_id,
        "preset_revision_id": preset.preset_revision_id,
        "preset_sha256": preset.content_sha256,
        "workflow_definition_key": "legacy-item-editorial-compatibility",
        "workflow_definition_version": workflow_definition_version,
        "workflow_definition_sha256": workflow_definition_sha256,
        "compatibility_request": request.model_dump(mode="json"),
        "capacity_policy_revision_id": preset.capacity_policy_revision_id,
        "steps": [step.model_dump(mode="json")],
        "resolver_version": "7.0.0",
        "resolved_at": (resolved_at or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
        "plan_sha256": "sha256:" + "0" * 64,
    }
    document["plan_sha256"] = compute_control_document_hash(document, "plan_sha256")
    validate_control_contract("resolved-execution-plan-v7", document)
    model = ResolvedExecutionPlanV7.model_validate(document)
    session.add(
        ResolvedExecutionPlanRecord(
            plan_id=model.plan_id,
            workflow_id=model.workflow_id,
            preset_id=model.preset_id,
            preset_revision_id=model.preset_revision_id,
            capacity_policy_revision_id=model.capacity_policy_revision_id,
            graph_snapshot_revision_id=None,
            evidence_bundle_revision_id=None,
            plan_sha256=model.plan_sha256,
            resolver_version=model.resolver_version,
            canonical_document=model.model_dump(mode="json"),
            resolved_at=model.resolved_at,
        )
    )
    session.flush()
    session.add(
        ResolvedExecutionPlanStepRecord(
            plan_id=model.plan_id,
            step_key=step.step_key,
            role=step.role,
            model=step.model,
            reasoning_effort=step.reasoning_effort,
            instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
            reference_bundle_revision_id=None,
            worker_pool_key=step.worker_pool_key,
            timeout_seconds=step.timeout_seconds,
            sandbox=step.sandbox,
            network=step.network,
            general_knowledge_mode=step.general_knowledge_mode,
        )
    )
    session.flush()
    return model
