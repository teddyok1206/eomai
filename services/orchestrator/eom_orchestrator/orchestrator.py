"""Synchronous vertical-slice orchestrator."""

from __future__ import annotations

import grp
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from eom_catalog_contracts import ContentTeamMaterialRequirement
from eom_catalog_contracts.external_item_learning_work import (
    validate_external_item_learning_result_for_work,
)
from eom_catalog_contracts.material_knowledge_analysis import KnowledgeAnalysisRequestV12
from eom_catalog_contracts.material_learning import MaterialLearningRoleReceipt
from eom_catalog_contracts.material_learning_role_receipt import (
    MaterialLearningRoleReceiptV2,
    MaterialLearningRoleReceiptV3,
)
from eom_identifiers import (
    content_sha256,
    new_job_id,
    new_logical_artifact_id,
    new_revision_id,
    sha256_bytes,
)
from eom_image_contracts import (
    LocalImageVisualReferencePublicationReceipt,
    SvgLabelLayoutValidationError,
    VisualReferenceImageResultArtifactPointer,
    VisualReferencePublicationEntry,
    text_sha256,
)
from eom_image_contracts import (
    validate_contract as validate_image_contract,
)
from eom_protocol import (
    ArtifactSpec,
    ErrorCode,
    JobRequest,
    SchemaValidationError,
    SmokePayload,
    WorkerInput,
    WorkerResult,
    validate_message,
)
from eom_workflow.control_plane import (
    EvidenceResultArtifactPointer,
    EvidenceResultArtifactPointerV2,
    EvidenceResultArtifactPointerV3,
    ResolvedExecutionPlanV3,
    ResolvedExecutionPlanV11,
    ResolvedExecutionPlanV12,
    ResolvedExecutionPlanV16,
    ResolvedExecutionPlanV17,
    ResolvedExecutionPlanV27,
    ResolvedExecutionPlanV28,
    ResolvedExecutionPlanV32,
    ResolvedExecutionPlanV33,
)
from eom_workflow.document_review import (
    PairedDocumentReviewWorkerRequest,
    PairedDocumentReviewWorkerRequestV2,
    PairedDocumentReviewWorkerRequestV3,
    PdfDocumentReviewWorkerRequest,
    validate_paired_document_review_output_against_request,
    validate_paired_document_review_v3_output_against_request,
    validate_pdf_document_review_output_against_request,
)
from eom_workflow.inference_transfer import (
    InferenceTransferPairWorkerRequest,
    InferenceTransferPairWorkerRequestV11,
    validate_inference_transfer_worker_result,
    validate_inference_transfer_worker_result_v11,
)
from eom_workflow.inference_transfer_control import ResolvedExecutionPlanV21
from eom_workflow.inference_transfer_materialization import (
    InferenceTransferMaterializationContext,
    InferenceTransferMaterializationContextV11,
    validate_inference_transfer_workflow_plan,
    validate_inference_transfer_workflow_plan_v11,
)
from eom_workflow.inference_transfer_workflow import (
    InferenceTransferWorkflowRequest,
    InferenceTransferWorkflowRequestV11,
)
from eom_workflow.item_production_settings import (
    SETTINGS_DEFINITION_KEY,
    SETTINGS_RESULT_SCHEMA,
    ItemProductionSettingsWorkerRequest,
)
from eom_workflow.kakao_concept_plan import KakaoConceptExecutionPlan
from eom_workflow.kakao_concept_request import (
    CONCEPT_RESULT_SCHEMA,
    KakaoConceptWorkerRequest,
)
from eom_workflow.kakao_report_plan import KakaoReportExecutionPlan
from eom_workflow.kakao_report_request import REPORT_ROLE_RESULT_SCHEMA, KakaoReportWorkerRequest
from eom_workflow.material_learning_request import (
    MaterialLearningWorkerRequest,
    MaterialLearningWorkerRequestFamily,
    MaterialLearningWorkerRequestV2,
    material_learning_contract,
    parse_material_learning_worker_request,
)
from eom_workflow.models import (
    ArtifactPointer,
    ContentTeamImageRoleResultV12,
    CustomerSupportWorkerRequest,
    ExternalItemLearningRoleResult,
    ExternalItemLearningRoleResultV2,
    ExternalItemLearningRoleResultV3,
    ExternalItemLearningWorkerRequest,
    GeneratedVectorDrawingV6,
    InferenceTransferPairRoleResult,
    InferenceTransferPairRoleResultV11,
    KakaoConceptRoleResultHeader,
    KakaoReportRoleResultHeader,
    KnowledgeAnalysisProposalRoleResult,
    KnowledgeAnalysisProposalRoleResultV2,
    KnowledgeAnalysisProposalRoleResultV3,
    KnowledgeAnalysisProposalRoleResultV4,
    KnowledgeAnalysisProposalRoleResultV5,
    KnowledgeAnalysisProposalRoleResultV6,
    KnowledgeAnalysisProposalRoleResultV7,
    KnowledgeAnalysisProposalRoleResultV8,
    KnowledgeAnalysisProposalRoleResultV9,
    KnowledgeAnalysisProposalRoleResultV10,
    KnowledgeAnalysisProposalRoleResultV11,
    KnowledgeAnalysisProposalRoleResultV12,
    KnowledgeAnalysisWorkerRequest,
    LegacyItemEditorialCompatibilityRoleResult,
    LegacyItemEditorialCompatibilityWorkerRequest,
    LegacyItemExtractionRoleResult,
    LegacyItemExtractionWorkerRequest,
    MaterialLearningRoleResult,
    MaterialLearningRoleResultV2,
    MaterialLearningRoleResultV3,
    PairedDocumentReviewRoleResult,
    PairedDocumentReviewRoleResultV3,
    PairedDocumentReviewRoleResultV4,
    PdfDocumentReviewRoleResult,
    PdfDocumentReviewRoleResultV5,
    RoleWorkerInput,
    WorkerRequest,
)
from eom_workflow.models import ArtifactSpec as WorkflowArtifactSpec
from eom_workflow.schemas import (
    WorkflowSchemaError,
    constrained_result_schema,
    result_schema_protocol,
    role_schema_bundle_hash,
    validate_role_input,
    validate_role_result_for_request,
)
from eom_workflow.similarity_control import (
    POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS,
    parse_post_registration_grounded_plan,
)
from pydantic import ValidationError
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from eom_orchestrator.artifacts import (
    commit_artifact,
    commit_file_set_artifact,
    stage_artifact,
    stage_structured_artifact,
)
from eom_orchestrator.capacity_controller import CodexCapacityController, LeaseClaim
from eom_orchestrator.chat_slot_reservation import (
    WORKER_HOST_CAPACITY_LOCK_ID,
    reserved_chat_slot_id,
)
from eom_orchestrator.control_models import ResolvedExecutionPlanRecord, WorkerLeaseRecord
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.database import build_session_factory, transaction
from eom_orchestrator.document_review_evidence_validation import (
    validate_document_review_evidence_for_commit,
)
from eom_orchestrator.errors import PlatformError
from eom_orchestrator.evidence_usage_validation import (
    EvidenceUsageValidationError,
    evidence_receipt_event_data,
    validate_evidence_usage_for_commit,
)
from eom_orchestrator.execution_materializer import (
    MaterializedExecution,
    authorized_execution_artifact_revisions,
    materialize_execution_step,
    preflight_inference_transfer_materialization,
)
from eom_orchestrator.external_item_learning_execution import (
    ExternalItemLearningExecutionContext,
    validate_external_item_learning_execution_plan,
)
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.kakao_concept_execution import KakaoConceptExecutionContext
from eom_orchestrator.kakao_concept_plan_resolution import validate_kakao_concept_execution_plan
from eom_orchestrator.kakao_report_execution import (
    KakaoReportExecutionContext,
    stage_kakao_report_result,
)
from eom_orchestrator.kakao_report_plan_resolution import validate_kakao_report_execution_plan
from eom_orchestrator.knowledge_analysis_artifact import stage_knowledge_analysis_proposal
from eom_orchestrator.legacy_item_editorial_compatibility_artifact import (
    stage_legacy_item_editorial_compatibility_proposal,
)
from eom_orchestrator.legacy_item_extraction_artifact import (
    stage_legacy_item_extraction_result,
)
from eom_orchestrator.logging import log_event
from eom_orchestrator.material_learning_execution import (
    MaterialLearningExecutionContext,
    validate_material_learning_execution_plan,
)
from eom_orchestrator.models import JobRecord
from eom_orchestrator.protocol import protocol_schema_hash
from eom_orchestrator.public_similarity_materialization import (
    PublicSimilarityMaterializationContext,
)
from eom_orchestrator.registered_variation_materials import RegisteredVariationWorkspaceReader
from eom_orchestrator.repository import (
    create_artifact_records,
    ensure_protocol_version,
    submit_job,
    submit_structured_job,
    upsert_worker_slot,
)
from eom_orchestrator.review_textbook_evidence_validation import (
    validate_paired_document_textbook_for_commit,
    validate_single_document_textbook_for_commit,
)
from eom_orchestrator.runtime_configuration import resolve_worker_configuration
from eom_orchestrator.settings import Settings
from eom_orchestrator.similarity_materialization import SimilarityMaterializationContext
from eom_orchestrator.state_machine import JobState, transition_job
from eom_orchestrator.svg_label_layout_validation import (
    svg_label_layout_event_data,
    validate_image_result_svg_label_layout,
)
from eom_orchestrator.visual_reference_acquisition import (
    VisualReferenceAcquisitionCoordinator,
    VisualReferenceCoordinatorError,
)
from eom_orchestrator.worker import CodexWorkerAdapter, WorkerRun, load_worker_result
from eom_orchestrator.worker_registry import WorkerSlot

LOGGER = logging.getLogger("eom.orchestrator")
TERMINAL_STATES = {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}
RETRYABLE_CONTROL_ADMISSION_ERRORS = frozenset(
    {
        "CONTROL_CAPACITY_EXHAUSTED",
        "CONTROL_KNOWLEDGE_CAPACITY_EXHAUSTED",
        "CONTROL_ELIGIBLE_SLOT_UNAVAILABLE",
    }
)
# Single-document textbook plans25/38 have no step-level evidence_access field;
# their exact textbook binding is enforced by materialization and commit receipts.
_EVIDENCE_ACCESS_PLAN_SCHEMA_VERSIONS = POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS | frozenset(
    {
        "resolved-execution-plan/3.0",
        "resolved-execution-plan/11.0",
        "resolved-execution-plan/12.0",
        "resolved-execution-plan/15.0",
        "resolved-execution-plan/16.0",
        "resolved-execution-plan/17.0",
        "resolved-execution-plan/18.0",
        "resolved-execution-plan/20.0",
        "resolved-execution-plan/39.0",
        "resolved-execution-plan/26.0",
    }
)


WorkflowRoleRequest = (
    WorkerRequest
    | ItemProductionSettingsWorkerRequest
    | KnowledgeAnalysisWorkerRequest
    | LegacyItemExtractionWorkerRequest
    | ExternalItemLearningWorkerRequest
    | MaterialLearningWorkerRequestFamily
    | KakaoConceptWorkerRequest
    | KakaoReportWorkerRequest
    | LegacyItemEditorialCompatibilityWorkerRequest
    | CustomerSupportWorkerRequest
    | PairedDocumentReviewWorkerRequest
    | PairedDocumentReviewWorkerRequestV2
    | PairedDocumentReviewWorkerRequestV3
    | PdfDocumentReviewWorkerRequest
    | InferenceTransferPairWorkerRequest
)


def _plan_step_evidence_access(
    plan_document: dict[str, object] | None,
    plan_step: dict[str, object] | None,
) -> Literal["NONE", "EVIDENCE_CONTEXT"] | None:
    """Read evidence access only from plan families that define the field."""

    if plan_step is None:
        return None
    schema_version = plan_document.get("schema_version") if plan_document is not None else None
    if schema_version not in _EVIDENCE_ACCESS_PLAN_SCHEMA_VERSIONS:
        if "evidence_access" in plan_step:
            raise ControlPlaneError(
                "CONTROL_PLAN_EVIDENCE_ACCESS_INVALID",
                "workflow execution plan has evidence access outside its contract family",
            )
        return None
    raw_evidence_access = plan_step.get("evidence_access")
    if raw_evidence_access not in {"NONE", "EVIDENCE_CONTEXT"}:
        raise ControlPlaneError(
            "CONTROL_PLAN_EVIDENCE_ACCESS_INVALID",
            "workflow execution plan evidence access is invalid",
        )
    return cast(Literal["NONE", "EVIDENCE_CONTEXT"], raw_evidence_access)


def _resolved_evidence_plan_for_response(
    plan_document: dict[str, object] | None,
    *,
    result_schema: str,
    evidence_access: Literal["NONE", "EVIDENCE_CONTEXT"] | None,
) -> ResolvedExecutionPlanV3 | None:
    """Validate the canonical evidence plan before projecting worker-owned output."""

    if (
        result_schema
        not in {
            "authoring-result@10.0",
            "review-result@10.0",
            "authoring-result@11.0",
            "review-result@11.0",
            "authoring-result@12.0",
            "review-result@12.0",
        }
        or evidence_access != "EVIDENCE_CONTEXT"
    ):
        return None
    try:
        if result_schema in {"authoring-result@11.0", "review-result@11.0"}:
            return ResolvedExecutionPlanV11.model_validate(plan_document)
        if result_schema in {"authoring-result@12.0", "review-result@12.0"}:
            if isinstance(plan_document, dict) and plan_document.get("schema_version") in {
                "resolved-execution-plan/16.0",
                "resolved-execution-plan/17.0",
                *POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS,
            }:
                return (
                    parse_post_registration_grounded_plan(plan_document)
                    if plan_document.get("schema_version")
                    in POST_REGISTRATION_GROUNDED_PLAN_SCHEMAS
                    else ResolvedExecutionPlanV17.model_validate(plan_document)
                    if plan_document.get("schema_version") == "resolved-execution-plan/17.0"
                    else ResolvedExecutionPlanV16.model_validate(plan_document)
                )
            return ResolvedExecutionPlanV12.model_validate(plan_document)
        return ResolvedExecutionPlanV3.model_validate(plan_document)
    except ValueError as exc:
        raise ControlPlaneError(
            "CONTROL_EVIDENCE_PLAN_INVALID",
            "evidence-enabled workflow result requires an exact V3 plan",
        ) from exc


def _validated_workflow_role_replay(
    existing: JobRecord,
    *,
    workflow_id: str,
    step_run_id: str,
    attempt: int,
    role: str,
    request: WorkflowRoleRequest,
    upstream_artifacts: tuple[ArtifactPointer, ...],
    result_schema: str,
) -> tuple[RoleWorkerInput, dict[str, object]]:
    """Bind one idempotent replay to the exact immutable worker input."""

    try:
        worker_input = RoleWorkerInput.model_validate(existing.request)
    except ValidationError as exc:
        raise ValueError("stored workflow role input is invalid") from exc
    input_document = worker_input.model_dump(mode="json")
    expected_task_type = f"workflow_{role}"
    expected_protocol = result_schema_protocol(result_schema)
    stored_request_hash = content_sha256(
        {
            "protocol_version": worker_input.protocol_version,
            "task_type": expected_task_type,
            "request": input_document,
        }
    )
    if (
        existing.job_id != worker_input.job_id
        or existing.logical_artifact_id != worker_input.artifact.logical_artifact_id
        or existing.revision_id != worker_input.artifact.revision_id
        or existing.task_type != expected_task_type
        or existing.protocol_version != worker_input.protocol_version
        or worker_input.protocol_version != expected_protocol
        or existing.request_hash != stored_request_hash
        or worker_input.workflow_id != workflow_id
        or worker_input.step_run_id != step_run_id
        or worker_input.attempt != attempt
        or worker_input.role != role
        or worker_input.request.model_dump(mode="json") != request.model_dump(mode="json")
        or worker_input.upstream_artifacts != upstream_artifacts
    ):
        raise ValueError("workflow role idempotency key conflicts with stored job")
    validate_role_input(input_document, role, worker_input.protocol_version)
    return worker_input, input_document


class Orchestrator:
    def __init__(
        self,
        engine: Engine,
        settings: Settings | None = None,
        worker_adapter: CodexWorkerAdapter | None = None,
        visual_reference_coordinator: VisualReferenceAcquisitionCoordinator | None = None,
        *,
        registered_variation_reader: RegisteredVariationWorkspaceReader | None = None,
    ) -> None:
        self.settings = settings or Settings.from_environment()
        self.sessions = build_session_factory(engine)
        self.registry = resolve_worker_configuration(self.settings).registry
        self.worker_adapter = worker_adapter or CodexWorkerAdapter(self.settings)
        self.capacity = CodexCapacityController(self.sessions)
        self.visual_reference_coordinator = visual_reference_coordinator
        self.registered_variation_reader = registered_variation_reader
        if (
            self.visual_reference_coordinator is None
            and self.settings.runtime_source_commit is not None
        ):
            self.visual_reference_coordinator = VisualReferenceAcquisitionCoordinator(
                publisher=ControlFileSetPublisher(engine, self.settings),
                settings=self.settings,
            )

    def submit(self, message: str, idempotency_key: str | None = None) -> JobRecord:
        request = JobRequest(
            job_id=new_job_id(),
            idempotency_key=idempotency_key or f"request-{uuid4().hex}",
            payload=SmokePayload(message=message),
            artifact=ArtifactSpec(
                logical_artifact_id=new_logical_artifact_id(), revision_id=new_revision_id()
            ),
            submitted_at=datetime.now(UTC),
        )
        with transaction(self.sessions) as session:
            self._sync_registry(session)
            ensure_protocol_version(session, request.protocol_version, protocol_schema_hash())
            job, created = submit_job(session, request)
        if not created:
            return self.get_job(job.job_id)

        slot: WorkerSlot | None = None
        try:
            validate_message("job-request", request.model_dump(mode="json"))
            self._transition(request.job_id, JobState.VALIDATED, "REQUEST_VALIDATED")
            self._transition(request.job_id, JobState.QUEUED, "JOB_QUEUED")
            slot = self.registry.select("authoring")
            with transaction(self.sessions) as session:
                claimed = session.get(JobRecord, request.job_id)
                if claimed is None:
                    raise RuntimeError("created job disappeared")
                claimed.worker_slot_id = slot.slot_id
                transition_job(
                    session,
                    request.job_id,
                    JobState.CLAIMED,
                    "WORKER_CLAIMED",
                    data={"worker_slot": slot.slot_id, "linux_user": slot.linux_user},
                )
            self._transition(request.job_id, JobState.RUNNING, "WORKER_STARTED")
            staging = self.settings.staging_root / request.job_id
            try:
                staging.mkdir(mode=0o750, parents=False, exist_ok=False)
            except OSError as exc:
                raise PlatformError(
                    ErrorCode.WORKER_EXEC_FAILED, "failed to create job staging directory"
                ) from exc
            worker_input = WorkerInput(
                job_id=request.job_id,
                payload=request.payload,
                artifact=request.artifact,
                submitted_at=request.submitted_at,
            )
            validate_message("worker-input", worker_input.model_dump(mode="json"))
            run = self.worker_adapter.run(worker_input, slot, staging)
            with transaction(self.sessions) as session:
                running = session.get(JobRecord, request.job_id)
                if running is None:
                    raise RuntimeError("running job disappeared")
                running.worker_exit_code = run.exit_code
                running.worker_stdout_path = str(run.stdout_path)
                running.worker_stderr_path = str(run.stderr_path)
            if run.exit_code != 0:
                raise PlatformError(
                    ErrorCode.WORKER_EXEC_FAILED, f"worker exited with code {run.exit_code}"
                )

            self._transition(request.job_id, JobState.VALIDATING_RESULT, "WORKER_RESULT_RECEIVED")
            raw_result = load_worker_result(run.result_path, run.result_path.parent)
            result = self._parse_worker_result(raw_result)
            self._validate_result_identity(request, result)
            staged = stage_artifact(result=result, staging=staging, worker_slot=slot.slot_id)
            self._transition(request.job_id, JobState.COMMITTING, "ARTIFACT_COMMIT_STARTED")
            final_path = commit_artifact(staged, self.settings.nas_artifact_root)
            with transaction(self.sessions) as session:
                committing = session.execute(
                    select(JobRecord).where(JobRecord.job_id == request.job_id).with_for_update()
                ).scalar_one()
                create_artifact_records(
                    session,
                    job=committing,
                    content_hash=staged.content_hash,
                    manifest_hash=staged.manifest_hash,
                    content_bytes=staged.manifest.content_bytes,
                    nas_path=str(final_path),
                    manifest=staged.manifest.model_dump(mode="json"),
                    result=result.model_dump(mode="json"),
                )
                transition_job(
                    session,
                    request.job_id,
                    JobState.SUCCEEDED,
                    "ARTIFACT_COMMITTED",
                    data={
                        "logical_artifact_id": request.artifact.logical_artifact_id,
                        "revision_id": request.artifact.revision_id,
                        "content_hash": staged.content_hash,
                    },
                )
            log_event(
                LOGGER,
                logging.INFO,
                "job succeeded",
                job_id=request.job_id,
                worker_slot=slot.slot_id,
                component="orchestrator",
                event="JOB_SUCCEEDED",
            )
        except (SchemaValidationError, ValidationError) as exc:
            self._fail(request.job_id, ErrorCode.PROTOCOL_VALIDATION_FAILED, str(exc), slot)
        except PlatformError as exc:
            self._fail(request.job_id, exc.code, str(exc), slot)
        except SQLAlchemyError as exc:
            self._fail(request.job_id, ErrorCode.DATABASE_ERROR, "database operation failed", slot)
            raise PlatformError(ErrorCode.DATABASE_ERROR, "database operation failed") from exc
        return self.get_job(request.job_id)

    def get_job(self, job_id: str) -> JobRecord:
        with self.sessions() as session:
            job = session.get(JobRecord, job_id)
            if job is None:
                raise KeyError(job_id)
            session.expunge(job)
            return job

    def _publish_visual_references(
        self,
        *,
        result: object,
        result_schema: str,
        workflow_id: str,
        step_run_id: str,
        job_id: str,
        artifact_id: str,
        revision_id: str,
        content_hash: str,
    ) -> dict[str, object]:
        """Publish immutable morphology references for latest hybrid image drawings.

        The image result remains the canonical worker output.  This method materializes no
        provider output and does not alter the content-team prompt; it only publishes the
        separately typed reference source and binds it to the exact image-result revision.
        """

        if result_schema != "image-result@12.0" or not isinstance(
            result, ContentTeamImageRoleResultV12
        ):
            return {}
        hybrid_drawings = tuple(
            item
            for item in result.output.drawings
            if isinstance(item.drawing, GeneratedVectorDrawingV6)
            and item.drawing.production_route == "HYBRID_LOCAL_GENERATIVE"
        )
        if not hybrid_drawings:
            return {}
        if self.visual_reference_coordinator is None or self.settings.runtime_source_commit is None:
            raise VisualReferenceCoordinatorError("VISUAL_REFERENCE_ROUTE_UNAVAILABLE")

        # The worker result timestamp is part of the immutable result envelope.  Reusing it keeps
        # discovery, acquisition, and the publication receipt byte-stable across recovery replay.
        published_at = result.completed_at
        entries: list[VisualReferencePublicationEntry] = []
        for item in hybrid_drawings:
            drawing_document = item.drawing.model_dump(mode="json")
            drawing_sha256 = content_sha256(drawing_document)
            discovered = self.visual_reference_coordinator.discover_and_acquire(
                workflow_id=workflow_id,
                image_step_run_id=step_run_id,
                image_job_id=job_id,
                visual_ordinal=item.visual_ordinal,
                drawing_sha256=drawing_sha256,
                subject=item.drawing.alt_text,
                source_commit=self.settings.runtime_source_commit,
                observed_at=published_at,
            )
            entries.append(
                VisualReferencePublicationEntry(
                    visual_ordinal=item.visual_ordinal,
                    drawing_sha256=drawing_sha256,
                    subject_sha256=text_sha256(item.drawing.alt_text),
                    discovery_command_sha256=discovered.discovery_command.command_sha256,
                    discovery_result_sha256=discovered.discovery_result.result_sha256,
                    intent_sha256=discovered.intent.intent_sha256,
                    acquisition_command_sha256=discovered.published.command.command_sha256,
                    acquisition_result_sha256=(
                        discovered.published.acquisition_result.result_sha256
                    ),
                    visual_reference=discovered.published.pointer,
                )
            )
        receipt_body = {
            "schema_version": "local-image-visual-reference-publication-receipt/1.0",
            "image_result_artifact": VisualReferenceImageResultArtifactPointer(
                logical_artifact_id=artifact_id,
                revision_id=revision_id,
                content_hash=content_hash,
            ).model_dump(mode="json"),
            "entries": [entry.model_dump(mode="json") for entry in entries],
            "published_at": published_at.isoformat().replace("+00:00", "Z"),
        }
        receipt = LocalImageVisualReferencePublicationReceipt.model_validate(
            {
                **receipt_body,
                "receipt_sha256": content_sha256(receipt_body),
            }
        )
        receipt_document = receipt.model_dump(mode="json")
        validate_image_contract(
            "visual-reference-publication-receipt",
            receipt_document,
        )
        return {"visual_reference_publication_receipt": receipt_document}

    def _validated_inference_transfer_plan(
        self,
        *,
        request: InferenceTransferPairWorkerRequest,
        workflow_request: InferenceTransferWorkflowRequest,
        workflow_id: str,
        step_key: str,
        core_prompt_sha256: str,
        prompt_text: str,
    ) -> ResolvedExecutionPlanV21:
        """Resolve exact purpose/prompt pins for new work and historical replay alike."""
        with self.sessions() as session:
            record = session.scalar(
                select(ResolvedExecutionPlanRecord).where(
                    ResolvedExecutionPlanRecord.workflow_id == workflow_id
                )
            )
            document = None if record is None else record.canonical_document
            try:
                if workflow_request.worker_request() != request:
                    raise ValueError("inference-transfer workflow/worker request mismatch")
                plan: ResolvedExecutionPlanV21
                if isinstance(workflow_request, InferenceTransferWorkflowRequestV11):
                    plan = validate_inference_transfer_workflow_plan_v11(
                        document,
                        workflow_request=workflow_request,
                        workflow_id=workflow_id,
                        step_key=cast(Literal["compare_pair"], step_key),
                        core_prompt_sha256=core_prompt_sha256,
                        prompt_sha256=sha256_bytes(prompt_text.encode("utf-8")),
                    )
                else:
                    plan = validate_inference_transfer_workflow_plan(
                        document,
                        workflow_request=workflow_request,
                        workflow_id=workflow_id,
                        step_key=cast(Literal["compare_pair"], step_key),
                        core_prompt_sha256=core_prompt_sha256,
                        prompt_sha256=sha256_bytes(prompt_text.encode("utf-8")),
                    )
                if record is None or (
                    record.plan_id,
                    record.workflow_id,
                    record.preset_id,
                    record.preset_revision_id,
                    record.capacity_policy_revision_id,
                    record.graph_snapshot_revision_id,
                    record.evidence_bundle_revision_id,
                    record.plan_sha256,
                    record.resolver_version,
                    record.resolved_at,
                ) != (
                    plan.plan_id,
                    plan.workflow_id,
                    plan.preset_id,
                    plan.preset_revision_id,
                    plan.capacity_policy_revision_id,
                    plan.graph_snapshot.graph_snapshot_revision_id,
                    None,
                    plan.plan_sha256,
                    plan.resolver_version,
                    plan.resolved_at,
                ):
                    # Terminal replay skips execution materialization, so it must
                    # independently bind canonical bytes to their persisted identity.
                    raise ValueError("inference-transfer plan row/document mismatch")
            except ValueError as exc:
                raise ControlPlaneError(
                    "CONTROL_TRANSFER_PLAN_UNAVAILABLE",
                    "a compatible purpose-pinned inference-transfer plan is required",
                ) from exc
        return plan

    @staticmethod
    def _reauthorize_inference_transfer_sources(
        request: InferenceTransferPairWorkerRequest,
        owner: Callable[[InferenceTransferPairWorkerRequest], None],
    ) -> None:
        """Normalize owner validation failures without importing Catalog adapters."""
        try:
            owner(request)
        except ValueError as exc:
            # Catalog validation exceptions are not runtime programming grants;
            # keep the safe owner error inside the existing job-failure boundary.
            raise ControlPlaneError(
                "CONTROL_TRANSFER_AUTHORIZATION_FAILED",
                "inference-transfer source authorization failed",
            ) from exc

    def submit_workflow_role(
        self,
        *,
        workflow_id: str,
        step_run_id: str,
        step_key: str,
        attempt: int,
        role: str,
        request: WorkflowRoleRequest,
        upstream_artifacts: tuple[ArtifactPointer, ...],
        result_schema: str,
        idempotency_key: str,
        prompt_path: Path | None = None,
        prompt_text: str | None = None,
        material_requirement: ContentTeamMaterialRequirement | None = None,
        before_execute: Callable[[str], None] | None = None,
        reauthorize_transfer_sources: Callable[[InferenceTransferPairWorkerRequest], None]
        | None = None,
        transfer_core_prompt_sha256: str | None = None,
        transfer_workflow_request: InferenceTransferWorkflowRequest | None = None,
        execution_tier: Literal["PRIMARY", "ESCALATED"] = "PRIMARY",
        similarity_context: SimilarityMaterializationContext
        | PublicSimilarityMaterializationContext
        | None = None,
        external_item_learning: ExternalItemLearningExecutionContext | None = None,
        material_learning: MaterialLearningExecutionContext | None = None,
        kakao_concepts: KakaoConceptExecutionContext | None = None,
        kakao_report: KakaoReportExecutionContext | None = None,
        reauthorize_knowledge_source: Callable[[KnowledgeAnalysisWorkerRequest], None]
        | None = None,
    ) -> JobRecord:
        if (prompt_path is None) == (prompt_text is None):
            raise ValueError("exactly one workflow prompt source is required")
        settings = (
            request.work if isinstance(request, ItemProductionSettingsWorkerRequest) else None
        )
        if (settings is not None) != (result_schema == SETTINGS_RESULT_SCHEMA):
            raise ControlPlaneError("CONTROL_ITEM_SETTINGS_OWNER_MISMATCH", "settings role differs")

        def reauthorize_settings() -> None:
            if settings is None:
                return
            if (
                role != "authoring"
                or step_key != "prepare"
                or upstream_artifacts
                or execution_tier != "PRIMARY"
                or self.registered_variation_reader is None
            ):
                raise ControlPlaneError(
                    "CONTROL_ITEM_SETTINGS_OWNER_MISMATCH", "settings work lacks its fixed role"
                )
            with self.sessions() as session:
                plan = session.scalar(
                    select(ResolvedExecutionPlanRecord).where(
                        ResolvedExecutionPlanRecord.workflow_id == workflow_id
                    )
                )
                if (
                    plan is None
                    or plan.canonical_document.get("workflow_definition_key")
                    != SETTINGS_DEFINITION_KEY
                ):
                    raise ControlPlaneError(
                        "CONTROL_PLAN_MISSING", "settings work requires its released plan"
                    )
                self.registered_variation_reader.authorize_settings(
                    session, workflow_id=workflow_id, work=settings
                )

        reauthorize_settings()
        is_concept = isinstance(request, KakaoConceptWorkerRequest)
        is_report = isinstance(request, KakaoReportWorkerRequest)

        def reauthorize_kakao_sources() -> None:
            if is_concept:
                if kakao_concepts is None or not isinstance(request, KakaoConceptWorkerRequest):
                    raise ControlPlaneError(
                        "CONTROL_KAKAO_CONCEPT_NOT_ACTIVATED", "concept source owner required"
                    )
                kakao_concepts.reauthorize(request)
            if isinstance(request, KakaoReportWorkerRequest):
                if kakao_report is None:
                    raise ControlPlaneError(
                        "CONTROL_KAKAO_REPORT_NOT_ACTIVATED", "report source owner required"
                    )
                kakao_report.reauthorize(request)

        concept_plan: KakaoConceptExecutionPlan | None = None
        if is_concept or kakao_concepts is not None:
            if (
                not isinstance(request, KakaoConceptWorkerRequest)
                or kakao_concepts is None
                or role != "support"
                or step_key != "assist"
                or attempt != 1
                or result_schema != CONCEPT_RESULT_SCHEMA
                or upstream_artifacts
                or execution_tier != "PRIMARY"
                or similarity_context is not None
                or external_item_learning is not None
                or material_learning is not None
                or material_requirement is not None
                or reauthorize_transfer_sources is not None
                or transfer_workflow_request is not None
                or transfer_core_prompt_sha256 is not None
                or reauthorize_knowledge_source is not None
            ):
                raise ControlPlaneError(
                    "CONTROL_KAKAO_CONCEPT_CONTEXT_INVALID", "concept context differs"
                )
            request = KakaoConceptWorkerRequest.model_validate(request.model_dump(mode="json"))
            reauthorize_kakao_sources()
            with self.sessions() as session:
                concept_plan = validate_kakao_concept_execution_plan(
                    session.scalar(
                        select(ResolvedExecutionPlanRecord).where(
                            ResolvedExecutionPlanRecord.workflow_id == workflow_id
                        )
                    ),
                    workflow_id=workflow_id,
                    step_key=step_key,
                    work=request.work_input,
                )
        report_plan: KakaoReportExecutionPlan | None = None
        if is_report or kakao_report is not None or result_schema == REPORT_ROLE_RESULT_SCHEMA:
            if (
                not isinstance(request, KakaoReportWorkerRequest)
                or kakao_report is None
                or role != "support"
                or step_key != "report"
                or attempt != 1
                or result_schema != REPORT_ROLE_RESULT_SCHEMA
                or upstream_artifacts
                or execution_tier != "PRIMARY"
                or any(
                    extra is not None
                    for extra in (
                        similarity_context,
                        external_item_learning,
                        material_learning,
                        kakao_concepts,
                        material_requirement,
                        reauthorize_transfer_sources,
                        transfer_workflow_request,
                        transfer_core_prompt_sha256,
                        reauthorize_knowledge_source,
                    )
                )
            ):
                raise ControlPlaneError(
                    "CONTROL_KAKAO_REPORT_CONTEXT_INVALID", "report context differs"
                )
            reauthorize_kakao_sources()
            with self.sessions() as session:
                report_plan = validate_kakao_report_execution_plan(
                    session.scalar(
                        select(ResolvedExecutionPlanRecord).where(
                            ResolvedExecutionPlanRecord.workflow_id == workflow_id
                        )
                    ),
                    workflow_id=workflow_id,
                )
            if report_plan.work_input != kakao_report.work:
                raise ControlPlaneError("CONTROL_KAKAO_REPORT_INPUT_CHANGED", "report plan differs")
        is_uploaded_knowledge = isinstance(request, KnowledgeAnalysisWorkerRequest) and isinstance(
            request.analysis_request, KnowledgeAnalysisRequestV12
        )

        def reauthorize_uploaded_knowledge() -> None:
            if not is_uploaded_knowledge:
                if reauthorize_knowledge_source is not None:
                    raise ControlPlaneError(
                        "CONTROL_MATERIAL_CONTEXT_INVALID",
                        "unexpected uploaded knowledge authority",
                    )
                return
            if (
                reauthorize_knowledge_source is None
                or not isinstance(request, KnowledgeAnalysisWorkerRequest)
                or role != "support"
                or step_key != "analyze"
                or result_schema != "knowledge-analysis-proposal-result@12.0"
                or upstream_artifacts
                or execution_tier != "PRIMARY"
                or external_item_learning is not None
                or material_learning is not None
            ):
                raise ControlPlaneError(
                    "CONTROL_MATERIAL_SOURCE_AUTHORIZATION_FAILED",
                    "uploaded knowledge requires its original Catalog authority",
                )
            try:
                reauthorize_knowledge_source(request)
            except ValueError as error:
                raise ControlPlaneError(
                    "CONTROL_MATERIAL_SOURCE_AUTHORIZATION_FAILED",
                    "uploaded knowledge source authority changed",
                ) from error

        reauthorize_uploaded_knowledge()
        is_creative = isinstance(request, ExternalItemLearningWorkerRequest)
        is_material = isinstance(
            request, (MaterialLearningWorkerRequest, MaterialLearningWorkerRequestV2)
        )
        material_plan: ResolvedExecutionPlanV33 | None = None
        if is_material and material_learning is None:
            raise ControlPlaneError(
                "CONTROL_MATERIAL_LEARNING_NOT_ACTIVATED", "material source owner required"
            )
        if material_learning is not None:
            if (
                not isinstance(
                    request, (MaterialLearningWorkerRequest, MaterialLearningWorkerRequestV2)
                )
                or role != "support"
                or result_schema != material_learning_contract(request).result_schema
                or upstream_artifacts
                or execution_tier != "PRIMARY"
                or external_item_learning is not None
                or similarity_context is not None
                or material_requirement is not None
                or reauthorize_transfer_sources is not None
                or transfer_workflow_request is not None
                or transfer_core_prompt_sha256 is not None
            ):
                raise ControlPlaneError(
                    "CONTROL_MATERIAL_CONTEXT_INVALID", "material execution context differs"
                )
            request = parse_material_learning_worker_request(request.model_dump(mode="json"))
            material_learning.reauthorize(request)
            with self.sessions() as session:
                material_plan = validate_material_learning_execution_plan(
                    session.scalar(
                        select(ResolvedExecutionPlanRecord).where(
                            ResolvedExecutionPlanRecord.workflow_id == workflow_id
                        )
                    ),
                    workflow_id=workflow_id,
                    step_key=step_key,
                    request=request,
                )
        creative_plan: (
            ResolvedExecutionPlanV27 | ResolvedExecutionPlanV28 | ResolvedExecutionPlanV32 | None
        ) = None
        if is_creative and external_item_learning is None:
            raise ControlPlaneError(
                "CONTROL_CREATIVE_LEARNING_NOT_ACTIVATED",
                "creative learning requires source reauthorization and staged page materialization",
            )
        if external_item_learning is not None:
            if (
                not isinstance(request, ExternalItemLearningWorkerRequest)
                or role != "support"
                or result_schema
                not in {
                    "external-item-learning-result@1.0",
                    "external-item-learning-result@2.0",
                    "external-item-learning-result@3.0",
                }
                or upstream_artifacts
                or execution_tier != "PRIMARY"
                or similarity_context is not None
                or material_requirement is not None
                or reauthorize_transfer_sources is not None
                or transfer_workflow_request is not None
                or transfer_core_prompt_sha256 is not None
            ):
                raise ControlPlaneError(
                    "CONTROL_CREATIVE_CONTEXT_INVALID", "creative execution context differs"
                )
            try:
                request = ExternalItemLearningWorkerRequest.model_validate(
                    request.model_dump(mode="json")
                )
            except ValueError as exc:
                raise ControlPlaneError(
                    "CONTROL_CREATIVE_CONTEXT_INVALID", "creative work input is invalid"
                ) from exc
            external_item_learning.reauthorize_source(request)
            with self.sessions() as session:
                creative_plan = validate_external_item_learning_execution_plan(
                    session.scalar(
                        select(ResolvedExecutionPlanRecord).where(
                            ResolvedExecutionPlanRecord.workflow_id == workflow_id
                        )
                    ),
                    workflow_id=workflow_id,
                    step_key=step_key,
                    request=request,
                )
            from eom_workflow.creative_learning_profile import creative_learning_profile

            if (
                result_schema
                != creative_learning_profile(
                    creative_plan.workflow_definition_version
                ).result_schema
            ):
                raise ControlPlaneError(
                    "CONTROL_CREATIVE_CONTEXT_INVALID", "creative result and plan family differ"
                )
            external_item_learning.verify_page_input(request)
        is_transfer = isinstance(request, InferenceTransferPairWorkerRequest)
        transfer_plan: ResolvedExecutionPlanV21 | None = None
        if is_transfer and reauthorize_transfer_sources is None:
            raise ControlPlaneError(
                "CONTROL_TRANSFER_AUTHORIZATION_REQUIRED",
                "inference-transfer execution requires owner reauthorization",
            )
        if isinstance(request, InferenceTransferPairWorkerRequest):
            assert reauthorize_transfer_sources is not None
            model = (
                InferenceTransferPairWorkerRequestV11
                if isinstance(request, InferenceTransferPairWorkerRequestV11)
                else InferenceTransferPairWorkerRequest
            )
            request = model.model_validate(request.model_dump(mode="json"))
            if transfer_core_prompt_sha256 is None:
                raise ControlPlaneError(
                    "CONTROL_TRANSFER_PROMPT_REQUIRED",
                    "inference-transfer requires its prepared core prompt hash",
                )
            if transfer_workflow_request is None:
                raise ControlPlaneError(
                    "CONTROL_TRANSFER_WORKFLOW_CONTEXT_REQUIRED",
                    "inference-transfer requires its application-prepared workflow context",
                )
            # Job/step binding is not source authorization. The Catalog owner
            # supplies a separate port pinned to the real actor and read scope.
            self._reauthorize_inference_transfer_sources(request, reauthorize_transfer_sources)
            if prompt_text is None:
                assert prompt_path is not None
                prompt_text = prompt_path.read_text(encoding="utf-8")
            transfer_plan = self._validated_inference_transfer_plan(
                request=request,
                workflow_request=transfer_workflow_request,
                workflow_id=workflow_id,
                step_key=step_key,
                core_prompt_sha256=transfer_core_prompt_sha256,
                prompt_text=prompt_text,
            )
        existing = self._job_by_idempotency_key(idempotency_key)
        recovery_state: JobState | None = None
        if existing is not None:
            worker_input, input_document = _validated_workflow_role_replay(
                existing,
                workflow_id=workflow_id,
                step_run_id=step_run_id,
                attempt=attempt,
                role=role,
                request=request,
                upstream_artifacts=upstream_artifacts,
                result_schema=result_schema,
            )
            job_id = existing.job_id
            artifact = worker_input.artifact
            protocol_version = worker_input.protocol_version
            if is_transfer:
                assert reauthorize_transfer_sources is not None
                assert isinstance(request, InferenceTransferPairWorkerRequest)
                # Exact history is immutable, but replay does not preserve a revoked permission.
                self._reauthorize_inference_transfer_sources(request, reauthorize_transfer_sources)
            if external_item_learning is not None:
                assert isinstance(request, ExternalItemLearningWorkerRequest)
                external_item_learning.reauthorize_source(request)
            if material_learning is not None:
                assert isinstance(
                    request, (MaterialLearningWorkerRequest, MaterialLearningWorkerRequestV2)
                )
                material_learning.reauthorize(request)
            reauthorize_kakao_sources()
            existing_state = self._resume_pre_execution_job(job_id)
            existing = self.get_job(job_id)
            if existing_state in TERMINAL_STATES:
                return existing
            if existing_state in {JobState.RUNNING, JobState.VALIDATING_RESULT} or (
                is_report and existing_state is JobState.COMMITTING
            ):
                recovery_state = existing_state
            elif existing_state is not JobState.QUEUED:
                return existing
        else:
            job_id = new_job_id()
            artifact = WorkflowArtifactSpec(
                logical_artifact_id=new_logical_artifact_id(), revision_id=new_revision_id()
            )
            protocol_version = result_schema_protocol(result_schema)
            worker_input = RoleWorkerInput(
                protocol_version=protocol_version,
                job_id=job_id,
                workflow_id=workflow_id,
                step_run_id=step_run_id,
                attempt=attempt,
                role=cast(
                    Literal["authoring", "image", "review", "item_management", "support"],
                    role,
                ),
                request=request,
                upstream_artifacts=upstream_artifacts,
                artifact=artifact,
            )
            input_document = worker_input.model_dump(mode="json")
            validate_role_input(input_document, role, protocol_version)
        if prompt_text is None:
            assert prompt_path is not None
            prompt_text = prompt_path.read_text(encoding="utf-8")
        transfer_materialization_context: InferenceTransferMaterializationContext | None = None
        if is_transfer:
            assert transfer_workflow_request is not None
            assert transfer_core_prompt_sha256 is not None
            try:
                context_model: type[InferenceTransferMaterializationContext] = (
                    InferenceTransferMaterializationContextV11
                    if isinstance(transfer_workflow_request, InferenceTransferWorkflowRequestV11)
                    else InferenceTransferMaterializationContext
                )
                transfer_materialization_context = context_model(
                    workflow_id=workflow_id,
                    step_key=cast(Literal["compare_pair"], step_key),
                    workflow_request=transfer_workflow_request,
                    worker_input=worker_input,
                    core_prompt_sha256=transfer_core_prompt_sha256,
                    prompt_sha256=sha256_bytes(prompt_text.encode("utf-8")),
                )
            except ValueError as exc:
                raise ControlPlaneError(
                    "CONTROL_TRANSFER_WORKFLOW_CONTEXT_INVALID",
                    "inference-transfer workflow and worker context differ",
                ) from exc
            assert transfer_plan is not None
            with self.sessions() as session:
                preflight_inference_transfer_materialization(
                    session,
                    plan_id=transfer_plan.plan_id,
                    step_key=step_key,
                    context=transfer_materialization_context,
                )
        if existing is None:
            with transaction(self.sessions) as session:
                self._sync_registry(session)
                ensure_protocol_version(
                    session, protocol_version, role_schema_bundle_hash(protocol_version)
                )
                job, created = submit_structured_job(
                    session,
                    job_id=job_id,
                    protocol_version=protocol_version,
                    idempotency_key=idempotency_key,
                    task_type=f"workflow_{role}",
                    request=input_document,
                    logical_artifact_id=artifact.logical_artifact_id,
                    revision_id=artifact.revision_id,
                )
            if not created:
                if is_transfer:
                    assert reauthorize_transfer_sources is not None
                    assert isinstance(request, InferenceTransferPairWorkerRequest)
                    self._reauthorize_inference_transfer_sources(
                        request, reauthorize_transfer_sources
                    )
                if external_item_learning is not None:
                    assert isinstance(request, ExternalItemLearningWorkerRequest)
                    external_item_learning.reauthorize_source(request)
                if material_learning is not None:
                    assert isinstance(
                        request, (MaterialLearningWorkerRequest, MaterialLearningWorkerRequestV2)
                    )
                    material_learning.reauthorize(request)
                reauthorize_kakao_sources()
                return self.get_job(job.job_id)
            self._transition(job_id, JobState.VALIDATED, "REQUEST_VALIDATED")
            self._transition(job_id, JobState.QUEUED, "JOB_QUEUED")

        slot: WorkerSlot | None = None
        lease_id: str | None = None
        worker_start_attempted = False
        worker_terminal_confirmed = False
        staging = self.settings.staging_root / job_id
        recovered_run: WorkerRun | None = None
        if recovery_state is not None:
            if existing is None or existing.worker_slot_id is None:
                return self.get_job(job_id)
            slot = self._slot_by_key(f"slot{existing.worker_slot_id}")
            recovered_run = self.worker_adapter.recover_completed_structured(
                job_id=job_id,
                slot=slot,
                staging=staging,
            )
            if recovered_run is None:
                return self.get_job(job_id)
        elif before_execute is not None:
            before_execute(job_id)

        try:
            reauthorize_uploaded_knowledge()
            reauthorize_kakao_sources()
            if material_learning is not None:
                assert isinstance(
                    request, (MaterialLearningWorkerRequest, MaterialLearningWorkerRequestV2)
                )
                material_learning.reauthorize(request)
            if external_item_learning is not None:
                assert isinstance(request, ExternalItemLearningWorkerRequest)
                external_item_learning.reauthorize_source(request)
            if isinstance(request, InferenceTransferPairWorkerRequest):
                assert reauthorize_transfer_sources is not None
                # This check is after job creation: owner failure must preserve
                # failed history rather than strand an executable QUEUED job.
                self._reauthorize_inference_transfer_sources(request, reauthorize_transfer_sources)
            with self.sessions() as session:
                if concept_plan is not None:
                    plan_document = concept_plan.model_dump(mode="json")
                    plan_id = concept_plan.plan_id
                elif report_plan is not None:
                    plan_document = report_plan.model_dump(mode="json")
                    plan_id = report_plan.plan_id
                elif transfer_plan is not None:
                    plan_document = transfer_plan.model_dump(mode="json")
                    plan_id = transfer_plan.plan_id
                elif creative_plan is not None:
                    plan_document = creative_plan.model_dump(mode="json")
                    plan_id = creative_plan.plan_id
                elif material_plan is not None:
                    plan_document = material_plan.model_dump(mode="json")
                    plan_id = material_plan.plan_id
                else:
                    plan_record = session.scalar(
                        select(ResolvedExecutionPlanRecord).where(
                            ResolvedExecutionPlanRecord.workflow_id == workflow_id
                        )
                    )
                    if plan_record is not None:
                        plan_document = plan_record.canonical_document
                        plan_id = plan_record.plan_id
                    else:
                        plan_document = None
                        plan_id = None
                if recovered_run is not None:
                    assert slot is not None
                    held_lease = session.scalar(
                        select(WorkerLeaseRecord).where(
                            WorkerLeaseRecord.job_id == job_id,
                            WorkerLeaseRecord.workflow_id == workflow_id,
                            WorkerLeaseRecord.attempt == attempt,
                            WorkerLeaseRecord.worker_slot_id == slot.slot_id,
                            WorkerLeaseRecord.state.in_(("ACTIVE", "RECONCILING")),
                        )
                    )
                    if held_lease is not None:
                        lease_id = held_lease.lease_id
            if recovered_run is not None:
                run = recovered_run
                worker_start_attempted = True
                worker_terminal_confirmed = True
            elif plan_document is not None:
                matching_steps = [
                    item
                    for item in plan_document.get("steps", [])
                    if isinstance(item, dict)
                    and item.get("role") == role
                    and item.get("step_key") == step_key
                ]
                if len(matching_steps) != 1 or plan_id is None:
                    raise ControlPlaneError(
                        "CONTROL_PLAN_STEP_MISSING", "workflow execution plan step is missing"
                    )
                plan_step = matching_steps[0]
                lease = self.capacity.claim(
                    LeaseClaim(
                        plan_id=plan_id,
                        step_key=str(plan_step["step_key"]),
                        job_id=job_id,
                        attempt=attempt,
                        workload_class=(
                            "KNOWLEDGE_ANALYSIS"
                            if request.request_name
                            in {
                                "KNOWLEDGE_ANALYSIS_REQUEST",
                                "KAKAO_CONCEPT_REQUEST",
                                "KAKAO_REPORT_REQUEST",
                                "LEGACY_ITEM_EXTRACTION_REQUEST",
                                "LEGACY_ITEM_EDITORIAL_COMPATIBILITY_REQUEST",
                                "EXTERNAL_ITEM_LEARNING_REQUEST",
                                "MATERIAL_LEARNING_REQUEST",
                            }
                            else "CODEX"
                        ),
                        acquired_at=datetime.now(UTC),
                        ttl=timedelta(seconds=int(plan_step["timeout_seconds"])),
                    )
                )
                lease_id = lease.lease_id
                slot = self._slot_by_key(lease.slot_key)
            elif recovered_run is None:
                plan_step = None
                plan_id = None
                with self.sessions() as session:
                    reserved = reserved_chat_slot_id(session)
                slot = self.registry.select(role, excluded_slot_ids=(reserved,) if reserved else ())
            if recovered_run is None:
                assert slot is not None
                evidence_access: Literal["NONE", "EVIDENCE_CONTEXT"] | None = None
                resolved_evidence_plan: ResolvedExecutionPlanV3 | None = None
                if plan_step is not None:
                    evidence_access = _plan_step_evidence_access(
                        plan_document,
                        plan_step,
                    )
                    resolved_evidence_plan = _resolved_evidence_plan_for_response(
                        plan_document,
                        result_schema=result_schema,
                        evidence_access=evidence_access,
                    )
                output_schema = constrained_result_schema(
                    result_schema,
                    worker_input,
                    evidence_access=evidence_access,
                    resolved_evidence_plan=resolved_evidence_plan,
                    material_requirement=material_requirement,
                )
                if kakao_concepts is not None:
                    output_schema = kakao_concepts.constrain_schema(output_schema)
                with transaction(self.sessions) as session:
                    # Reservation activation uses the same fence and rejects this claimed Job.
                    session.execute(
                        select(func.pg_advisory_xact_lock(WORKER_HOST_CAPACITY_LOCK_ID))
                    )
                    if reserved_chat_slot_id(session) == slot.slot_id:
                        raise ControlPlaneError(
                            "CONTROL_SLOT_RESERVED", "worker slot is reserved for chat"
                        )
                    claimed = session.get(JobRecord, job_id)
                    if claimed is None:
                        raise RuntimeError("created workflow job disappeared")
                    claimed.worker_slot_id = slot.slot_id
                    transition_job(
                        session,
                        job_id,
                        JobState.CLAIMED,
                        "WORKER_CLAIMED",
                        data={"worker_slot": slot.slot_id, "linux_user": slot.linux_user},
                    )
                staging.mkdir(mode=0o750, parents=False, exist_ok=False)
                if plan_step is None or plan_id is None:
                    self._transition(job_id, JobState.RUNNING, "WORKER_STARTED")
                    run = self.worker_adapter.run_structured(
                        job_id=job_id,
                        input_document=input_document,
                        output_schema=output_schema,
                        prompt_text=prompt_text,
                        slot=slot,
                        staging=staging,
                    )
                else:
                    private_group = grp.getgrnam(slot.linux_user)
                    variation_stage = (
                        plan_document is not None
                        and plan_document.get("schema_version") == "resolved-execution-plan/43.0"
                        and role in {"authoring", "review"}
                    )
                    prepare_before_launch = (
                        is_transfer
                        or is_creative
                        or is_material
                        or is_uploaded_knowledge
                        or is_concept
                        or is_report
                        or variation_stage
                    )

                    def materialize(workspace: Path) -> MaterializedExecution:
                        with self.sessions() as materialization_session:
                            authorized = authorized_execution_artifact_revisions(
                                materialization_session,
                                plan_id=plan_id,
                                step_key=str(plan_step["step_key"]),
                                inference_transfer_context=transfer_materialization_context,
                                similarity_context=similarity_context,
                                kakao_concept_authorize=(
                                    kakao_concepts.authorize_work
                                    if kakao_concepts is not None
                                    else None
                                ),
                                kakao_report=kakao_report,
                            )
                            evidence = materialize_execution_step(
                                materialization_session,
                                plan_id=plan_id,
                                step_key=str(plan_step["step_key"]),
                                workspace=workspace,
                                canonical_artifact_root=self.settings.nas_artifact_root,
                                worker_group_id=private_group.gr_gid,
                                authorized_artifact_revision_ids=authorized,
                                execution_tier=execution_tier,
                                inference_transfer_context=transfer_materialization_context,
                                similarity_context=similarity_context,
                                kakao_concept_authorize=(
                                    kakao_concepts.authorize_work
                                    if kakao_concepts is not None
                                    else None
                                ),
                                kakao_report=kakao_report,
                                creative_page_publisher=(
                                    external_item_learning.page_publisher
                                    if external_item_learning is not None
                                    else None
                                ),
                                registered_variation_reader=(
                                    self.registered_variation_reader
                                    if variation_stage or settings is not None
                                    else None
                                ),
                                item_settings=settings,
                            )
                        event_data: dict[str, object] = dict(evidence.event_data())
                        if not prepare_before_launch:
                            self._transition(
                                job_id,
                                JobState.RUNNING,
                                "RESOLVED_WORKER_STARTED",
                                data=event_data,
                            )
                        return evidence

                    if prepare_before_launch:
                        # Preparation and materialization cannot have started a process.
                        # Only the actual launch boundary may retain an uncertain lease.
                        prepared_workspace = self.worker_adapter.prepare_structured_workspace(
                            job_id=job_id,
                            input_document=input_document,
                            output_schema=output_schema,
                            prompt_text=prompt_text,
                            slot=slot,
                        )
                        evidence = materialize(prepared_workspace.workspace)
                        if is_concept or is_report:
                            reauthorize_kakao_sources()
                        elif is_uploaded_knowledge:
                            reauthorize_uploaded_knowledge()
                        elif isinstance(request, InferenceTransferPairWorkerRequest):
                            assert reauthorize_transfer_sources is not None
                            self._reauthorize_inference_transfer_sources(
                                request, reauthorize_transfer_sources
                            )
                        elif isinstance(
                            request,
                            (MaterialLearningWorkerRequest, MaterialLearningWorkerRequestV2),
                        ):
                            assert material_learning is not None
                            material_learning.reauthorize(request)
                        elif is_creative:
                            assert external_item_learning is not None
                            assert isinstance(request, ExternalItemLearningWorkerRequest)
                            external_item_learning.reauthorize_source(request)
                        self._transition(
                            job_id,
                            JobState.RUNNING,
                            "RESOLVED_WORKER_STARTED",
                            data=dict(evidence.event_data()),
                        )
                        worker_start_attempted = True
                        run = self.worker_adapter.run_prepared(
                            prepared=prepared_workspace,
                            slot=slot,
                            staging=staging,
                            timeout_seconds=int(plan_step["timeout_seconds"]),
                        )
                    else:
                        worker_start_attempted = True
                        resolved_run = self.worker_adapter.run_resolved_structured(
                            job_id=job_id,
                            input_document=input_document,
                            output_schema=output_schema,
                            prompt_text=prompt_text,
                            slot=slot,
                            staging=staging,
                            materialize=materialize,
                            timeout_seconds=int(plan_step["timeout_seconds"]),
                        )
                        run = resolved_run.run
                    worker_terminal_confirmed = True
            assert slot is not None
            with transaction(self.sessions) as session:
                running = session.get(JobRecord, job_id)
                if running is None:
                    raise RuntimeError("running workflow job disappeared")
                running.worker_exit_code = run.exit_code
                running.worker_stdout_path = str(run.stdout_path)
                running.worker_stderr_path = str(run.stderr_path)
            if run.exit_code != 0:
                raise PlatformError(
                    ErrorCode.WORKER_EXEC_FAILED, f"worker exited with code {run.exit_code}"
                )

            if recovery_state not in {JobState.VALIDATING_RESULT, JobState.COMMITTING}:
                self._transition(job_id, JobState.VALIDATING_RESULT, "WORKER_RESULT_RECEIVED")
            reauthorize_settings()
            raw_result = load_worker_result(run.result_path, run.result_path.parent)
            result = validate_role_result_for_request(raw_result, role, result_schema, worker_input)
            if (
                result.job_id != worker_input.job_id
                or result.workflow_id != worker_input.workflow_id
                or result.step_run_id != worker_input.step_run_id
                or result.artifact != worker_input.artifact
            ):
                raise PlatformError(
                    ErrorCode.WORKER_RESULT_INVALID,
                    "workflow worker result identifiers do not match input",
                )
            if isinstance(result, KakaoConceptRoleResultHeader):
                if kakao_concepts is None or not isinstance(
                    worker_input.request, KakaoConceptWorkerRequest
                ):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "concept result has no pinned source context",
                    )
                try:
                    kakao_concepts.validate_result(worker_input.request, result)
                except ValueError as error:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "concept result differs from its exact request",
                    ) from error
                reauthorize_kakao_sources()
            if isinstance(
                result,
                (
                    MaterialLearningRoleResult,
                    MaterialLearningRoleResultV2,
                    MaterialLearningRoleResultV3,
                ),
            ):
                if (
                    not isinstance(
                        worker_input.request,
                        (MaterialLearningWorkerRequest, MaterialLearningWorkerRequestV2),
                    )
                    or material_learning is None
                ):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID, "material result has no pinned request"
                    )
                try:
                    material_learning.validate_result(worker_input.request, result)
                except ValueError as error:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID, "material result differs from its source"
                    ) from error
                material_learning.reauthorize(worker_input.request)
            if isinstance(
                result,
                (
                    ExternalItemLearningRoleResult,
                    ExternalItemLearningRoleResultV2,
                    ExternalItemLearningRoleResultV3,
                ),
            ):
                if not isinstance(worker_input.request, ExternalItemLearningWorkerRequest):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "creative learning result has no pinned work input",
                    )
                try:
                    validate_external_item_learning_result_for_work(
                        result.output.learning_result,
                        worker_input.request.work_input,
                    )
                    if isinstance(result, ExternalItemLearningRoleResultV3):
                        assert external_item_learning is not None
                        external_item_learning.verify_office_result(
                            worker_input.request,
                            result=result.output.learning_result,
                            selection=result.output.office_visuals,
                        )
                except ValueError as exc:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "creative learning result differs from its immutable source",
                    ) from exc
                assert external_item_learning is not None
                external_item_learning.reauthorize_source(worker_input.request)
                external_item_learning.verify_page_input(worker_input.request)
            if isinstance(
                result, (InferenceTransferPairRoleResult, InferenceTransferPairRoleResultV11)
            ):
                if not isinstance(worker_input.request, InferenceTransferPairWorkerRequest):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "inference-transfer result has no typed immutable request",
                    )
                try:
                    if isinstance(result, InferenceTransferPairRoleResultV11):
                        if not isinstance(
                            worker_input.request, InferenceTransferPairWorkerRequestV11
                        ):
                            raise ValueError(
                                "three-axis result requires its exact successor request"
                            )
                        validate_inference_transfer_worker_result_v11(
                            worker_input.request, result.output
                        )
                    else:
                        if isinstance(worker_input.request, InferenceTransferPairWorkerRequestV11):
                            raise ValueError("three-axis request cannot admit a legacy result")
                        validate_inference_transfer_worker_result(
                            worker_input.request, result.output
                        )
                except ValueError as exc:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "inference-transfer result differs from its immutable request",
                    ) from exc
                assert reauthorize_transfer_sources is not None
                # Reauthorize exact sources after execution as well, before committing bytes.
                self._reauthorize_inference_transfer_sources(
                    worker_input.request, reauthorize_transfer_sources
                )
            if isinstance(result, PdfDocumentReviewRoleResult):
                if not isinstance(worker_input.request, PdfDocumentReviewWorkerRequest):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "PDF document review result has no typed immutable request",
                    )
                try:
                    validate_pdf_document_review_output_against_request(
                        result.output,
                        worker_input.request.review_request,
                    )
                except ValueError as exc:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "PDF document review result differs from its immutable request",
                    ) from exc
            if isinstance(result, PairedDocumentReviewRoleResult):
                if not isinstance(worker_input.request, PairedDocumentReviewWorkerRequest):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "paired document review result has no typed immutable request",
                    )
                try:
                    validate_paired_document_review_output_against_request(
                        result.output,
                        worker_input.request.review_request,
                    )
                except ValueError as exc:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "paired document review result differs from its immutable request",
                    ) from exc
            if isinstance(result, PairedDocumentReviewRoleResultV3):
                if not isinstance(worker_input.request, PairedDocumentReviewWorkerRequestV2):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "exhaustive paired review result has no Graph-grounded request",
                    )
                try:
                    validate_paired_document_review_v3_output_against_request(
                        result.output,
                        worker_input.request.review_request,
                    )
                except ValueError as exc:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "exhaustive paired review result differs from its immutable request",
                    ) from exc
            if isinstance(result, PairedDocumentReviewRoleResultV4):
                if not isinstance(worker_input.request, PairedDocumentReviewWorkerRequestV3):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "textbook paired review result has no exact typed request",
                    )
                try:
                    validate_paired_document_review_v3_output_against_request(
                        result.output,
                        worker_input.request.review_request,
                    )
                except ValueError as exc:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "textbook paired review result differs from its immutable request",
                    ) from exc
            svg_label_layout_receipts = validate_image_result_svg_label_layout(
                result=result,
                result_schema=result_schema,
                plan_document=plan_document,
            )
            result_document = result.model_dump(mode="json")
            evidence_receipt = None
            evidence_event_data: dict[str, object] = {}
            visual_reference_event_data: dict[str, object] = {}
            if result_schema in {
                "knowledge-analysis-proposal-result@1.0",
                "knowledge-analysis-proposal-result@2.0",
                "knowledge-analysis-proposal-result@3.0",
                "knowledge-analysis-proposal-result@4.0",
                "knowledge-analysis-proposal-result@5.0",
                "knowledge-analysis-proposal-result@6.0",
                "knowledge-analysis-proposal-result@7.0",
                "knowledge-analysis-proposal-result@8.0",
                "knowledge-analysis-proposal-result@9.0",
                "knowledge-analysis-proposal-result@10.0",
                "knowledge-analysis-proposal-result@11.0",
                "knowledge-analysis-proposal-result@12.0",
            }:
                expected_result_type = {
                    "knowledge-analysis-proposal-result@1.0": (KnowledgeAnalysisProposalRoleResult),
                    "knowledge-analysis-proposal-result@2.0": (
                        KnowledgeAnalysisProposalRoleResultV2
                    ),
                    "knowledge-analysis-proposal-result@3.0": (
                        KnowledgeAnalysisProposalRoleResultV3
                    ),
                    "knowledge-analysis-proposal-result@4.0": (
                        KnowledgeAnalysisProposalRoleResultV4
                    ),
                    "knowledge-analysis-proposal-result@5.0": (
                        KnowledgeAnalysisProposalRoleResultV5
                    ),
                    "knowledge-analysis-proposal-result@6.0": (
                        KnowledgeAnalysisProposalRoleResultV6
                    ),
                    "knowledge-analysis-proposal-result@7.0": (
                        KnowledgeAnalysisProposalRoleResultV7
                    ),
                    "knowledge-analysis-proposal-result@8.0": (
                        KnowledgeAnalysisProposalRoleResultV8
                    ),
                    "knowledge-analysis-proposal-result@9.0": (
                        KnowledgeAnalysisProposalRoleResultV9
                    ),
                    "knowledge-analysis-proposal-result@10.0": (
                        KnowledgeAnalysisProposalRoleResultV10
                    ),
                    "knowledge-analysis-proposal-result@11.0": (
                        KnowledgeAnalysisProposalRoleResultV11
                    ),
                    "knowledge-analysis-proposal-result@12.0": (
                        KnowledgeAnalysisProposalRoleResultV12
                    ),
                }[result_schema]
                if not isinstance(result, expected_result_type) or not isinstance(
                    worker_input.request, KnowledgeAnalysisWorkerRequest
                ):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "knowledge proposal typed boundary is inconsistent",
                    )
                staged_file_set, receipt = stage_knowledge_analysis_proposal(
                    proposal=result.output.proposal,
                    request=worker_input.request.analysis_request,
                    job_id=job_id,
                    logical_artifact_id=artifact.logical_artifact_id,
                    revision_id=artifact.revision_id,
                    staging=staging,
                )
                reauthorize_uploaded_knowledge()
                self._transition(job_id, JobState.COMMITTING, "ARTIFACT_COMMIT_STARTED")
                final_path = commit_file_set_artifact(
                    staged_file_set, self.settings.nas_artifact_root
                )
                content_hash = staged_file_set.primary_hash
                manifest_hash = staged_file_set.manifest_hash
                content_bytes = staged_file_set.primary_bytes
                manifest_document = staged_file_set.manifest
                database_result = receipt.model_dump(mode="json")
            elif result_schema == "legacy-item-extraction-result@1.0":
                if not isinstance(result, LegacyItemExtractionRoleResult) or not isinstance(
                    worker_input.request, LegacyItemExtractionWorkerRequest
                ):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "legacy extraction typed boundary is inconsistent",
                    )
                staged_file_set, receipt = stage_legacy_item_extraction_result(
                    result=result.output.extraction_result,
                    request=worker_input.request.extraction_request,
                    completed_at=result.completed_at,
                    job_id=job_id,
                    logical_artifact_id=artifact.logical_artifact_id,
                    revision_id=artifact.revision_id,
                    staging=staging,
                )
                self._transition(job_id, JobState.COMMITTING, "ARTIFACT_COMMIT_STARTED")
                final_path = commit_file_set_artifact(
                    staged_file_set, self.settings.nas_artifact_root
                )
                content_hash = staged_file_set.primary_hash
                manifest_hash = staged_file_set.manifest_hash
                content_bytes = staged_file_set.primary_bytes
                manifest_document = staged_file_set.manifest
                database_result = receipt.model_dump(mode="json")
            elif result_schema == "legacy-item-editorial-compatibility-result@1.0":
                if not isinstance(
                    result, LegacyItemEditorialCompatibilityRoleResult
                ) or not isinstance(
                    worker_input.request, LegacyItemEditorialCompatibilityWorkerRequest
                ):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "editorial compatibility typed boundary is inconsistent",
                    )
                staged_file_set = stage_legacy_item_editorial_compatibility_proposal(
                    proposal=result.output.proposal,
                    request=worker_input.request.compatibility_request,
                    job_id=job_id,
                    logical_artifact_id=artifact.logical_artifact_id,
                    revision_id=artifact.revision_id,
                    staging=staging,
                )
                self._transition(job_id, JobState.COMMITTING, "ARTIFACT_COMMIT_STARTED")
                final_path = commit_file_set_artifact(
                    staged_file_set, self.settings.nas_artifact_root
                )
                content_hash = staged_file_set.primary_hash
                manifest_hash = staged_file_set.manifest_hash
                content_bytes = staged_file_set.primary_bytes
                manifest_document = staged_file_set.manifest
                database_result = result.output.proposal.model_dump(mode="json")
            elif isinstance(result, KakaoReportRoleResultHeader):
                if kakao_report is None or not isinstance(
                    worker_input.request, KakaoReportWorkerRequest
                ):
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "report result has no pinned source context",
                    )
                try:
                    report_result = kakao_report.prepare_result(worker_input.request, result)
                except ValueError as error:
                    raise PlatformError(
                        ErrorCode.WORKER_RESULT_INVALID,
                        "report result differs from its exact input",
                    ) from error
                reauthorize_kakao_sources()
                staged_file_set = stage_kakao_report_result(
                    result=report_result.result, staging=staging
                )
                evidence_event_data = report_result.event_data()
                if recovery_state is not JobState.COMMITTING:
                    self._transition(job_id, JobState.COMMITTING, "ARTIFACT_COMMIT_STARTED")
                final_path = commit_file_set_artifact(
                    staged_file_set, self.settings.nas_artifact_root
                )
                content_hash = staged_file_set.primary_hash
                manifest_hash = staged_file_set.manifest_hash
                content_bytes = staged_file_set.primary_bytes
                manifest_document = staged_file_set.manifest
                database_result = KakaoReportRoleResultHeader.model_validate(
                    result.model_dump(exclude={"output"})
                ).model_dump(mode="json")
            else:
                if result_schema == "kakao-concepts-result@1.0":
                    from eom_workflow.kakao_concept_result import KakaoConceptRoleResult

                    from eom_orchestrator.kakao_concept_artifact import stage_kakao_concept_artifact

                    if not isinstance(result, KakaoConceptRoleResult):
                        raise PlatformError(
                            ErrorCode.WORKER_RESULT_INVALID,
                            "concept result typed boundary is inconsistent",
                        )
                    staged = stage_kakao_concept_artifact(
                        result=result,
                        staging=staging,
                        worker_slot=slot.slot_id,
                    )
                else:
                    staged = stage_structured_artifact(
                        result=result_document,
                        job_id=job_id,
                        logical_artifact_id=artifact.logical_artifact_id,
                        revision_id=artifact.revision_id,
                        staging=staging,
                        worker_slot=slot.slot_id,
                    )
                if isinstance(result, PdfDocumentReviewRoleResultV5):
                    with self.sessions() as validation_session:
                        textbook_receipt = validate_single_document_textbook_for_commit(
                            validation_session,
                            plan_id=plan_id,
                            worker_input=worker_input,
                            result=result,
                            result_artifact_id=artifact.logical_artifact_id,
                            result_artifact_revision_id=artifact.revision_id,
                            result_content_sha256=staged.content_hash,
                            canonical_artifact_root=self.settings.nas_artifact_root,
                        )
                    evidence_event_data = {
                        "review_textbook_validation_receipt": textbook_receipt.model_dump(
                            mode="json"
                        )
                    }
                if isinstance(result, PairedDocumentReviewRoleResultV4):
                    with self.sessions() as validation_session:
                        textbook_receipt = validate_paired_document_textbook_for_commit(
                            validation_session,
                            plan_id=plan_id,
                            worker_input=worker_input,
                            result=result,
                            result_artifact_id=artifact.logical_artifact_id,
                            result_artifact_revision_id=artifact.revision_id,
                            result_content_sha256=staged.content_hash,
                            canonical_artifact_root=self.settings.nas_artifact_root,
                        )
                    evidence_event_data = {
                        "review_textbook_validation_receipt": textbook_receipt.model_dump(
                            mode="json"
                        )
                    }
                visual_reference_event_data = self._publish_visual_references(
                    result=result,
                    result_schema=result_schema,
                    workflow_id=workflow_id,
                    step_run_id=step_run_id,
                    job_id=job_id,
                    artifact_id=artifact.logical_artifact_id,
                    revision_id=artifact.revision_id,
                    content_hash=staged.content_hash,
                )
                if isinstance(result, PairedDocumentReviewRoleResultV3):
                    with self.sessions() as validation_session:
                        document_review_receipt = validate_document_review_evidence_for_commit(
                            validation_session,
                            plan_id=plan_id,
                            worker_input=worker_input,
                            result=result,
                            result_artifact_id=artifact.logical_artifact_id,
                            result_artifact_revision_id=artifact.revision_id,
                            result_content_sha256=staged.content_hash,
                            canonical_artifact_root=self.settings.nas_artifact_root,
                        )
                    evidence_event_data = {
                        "document_review_evidence_validation_receipt": (
                            document_review_receipt.model_dump(mode="json")
                        )
                    }
                if result_schema in {
                    "authoring-result@10.0",
                    "review-result@10.0",
                    "authoring-result@11.0",
                    "review-result@11.0",
                    "authoring-result@12.0",
                    "review-result@12.0",
                }:
                    result_artifact_pointer: (
                        EvidenceResultArtifactPointer
                        | EvidenceResultArtifactPointerV2
                        | EvidenceResultArtifactPointerV3
                    )
                    if result_schema in {"authoring-result@12.0", "review-result@12.0"}:
                        result_artifact_pointer = EvidenceResultArtifactPointerV3(
                            logical_artifact_id=artifact.logical_artifact_id,
                            revision_id=artifact.revision_id,
                            content_hash=staged.content_hash,
                            result_schema=cast(
                                Literal["authoring-result@12.0", "review-result@12.0"],
                                result_schema,
                            ),
                        )
                    elif result_schema in {"authoring-result@11.0", "review-result@11.0"}:
                        result_artifact_pointer = EvidenceResultArtifactPointerV2(
                            logical_artifact_id=artifact.logical_artifact_id,
                            revision_id=artifact.revision_id,
                            content_hash=staged.content_hash,
                            result_schema=cast(
                                Literal["authoring-result@11.0", "review-result@11.0"],
                                result_schema,
                            ),
                        )
                    else:
                        result_artifact_pointer = EvidenceResultArtifactPointer(
                            logical_artifact_id=artifact.logical_artifact_id,
                            revision_id=artifact.revision_id,
                            content_hash=staged.content_hash,
                            result_schema=cast(
                                Literal["authoring-result@10.0", "review-result@10.0"],
                                result_schema,
                            ),
                        )
                    with self.sessions() as validation_session:
                        evidence_receipt = validate_evidence_usage_for_commit(
                            validation_session,
                            plan_id=plan_id,
                            step_key=step_key,
                            worker_input=worker_input,
                            result=result,
                            result_artifact=result_artifact_pointer,
                            canonical_artifact_root=self.settings.nas_artifact_root,
                            material_requirement=material_requirement,
                        )
                    evidence_event_data = evidence_receipt_event_data(
                        result,
                        evidence_receipt,
                        logical_artifact_id=artifact.logical_artifact_id,
                        revision_id=artifact.revision_id,
                        content_hash=staged.content_hash,
                    )
                reauthorize_kakao_sources()
                self._transition(job_id, JobState.COMMITTING, "ARTIFACT_COMMIT_STARTED")
                final_path = commit_artifact(staged, self.settings.nas_artifact_root)
                content_hash = staged.content_hash
                manifest_hash = staged.manifest_hash
                content_bytes = staged.manifest.content_bytes
                manifest_document = staged.manifest.model_dump(mode="json")
                database_result = result_document
                if isinstance(result, KakaoConceptRoleResultHeader):
                    # Full private text/citations remain in the canonical Artifact, not a
                    # second DB copy. This existing header is sufficient for Job outcome.
                    database_result = KakaoConceptRoleResultHeader.model_validate(
                        result.model_dump(exclude={"output"})
                    ).model_dump(mode="json")
                if isinstance(
                    result,
                    (
                        MaterialLearningRoleResult,
                        MaterialLearningRoleResultV2,
                        MaterialLearningRoleResultV3,
                    ),
                ):
                    assert isinstance(
                        worker_input.request,
                        (MaterialLearningWorkerRequest, MaterialLearningWorkerRequestV2),
                    )
                    receipt_type = (
                        MaterialLearningRoleReceiptV3
                        if isinstance(result, MaterialLearningRoleResultV3)
                        else MaterialLearningRoleReceiptV2
                        if isinstance(result, MaterialLearningRoleResultV2)
                        else MaterialLearningRoleReceipt
                    )
                    database_result = receipt_type(
                        task_kind=worker_input.request.work_input.task_kind,
                        input_sha256=worker_input.request.work_input.input_sha256,
                        result_sha256=content_sha256(result_document),
                    ).model_dump(mode="json")
            reauthorize_kakao_sources()
            with transaction(self.sessions) as session:
                committing = session.execute(
                    select(JobRecord).where(JobRecord.job_id == job_id).with_for_update()
                ).scalar_one()
                create_artifact_records(
                    session,
                    job=committing,
                    content_hash=content_hash,
                    manifest_hash=manifest_hash,
                    content_bytes=content_bytes,
                    nas_path=str(final_path),
                    manifest=manifest_document,
                    result=database_result,
                )
                event_data: dict[str, object] = {
                    "logical_artifact_id": artifact.logical_artifact_id,
                    "revision_id": artifact.revision_id,
                    "content_hash": content_hash,
                    **evidence_event_data,
                    **visual_reference_event_data,
                    **svg_label_layout_event_data(svg_label_layout_receipts),
                }
                transition_job(
                    session,
                    job_id,
                    JobState.SUCCEEDED,
                    "ARTIFACT_COMMITTED",
                    data=event_data,
                )
        except WorkflowSchemaError as exc:
            self._fail(job_id, ErrorCode.WORKER_RESULT_INVALID, str(exc), slot)
        except EvidenceUsageValidationError as exc:
            self._fail(job_id, ErrorCode.WORKER_RESULT_INVALID, exc.code, slot)
        except SvgLabelLayoutValidationError as exc:
            self._fail(job_id, ErrorCode.WORKER_RESULT_INVALID, exc.code, slot)
        except VisualReferenceCoordinatorError as exc:
            self._fail(job_id, ErrorCode.WORKER_UNAVAILABLE, exc.code, slot)
        except ControlPlaneError as exc:
            if exc.code not in RETRYABLE_CONTROL_ADMISSION_ERRORS:
                self._fail(job_id, ErrorCode.WORKER_UNAVAILABLE, exc.code, slot)
        except PlatformError as exc:
            self._fail(job_id, exc.code, str(exc), slot)
        except OSError:
            self._fail(job_id, ErrorCode.WORKER_EXEC_FAILED, "workflow worker I/O failed", slot)
        except SQLAlchemyError as exc:
            self._fail(job_id, ErrorCode.DATABASE_ERROR, "database operation failed", slot)
            raise PlatformError(ErrorCode.DATABASE_ERROR, "database operation failed") from exc
        finally:
            if lease_id is not None:
                try:
                    observed_at = datetime.now(UTC)
                    if not worker_start_attempted or worker_terminal_confirmed:
                        final_job = self.get_job(job_id)
                        self.capacity.release(
                            lease_id=lease_id,
                            reason_code=(
                                "WORKER_ATTEMPT_SUCCEEDED"
                                if final_job.status == JobState.SUCCEEDED.value
                                else "WORKER_ATTEMPT_TERMINATED"
                            ),
                            released_at=observed_at,
                        )
                    else:
                        self.capacity.defer_uncertain_process(
                            lease_id=lease_id,
                            observed_at=observed_at,
                        )
                except (ControlPlaneError, SQLAlchemyError, KeyError):
                    LOGGER.exception("failed to release worker capacity lease")
        return self.get_job(job_id)

    def _resume_pre_execution_job(self, job_id: str) -> JobState:
        """Advance only unambiguous pre-worker states under one row lock."""

        with transaction(self.sessions) as session:
            job = session.execute(
                select(JobRecord).where(JobRecord.job_id == job_id).with_for_update()
            ).scalar_one()
            state = JobState(job.status)
            if state is JobState.CREATED:
                transition_job(session, job_id, JobState.VALIDATED, "REQUEST_VALIDATED")
                state = JobState.VALIDATED
            if state is JobState.VALIDATED:
                transition_job(session, job_id, JobState.QUEUED, "JOB_QUEUED")
                state = JobState.QUEUED
            return state

    def _job_by_idempotency_key(self, idempotency_key: str) -> JobRecord | None:
        with self.sessions() as session:
            job = session.scalar(
                select(JobRecord).where(JobRecord.idempotency_key == idempotency_key)
            )
            if job is not None:
                session.expunge(job)
            return job

    def _sync_registry(self, session: Session) -> None:
        for slot in self.registry.config.slots:
            upsert_worker_slot(
                session,
                slot_id=slot.slot_id,
                linux_user=slot.linux_user,
                role=slot.role,
                enabled=slot.enabled,
                gpu=slot.gpu,
            )

    def _transition(
        self,
        job_id: str,
        target: JobState,
        event: str,
        data: dict[str, object] | None = None,
    ) -> None:
        with transaction(self.sessions) as session:
            transition_job(session, job_id, target, event, data=data)

    def _slot_by_key(self, slot_key: str) -> WorkerSlot:
        slot_id = slot_key.removeprefix("slot")
        matches = [slot for slot in self.registry.config.slots if slot.slot_id == slot_id]
        if len(matches) != 1 or not matches[0].enabled:
            raise ControlPlaneError("CONTROL_LEASE_SLOT_MISSING", "leased worker slot is missing")
        return matches[0]

    def _fail(self, job_id: str, code: ErrorCode, message: str, slot: WorkerSlot | None) -> None:
        try:
            with transaction(self.sessions) as session:
                job = session.execute(
                    select(JobRecord).where(JobRecord.job_id == job_id).with_for_update()
                ).scalar_one()
                if JobState(job.status) not in TERMINAL_STATES:
                    job.error_code = code.value
                    job.error_message = message[:2048]
                    staging = self.settings.staging_root / job_id
                    stdout_path = staging / "worker.stdout.log"
                    stderr_path = staging / "worker.stderr.log"
                    if job.worker_stdout_path is None and stdout_path.is_file():
                        job.worker_stdout_path = str(stdout_path)
                    if job.worker_stderr_path is None and stderr_path.is_file():
                        job.worker_stderr_path = str(stderr_path)
                    transition_job(
                        session,
                        job_id,
                        JobState.FAILED,
                        "JOB_FAILED",
                        data={"error_code": code.value},
                    )
        except SQLAlchemyError:
            LOGGER.exception("failed to persist job failure")
        log_event(
            LOGGER,
            logging.ERROR,
            message,
            job_id=job_id,
            worker_slot=slot.slot_id if slot else None,
            component="orchestrator",
            event="JOB_FAILED",
            error_code=code.value,
        )

    @staticmethod
    def _parse_worker_result(raw_result: object) -> WorkerResult:
        try:
            validate_message("worker-result", raw_result)
            return WorkerResult.model_validate(raw_result)
        except (SchemaValidationError, ValidationError) as exc:
            raise PlatformError(
                ErrorCode.WORKER_RESULT_INVALID, "worker result failed protocol validation"
            ) from exc

    @staticmethod
    def _validate_result_identity(request: JobRequest, result: WorkerResult) -> None:
        if result.job_id != request.job_id or result.artifact != request.artifact:
            raise PlatformError(
                ErrorCode.WORKER_RESULT_INVALID,
                "worker result identifiers do not match worker input",
            )
