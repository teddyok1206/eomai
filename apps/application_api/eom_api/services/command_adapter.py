"""Application command adapter reusing established domain application services."""

from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any, Literal

from eom_api_contracts.assessment_assemblies import (
    CreateMockExamAssemblyRequest,
    CreatePlannedMockExamAssemblyRequest,
)
from eom_api_contracts.content_packs import ActivateContentPackRequest
from eom_api_contracts.customer_support import CreateCustomerSupportCaseRequest
from eom_api_contracts.deliverables import CreateDeliverableRequest
from eom_api_contracts.items import ItemRetirementRequest, StructuredItemContentImportRequest
from eom_api_contracts.usage import CreateUsagePlanRequest, FulfillUsagePlanRequest
from eom_api_contracts.workflows import (
    ContentTeamItemBriefRequestV3,
    ContentTeamItemBriefRequestV4,
    ContentTeamItemBriefRequestV5,
    KnowledgeItemBriefRequestV2,
    WorkflowActionRequest,
    WorkflowExpectedResolutionV1,
    WorkflowStartRequest,
)
from eom_catalog_contracts import (
    ContentTeamMaterialRequirementV2,
    CreateDeliverable,
    CreateDocumentReviewTextbookEvidenceCommand,
    CreateItemProductionEvidenceCommand,
    CreateMockExamAssemblyCommand,
    CreatePlannedMockExamAssemblyCommand,
    CreateUsagePlan,
    DocumentReviewTextbookEvidenceSource,
    EducationalRetrievalRequirement,
    EducationalRetrievalRequirementV2,
    EducationalRetrievalRequirementV3,
    EvidenceBudget,
    EvidenceBundlePublicationResultV5,
    FulfillUsagePlan,
    IntegratedScienceCurriculumContractError,
    IntegratedScienceCurriculumScope,
    ReviewedItemContentImportCommand,
    derive_item_content_material_requirement_v2,
    resolve_integrated_science_curriculum_scope,
)
from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_service.content_pack_service import ContentPackService
from eom_catalog_service.registry_service import RegistryService
from eom_catalog_service.usage_service import UsageLedgerService
from eom_catalog_service.workflow_catalog import WorkflowCatalogService
from eom_identifiers import content_sha256
from eom_operator_identity import ActorContext, PermissionKey
from eom_orchestrator.control_models import ResolvedExecutionPlanRecord
from eom_orchestrator.control_service import ControlPlaneError, ResolvedPlanDependencyEvidence
from eom_orchestrator.database import build_session_factory, transaction
from eom_orchestrator.execution_resolver import (
    ExecutionStepRequirement,
    current_knowledge_backed_preset,
    lock_current_execution_preset,
    pinned_knowledge_backed_preset,
    resolve_customer_support_plan,
    resolve_execution_plan,
    resolve_knowledge_backed_execution_plan,
    resolve_paired_document_review_plan,
    resolve_pdf_document_review_plan,
    validate_educational_retrieval_policy,
)
from eom_workflow import (
    AgentStep,
    CustomerSupportCase,
    CustomerSupportDiagnostics,
    PairedDocumentReviewRequest,
    PairedDocumentReviewRequestV2,
    PdfDocumentReviewRequest,
    PdfDocumentReviewRequestV2,
    ResolvedExecutionPlan,
    ResolvedExecutionPlanV3,
    WorkflowRequest,
    compile_definition_data,
)
from eom_workflow.control_plane import (
    REGISTERED_VARIATION_PRESET_KEYS,
    RegisteredVariationLevel,
    RegisteredVariationPlanInput,
    ResolvedExecutionPlanV43,
    WorkerRole,
    registered_variation_preset_key,
)
from eom_workflow.schemas import result_schema_protocol
from eom_workflow.similarity_control import parse_post_registration_grounded_plan
from eom_workflow.single_document_review_contract import (
    EXTENDED_SINGLE_DOCUMENT_REVIEW,
    TEXTBOOK_SINGLE_DOCUMENT_REVIEW,
    single_document_review_contract_for_definition,
)
from eom_workflow_runner.errors import WorkflowError, WorkflowErrorCode
from eom_workflow_runner.item_similarity_preparation import SupportedPreparedItemSimilarity
from eom_workflow_runner.models import (
    WorkflowCommandRecord,
    WorkflowDefinitionRecord,
    WorkflowInstanceRecord,
)
from eom_workflow_runner.repository import (
    CommandType,
    active_approval,
    admitted_workflow_definition,
    create_workflow_instance,
    enqueue_command,
    load_persisted_workflow_request,
    workflow_request_storage_document,
)
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from eom_api.errors import ApiError
from eom_api.services.catalog_application_client import (
    CatalogApplicationClient,
    CatalogApplicationClientError,
)
from eom_api.services.current_item_authoring_admission import (
    require_current_item_authoring_grounding,
    require_current_item_authoring_pack,
)
from eom_api.services.item_similarity_start import (
    CheckedSimilarityStart,
    check_similarity_not_offered,
    check_similarity_start,
    require_similarity_start_replay,
    require_similarity_start_resolution,
    selected_workflow_resolution,
    similarity_start_context,
)
from eom_api.services.reference_item_start_ports import (
    ReferenceItemSimilarityNotOffered,
    ReferenceItemStartPending,
    ReferenceItemStartPreparationPort,
)


def new_api_command_id() -> str:
    return f"apicmd_{secrets.token_hex(16)}"


def _workflow_request_from_api(request: WorkflowStartRequest) -> WorkflowRequest:
    """Resolve presentation-only curriculum identity before any workflow side effect."""

    item_brief_data: dict[str, Any] | None = None
    curriculum_scope: IntegratedScienceCurriculumScope | None = None
    if request.item_brief is not None:
        item_brief_data = request.item_brief.model_dump(mode="json")
        if isinstance(
            request.item_brief,
            (
                KnowledgeItemBriefRequestV2,
                ContentTeamItemBriefRequestV3,
                ContentTeamItemBriefRequestV4,
                ContentTeamItemBriefRequestV5,
            ),
        ):
            item_brief_data.pop("curriculum_selected_unit_key")
            selected_unit_key = request.item_brief.curriculum_selected_unit_key
            if selected_unit_key is not None:
                try:
                    curriculum_scope = resolve_integrated_science_curriculum_scope(
                        selected_unit_key
                    )
                except IntegratedScienceCurriculumContractError as exc:
                    raise ApiError(
                        422,
                        "WORKFLOW_CURRICULUM_SELECTION_INVALID",
                        "Curriculum selection is invalid",
                        "The selected curriculum unit does not exist in the pinned outline.",
                    ) from exc
            item_brief_data["curriculum_scope"] = (
                curriculum_scope.model_dump(mode="json") if curriculum_scope is not None else None
            )
    retrieval_data = (
        request.educational_retrieval.model_dump(mode="json")
        if request.educational_retrieval is not None
        else None
    )
    exact_variation = isinstance(
        request.educational_retrieval,
        EducationalRetrievalRequirementV2,
    )
    if (
        isinstance(
            request.item_brief,
            (
                KnowledgeItemBriefRequestV2,
                ContentTeamItemBriefRequestV3,
                ContentTeamItemBriefRequestV4,
                ContentTeamItemBriefRequestV5,
            ),
        )
        and retrieval_data is not None
    ):
        if curriculum_scope is None:
            raise ApiError(
                422,
                "WORKFLOW_CURRICULUM_SELECTION_INVALID",
                "Curriculum selection is invalid",
                "Graph-grounded item authoring requires one curriculum selection.",
            )
        if not exact_variation or isinstance(
            request.educational_retrieval, EducationalRetrievalRequirementV3
        ):
            retrieval_data["curriculum_root_key"] = curriculum_scope.graph_root_stable_key
            retrieval_data["topic_keys"] = []
    if retrieval_data is not None:
        retrieval_model = (
            EducationalRetrievalRequirementV3
            if isinstance(request.educational_retrieval, EducationalRetrievalRequirementV3)
            else EducationalRetrievalRequirementV2
            if exact_variation
            else EducationalRetrievalRequirement
        )
        retrieval_data = retrieval_model.model_validate(retrieval_data).model_dump(mode="json")
    request_data: dict[str, Any] = {
        "request_name": request.request_name,
        "image_mode": request.image_mode,
        "execution_preset_key": request.execution_preset_key,
        "educational_retrieval": retrieval_data,
        "production_occurrence": (
            request.production_occurrence.model_dump(mode="json")
            if request.production_occurrence is not None
            else None
        ),
        "expected_resolution": (
            request.expected_resolution.model_dump(mode="json")
            if request.expected_resolution is not None
            else None
        ),
    }
    if request.pack_key is not None:
        knowledge_request = request.request_name == "KNOWLEDGE_ITEM_REQUEST"
        generated_request = request.request_name == "GENERATED_KNOWLEDGE_ITEM_REQUEST"
        content_team_request = isinstance(request.item_brief, ContentTeamItemBriefRequestV3)
        request_data.update(
            {
                "content_pack": {
                    "pack_key": request.pack_key,
                    "environment": request.environment,
                },
                "profiles": {
                    "authoring": (
                        "knowledge-authoring"
                        if knowledge_request
                        else (
                            "generated-knowledge-authoring"
                            if generated_request
                            else "authoring-default"
                        )
                    ),
                    "review": (
                        "knowledge-review"
                        if knowledge_request
                        else (
                            "generated-knowledge-review" if generated_request else "review-default"
                        )
                    ),
                    "image": (
                        "fixed-stimulus-review"
                        if knowledge_request
                        else None
                        if content_team_request and request.image_mode == "skip"
                        else "generated-stimulus-drawing"
                        if generated_request
                        else "image-placeholder"
                    ),
                    "registration": (
                        "structured-registration"
                        if knowledge_request
                        else (
                            "generated-structured-registration"
                            if generated_request
                            else "registration-default"
                        )
                    ),
                },
                "source_intake": {"batch_ids": list(request.source_intake_batch_ids)},
                "registry_intent": {
                    "mode": request.registry_mode,
                    "item_id": request.item_id,
                    "base_revision_id": request.base_revision_id,
                },
            }
        )
        if knowledge_request or generated_request:
            assert item_brief_data is not None
            request_data["item_brief"] = item_brief_data
        if knowledge_request:
            assert request.stimulus_asset_key is not None
            request_data["stimulus_asset"] = {"asset_key": request.stimulus_asset_key}
    return WorkflowRequest.model_validate(request_data)


class CommandAdapter:
    def __init__(
        self,
        engine: Engine,
        *,
        catalog_application: CatalogApplicationClient | None = None,
    ) -> None:
        self.engine = engine
        self.sessions = build_session_factory(engine)
        self.catalog = WorkflowCatalogService(engine)
        self.content_packs = ContentPackService(engine)
        self.registry = RegistryService(engine)
        self.catalog_application = catalog_application or CatalogApplicationClient()
        self.usage = UsageLedgerService(engine)

    def start_workflow(
        self,
        request: WorkflowStartRequest,
        actor: ActorContext,
        *,
        idempotency_key: str,
        prepared_similarity: SupportedPreparedItemSimilarity | None = None,
    ) -> tuple[str, str, int]:
        result = self._start_workflow(
            request,
            actor,
            idempotency_key=idempotency_key,
            prepared_similarity=prepared_similarity,
            reference_preparation=None,
        )
        assert isinstance(result, tuple)
        return result

    def start_reference_workflow(
        self,
        request: WorkflowStartRequest,
        actor: ActorContext,
        *,
        idempotency_key: str,
        preparation: ReferenceItemStartPreparationPort,
    ) -> tuple[str, str, int] | ReferenceItemStartPending:
        """Pending auxiliary work never creates an authoring Workflow or first plan."""
        return self._start_workflow(
            request,
            actor,
            idempotency_key=idempotency_key,
            prepared_similarity=None,
            reference_preparation=preparation,
        )

    def start_registered_item_variation(
        self,
        request: WorkflowStartRequest,
        actor: ActorContext,
        *,
        idempotency_key: str,
        variation: RegisteredVariationPlanInput,
    ) -> tuple[str, str, int]:
        """Trusted producer only; public Workflow requests cannot select this mode."""
        if actor.actor_id != variation.actor_id or not {
            PermissionKey.ITEM_READ,
            PermissionKey.WORKFLOW_START,
            PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE,
        }.issubset(actor.permissions):
            raise ApiError(
                403,
                "VARIATION_OPERATOR_INELIGIBLE",
                "Variation operator not eligible",
                "Starting a variation requires current item, workflow and knowledge access.",
            )
        result = self._start_workflow(
            request,
            actor,
            idempotency_key=idempotency_key,
            prepared_similarity=None,
            reference_preparation=None,
            registered_variation=variation,
        )
        assert isinstance(result, tuple)
        return result

    def pin_item_production_release(
        self, request: WorkflowStartRequest
    ) -> WorkflowExpectedResolutionV1:
        """Read the current released authoring controls without retrieving or launching."""
        normalized = _workflow_request_from_api(request)
        if normalized.execution_preset_key not in REGISTERED_VARIATION_PRESET_KEYS | {
            "knowledge-grounded-item"
        }:
            raise ValueError("not a supported Item production preset")
        assert normalized.execution_preset_key is not None
        assert normalized.educational_retrieval is not None
        with self.sessions() as session:
            definition = admitted_workflow_definition(
                session,
                definition_key=request.definition_key,
                definition_version=request.definition_version,
            )
            if definition is None:
                raise ApiError(
                    409,
                    "WORKFLOW_DEFINITION_NOT_FOUND",
                    "Workflow definition not found",
                    "The compatible variation workflow is not active.",
                )
            compiled = compile_definition_data(
                definition.canonical_definition,
                definition.source_path,
                {"authoring", "image", "review", "item_management"},
            )
            protocols = {
                result_schema_protocol(step.result_schema)
                for step in compiled.definition.steps
                if isinstance(step, AgentStep)
            }
            if len(protocols) != 1:
                raise ApiError(
                    409,
                    "WORKFLOW_DEFINITION_INVALID",
                    "Workflow definition invalid",
                    "The variation workflow has inconsistent role protocols.",
                )
            try:
                preset = current_knowledge_backed_preset(
                    session,
                    preset_key=normalized.execution_preset_key,
                    workflow_role_schema_version=str(next(iter(protocols))),
                )
                validate_educational_retrieval_policy(preset, normalized.educational_retrieval)
            except ControlPlaneError as exc:
                raise ApiError(
                    409,
                    exc.code,
                    "Variation preset unavailable",
                    "Publish the selected Shallow or Deep preset before starting.",
                ) from exc
            context = self.catalog.bind_request(
                normalized,
                definition_key=request.definition_key,
                definition_version=request.definition_version,
                session=session,
            )
            require_current_item_authoring_pack(normalized, context)
            return WorkflowExpectedResolutionV1.model_validate(
                selected_workflow_resolution(
                    definition=definition,
                    runtime_context=context,
                    preset=preset,
                    preset_key=normalized.execution_preset_key,
                ).model_dump(mode="json")
            )

    def observe_accepted_registered_variation(
        self,
        *,
        idempotency_key: str,
        operator_id: str,
        level: RegisteredVariationLevel,
        target: OriginItemRevisionPointer,
        expected: WorkflowExpectedResolutionV1,
    ) -> str | None:
        """Recover a committed receipt without reopening the source or running the workflow."""
        with self.sessions() as session:
            row = session.scalar(
                select(WorkflowInstanceRecord).where(
                    WorkflowInstanceRecord.idempotency_key == idempotency_key
                )
            )
            if row is None:
                return None
            plan = self._registered_variation_plan(session, row)
            if (
                row.created_actor_type != "human"
                or row.created_actor_id != operator_id
                or plan is None
                or plan.registered_variation.actor_id != operator_id
                or plan.registered_variation.level != level
                or plan.registered_variation.source.target != target
                or row.runtime_context.get("accepted_resolution")
                != expected.model_dump(mode="json")
            ):
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_COMMAND_DUPLICATE,
                    "registered variation admission receipt differs",
                )
            return row.workflow_id

    def _start_workflow(
        self,
        request: WorkflowStartRequest,
        actor: ActorContext,
        *,
        idempotency_key: str,
        prepared_similarity: SupportedPreparedItemSimilarity | None,
        reference_preparation: ReferenceItemStartPreparationPort | None,
        registered_variation: RegisteredVariationPlanInput | None = None,
    ) -> tuple[str, str, int] | ReferenceItemStartPending:
        workflow_request = _workflow_request_from_api(request)
        if registered_variation is not None:
            if (
                request.definition_version != "1.16.0"
                or workflow_request.request_name != "GENERATED_KNOWLEDGE_ITEM_REQUEST"
                or workflow_request.execution_preset_key
                != registered_variation_preset_key(registered_variation.level)
                or workflow_request.production_occurrence is None
                or workflow_request.expected_resolution is None
                or type(workflow_request.educational_retrieval)
                is not EducationalRetrievalRequirement
                or prepared_similarity is not None
                or reference_preparation is not None
            ):
                raise ApiError(
                    422,
                    "VARIATION_REQUEST_INVALID",
                    "Variation request invalid",
                    "The internal variation does not match the workflow or preset.",
                )
        elif workflow_request.execution_preset_key in REGISTERED_VARIATION_PRESET_KEYS:
            raise ApiError(
                422,
                "VARIATION_REQUEST_INVALID",
                "Variation request invalid",
                "The variation preset requires an exact registered original from a variation run.",
            )
        # Private trusted producer handoff only; never a public request field,
        # source permission grant or native executor constructed inside the API.
        checked_similarity = (
            check_similarity_start(prepared_similarity, workflow_request, actor)
            if prepared_similarity is not None
            else None
        )
        replay = self._workflow_start_replay(
            workflow_request,
            actor=actor,
            idempotency_key=idempotency_key,
            definition_key=request.definition_key,
            definition_version=request.definition_version,
            similarity=checked_similarity,
            registered_variation=registered_variation,
        )
        if replay is not None:
            return replay
        require_current_item_authoring_grounding(workflow_request)
        past_exam_source_material_requirement: ContentTeamMaterialRequirementV2 | None = None
        knowledge_preset = None
        knowledge_evidence = None
        compiled_item_definition = None
        preflight_definition: WorkflowDefinitionRecord | None = None
        preflight_definition_hash: str | None = None
        if workflow_request.educational_retrieval is not None:
            with self.sessions() as preflight_session:
                preflight_definition = admitted_workflow_definition(
                    preflight_session,
                    definition_key=request.definition_key,
                    definition_version=request.definition_version,
                )
                if preflight_definition is None:
                    raise ApiError(
                        404,
                        "WORKFLOW_DEFINITION_NOT_FOUND",
                        "Workflow definition not found",
                        "The requested active workflow definition does not exist.",
                    )
                self._require_expected_definition(workflow_request, preflight_definition)
                assert workflow_request.execution_preset_key is not None
                compiled_preflight = compile_definition_data(
                    preflight_definition.canonical_definition,
                    preflight_definition.source_path,
                    {"authoring", "image", "review", "item_management"},
                )
                compiled_item_definition = compiled_preflight
                role_protocols = {
                    result_schema_protocol(step.result_schema)
                    for step in compiled_preflight.definition.steps
                    if isinstance(step, AgentStep)
                }
                if len(role_protocols) != 1:
                    raise ApiError(
                        409,
                        "WORKFLOW_DEFINITION_INVALID",
                        "Workflow definition invalid",
                        "The workflow definition has inconsistent role protocols.",
                    )
                try:
                    expected = workflow_request.expected_resolution
                    knowledge_preset = (
                        pinned_knowledge_backed_preset(
                            preflight_session,
                            preset_id=expected.execution_preset_id,
                            preset_revision_id=expected.execution_preset_revision_id,
                            preset_key=expected.execution_preset_key,
                            preset_content_sha256=expected.execution_preset_content_sha256,
                            workflow_role_schema_version=str(next(iter(role_protocols))),
                        )
                        if expected is not None
                        else current_knowledge_backed_preset(
                            preflight_session,
                            preset_key=workflow_request.execution_preset_key,
                            workflow_role_schema_version=str(next(iter(role_protocols))),
                        )
                    )
                    validate_educational_retrieval_policy(
                        knowledge_preset, workflow_request.educational_retrieval
                    )
                except ControlPlaneError as exc:
                    raise ApiError(
                        409,
                        exc.code,
                        "Execution preset unavailable",
                        "The selected execution preset is not published for this workflow.",
                    ) from exc
                preflight_definition_hash = preflight_definition.definition_hash
            past_exam_source_material_requirement = (
                self._resolve_past_exam_source_material_requirement(workflow_request)
            )
            requester_role = self._knowledge_requester_role(actor)
            requester_permission_keys = tuple(
                sorted(permission.value for permission in actor.permissions)
            )
            solution_evidence_requirement: Literal["NONE", "REQUIRE_ACCEPTED_SOLUTION_REPORT"] = (
                "REQUIRE_ACCEPTED_SOLUTION_REPORT"
                if request.definition_version
                in {
                    "1.11.0",
                    "1.12.0",
                    "1.13.0",
                    "1.14.0",
                    "1.15.0",
                    "1.16.0",
                }
                else "NONE"
            )
            command_value = {
                "operation": "CREATE_ITEM_PRODUCTION_EVIDENCE",
                "requirement": workflow_request.educational_retrieval.model_dump(mode="json"),
                "evidence_budget": knowledge_preset.retrieval_policy.maximum_budget.model_dump(
                    mode="json"
                ),
                "access_policy_revision_id": (
                    knowledge_preset.retrieval_policy.access_policy_revision_id
                ),
                "access_policy_sha256": knowledge_preset.retrieval_policy.access_policy_sha256,
                "requester_role": requester_role,
                "requester_permission_keys": list(requester_permission_keys),
                "requested_by": actor.actor_id,
                "solution_evidence_requirement": solution_evidence_requirement,
            }
            evidence_command = CreateItemProductionEvidenceCommand(
                operation="CREATE_ITEM_PRODUCTION_EVIDENCE",
                requirement=workflow_request.educational_retrieval,
                evidence_budget=knowledge_preset.retrieval_policy.maximum_budget,
                access_policy_revision_id=(
                    knowledge_preset.retrieval_policy.access_policy_revision_id
                ),
                access_policy_sha256=knowledge_preset.retrieval_policy.access_policy_sha256,
                requester_role=requester_role,
                requester_permission_keys=requester_permission_keys,
                requested_by=actor.actor_id,
                solution_evidence_requirement=solution_evidence_requirement,
                idempotency_key=idempotency_key,
                submission_sha256=content_sha256(command_value),
            )
            knowledge_evidence = self.catalog_application.create_item_production_evidence(
                evidence_command
            )
        if reference_preparation is not None:
            if (
                knowledge_preset is None
                or preflight_definition is None
                or not isinstance(knowledge_evidence, EvidenceBundlePublicationResultV5)
                or workflow_request.execution_preset_key is None
            ):
                raise ApiError(
                    409,
                    "CONTROL_SIMILARITY_PREPARATION_INVALID",
                    "Reference preparation unavailable",
                    "A compatible reference request and accepted Evidence are required.",
                )
            with self.sessions() as selection_session:
                selection_context = self.catalog.bind_request(
                    workflow_request,
                    definition_key=request.definition_key,
                    definition_version=request.definition_version,
                    past_exam_source_material_requirement=past_exam_source_material_requirement,
                    session=selection_session,
                )
                require_current_item_authoring_pack(workflow_request, selection_context)
                selected_resolution = selected_workflow_resolution(
                    definition=preflight_definition,
                    runtime_context=selection_context,
                    preset=knowledge_preset,
                    preset_key=workflow_request.execution_preset_key,
                )
            reference = reference_preparation.prepare(
                actor,
                workflow_request=workflow_request,
                expected_resolution=selected_resolution,
                evidence=knowledge_evidence,
                preset=knowledge_preset,
                idempotency_key=idempotency_key,
            )
            if isinstance(reference, ReferenceItemStartPending):
                return reference
            if isinstance(reference, ReferenceItemSimilarityNotOffered):
                check_similarity_not_offered(
                    reference,
                    request=workflow_request,
                    expected_resolution=selected_resolution,
                    evidence=knowledge_evidence,
                    preset=knowledge_preset,
                )
            else:
                checked_similarity = check_similarity_start(reference, workflow_request, actor)
        with transaction(self.sessions) as session:
            definition = admitted_workflow_definition(
                session,
                definition_key=request.definition_key,
                definition_version=request.definition_version,
            )
            if definition is None:
                raise ApiError(
                    404,
                    "WORKFLOW_DEFINITION_NOT_FOUND",
                    "Workflow definition not found",
                    "The requested active workflow definition does not exist.",
                )
            self._require_expected_definition(workflow_request, definition)
            if (
                preflight_definition_hash is not None
                and definition.definition_hash != preflight_definition_hash
            ):
                raise ApiError(
                    409,
                    "WORKFLOW_DEFINITION_CHANGED",
                    "Workflow definition changed",
                    "The workflow definition changed during evidence resolution.",
                )
            transaction_preset = None
            if workflow_request.expected_resolution is not None:
                compiled_resolution = compile_definition_data(
                    definition.canonical_definition,
                    definition.source_path,
                    {"authoring", "image", "review", "item_management"},
                )
                compiled_item_definition = compiled_resolution
                resolution_protocols = {
                    result_schema_protocol(step.result_schema)
                    for step in compiled_resolution.definition.steps
                    if isinstance(step, AgentStep)
                }
                if len(resolution_protocols) != 1:
                    raise ApiError(
                        409,
                        "WORKFLOW_DEFINITION_INVALID",
                        "Workflow definition invalid",
                        "The workflow definition has inconsistent role protocols.",
                    )
                expected = workflow_request.expected_resolution
                try:
                    transaction_preset = pinned_knowledge_backed_preset(
                        session,
                        preset_id=expected.execution_preset_id,
                        preset_revision_id=expected.execution_preset_revision_id,
                        preset_key=expected.execution_preset_key,
                        preset_content_sha256=expected.execution_preset_content_sha256,
                        workflow_role_schema_version=str(next(iter(resolution_protocols))),
                    )
                except ControlPlaneError as exc:
                    raise ApiError(
                        409,
                        exc.code,
                        "Execution preset unavailable",
                        "The expected execution preset does not resolve exactly.",
                    ) from exc
            runtime_context = (
                self.catalog.bind_request(
                    workflow_request,
                    definition_key=definition.definition_key,
                    definition_version=definition.definition_version,
                    past_exam_source_material_requirement=(past_exam_source_material_requirement),
                    session=session,
                )
                if workflow_request.content_pack is not None
                else None
            )
            require_current_item_authoring_pack(workflow_request, runtime_context)
            if runtime_context is not None and workflow_request.expected_resolution is not None:
                expected = workflow_request.expected_resolution
                pack = runtime_context["content_pack"]
                assert transaction_preset is not None
                runtime_context["accepted_resolution"] = {
                    "schema_version": expected.schema_version,
                    "workflow_definition_key": definition.definition_key,
                    "workflow_definition_version": definition.definition_version,
                    "workflow_definition_sha256": definition.definition_hash,
                    "content_pack_release_id": str(pack["release_id"]),
                    "content_pack_key": str(pack["pack_key"]),
                    "content_pack_version": str(pack["version"]),
                    "content_pack_bundle_sha256": str(pack["release_sha256"]),
                    "content_pack_source_tree_sha256": str(pack["source_tree_sha256"]),
                    "execution_preset_id": transaction_preset.preset_id,
                    "execution_preset_revision_id": transaction_preset.preset_revision_id,
                    "execution_preset_key": expected.execution_preset_key,
                    "execution_preset_content_sha256": transaction_preset.content_sha256,
                }
            completed_preset_revision_id = None
            if (
                workflow_request.execution_preset_key is not None
                and workflow_request.expected_resolution is None
            ):
                if knowledge_preset is not None:
                    completed_preset_revision_id = knowledge_preset.preset_revision_id
                else:
                    compiled_item_definition = compile_definition_data(
                        definition.canonical_definition,
                        definition.source_path,
                        {"authoring", "image", "review", "item_management"},
                    )
                    role_protocols = {
                        result_schema_protocol(step.result_schema)
                        for step in compiled_item_definition.definition.steps
                        if isinstance(step, AgentStep)
                    }
                    if len(role_protocols) != 1:
                        raise ApiError(
                            409,
                            "WORKFLOW_DEFINITION_INVALID",
                            "Workflow definition invalid",
                            "The workflow definition has inconsistent role protocols.",
                        )
                    try:
                        current_preset = lock_current_execution_preset(
                            session,
                            preset_key=workflow_request.execution_preset_key,
                            workflow_role_schema_version=str(next(iter(role_protocols))),
                        )
                    except ControlPlaneError as exc:
                        raise ApiError(
                            409,
                            exc.code,
                            "Execution preset unavailable",
                            "The current execution preset is not published for this workflow.",
                        ) from exc
                    completed_preset_revision_id = current_preset.preset_revision_id
            workflow, created = create_workflow_instance(
                session,
                definition=definition,
                request=workflow_request,
                idempotency_key=idempotency_key,
                actor_type="human",
                actor_id=actor.actor_id,
                runtime_context=runtime_context,
                completed_preset_revision_id=completed_preset_revision_id,
            )
            command: WorkflowCommandRecord | None
            if created:
                if checked_similarity is not None:
                    require_similarity_start_resolution(
                        checked_similarity,
                        definition=definition,
                        runtime_context=runtime_context,
                        preset=transaction_preset or knowledge_preset,
                        evidence=knowledge_evidence,
                    )
                if workflow_request.execution_preset_key is not None:
                    if runtime_context is None:
                        raise ApiError(
                            409,
                            "CONTROL_PLAN_CONTEXT_MISSING",
                            "Execution plan context missing",
                            "The preset-backed request has no pinned Content Pack context.",
                        )
                    compiled = compiled_item_definition or compile_definition_data(
                        definition.canonical_definition,
                        definition.source_path,
                        {"authoring", "image", "review", "item_management"},
                    )
                    requirements = tuple(
                        ExecutionStepRequirement(
                            step_key=step.key, role=WorkerRole(step.worker_role)
                        )
                        for step in compiled.definition.steps
                        if isinstance(step, AgentStep)
                    )
                    pack = runtime_context["content_pack"]
                    dependencies = ResolvedPlanDependencyEvidence(
                        workflow_id=workflow.workflow_id,
                        workflow_definition_key=definition.definition_key,
                        workflow_definition_version=definition.definition_version,
                        workflow_definition_sha256=definition.definition_hash,
                        workflow_role_schema_version=workflow.role_schema_version,
                        content_pack_release_id=str(pack["release_id"]),
                        content_pack_sha256=str(pack["release_sha256"]),
                        graph_snapshot_revision_id=(
                            knowledge_evidence.graph_snapshot.graph_snapshot_revision_id
                            if knowledge_evidence is not None
                            else None
                        ),
                        evidence_bundle_revision_id=(
                            knowledge_evidence.evidence_bundle_revision_id
                            if knowledge_evidence is not None
                            else None
                        ),
                    )
                    plan: ResolvedExecutionPlan | ResolvedExecutionPlanV3
                    try:
                        if knowledge_evidence is not None:
                            selected_preset = transaction_preset or knowledge_preset
                            assert selected_preset is not None
                            assert workflow_request.educational_retrieval is not None
                            plan = resolve_knowledge_backed_execution_plan(
                                session,
                                preset_revision_id=selected_preset.preset_revision_id,
                                requirement=workflow_request.educational_retrieval,
                                evidence=knowledge_evidence,
                                dependencies=dependencies,
                                steps=requirements,
                                similarity=(
                                    checked_similarity.preparation.plan
                                    if checked_similarity is not None
                                    else None
                                ),
                                registered_variation=registered_variation,
                            )
                        else:
                            plan = resolve_execution_plan(
                                session,
                                preset_key=workflow_request.execution_preset_key,
                                dependencies=dependencies,
                                steps=requirements,
                            )
                    except ControlPlaneError as exc:
                        raise ApiError(
                            503,
                            exc.code,
                            "Execution plan unavailable",
                            "The workflow execution plan could not be validated.",
                        ) from exc
                    context = dict(workflow.runtime_context)
                    context["execution_plan"] = {
                        "plan_id": plan.plan_id,
                        "plan_sha256": plan.plan_sha256,
                        "preset_id": plan.preset_id,
                        "preset_revision_id": plan.preset_revision_id,
                    }
                    if checked_similarity is not None:
                        context = similarity_start_context(context, checked_similarity, plan)
                    workflow.runtime_context = context
                command, _ = enqueue_command(
                    session,
                    workflow_id=workflow.workflow_id,
                    command_type=CommandType.START_WORKFLOW,
                    payload={},
                    actor_type="human",
                    actor_id=actor.actor_id,
                    source="application_api",
                    idempotency_key=f"start:{workflow.workflow_id}",
                )
            else:
                if checked_similarity is not None:
                    require_similarity_start_replay(workflow.runtime_context, checked_similarity)
                if registered_variation is not None:
                    self._require_registered_variation_replay(
                        session, workflow, registered_variation
                    )
                command = session.scalar(
                    select(WorkflowCommandRecord)
                    .where(
                        WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                        WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                    )
                    .order_by(
                        WorkflowCommandRecord.created_at,
                        WorkflowCommandRecord.command_id,
                    )
                    .limit(1)
                )
                if command is None:
                    raise WorkflowError(
                        WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                        "existing workflow occurrence has no start command",
                    )
            assert command is not None
            command_id = command.command_id
            return command_id, workflow.workflow_id, workflow.lock_version

    def _resolve_past_exam_source_material_requirement(
        self,
        request: WorkflowRequest,
    ) -> ContentTeamMaterialRequirementV2 | None:
        """Resolve exact-source presentation through the private Catalog boundary.

        The Application API runtime cannot dereference NAS artifacts.  Catalog validates the
        pinned Item content and returns the existing typed content value; only the small derived
        material requirement crosses into workflow binding.
        """

        requirement = request.educational_retrieval
        if not isinstance(requirement, EducationalRetrievalRequirementV2):
            return None
        source = self.catalog_application.load_item_content(
            requirement.past_exam_variation.source_item_revision_id
        )
        try:
            return derive_item_content_material_requirement_v2(source)
        except ValueError as exc:
            raise ApiError(
                409,
                "ITEM_PRESENTATION_AMBIGUOUS",
                "Item presentation is ambiguous",
                "The pinned source Item cannot be represented by the material contract.",
            ) from exc

    def start_customer_support(
        self,
        request: CreateCustomerSupportCaseRequest,
        actor: ActorContext,
        *,
        idempotency_key: str,
        api_release_commit: str | None,
        observed_at: datetime,
    ) -> tuple[str, str, int]:
        """Create one read-only support Workflow and pin its exact execution plan."""

        replay = self._customer_support_start_replay(
            request,
            actor=actor,
            idempotency_key=idempotency_key,
        )
        if replay is not None:
            return replay
        support_case = CustomerSupportCase(
            category=request.category,
            subject=request.subject,
            question=request.question,
            locale=request.locale,
            diagnostics=CustomerSupportDiagnostics(
                observed_at=observed_at,
                browser_route=request.browser_route,
                inquiry_id=request.inquiry_id,
                stable_error_code=request.stable_error_code,
                api_release_commit=api_release_commit,
                web_release_commit=request.web_release_commit,
            ),
        )
        workflow_request = WorkflowRequest(
            request_name="CUSTOMER_SUPPORT_REQUEST",
            image_mode="skip",
            execution_preset_key="customer-support",
            customer_support_case=support_case,
        )
        with transaction(self.sessions) as session:
            definition = admitted_workflow_definition(
                session,
                definition_key="customer-support",
                definition_version="1.0.0",
            )
            if definition is None:
                raise ApiError(
                    503,
                    "CUSTOMER_SUPPORT_NOT_READY",
                    "Customer support unavailable",
                    "The customer-support workflow is not active.",
                )
            compiled = compile_definition_data(
                definition.canonical_definition,
                definition.source_path,
                {"support"},
            )
            protocols = {
                result_schema_protocol(step.result_schema)
                for step in compiled.definition.steps
                if isinstance(step, AgentStep)
            }
            if protocols != {"workflow-role/1.22.0"}:
                raise ApiError(
                    503,
                    "CUSTOMER_SUPPORT_CONTRACT_INVALID",
                    "Customer support unavailable",
                    "The customer-support workflow contract is not installed correctly.",
                )
            workflow, created = create_workflow_instance(
                session,
                definition=definition,
                request=workflow_request,
                idempotency_key=idempotency_key,
                actor_type="human",
                actor_id=actor.actor_id,
                runtime_context={},
            )
            if created:
                try:
                    plan = resolve_customer_support_plan(
                        session,
                        workflow_id=workflow.workflow_id,
                        workflow_definition_version=definition.definition_version,
                        workflow_definition_sha256=definition.definition_hash,
                        workflow_role_schema_version=workflow.role_schema_version,
                        support_case=support_case,
                    )
                except ControlPlaneError as exc:
                    raise ApiError(
                        503,
                        exc.code,
                        "Customer support unavailable",
                        "The customer-support execution policy is not published.",
                    ) from exc
                context = dict(workflow.runtime_context)
                context["execution_plan"] = {
                    "plan_id": plan.plan_id,
                    "plan_sha256": plan.plan_sha256,
                    "preset_id": plan.preset_id,
                    "preset_revision_id": plan.preset_revision_id,
                }
                workflow.runtime_context = context
                command, _ = enqueue_command(
                    session,
                    workflow_id=workflow.workflow_id,
                    command_type=CommandType.START_WORKFLOW,
                    payload={},
                    actor_type="human",
                    actor_id=actor.actor_id,
                    source="application_api",
                    idempotency_key=f"start:{workflow.workflow_id}",
                )
            else:
                existing_command = session.scalar(
                    select(WorkflowCommandRecord)
                    .where(
                        WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                        WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                    )
                    .order_by(
                        WorkflowCommandRecord.created_at,
                        WorkflowCommandRecord.command_id,
                    )
                    .limit(1)
                )
                if existing_command is None:
                    raise WorkflowError(
                        WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                        "existing customer-support workflow has no start command",
                    )
                command = existing_command
            return command.command_id, workflow.workflow_id, workflow.lock_version

    def start_pdf_document_review(
        self,
        review_request: PdfDocumentReviewRequest,
        actor: ActorContext,
        *,
        idempotency_key: str,
    ) -> tuple[str, str, int]:
        """Create one PDF review after authorized textbook Graph publication."""

        review_contract = (
            EXTENDED_SINGLE_DOCUMENT_REVIEW
            if isinstance(review_request, PdfDocumentReviewRequestV2)
            else TEXTBOOK_SINGLE_DOCUMENT_REVIEW
        )

        replay = self._single_document_review_start_replay(
            review_request, actor=actor, idempotency_key=idempotency_key
        )
        if replay is not None:
            return replay
        with self.sessions() as preflight_session:
            try:
                preset = current_knowledge_backed_preset(
                    preflight_session,
                    preset_key="pdf-document-review",
                    workflow_role_schema_version=review_contract.preset_protocol_version,
                )
            except ControlPlaneError as exc:
                raise ApiError(
                    503,
                    exc.code,
                    "PDF document review is unavailable",
                    "The textbook-grounded review policy is not published.",
                ) from exc
        policy = preset.retrieval_policy
        if (
            policy is None
            or "TEXTBOOK" not in policy.allowed_source_classes
            or not policy.allowed_corpus_keys
        ):
            raise ApiError(
                503,
                "PDF_DOCUMENT_REVIEW_TEXTBOOK_POLICY_INVALID",
                "PDF document review is unavailable",
                "The published review policy does not authorize textbook evidence.",
            )
        evidence_budget = EvidenceBudget.model_validate(
            {**policy.maximum_budget.model_dump(mode="json"), "max_item_revisions": 0}
        )
        evidence_value: dict[str, object] = {
            "schema_version": "document-review-textbook-evidence-request/1.0",
            "operation": "CREATE_DOCUMENT_REVIEW_TEXTBOOK_EVIDENCE",
            "review_input_sha256": review_request.request_sha256,
            "documents": [
                DocumentReviewTextbookEvidenceSource(
                    role="DOCUMENT", document=review_request.document
                ).model_dump(mode="json")
            ],
            "corpus_key": policy.allowed_corpus_keys[0],
            "evidence_budget": evidence_budget.model_dump(mode="json"),
            "access_policy_revision_id": policy.access_policy_revision_id,
            "access_policy_sha256": policy.access_policy_sha256,
            "requester_role": self._knowledge_requester_role(actor),
            "requester_permission_keys": sorted(value.value for value in actor.permissions),
            "requested_by": actor.actor_id,
        }
        evidence_value["submission_sha256"] = content_sha256(evidence_value)
        evidence_value["idempotency_key"] = "document-review-textbook:" + content_sha256(
            {"workflow_key": idempotency_key, "request_sha256": review_request.request_sha256}
        ).removeprefix("sha256:")
        try:
            textbook_evidence = self.catalog_application.create_document_review_textbook_evidence(
                CreateDocumentReviewTextbookEvidenceCommand.model_validate(evidence_value)
            )
        except CatalogApplicationClientError as exc:
            raise ApiError(
                503,
                exc.code,
                "PDF document review textbook evidence is unavailable",
                "No Workflow was created. Replay the exact request after recovery.",
            ) from exc

        workflow_request = WorkflowRequest(
            request_name="PDF_DOCUMENT_REVIEW_REQUEST",
            image_mode="skip",
            execution_preset_key="pdf-document-review",
            pdf_document_review_request=review_request,
            document_review_textbook_evidence=textbook_evidence,
        )
        replay = self._workflow_start_replay(
            workflow_request,
            actor=actor,
            idempotency_key=idempotency_key,
            definition_key="pdf-document-review",
            definition_version=review_contract.definition_version,
        )
        if replay is not None:
            return replay
        with transaction(self.sessions) as session:
            definition = admitted_workflow_definition(
                session,
                definition_key="pdf-document-review",
                definition_version=review_contract.definition_version,
            )
            if definition is None:
                raise ApiError(
                    503,
                    "PDF_DOCUMENT_REVIEW_NOT_READY",
                    "PDF document review is unavailable",
                    "The PDF document-review workflow is not active.",
                )
            compiled = compile_definition_data(
                definition.canonical_definition,
                definition.source_path,
                {"support"},
            )
            protocols = {
                result_schema_protocol(step.result_schema)
                for step in compiled.definition.steps
                if isinstance(step, AgentStep)
            }
            if protocols != {review_contract.protocol_version}:
                raise ApiError(
                    503,
                    "PDF_DOCUMENT_REVIEW_CONTRACT_INVALID",
                    "PDF document review is unavailable",
                    "The PDF document-review workflow contract is not installed correctly.",
                )
            workflow, created = create_workflow_instance(
                session,
                definition=definition,
                request=workflow_request,
                idempotency_key=idempotency_key,
                actor_type="human",
                actor_id=actor.actor_id,
                runtime_context={},
            )
            if created:
                try:
                    plan = resolve_pdf_document_review_plan(
                        session,
                        workflow_id=workflow.workflow_id,
                        workflow_definition_version=definition.definition_version,
                        workflow_definition_sha256=definition.definition_hash,
                        workflow_role_schema_version=workflow.role_schema_version,
                        review_request=review_request,
                        textbook_evidence=textbook_evidence,
                    )
                except ControlPlaneError as exc:
                    raise ApiError(
                        503,
                        exc.code,
                        "PDF document review is unavailable",
                        "The PDF document-review execution policy is not published.",
                    ) from exc
                context = dict(workflow.runtime_context)
                context["execution_plan"] = {
                    "plan_id": plan.plan_id,
                    "plan_sha256": plan.plan_sha256,
                    "preset_id": plan.preset_id,
                    "preset_revision_id": plan.preset_revision_id,
                }
                workflow.runtime_context = context
                command, _ = enqueue_command(
                    session,
                    workflow_id=workflow.workflow_id,
                    command_type=CommandType.START_WORKFLOW,
                    payload={},
                    actor_type="human",
                    actor_id=actor.actor_id,
                    source="application_api",
                    idempotency_key=f"start:{workflow.workflow_id}",
                )
            else:
                existing_command = session.scalar(
                    select(WorkflowCommandRecord)
                    .where(
                        WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                        WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                    )
                    .order_by(
                        WorkflowCommandRecord.created_at,
                        WorkflowCommandRecord.command_id,
                    )
                    .limit(1)
                )
                if existing_command is None:
                    raise WorkflowError(
                        WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                        "existing PDF document-review Workflow has no start command",
                    )
                command = existing_command
            return command.command_id, workflow.workflow_id, workflow.lock_version

    def start_paired_document_review(
        self,
        review_request: PairedDocumentReviewRequest,
        actor: ActorContext,
        *,
        idempotency_key: str,
    ) -> tuple[str, str, int]:
        """Create a paired review pinned to both documents and textbook Graph evidence."""

        replay = self._paired_document_review_start_replay(
            review_request,
            actor=actor,
            idempotency_key=idempotency_key,
        )
        if replay is not None:
            return replay
        with self.sessions() as preflight_session:
            try:
                preset = current_knowledge_backed_preset(
                    preflight_session,
                    preset_key="pdf-document-review",
                    workflow_role_schema_version="workflow-role/1.32.0",
                )
            except ControlPlaneError as exc:
                raise ApiError(
                    503,
                    exc.code,
                    "Paired document review is unavailable",
                    "The textbook-grounded document-review policy is not published.",
                ) from exc
        policy = preset.retrieval_policy
        if (
            policy is None
            or "TEXTBOOK" not in policy.allowed_source_classes
            or not policy.allowed_corpus_keys
        ):
            raise ApiError(
                503,
                "PAIRED_DOCUMENT_REVIEW_TEXTBOOK_POLICY_INVALID",
                "Paired document review is unavailable",
                "The published review policy does not authorize textbook evidence.",
            )
        evidence_budget = EvidenceBudget.model_validate(
            {**policy.maximum_budget.model_dump(mode="json"), "max_item_revisions": 0}
        )
        evidence_value: dict[str, object] = {
            "schema_version": "document-review-textbook-evidence-request/1.0",
            "operation": "CREATE_DOCUMENT_REVIEW_TEXTBOOK_EVIDENCE",
            "review_input_sha256": review_request.request_sha256,
            "documents": [
                DocumentReviewTextbookEvidenceSource(
                    role=value.role,
                    document=value.document,
                ).model_dump(mode="json")
                for value in review_request.documents
            ],
            "corpus_key": policy.allowed_corpus_keys[0],
            "evidence_budget": evidence_budget.model_dump(mode="json"),
            "access_policy_revision_id": policy.access_policy_revision_id,
            "access_policy_sha256": policy.access_policy_sha256,
            "requester_role": self._knowledge_requester_role(actor),
            "requester_permission_keys": sorted(value.value for value in actor.permissions),
            "requested_by": actor.actor_id,
        }
        evidence_value["submission_sha256"] = content_sha256(evidence_value)
        evidence_value["idempotency_key"] = "document-review-textbook:" + content_sha256(
            {"workflow_key": idempotency_key, "request_sha256": review_request.request_sha256}
        ).removeprefix("sha256:")
        try:
            textbook_evidence = self.catalog_application.create_document_review_textbook_evidence(
                CreateDocumentReviewTextbookEvidenceCommand.model_validate(evidence_value)
            )
        except CatalogApplicationClientError as exc:
            raise ApiError(
                503,
                exc.code,
                "Paired document review textbook evidence is unavailable",
                "No Workflow was created. Replay the exact review request after recovery.",
            ) from exc

        workflow_request = WorkflowRequest(
            request_name="PAIRED_DOCUMENT_REVIEW_REQUEST",
            image_mode="skip",
            execution_preset_key="pdf-document-review",
            paired_document_review_request=review_request,
            document_review_textbook_evidence=textbook_evidence,
        )
        replay = self._workflow_start_replay(
            workflow_request,
            actor=actor,
            idempotency_key=idempotency_key,
            definition_key="pdf-document-review",
            definition_version="1.5.0",
        )
        if replay is not None:
            return replay
        with transaction(self.sessions) as session:
            definition = admitted_workflow_definition(
                session,
                definition_key="pdf-document-review",
                definition_version="1.5.0",
            )
            if definition is None:
                raise ApiError(
                    503,
                    "PAIRED_DOCUMENT_REVIEW_NOT_READY",
                    "Paired document review is unavailable",
                    "The paired document-review workflow is not active.",
                )
            compiled = compile_definition_data(
                definition.canonical_definition,
                definition.source_path,
                {"support"},
            )
            protocols = {
                result_schema_protocol(step.result_schema)
                for step in compiled.definition.steps
                if isinstance(step, AgentStep)
            }
            if protocols != {"workflow-role/1.32.0"}:
                raise ApiError(
                    503,
                    "PAIRED_DOCUMENT_REVIEW_CONTRACT_INVALID",
                    "Paired document review is unavailable",
                    "The paired document-review contract is not installed correctly.",
                )
            workflow, created = create_workflow_instance(
                session,
                definition=definition,
                request=workflow_request,
                idempotency_key=idempotency_key,
                actor_type="human",
                actor_id=actor.actor_id,
                runtime_context={},
            )
            if created:
                try:
                    plan = resolve_paired_document_review_plan(
                        session,
                        workflow_id=workflow.workflow_id,
                        workflow_definition_version=definition.definition_version,
                        workflow_definition_sha256=definition.definition_hash,
                        workflow_role_schema_version=workflow.role_schema_version,
                        review_request=review_request,
                        textbook_evidence=textbook_evidence,
                    )
                except ControlPlaneError as exc:
                    raise ApiError(
                        503,
                        exc.code,
                        "Paired document review is unavailable",
                        "The paired document-review execution policy is not published.",
                    ) from exc
                context = dict(workflow.runtime_context)
                context["execution_plan"] = {
                    "plan_id": plan.plan_id,
                    "plan_sha256": plan.plan_sha256,
                    "preset_id": plan.preset_id,
                    "preset_revision_id": plan.preset_revision_id,
                }
                workflow.runtime_context = context
                command, _ = enqueue_command(
                    session,
                    workflow_id=workflow.workflow_id,
                    command_type=CommandType.START_WORKFLOW,
                    payload={},
                    actor_type="human",
                    actor_id=actor.actor_id,
                    source="application_api",
                    idempotency_key=f"start:{workflow.workflow_id}",
                )
            else:
                existing_command = session.scalar(
                    select(WorkflowCommandRecord)
                    .where(
                        WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                        WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                    )
                    .order_by(
                        WorkflowCommandRecord.created_at,
                        WorkflowCommandRecord.command_id,
                    )
                    .limit(1)
                )
                if existing_command is None:
                    raise WorkflowError(
                        WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                        "existing paired document-review Workflow has no start command",
                    )
                command = existing_command
            return command.command_id, workflow.workflow_id, workflow.lock_version

    def _single_document_review_start_replay(
        self,
        request: PdfDocumentReviewRequest,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> tuple[str, str, int] | None:
        """Replay the exact successor request before consulting mutable Graph policy."""

        with self.sessions() as session:
            workflow = session.scalar(
                select(WorkflowInstanceRecord).where(
                    WorkflowInstanceRecord.idempotency_key == idempotency_key
                )
            )
            if workflow is None:
                return None
            try:
                review_contract = single_document_review_contract_for_definition(
                    workflow.definition_version
                )
                stored = load_persisted_workflow_request(workflow.initial_request)
            except ValueError as exc:
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                    "stored document-review request is invalid",
                ) from exc
            if (
                workflow.created_actor_type != "human"
                or workflow.created_actor_id != actor.actor_id
                or workflow.definition_key != "pdf-document-review"
                or not isinstance(stored, WorkflowRequest)
                or isinstance(request, PdfDocumentReviewRequestV2)
                != (review_contract == EXTENDED_SINGLE_DOCUMENT_REVIEW)
                or stored.request_name != "PDF_DOCUMENT_REVIEW_REQUEST"
                or stored.pdf_document_review_request != request
                or (
                    (stored.document_review_textbook_evidence is not None)
                    != review_contract.textbook_grounded
                )
            ):
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_COMMAND_DUPLICATE,
                    "document-review idempotency key was reused with different input",
                )
            command = session.scalar(
                select(WorkflowCommandRecord)
                .where(
                    WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                    WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                )
                .order_by(
                    WorkflowCommandRecord.created_at,
                    WorkflowCommandRecord.command_id,
                )
                .limit(1)
            )
            if command is None:
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                    "existing document-review Workflow has no start command",
                )
            return command.command_id, workflow.workflow_id, workflow.lock_version

    def _paired_document_review_start_replay(
        self,
        request: PairedDocumentReviewRequest,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> tuple[str, str, int] | None:
        """Replay historical or textbook-pinned paired work before mutable lookups."""

        with self.sessions() as session:
            workflow = session.scalar(
                select(WorkflowInstanceRecord).where(
                    WorkflowInstanceRecord.idempotency_key == idempotency_key
                )
            )
            if workflow is None:
                return None
            try:
                stored = load_persisted_workflow_request(workflow.initial_request)
            except ValueError as exc:
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                    "stored paired document-review request is invalid",
                ) from exc
            stored_review = stored.paired_document_review_request
            if (
                workflow.created_actor_type != "human"
                or workflow.created_actor_id != actor.actor_id
                or workflow.definition_key != "pdf-document-review"
                or workflow.definition_version not in {"1.2.0", "1.5.0"}
                or stored.request_name != "PAIRED_DOCUMENT_REVIEW_REQUEST"
                or not isinstance(
                    stored_review,
                    (PairedDocumentReviewRequestV2, PairedDocumentReviewRequest),
                )
                or (
                    isinstance(stored_review, PairedDocumentReviewRequestV2)
                    != (workflow.definition_version == "1.2.0")
                )
                or (
                    (stored.document_review_textbook_evidence is not None)
                    != (workflow.definition_version == "1.5.0")
                )
                or stored_review.documents != request.documents
                or stored_review.preset != request.preset
                or stored_review.additional_guidance != request.additional_guidance
                or stored_review.additional_guidance_sha256 != request.additional_guidance_sha256
                or stored_review.locale != request.locale
            ):
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_COMMAND_DUPLICATE,
                    "paired document-review idempotency key was reused with different input",
                )
            command = session.scalar(
                select(WorkflowCommandRecord)
                .where(
                    WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                    WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                )
                .order_by(
                    WorkflowCommandRecord.created_at,
                    WorkflowCommandRecord.command_id,
                )
                .limit(1)
            )
            if command is None:
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                    "existing paired document-review Workflow has no start command",
                )
            return command.command_id, workflow.workflow_id, workflow.lock_version

    def _customer_support_start_replay(
        self,
        request: CreateCustomerSupportCaseRequest,
        *,
        actor: ActorContext,
        idempotency_key: str,
    ) -> tuple[str, str, int] | None:
        """Replay a case while excluding server-observation time from request identity."""

        with self.sessions() as session:
            workflow = session.scalar(
                select(WorkflowInstanceRecord).where(
                    WorkflowInstanceRecord.idempotency_key == idempotency_key
                )
            )
            if workflow is None:
                return None
            try:
                stored = load_persisted_workflow_request(workflow.initial_request)
            except ValueError as exc:
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                    "stored customer-support request is invalid",
                ) from exc
            case = stored.customer_support_case
            expected_values = (
                request.category,
                request.subject,
                request.question,
                request.locale,
                request.browser_route,
                request.stable_error_code,
            )
            stored_values = (
                case.category if case is not None else None,
                case.subject if case is not None else None,
                case.question if case is not None else None,
                case.locale if case is not None else None,
                case.diagnostics.browser_route if case is not None else None,
                case.diagnostics.stable_error_code if case is not None else None,
            )
            if (
                workflow.created_actor_type != "human"
                or workflow.created_actor_id != actor.actor_id
                or workflow.definition_key != "customer-support"
                or workflow.definition_version != "1.0.0"
                or stored.request_name != "CUSTOMER_SUPPORT_REQUEST"
                or expected_values != stored_values
            ):
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_COMMAND_DUPLICATE,
                    "customer-support idempotency key was reused with different input",
                )
            command = session.scalar(
                select(WorkflowCommandRecord)
                .where(
                    WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                    WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                )
                .order_by(
                    WorkflowCommandRecord.created_at,
                    WorkflowCommandRecord.command_id,
                )
                .limit(1)
            )
            if command is None:
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                    "existing customer-support workflow has no start command",
                )
            return command.command_id, workflow.workflow_id, workflow.lock_version

    def _workflow_start_replay(
        self,
        request: WorkflowRequest,
        *,
        actor: ActorContext,
        idempotency_key: str,
        definition_key: str,
        definition_version: str | tuple[str, ...],
        similarity: CheckedSimilarityStart | None = None,
        registered_variation: RegisteredVariationPlanInput | None = None,
    ) -> tuple[str, str, int] | None:
        """Return an exact prior receipt before consulting any mutable current pointer."""

        with self.sessions() as session:
            workflow = session.scalar(
                select(WorkflowInstanceRecord).where(
                    WorkflowInstanceRecord.idempotency_key == idempotency_key
                )
            )
            if workflow is None:
                return None
            expected_document = workflow_request_storage_document(request)
            if (
                workflow.created_actor_type != "human"
                or workflow.created_actor_id != actor.actor_id
                or workflow.definition_key != definition_key
                or workflow.definition_version
                not in (
                    (definition_version,)
                    if isinstance(definition_version, str)
                    else definition_version
                )
                or workflow.initial_request != expected_document
            ):
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_COMMAND_DUPLICATE,
                    "workflow idempotency key was reused with different input",
                )
            expected = request.expected_resolution
            if expected is not None and workflow.runtime_context.get(
                "accepted_resolution"
            ) != expected.model_dump(mode="json"):
                raise ApiError(
                    409,
                    "WORKFLOW_ACCEPTED_RESOLUTION_MISMATCH",
                    "Workflow resolution mismatch",
                    "The stored Workflow did not accept the exact requested resolution.",
                )
            if similarity is not None:
                require_similarity_start_replay(workflow.runtime_context, similarity)
            if registered_variation is not None:
                self._require_registered_variation_replay(session, workflow, registered_variation)
            command = session.scalar(
                select(WorkflowCommandRecord)
                .where(
                    WorkflowCommandRecord.workflow_id == workflow.workflow_id,
                    WorkflowCommandRecord.command_type == CommandType.START_WORKFLOW.value,
                )
                .order_by(
                    WorkflowCommandRecord.created_at,
                    WorkflowCommandRecord.command_id,
                )
                .limit(1)
            )
            if command is None:
                raise WorkflowError(
                    WorkflowErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
                    "existing workflow occurrence has no start command",
                )
            return command.command_id, workflow.workflow_id, workflow.lock_version

    @staticmethod
    def _require_registered_variation_replay(
        session: Session,
        workflow: WorkflowInstanceRecord,
        variation: RegisteredVariationPlanInput,
    ) -> None:
        plan = CommandAdapter._registered_variation_plan(session, workflow)
        if plan is None or plan.registered_variation != variation:
            raise WorkflowError(
                WorkflowErrorCode.WORKFLOW_COMMAND_DUPLICATE,
                "workflow idempotency key was reused for another variation",
            )

    @staticmethod
    def _registered_variation_plan(
        session: Session,
        workflow: WorkflowInstanceRecord,
    ) -> ResolvedExecutionPlanV43 | None:
        pin = workflow.runtime_context.get("execution_plan")
        record = (
            session.get(ResolvedExecutionPlanRecord, pin["plan_id"])
            if isinstance(pin, dict) and isinstance(pin.get("plan_id"), str)
            else None
        )
        if (
            isinstance(pin, dict)
            and record is not None
            and (record.canonical_document.get("schema_version") == "resolved-execution-plan/43.0")
        ):
            plan = parse_post_registration_grounded_plan(record.canonical_document)
            if (
                isinstance(plan, ResolvedExecutionPlanV43)
                and plan.workflow_id == record.workflow_id == workflow.workflow_id
                and plan.plan_sha256 == record.plan_sha256 == pin.get("plan_sha256")
                and plan.preset_id == record.preset_id == pin.get("preset_id")
                and plan.preset_revision_id
                == record.preset_revision_id
                == pin.get("preset_revision_id")
            ):
                return plan
        return None

    @staticmethod
    def _require_expected_definition(
        request: WorkflowRequest, definition: WorkflowDefinitionRecord
    ) -> None:
        expected = request.expected_resolution
        if expected is not None and (
            definition.definition_key != expected.workflow_definition_key
            or definition.definition_version != expected.workflow_definition_version
            or definition.definition_hash != expected.workflow_definition_sha256
        ):
            raise ApiError(
                409,
                "WORKFLOW_EXPECTED_DEFINITION_MISMATCH",
                "Workflow definition mismatch",
                "The active Workflow definition differs from the exact expected resolution.",
            )

    @staticmethod
    def _knowledge_requester_role(
        actor: ActorContext,
    ) -> Literal["ADMIN", "EDITOR", "REVIEWER"]:
        if PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE not in actor.permissions:
            raise ApiError(
                403,
                "KNOWLEDGE_RETRIEVAL_FORBIDDEN",
                "Knowledge retrieval forbidden",
                "The operator is not allowed to create graph-backed evidence.",
            )
        if actor.permissions == frozenset(PermissionKey):
            return "ADMIN"
        if PermissionKey.HWPX_BUILD_CREATE in actor.permissions:
            return "EDITOR"
        if PermissionKey.WORKFLOW_APPROVE in actor.permissions:
            return "REVIEWER"
        raise ApiError(
            403,
            "KNOWLEDGE_RETRIEVAL_ROLE_FORBIDDEN",
            "Knowledge retrieval role forbidden",
            "The operator role is not approved for graph-backed item production.",
        )

    def workflow_action(
        self,
        workflow_id: str,
        action: CommandType,
        request: WorkflowActionRequest,
        actor: ActorContext,
        *,
        expected_version: int,
        idempotency_key: str,
    ) -> tuple[str, int]:
        with transaction(self.sessions) as session:
            from eom_workflow_runner.models import WorkflowInstanceRecord

            workflow = session.scalar(
                select(WorkflowInstanceRecord)
                .where(WorkflowInstanceRecord.workflow_id == workflow_id)
                .with_for_update()
            )
            if workflow is None:
                raise ApiError(
                    404,
                    "WORKFLOW_NOT_FOUND",
                    "Workflow not found",
                    "The requested workflow does not exist.",
                )
            if workflow.lock_version != expected_version:
                self._version_mismatch()
            payload: dict[str, Any] = {}
            if action in {CommandType.APPROVE_WORKFLOW, CommandType.REQUEST_REWORK}:
                approval = active_approval(session, workflow_id)
                if approval is None:
                    raise ApiError(
                        409,
                        "WORKFLOW_APPROVAL_NOT_PENDING",
                        "Approval is not pending",
                        "The workflow does not have an active approval request.",
                    )
                expectation = request.approval_expectation
                if expectation is not None and (
                    approval.approval_request_id != expectation.approval_request_id
                    or approval.lock_version != expectation.approval_resource_version
                ):
                    raise ApiError(
                        409,
                        "WORKFLOW_APPROVAL_EXPECTATION_MISMATCH",
                        "Workflow approval changed",
                        "The active approval request differs from the observed approval pointer.",
                    )
                payload.update(
                    {
                        "approval_request_id": approval.approval_request_id,
                        "approval_lock_version": approval.lock_version,
                    }
                )
            elif request.approval_expectation is not None:
                raise ApiError(
                    409,
                    "WORKFLOW_APPROVAL_EXPECTATION_UNSUPPORTED",
                    "Workflow approval expectation unsupported",
                    "Only approval and rework commands accept an approval expectation.",
                )
            if request.reason:
                payload["reason"] = request.reason
            if action is CommandType.REQUEST_REWORK:
                payload["target"] = "authoring"
            command, _ = enqueue_command(
                session,
                workflow_id=workflow_id,
                command_type=action,
                payload=payload,
                actor_type="human",
                actor_id=actor.actor_id,
                source="application_api",
                idempotency_key=idempotency_key,
            )
            return command.command_id, workflow.lock_version

    def require_public_workflow_action_allowed(
        self,
        workflow_id: str,
        action: CommandType,
    ) -> None:
        """Reject public mutation of coordinator-owned production Workflows.

        This read-only preflight is called by the HTTP boundary before API idempotency or audit
        writes. Internal application callers intentionally continue to use ``workflow_action``
        directly so the production coordinator remains the sole mutation authority.
        """

        if action not in {
            CommandType.APPROVE_WORKFLOW,
            CommandType.REQUEST_REWORK,
            CommandType.CANCEL_WORKFLOW,
        }:
            return
        with self.sessions() as session:
            workflow = session.get(WorkflowInstanceRecord, workflow_id)
            if workflow is None:
                raise ApiError(
                    404,
                    "WORKFLOW_NOT_FOUND",
                    "Workflow not found",
                    "The requested workflow does not exist.",
                )
            try:
                persisted_request = load_persisted_workflow_request(workflow.initial_request)
            except (TypeError, ValueError) as exc:
                raise ApiError(
                    500,
                    "WORKFLOW_STORED_REQUEST_INVALID",
                    "Workflow request is invalid",
                    "The stored Workflow request cannot be validated.",
                ) from exc
            if persisted_request.production_occurrence is not None:
                raise ApiError(
                    403,
                    "WORKFLOW_PRODUCTION_OCCURRENCE_INTERNAL_ONLY",
                    "Production occurrence is internal-only",
                    "Coordinated production Workflows may be changed only by the "
                    "mock-exam production service.",
                )

    def release_pack(
        self, release_id: str, actor: ActorContext, *, expected_version: int
    ) -> tuple[str, int]:
        self._check_pack_version(release_id, expected_version)
        row = self.content_packs.release(release_id, actor_id=actor.actor_id)
        return new_api_command_id(), row.lock_version

    def activate_pack(
        self,
        release_id: str,
        request: ActivateContentPackRequest,
        actor: ActorContext,
        *,
        expected_version: int,
    ) -> tuple[str, str, int]:
        self._check_pack_version(release_id, expected_version)
        row = self.content_packs.activate(
            release_id, environment=request.environment, actor_id=actor.actor_id
        )
        return new_api_command_id(), row.activation_id, row.lock_version

    def retire_item(
        self,
        item_id: str,
        request: ItemRetirementRequest,
        actor: ActorContext,
        *,
        expected_version: int,
    ) -> tuple[str, int]:
        from eom_catalog_service.models import ItemRecord

        self._check_version(ItemRecord, item_id, expected_version, "ITEM_NOT_FOUND")
        row = self.registry.retire(item_id, actor_id=actor.actor_id, reason=request.reason)
        return new_api_command_id(), row.lock_version

    def import_structured_item_content(
        self,
        base_revision_id: str,
        request: StructuredItemContentImportRequest,
        actor: ActorContext,
        *,
        expected_version: int,
    ) -> tuple[str, str, int]:
        result = self.catalog_application.import_reviewed(
            ReviewedItemContentImportCommand(
                base_revision_id=base_revision_id,
                expected_version=expected_version,
                reviewed_by=actor.actor_id,
                review_reason=request.review_reason,
                content=request.content,
            )
        )
        return new_api_command_id(), result.item_revision_id, result.resource_version

    def create_deliverable(
        self, request: CreateDeliverableRequest, actor: ActorContext
    ) -> tuple[str, str, int]:
        row, revision = self.usage.create_deliverable(
            CreateDeliverable(**request.model_dump(), metadata={}, actor_id=actor.actor_id)
        )
        return new_api_command_id(), row.deliverable_id, revision.revision_number

    def create_mock_exam_assembly(
        self, request: CreateMockExamAssemblyRequest, actor: ActorContext
    ) -> tuple[str, str, int]:
        manifest = self.catalog_application.create_mock_exam_assembly(
            CreateMockExamAssemblyCommand(
                **request.model_dump(mode="json"),
                actor_id=actor.actor_id,
            )
        )
        return (
            new_api_command_id(),
            manifest.assessment_assembly_revision_id,
            1,
        )

    def create_planned_mock_exam_assembly(
        self, request: CreatePlannedMockExamAssemblyRequest, actor: ActorContext
    ) -> tuple[str, str, int]:
        manifest = self.catalog_application.create_planned_mock_exam_assembly(
            CreatePlannedMockExamAssemblyCommand(
                **request.model_dump(mode="json"),
                actor_id=actor.actor_id,
            )
        )
        return new_api_command_id(), manifest.assessment_assembly_revision_id, 1

    def create_usage_plan(
        self, request: CreateUsagePlanRequest, actor: ActorContext
    ) -> tuple[str, str, int]:
        row = self.usage.create_plan(
            CreateUsagePlan(**request.model_dump(), actor_id=actor.actor_id)
        )
        return new_api_command_id(), row.usage_plan_id, row.lock_version

    def reserve_usage_plan(
        self, plan_id: str, actor: ActorContext, *, expected_version: int
    ) -> tuple[str, int]:
        from eom_catalog_service.models import UsagePlanRecord

        self._check_version(UsagePlanRecord, plan_id, expected_version, "USAGE_PLAN_NOT_FOUND")
        row = self.usage.reserve(plan_id, actor_id=actor.actor_id)
        return new_api_command_id(), row.lock_version

    def cancel_usage_plan(
        self, plan_id: str, actor: ActorContext, *, expected_version: int
    ) -> tuple[str, int]:
        from eom_catalog_service.models import UsagePlanRecord

        self._check_version(UsagePlanRecord, plan_id, expected_version, "USAGE_PLAN_NOT_FOUND")
        row = self.usage.cancel(plan_id, actor_id=actor.actor_id)
        return new_api_command_id(), row.lock_version

    def fulfill_usage_plan(
        self,
        plan_id: str,
        request: FulfillUsagePlanRequest,
        actor: ActorContext,
        *,
        expected_version: int,
    ) -> tuple[str, str, int]:
        from eom_catalog_service.models import UsagePlanRecord

        self._check_version(UsagePlanRecord, plan_id, expected_version, "USAGE_PLAN_NOT_FOUND")
        row = self.usage.fulfill(
            FulfillUsagePlan(
                usage_plan_id=plan_id,
                actor_id=actor.actor_id,
                page=request.page,
                usage_role=request.usage_role,
                metadata={},
            )
        )
        return new_api_command_id(), row.usage_record_id, expected_version + 1

    def _check_pack_version(self, release_id: str, expected_version: int) -> None:
        from eom_catalog_service.models import ContentPackReleaseRecord

        self._check_version(
            ContentPackReleaseRecord,
            release_id,
            expected_version,
            "CONTENT_PACK_NOT_FOUND",
        )

    def _check_version(
        self, model: Any, identifier: str, expected: int, not_found_code: str
    ) -> None:
        with self.sessions() as session:
            row = session.get(model, identifier)
            if row is None:
                raise ApiError(
                    404,
                    not_found_code,
                    "Resource not found",
                    "The requested resource does not exist.",
                )
            if row.lock_version != expected:
                self._version_mismatch()

    @staticmethod
    def _version_mismatch() -> None:
        raise ApiError(
            412,
            "API_PRECONDITION_FAILED",
            "Precondition failed",
            "The resource has changed since it was read.",
        )
