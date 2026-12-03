"""Read-only SQLAlchemy adapter for stable API projections."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Never, cast

from eom_api_contracts.assessment_assemblies import (
    MockExamAssemblyPlanView,
    MockExamAssemblyPolicyView,
    MockExamAssemblyPolicyViewV2,
    MockExamAssemblyView,
    MockExamAssemblyViewContract,
    MockExamAssemblyViewV2,
    MockExamAssemblyViewV3,
    MockExamCoverageRequirementView,
    MockExamScoreBucketView,
    PreviewMockExamAssemblyPlanRequest,
)
from eom_api_contracts.assessment_learning import (
    AssessmentLearningBatchView,
    AssessmentLearningCorpusViewV2,
    AssessmentLearningExamView,
    AssessmentLearningExamViewV2,
    AssessmentLearningItemCounts,
    AssessmentLearningWorkUnitCounts,
)
from eom_api_contracts.common import ArtifactPointer
from eom_api_contracts.content_intakes import (
    ContentIntakeSummary,
    IntakeDetail,
    SourceFileView,
)
from eom_api_contracts.content_packs import (
    ContentPackActivationView,
    ContentPackReleaseView,
)
from eom_api_contracts.curriculum import (
    AssessmentItemOccurrenceViewV2,
    CurriculumGraphCapabilityView,
)
from eom_api_contracts.customer_support import (
    CustomerSupportActionView,
    CustomerSupportCaseView,
)
from eom_api_contracts.deliverables import DeliverableView
from eom_api_contracts.document_review import (
    PairedDocumentReviewDocumentView,
    PairedDocumentReviewPageView,
    PairedDocumentReviewView,
    PdfDocumentReviewPageView,
    PdfDocumentReviewResultArtifactView,
    PdfDocumentReviewView,
)
from eom_api_contracts.events import EventView
from eom_api_contracts.hwpx import HwpxBuildView
from eom_api_contracts.item_bank import (
    ItemBankCurriculumUnitView,
    ItemBankEntryView,
    ProductionContentProfileV2,
    ProductionIneligibilityReason,
    ProductionItemCandidateView,
    ProductionItemCandidateViewContract,
    ProductionItemCandidateViewV2,
    ProductionItemContentComponentView,
    ProductionItemContentComponentViewV2,
    ProductionPastExamContextView,
)
from eom_api_contracts.item_db_registration import (
    AiItemDbEntryView,
    MaterialDbEntryView,
    MaterialExternalAiItemDbEntryView,
    MaterialItemDbEntryView,
    MaterialNativeItemDbEntryView,
    PastExamItemDbEntryView,
    PastExamOriginalUnitView,
)
from eom_api_contracts.item_variation_lists import ItemVariationTarget
from eom_api_contracts.items import (
    ItemApprovalView,
    ItemComponentView,
    ItemRelationshipView,
    ItemRevisionView,
    ItemView,
)
from eom_api_contracts.knowledge_analysis import (
    KnowledgeAnalysisBatchRangeView,
    KnowledgeAnalysisBatchView,
    KnowledgeAnalysisCountsView,
    KnowledgeAnalysisRunView,
)
from eom_api_contracts.knowledge_retrieval import (
    EvidenceBundleBudgetView,
    EvidenceBundleView,
)
from eom_api_contracts.usage import UsagePlanView, UsageRecordView
from eom_api_contracts.workflows import (
    WorkflowAcceptedResolutionView,
    WorkflowItemRegistrationView,
    WorkflowKnowledgeProvenanceView,
    WorkflowStepView,
    WorkflowView,
)
from eom_catalog_contracts import (
    INTEGRATED_SCIENCE_EDITORIAL_OUTLINE_SHA256,
    INTEGRATED_SCIENCE_TEXTBOOK_CORPUS_KEY,
    DocumentReviewResultMemberPointer,
    DocumentReviewResultMemberPointerV2,
    DocumentReviewResultMemberPointerV3,
    GraphGroundedDocumentReviewResultMemberPointer,
    InspectMockExamAssemblyQuery,
    PdfDocumentReviewResultMemberPointer,
    PdfDocumentReviewResultMemberPointerV2,
    PdfDocumentReviewResultMemberPointerV3,
    PreviewMockExamAssemblyPlanCommand,
    TextbookGroundedPairedReviewResultMemberPointer,
    load_integrated_science_mock_exam_policy,
)
from eom_catalog_contracts.content_usage_filter import ContentUsageFilter
from eom_catalog_contracts.inference_transfer_experiment import PopulationSource
from eom_catalog_service.content_usage_filter import content_usage_condition
from eom_catalog_service.curriculum_graph_structure import (
    integrated_science_curriculum_units,
)
from eom_catalog_service.item_origin_models import AssessmentOccurrenceRevisionRecord
from eom_catalog_service.knowledge_analysis_batch_models import (
    KnowledgeAnalysisBatchRangeRecord,
    KnowledgeAnalysisBatchRecord,
)
from eom_catalog_service.knowledge_graph_models import (
    AssessmentItemOccurrenceReferenceRecord,
    CurriculumUnitClosureRecord,
    CurriculumUnitRecord,
    EducationRetrievalRequestRecord,
    EvidenceBundleRecord,
    EvidenceBundleRevisionRecord,
    KnowledgeCorpusRecord,
    KnowledgeEdgeRecord,
    KnowledgeGraphSnapshotRecord,
    KnowledgeNodeRecord,
    KnowledgeNodeSourcePointerRecord,
    KnowledgeSnapshotAnalysisRecord,
)
from eom_catalog_service.knowledge_map_read import KnowledgeMapReadService
from eom_catalog_service.legacy_assessment_models import (
    AssessmentLayoutObservationRecord,
    AssessmentSourceBundleMemberRecord,
    AssessmentSourceBundleRevisionRecord,
    LegacyItemExtractionDecisionRecord,
)
from eom_catalog_service.legacy_item_extraction_batch_models import (
    LegacyItemExtractionBatchRecord,
    LegacyItemExtractionBatchWorkUnitRecord,
)
from eom_catalog_service.models import (
    ContentIntakeBatchRecord,
    ContentIntakeEventRecord,
    ContentIntakeSourceFileRecord,
    ContentPackActivationRecord,
    ContentPackEventRecord,
    ContentPackRecord,
    ContentPackReleaseRecord,
    DeliverableEventRecord,
    DeliverableRecord,
    DeliverableRevisionRecord,
    ItemComponentRecord,
    ItemEventRecord,
    ItemRecord,
    ItemRelationshipRecord,
    ItemRevisionRecord,
    UsagePlanRecord,
    UsageRecord,
)
from eom_catalog_service.past_exam_original_units import (
    PastExamOriginalUnits,
    read_past_exam_original_units,
)
from eom_catalog_service.registered_score_restoration import (
    graph_printed_score_successors,
    printed_score_predecessors,
)
from eom_hwpx_manager.models import HwpxApplicationBuildRecord
from eom_identifiers import canonical_json_bytes, content_sha256
from eom_identity_service.models import OperatorEventRecord
from eom_orchestrator.control_models import ResolvedExecutionPlanRecord
from eom_orchestrator.database import build_session_factory
from eom_orchestrator.knowledge_analysis_models import (
    KnowledgeAnalysisEventRecord,
    KnowledgeAnalysisRunRecord,
)
from eom_orchestrator.models import (
    ArtifactRecord,
    ArtifactRevisionRecord,
    JobEventRecord,
    JobRecord,
)
from eom_protocol import ArtifactManifest
from eom_workflow import (
    ArtifactPointer as WorkflowArtifactPointer,
)
from eom_workflow import (
    CustomerSupportRoleResult,
    DocumentReviewEvidenceValidationReceipt,
    PairedDocumentReviewRequest,
    PairedDocumentReviewRequestV2,
    PairedDocumentReviewRoleResult,
    PairedDocumentReviewRoleResultV3,
    PairedDocumentReviewRoleResultV4,
    PairedDocumentReviewWorkerRequest,
    PairedDocumentReviewWorkerRequestV2,
    PairedDocumentReviewWorkerRequestV3,
    PdfDocumentReviewRequest,
    PdfDocumentReviewRoleResult,
    PdfDocumentReviewRoleResultV4,
    PdfDocumentReviewRoleResultV5,
    PdfDocumentReviewWorkerRequest,
    PdfDocumentReviewWorkerRequestV5,
    PdfReviewDocumentPointer,
    PdfReviewPagePointer,
    ResolvedExecutionPlanV3,
    ResolvedExecutionPlanV11,
    ResolvedExecutionPlanV12,
    ResolvedExecutionPlanV16,
    ResolvedExecutionPlanV17,
    ResolvedExecutionPlanV19,
    ReviewTextbookValidationReceipt,
    RoleWorkerInput,
    WorkflowRequest,
    single_document_review_contract_for_definition,
    validate_paired_document_review_output_against_request,
    validate_paired_document_review_v3_output_against_request,
    validate_pdf_document_review_output_against_request,
)
from eom_workflow.schemas import validate_role_result
from eom_workflow_runner.models import (
    WorkflowEventRecord,
    WorkflowInstanceRecord,
    WorkflowStepRunRecord,
)
from eom_workflow_runner.repository import load_persisted_workflow_request
from sqlalchemy import Engine, Select, and_, func, literal, or_, select
from sqlalchemy.orm import Session

from eom_api.errors import ApiError
from eom_api.pdf_document_review_models import (
    DocumentReviewSetMemberRecord,
    DocumentReviewSetRecord,
    PdfDocumentReviewUploadIntentRecord,
)
from eom_api.services.catalog_application_client import CatalogApplicationClient
from eom_api.services.hwpx_projection import project_hwpx_build
from eom_api.services.item_candidate_navigation import read_selected_item_candidates
from eom_api.services.pagination import CursorCodec, PageResult

_LEGACY_ITEM_CONTENT_SCHEMA_REFS = frozenset(
    {
        "eom.assessment.item-content/1.0",
        "eom://schemas/item-registry/assessment-item-content-v1",
    }
)
_CONTENT_TEAM_ITEM_CONTENT_V2_SCHEMA_REFS = frozenset(
    {
        "eom.assessment.item-content/2.0",
        "eom://schemas/item-registry/assessment-item-content-v2",
    }
)
_CONTENT_TEAM_ITEM_CONTENT_V3_SCHEMA_REFS = frozenset(
    {
        "eom.assessment.item-content/3.0",
        "eom://schemas/item-registry/assessment-item-content-v3",
    }
)
_SHA256_PATTERN = r"^sha256:[0-9a-f]{64}$"
_SHA256_RE = re.compile(_SHA256_PATTERN)
_ACTIVE_KNOWLEDGE_ANALYSIS_STATES = frozenset(
    {"REQUESTED", "RESOLVED", "QUEUED", "RUNNING", "VALIDATING", "NEEDS_REVIEW"}
)


def _production_content_profile(media_type: str, schema_ref: str) -> ProductionContentProfileV2:
    """Classify one canonical Item-content pointer by its exact schema family."""

    if media_type != "application/json":
        return "UNSUPPORTED"
    if schema_ref in _LEGACY_ITEM_CONTENT_SCHEMA_REFS:
        return "LEGACY_ITEM_CONTENT_V1"
    if schema_ref in _CONTENT_TEAM_ITEM_CONTENT_V2_SCHEMA_REFS:
        return "CONTENT_TEAM_ITEM_CONTENT_V2"
    if schema_ref in _CONTENT_TEAM_ITEM_CONTENT_V3_SCHEMA_REFS:
        return "CONTENT_TEAM_ITEM_CONTENT_V3"
    return "UNSUPPORTED"


def _graph_cursor_scope(filters: Mapping[str, object], snapshot_id: str) -> str:
    """Make a later page fail closed if Graph publication changes the head."""

    return hashlib.sha256(
        json.dumps(
            {**filters, "graph_snapshot_revision_id": snapshot_id},
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


@dataclass
class _AssessmentLearningExamAggregate:
    batch_id: str
    bundle_revision_id: str
    occurrence: AssessmentOccurrenceRevisionRecord
    layout_ids: set[str] = field(default_factory=set)
    expected_item_counts: set[int] = field(default_factory=set)
    work_unit_states: dict[str, int] = field(default_factory=dict)
    accepted_item_keys: set[str] = field(default_factory=set)
    promoted_item_revision_ids: set[str] = field(default_factory=set)
    analysis_accepted_item_revision_ids: set[str] = field(default_factory=set)
    analysis_active_item_revision_ids: set[str] = field(default_factory=set)
    analysis_failed_item_revision_ids: set[str] = field(default_factory=set)
    graph_item_revision_ids: set[str] = field(default_factory=set)
    progress_updated_at: datetime | None = None


@dataclass(frozen=True)
class _AssessmentLearningCorpusProjection:
    corpus: KnowledgeCorpusRecord
    snapshot: KnowledgeGraphSnapshotRecord
    placements: tuple[AssessmentItemOccurrenceReferenceRecord, ...]
    source_members_by_bundle: dict[str, tuple[AssessmentSourceBundleMemberRecord, ...]]


@dataclass(frozen=True)
class _SolutionReportProgress:
    total: int
    completed: int
    active: int
    failed: int
    pending: int
    status: Literal["NOT_STARTED", "RUNNING", "COMPLETED", "BLOCKED"]
    updated_at: datetime | None


class QueryAdapter:
    def __init__(
        self,
        engine: Engine,
        cursor_key: bytes,
        *,
        catalog_application: CatalogApplicationClient | None = None,
    ) -> None:
        self.sessions = build_session_factory(engine)
        self.cursors = CursorCodec(cursor_key)
        self.catalog_application = catalog_application or CatalogApplicationClient()
        self.knowledge_map = KnowledgeMapReadService(engine)

    def integrated_science_graph_capability(self) -> CurriculumGraphCapabilityView:
        """Verify the current Graph contains the exact reviewed curriculum hierarchy."""

        expected_units = integrated_science_curriculum_units()
        expected_framework = expected_units[0].framework_revision_id
        expected_unit_rows = {
            (
                unit.curriculum_unit_id,
                unit.node_stable_key,
                unit.framework_revision_id,
                unit.parent_unit_id,
                unit.unit_level,
                unit.ordinal,
            )
            for unit in expected_units
        }
        expected_by_id = {unit.curriculum_unit_id: unit for unit in expected_units}
        expected_closure: set[tuple[str, str, str, int]] = set()
        for unit in expected_units:
            expected_closure.add(
                (
                    unit.framework_revision_id,
                    unit.curriculum_unit_id,
                    unit.curriculum_unit_id,
                    0,
                )
            )
            current = unit
            depth = 0
            while current.parent_unit_id is not None:
                depth += 1
                parent = expected_by_id[current.parent_unit_id]
                expected_closure.add(
                    (
                        unit.framework_revision_id,
                        parent.curriculum_unit_id,
                        unit.curriculum_unit_id,
                        depth,
                    )
                )
                current = parent

        with self.sessions() as session:
            corpus = session.scalar(
                select(KnowledgeCorpusRecord).where(
                    KnowledgeCorpusRecord.corpus_key == INTEGRATED_SCIENCE_TEXTBOOK_CORPUS_KEY
                )
            )
            if (
                corpus is None
                or corpus.lifecycle_state != "ACTIVE"
                or corpus.current_graph_snapshot_revision_id is None
            ):
                return self._unavailable_curriculum_graph("CORPUS_UNAVAILABLE")
            snapshot_id = corpus.current_graph_snapshot_revision_id
            snapshot = session.get(KnowledgeGraphSnapshotRecord, snapshot_id)
            if (
                snapshot is None
                or snapshot.state != "PUBLISHED"
                or snapshot.graph_id != corpus.graph_id
            ):
                return self._unavailable_curriculum_graph("SNAPSHOT_UNAVAILABLE")
            manifest_artifact = session.get(ArtifactRecord, snapshot.manifest_artifact_id)
            manifest_revision = session.get(
                ArtifactRevisionRecord, snapshot.manifest_artifact_revision_id
            )
            projection_artifact = session.get(ArtifactRecord, snapshot.projection_artifact_id)
            projection_revision = session.get(
                ArtifactRevisionRecord, snapshot.projection_artifact_revision_id
            )
            if (
                manifest_artifact is None
                or manifest_revision is None
                or not manifest_artifact.approved
                or not manifest_revision.approved
                or manifest_revision.logical_artifact_id != snapshot.manifest_artifact_id
                or manifest_revision.content_hash != snapshot.manifest_sha256
                or projection_artifact is None
                or projection_revision is None
                or not projection_artifact.approved
                or not projection_revision.approved
                or projection_revision.logical_artifact_id != snapshot.projection_artifact_id
            ):
                return self._unavailable_curriculum_graph("SNAPSHOT_UNAVAILABLE")
            unit_rows = tuple(
                session.execute(
                    select(CurriculumUnitRecord, KnowledgeNodeRecord)
                    .join(
                        KnowledgeNodeRecord,
                        and_(
                            KnowledgeNodeRecord.graph_snapshot_revision_id
                            == CurriculumUnitRecord.graph_snapshot_revision_id,
                            KnowledgeNodeRecord.node_id == CurriculumUnitRecord.node_id,
                        ),
                    )
                    .where(
                        CurriculumUnitRecord.graph_snapshot_revision_id == snapshot_id,
                        CurriculumUnitRecord.framework_revision_id == expected_framework,
                    )
                ).all()
            )
            closure_rows = tuple(
                session.scalars(
                    select(CurriculumUnitClosureRecord).where(
                        CurriculumUnitClosureRecord.graph_snapshot_revision_id == snapshot_id,
                        CurriculumUnitClosureRecord.framework_revision_id == expected_framework,
                    )
                )
            )
            observed_unit_rows = {
                (
                    unit.curriculum_unit_id,
                    node.stable_key,
                    unit.framework_revision_id,
                    unit.parent_unit_id,
                    unit.unit_level,
                    unit.ordinal,
                )
                for unit, node in unit_rows
            }
            observed_closure = {
                (
                    row.framework_revision_id,
                    row.ancestor_unit_id,
                    row.descendant_unit_id,
                    row.depth,
                )
                for row in closure_rows
            }
            current_snapshot_id = session.scalar(
                select(KnowledgeCorpusRecord.current_graph_snapshot_revision_id).where(
                    KnowledgeCorpusRecord.corpus_id == corpus.corpus_id
                )
            )
            if current_snapshot_id != snapshot_id:
                return self._unavailable_curriculum_graph("CURRENT_POINTER_CHANGED")
            if observed_unit_rows != expected_unit_rows or observed_closure != expected_closure:
                return self._unavailable_curriculum_graph(
                    "CURRICULUM_MAPPING_INCOMPLETE",
                    unit_count=len(unit_rows),
                    closure_count=len(closure_rows),
                )
            return CurriculumGraphCapabilityView(
                outline_sha256=INTEGRATED_SCIENCE_EDITORIAL_OUTLINE_SHA256,
                capability_state="READY",
                graph_grounding_available=True,
                reason="READY",
                graph_snapshot_revision_id=snapshot_id,
                snapshot_sha256=snapshot.snapshot_sha256,
                framework_revision_id=expected_framework,
                unit_count=len(unit_rows),
                closure_count=len(closure_rows),
            )

    @staticmethod
    def mock_exam_assembly_policy() -> MockExamAssemblyPolicyView:
        policy = load_integrated_science_mock_exam_policy()
        return MockExamAssemblyPolicyView(
            schema_version=policy.schema_version,
            policy_key=policy.policy_key,
            policy_revision_id=policy.policy_revision_id,
            policy_sha256=content_sha256(policy.model_dump(mode="json")),
            subject_key=policy.subject_key,
            item_count=policy.item_count,
            total_points_milli=policy.total_points_milli,
            score_distribution=tuple(
                MockExamScoreBucketView.model_validate(row.model_dump(mode="json"))
                for row in policy.score_distribution
            ),
            required_slot_count=policy.required_slot_count,
            balance_slot_count=policy.balance_slot_count,
            inquiry_min_count=policy.inquiry_min_count,
            inquiry_max_count=policy.inquiry_max_count,
            coverage_requirements=tuple(
                MockExamCoverageRequirementView.model_validate(row.model_dump(mode="json"))
                for row in policy.coverage_requirements
            ),
            eligible_item_revision_states=policy.eligible_item_revision_states,
            outline_key=policy.outline_key,
            outline_revision=policy.outline_revision,
            outline_sha256=policy.outline_sha256,
            guidance_revision=policy.guidance_pointer.revision,
            guidance_reviewed_document_sha256=(policy.guidance_pointer.reviewed_document_sha256),
            guidance_original_sha256=policy.guidance_pointer.original_sha256,
        )

    @staticmethod
    def mock_exam_assembly_policy_view() -> MockExamAssemblyPolicyViewV2:
        legacy = QueryAdapter.mock_exam_assembly_policy()
        return MockExamAssemblyPolicyViewV2.model_validate(
            legacy.model_dump(mode="json")
            | {"schema_version": "mock-exam-assembly-policy-view/1.0"}
        )

    def mock_exam_assembly(self, assembly_revision_id: str) -> MockExamAssemblyViewContract:
        manifest = self.catalog_application.inspect_mock_exam_assembly(
            InspectMockExamAssemblyQuery(
                assessment_assembly_revision_id=assembly_revision_id,
            )
        )
        if manifest.schema_version == "mock-exam-assembly-manifest/1.0":
            return MockExamAssemblyView.model_validate(manifest.model_dump(mode="json"))
        if manifest.schema_version == "mock-exam-assembly-manifest/2.0":
            return MockExamAssemblyViewV2.model_validate(manifest.model_dump(mode="json"))
        return MockExamAssemblyViewV3.model_validate(manifest.model_dump(mode="json"))

    def mock_exam_assembly_plan(
        self, request: PreviewMockExamAssemblyPlanRequest
    ) -> MockExamAssemblyPlanView:
        return self.catalog_application.preview_mock_exam_assembly_plan(
            PreviewMockExamAssemblyPlanCommand(**request.model_dump(mode="json"))
        )

    def assessment_items_by_exam(
        self,
        *,
        administration_year: int,
        target_school_level: str,
        target_grade: int,
        administration_month: int,
        subject_key: str,
        assessment_occurrence_revision_id: str | None,
        item_number: int | None,
        limit: int,
        cursor: str | None,
    ) -> PageResult[AssessmentItemOccurrenceViewV2]:
        """Return ordered placements for one exact exam key in the current snapshot."""

        aggregate = (
            f"{administration_year}:{target_school_level}:{target_grade}:"
            f"{administration_month}:{subject_key}:"
            f"{assessment_occurrence_revision_id or '*'}:{item_number or '*'}"
        )
        offset = self.cursors.decode_ordinal(cursor, "assessment-exam", aggregate) if cursor else 0
        with self.sessions() as session:
            snapshot_id = self._current_assessment_snapshot_id(session)
            if snapshot_id is None:
                return PageResult((), None, False)
            conditions = [
                AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id == snapshot_id,
                AssessmentItemOccurrenceReferenceRecord.administration_year == administration_year,
                AssessmentItemOccurrenceReferenceRecord.target_school_level == target_school_level,
                AssessmentItemOccurrenceReferenceRecord.target_grade == target_grade,
                AssessmentItemOccurrenceReferenceRecord.administration_month
                == administration_month,
                AssessmentItemOccurrenceReferenceRecord.subject_key == subject_key,
            ]
            if assessment_occurrence_revision_id is not None:
                conditions.append(
                    AssessmentItemOccurrenceReferenceRecord.assessment_occurrence_revision_id
                    == assessment_occurrence_revision_id
                )
            if item_number is not None:
                conditions.append(
                    AssessmentItemOccurrenceReferenceRecord.item_number == item_number
                )
            statement = (
                select(AssessmentItemOccurrenceReferenceRecord)
                .where(*conditions)
                .order_by(
                    AssessmentItemOccurrenceReferenceRecord.item_number,
                    AssessmentItemOccurrenceReferenceRecord.item_revision_id,
                )
                .offset(offset)
                .limit(limit + 1)
            )
            rows = tuple(session.scalars(statement))
            return self._assessment_item_page(
                session,
                rows,
                limit=limit,
                offset=offset,
                cursor_resource="assessment-exam",
                cursor_aggregate=aggregate,
            )

    def assessment_items_by_curriculum_unit(
        self,
        *,
        curriculum_unit_id: str,
        limit: int,
        cursor: str | None,
    ) -> PageResult[AssessmentItemOccurrenceViewV2]:
        """Traverse current Graph adjacency from a unit to its past-exam placements."""

        offset = (
            self.cursors.decode_ordinal(cursor, "assessment-unit", curriculum_unit_id)
            if cursor
            else 0
        )
        with self.sessions() as session:
            snapshot_id = self._current_assessment_snapshot_id(session)
            if snapshot_id is None:
                return PageResult((), None, False)
            unit = session.get(CurriculumUnitRecord, (snapshot_id, curriculum_unit_id))
            if unit is None:
                return PageResult((), None, False)
            statement = (
                select(AssessmentItemOccurrenceReferenceRecord)
                .join(
                    KnowledgeEdgeRecord,
                    and_(
                        KnowledgeEdgeRecord.graph_snapshot_revision_id
                        == AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id,
                        KnowledgeEdgeRecord.from_node_id
                        == AssessmentItemOccurrenceReferenceRecord.placement_node_id,
                    ),
                )
                .where(
                    AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id
                    == snapshot_id,
                    KnowledgeEdgeRecord.to_node_id == unit.node_id,
                    KnowledgeEdgeRecord.edge_type == "ALIGNS_WITH_CURRICULUM",
                )
                .order_by(
                    AssessmentItemOccurrenceReferenceRecord.administration_year.desc(),
                    AssessmentItemOccurrenceReferenceRecord.administration_month.desc(),
                    AssessmentItemOccurrenceReferenceRecord.target_grade,
                    AssessmentItemOccurrenceReferenceRecord.occurrence_display_label,
                    AssessmentItemOccurrenceReferenceRecord.item_number,
                    AssessmentItemOccurrenceReferenceRecord.item_revision_id,
                )
                .offset(offset)
                .limit(limit + 1)
            )
            rows = tuple(session.scalars(statement))
            return self._assessment_item_page(
                session,
                rows,
                limit=limit,
                offset=offset,
                cursor_resource="assessment-unit",
                cursor_aggregate=curriculum_unit_id,
            )

    def item_bank_entries(
        self,
        *,
        curriculum_unit_key: str | None,
        administration_year: int | None,
        administration_month: int | None,
        target_school_level: str | None,
        target_grade: int | None,
        assessment_occurrence_revision_id: str | None,
        item_number: int | None,
        item_type_key: str | None,
        difficulty_band: str | None,
        limit: int,
        cursor: str | None,
    ) -> PageResult[ItemBankEntryView]:
        """Browse pinned Integrated Science Items through the current Graph snapshot."""

        filters = {
            "curriculum_unit_key": curriculum_unit_key,
            "administration_year": administration_year,
            "administration_month": administration_month,
            "target_school_level": target_school_level,
            "target_grade": target_grade,
            "assessment_occurrence_revision_id": assessment_occurrence_revision_id,
            "item_number": item_number,
            "item_type_key": item_type_key,
            "difficulty_band": difficulty_band,
        }
        expected_units = integrated_science_curriculum_units()
        expected_by_id = {unit.curriculum_unit_id: unit for unit in expected_units}
        with self.sessions() as session:
            snapshot_id = self._current_assessment_snapshot_id(session)
            if snapshot_id is None:
                return PageResult((), None, False)
            snapshot = session.get(KnowledgeGraphSnapshotRecord, snapshot_id)
            if snapshot is None:
                return PageResult((), None, False)
            aggregate = _graph_cursor_scope(filters, snapshot_id)
            offset = self.cursors.decode_ordinal(cursor, "item-bank", aggregate) if cursor else 0
            conditions = [
                AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id == snapshot_id,
                AssessmentItemOccurrenceReferenceRecord.subject_key == "integrated-science",
            ]
            if administration_year is not None:
                conditions.append(
                    AssessmentItemOccurrenceReferenceRecord.administration_year
                    == administration_year
                )
            if administration_month is not None:
                conditions.append(
                    AssessmentItemOccurrenceReferenceRecord.administration_month
                    == administration_month
                )
            if target_school_level is not None:
                conditions.append(
                    AssessmentItemOccurrenceReferenceRecord.target_school_level
                    == target_school_level
                )
            if target_grade is not None:
                conditions.append(
                    AssessmentItemOccurrenceReferenceRecord.target_grade == target_grade
                )
            if assessment_occurrence_revision_id is not None:
                conditions.append(
                    AssessmentItemOccurrenceReferenceRecord.assessment_occurrence_revision_id
                    == assessment_occurrence_revision_id
                )
            if item_number is not None:
                conditions.append(
                    AssessmentItemOccurrenceReferenceRecord.item_number == item_number
                )
            if item_type_key is not None:
                conditions.append(ItemRevisionRecord.item_type_key == item_type_key)
            if difficulty_band is not None:
                conditions.append(ItemRevisionRecord.difficulty_band == difficulty_band)

            statement = select(
                AssessmentItemOccurrenceReferenceRecord,
                ItemRevisionRecord,
            ).join(
                ItemRevisionRecord,
                ItemRevisionRecord.item_revision_id
                == AssessmentItemOccurrenceReferenceRecord.item_revision_id,
            )
            if curriculum_unit_key is not None:
                descendant_node_ids = self._curriculum_descendant_node_ids(
                    session, snapshot_id, curriculum_unit_key
                )
                if descendant_node_ids is None:
                    return PageResult((), None, False)
                statement = statement.join(
                    KnowledgeEdgeRecord,
                    and_(
                        KnowledgeEdgeRecord.graph_snapshot_revision_id
                        == AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id,
                        KnowledgeEdgeRecord.from_node_id
                        == AssessmentItemOccurrenceReferenceRecord.placement_node_id,
                    ),
                )
                conditions.extend(
                    (
                        KnowledgeEdgeRecord.to_node_id.in_(descendant_node_ids),
                        KnowledgeEdgeRecord.edge_type == "ALIGNS_WITH_CURRICULUM",
                    )
                )
            rows = tuple(
                session.execute(
                    statement.where(*conditions)
                    .order_by(
                        AssessmentItemOccurrenceReferenceRecord.administration_year.desc(),
                        AssessmentItemOccurrenceReferenceRecord.administration_month.desc(),
                        AssessmentItemOccurrenceReferenceRecord.occurrence_display_label,
                        AssessmentItemOccurrenceReferenceRecord.item_number,
                        AssessmentItemOccurrenceReferenceRecord.item_revision_id,
                    )
                    .offset(offset)
                    .limit(limit + 1)
                ).all()
            )
            page_rows = rows[:limit]
            placement_ids = {reference.placement_node_id for reference, _ in page_rows}
            unit_ids_by_placement: dict[str, list[str]] = {}
            if placement_ids:
                for placement_node_id, curriculum_unit_id in session.execute(
                    select(
                        KnowledgeEdgeRecord.from_node_id,
                        CurriculumUnitRecord.curriculum_unit_id,
                    )
                    .join(
                        CurriculumUnitRecord,
                        and_(
                            CurriculumUnitRecord.graph_snapshot_revision_id
                            == KnowledgeEdgeRecord.graph_snapshot_revision_id,
                            CurriculumUnitRecord.node_id == KnowledgeEdgeRecord.to_node_id,
                        ),
                    )
                    .where(
                        KnowledgeEdgeRecord.graph_snapshot_revision_id == snapshot_id,
                        KnowledgeEdgeRecord.from_node_id.in_(placement_ids),
                        KnowledgeEdgeRecord.edge_type == "ALIGNS_WITH_CURRICULUM",
                    )
                ):
                    unit_ids_by_placement.setdefault(placement_node_id, []).append(
                        curriculum_unit_id
                    )
            values: list[ItemBankEntryView] = []
            for reference, revision in page_rows:
                if reference.item_id != revision.item_id or revision.revision_state not in {
                    "APPROVED",
                    "SUPERSEDED",
                }:
                    raise ApiError(
                        500,
                        "ITEM_BANK_POINTER_INVALID",
                        "Item bank pointer invalid",
                        "A Graph item pointer does not resolve to an eligible immutable revision.",
                    )
                try:
                    linked_units = tuple(
                        ItemBankCurriculumUnitView(
                            curriculum_unit_id=unit.curriculum_unit_id,
                            unit_key=unit.unit_key,
                            unit_code=unit.unit_code,
                            label=unit.label,
                            unit_level=unit.unit_level,
                            parent_unit_id=unit.parent_unit_id,
                        )
                        for unit in sorted(
                            (
                                expected_by_id[unit_id]
                                for unit_id in unit_ids_by_placement.get(
                                    reference.placement_node_id, ()
                                )
                            ),
                            key=lambda value: value.unit_key,
                        )
                    )
                except KeyError as exc:
                    raise ApiError(
                        500,
                        "ITEM_BANK_CURRICULUM_POINTER_INVALID",
                        "Item bank curriculum pointer invalid",
                        "A Graph placement references an unreviewed curriculum unit.",
                    ) from exc
                values.append(
                    ItemBankEntryView(
                        graph_snapshot_revision_id=snapshot_id,
                        snapshot_sha256=snapshot.snapshot_sha256,
                        analysis_run_id=reference.analysis_run_id,
                        graph_placement_node_id=reference.placement_node_id,
                        assessment_occurrence_id=reference.assessment_occurrence_id,
                        assessment_occurrence_revision_id=(
                            reference.assessment_occurrence_revision_id
                        ),
                        assessment_occurrence_revision_sha256=(
                            reference.assessment_occurrence_revision_sha256
                        ),
                        occurrence_display_label=reference.occurrence_display_label,
                        administration_year=reference.administration_year,
                        administration_month=reference.administration_month,
                        target_school_level=cast(
                            Literal["ELEMENTARY", "MIDDLE_SCHOOL", "HIGH_SCHOOL"],
                            reference.target_school_level,
                        ),
                        target_grade=reference.target_grade,
                        subject_key=reference.subject_key,
                        item_number=reference.item_number,
                        item_id=reference.item_id,
                        item_revision_id=reference.item_revision_id,
                        item_revision_state=cast(
                            Literal["APPROVED", "SUPERSEDED"], revision.revision_state
                        ),
                        item_type_key=revision.item_type_key,
                        difficulty_band=revision.difficulty_band,
                        item_manifest_sha256=revision.manifest_sha256,
                        curriculum_units=linked_units,
                        placement_sha256=reference.placement_sha256,
                    )
                )
            has_more = len(rows) > limit
            next_cursor = (
                self.cursors.encode_ordinal("item-bank", aggregate, offset + len(values))
                if has_more
                else None
            )
            return PageResult(tuple(values), next_cursor, has_more)

    def ai_item_db_entries(
        self,
        *,
        approval_state: str | None,
        limit: int,
        cursor: str | None,
        usage_filter: ContentUsageFilter | None = None,
    ) -> PageResult[AiItemDbEntryView]:
        """Canonical current generated Items, including pending human approval."""
        from eom_workflow_runner.models import WorkflowInstanceRecord

        from eom_api.services.external_item_db_read import registration_view

        scope = "ai-item-db:" + (approval_state or "ALL")
        if usage_filter is not None:
            scope += ":" + usage_filter.model_dump_json()
        conditions = [
            WorkflowInstanceRecord.definition_key == "generic-item-development",
            ItemRecord.current_revision_id == ItemRevisionRecord.item_revision_id,
            ItemRecord.lifecycle_state == "ACTIVE",
        ]
        if usage_filter is not None:
            conditions.append(content_usage_condition(usage_filter, target_kind="ITEM"))
        if approval_state is not None:
            conditions.append(ItemRevisionRecord.revision_state == approval_state)
        if cursor:
            last_created_at, last_revision_id = self.cursors.decode(cursor, scope)
            conditions.append(
                or_(
                    ItemRevisionRecord.created_at < last_created_at,
                    and_(
                        ItemRevisionRecord.created_at == last_created_at,
                        ItemRevisionRecord.item_revision_id > last_revision_id,
                    ),
                )
            )
        with self.sessions() as session:
            revisions = tuple(
                session.scalars(
                    select(ItemRevisionRecord)
                    .join(ItemRecord, ItemRecord.item_id == ItemRevisionRecord.item_id)
                    .join(
                        WorkflowInstanceRecord,
                        WorkflowInstanceRecord.workflow_id == ItemRevisionRecord.workflow_id,
                    )
                    .where(*conditions)
                    .order_by(
                        ItemRevisionRecord.created_at.desc(), ItemRevisionRecord.item_revision_id
                    )
                    .limit(limit + 1)
                )
            )
            values = tuple(
                AiItemDbEntryView(
                    registration=registration_view(revision),
                    title="AI 생성 문항",
                )
                for revision in revisions[:limit]
            )
        more = len(revisions) > limit
        return PageResult(
            values,
            self.cursors.encode(
                scope, revisions[limit - 1].created_at, revisions[limit - 1].item_revision_id
            )
            if more
            else None,
            more,
        )

    def material_item_db_entries(
        self,
        *,
        approval_state: str | None,
        limit: int,
        cursor: str | None,
        usage_filter: ContentUsageFilter | None = None,
        source_class: Literal["EXTERNAL", "EXTERNAL_AI"] | None = None,
        assigned_number: str | None = None,
    ) -> PageResult[MaterialDbEntryView]:
        """Uploaded external Items in the current shared Graph, not invented Notion rows."""
        from eom_catalog_contracts.material_item_lineage import MaterialImportedItemMetadata
        from eom_catalog_contracts.material_native_files import MaterialImportedNativeItemMetadata
        from eom_catalog_service.material_learning_models import (
            LearningMaterialRecord,
            LearningMaterialRevisionRecord,
        )

        from eom_api.services.external_item_db_read import registration_view

        with self.sessions() as session:
            snapshot_id = self._current_assessment_snapshot_id(session)
            if snapshot_id is None:
                return PageResult((), None, False)
            scope = "material-item-db:" + snapshot_id + ":" + (approval_state or "ALL")
            if source_class is not None:
                scope += ":" + source_class + ":" + (assigned_number or "ALL")
            if usage_filter is not None:
                scope += ":" + usage_filter.model_dump_json()
            membership = (
                select(KnowledgeSnapshotAnalysisRecord.analysis_run_id)
                .where(
                    KnowledgeSnapshotAnalysisRecord.graph_snapshot_revision_id == snapshot_id,
                    KnowledgeSnapshotAnalysisRecord.source_kind == "APPROVED_ITEM_REVISION",
                    KnowledgeSnapshotAnalysisRecord.source_revision_id
                    == ItemRevisionRecord.item_revision_id,
                )
                .exists()
            )
            restored = tuple(graph_printed_score_successors(session, snapshot_id).values())
            conditions = [
                ItemRevisionRecord.item_type_key == "uploaded-material-item",
                ItemRevisionRecord.metadata_json["source_kind"].as_string() == "EXTERNAL",
                ItemRecord.current_revision_id == ItemRevisionRecord.item_revision_id,
                ItemRecord.lifecycle_state == "ACTIVE",
                LearningMaterialRecord.lifecycle_state == "ACTIVE",
                LearningMaterialRecord.current_revision_id
                == LearningMaterialRevisionRecord.material_revision_id,
                or_(membership, ItemRevisionRecord.item_revision_id.in_(restored))
                if restored
                else membership,
            ]
            if source_class == "EXTERNAL":
                conditions.append(ItemRecord.intake_channel.is_(None))
            elif source_class == "EXTERNAL_AI":
                conditions.append(ItemRecord.intake_channel == "EXTERNAL_AI")
            if assigned_number is not None:
                conditions.append(ItemRecord.human_reference_code == assigned_number)
            if usage_filter is not None:
                conditions.append(content_usage_condition(usage_filter, target_kind="ITEM"))
            if approval_state is not None:
                conditions.append(ItemRevisionRecord.revision_state == approval_state)
            if cursor:
                created, revision_id = self.cursors.decode(cursor, scope)
                conditions.append(
                    or_(
                        ItemRevisionRecord.created_at < created,
                        and_(
                            ItemRevisionRecord.created_at == created,
                            ItemRevisionRecord.item_revision_id > revision_id,
                        ),
                    )
                )
            rows = tuple(
                session.execute(
                    select(
                        ItemRevisionRecord,
                        LearningMaterialRevisionRecord.title,
                        ItemRecord.intake_channel,
                        ItemRecord.human_reference_code,
                    )
                    .join(ItemRecord, ItemRecord.item_id == ItemRevisionRecord.item_id)
                    .join(
                        LearningMaterialRevisionRecord,
                        LearningMaterialRevisionRecord.material_revision_id
                        == ItemRevisionRecord.metadata_json["material_revision_id"].as_string(),
                    )
                    .join(
                        LearningMaterialRecord,
                        LearningMaterialRecord.material_id
                        == LearningMaterialRevisionRecord.material_id,
                    )
                    .where(*conditions)
                    .order_by(
                        ItemRevisionRecord.created_at.desc(), ItemRevisionRecord.item_revision_id
                    )
                    .limit(limit + 1)
                ).tuples()
            )
            entries: list[MaterialDbEntryView] = []
            for revision, title, channel, number in rows[:limit]:
                registration = registration_view(revision)
                if channel == "EXTERNAL_AI":
                    assert number is not None  # constrained on the logical Item
                    entries.append(
                        MaterialExternalAiItemDbEntryView(
                            metadata=MaterialImportedNativeItemMetadata.model_validate(
                                revision.metadata_json
                            ),
                            material_title=title,
                            registration=registration,
                            assigned_number=number,
                        )
                    )
                elif (
                    revision.metadata_json.get("schema_version")
                    == "material-imported-native-item-metadata/2.0"
                ):
                    entries.append(
                        MaterialNativeItemDbEntryView(
                            metadata=MaterialImportedNativeItemMetadata.model_validate(
                                revision.metadata_json
                            ),
                            material_title=title,
                            registration=registration,
                        )
                    )
                else:
                    entries.append(
                        MaterialItemDbEntryView(
                            metadata=MaterialImportedItemMetadata.model_validate(
                                revision.metadata_json
                            ),
                            material_title=title,
                            registration=registration,
                        )
                    )
            more = len(rows) > limit
            return PageResult(
                tuple(entries),
                self.cursors.encode(
                    scope, rows[limit - 1][0].created_at, rows[limit - 1][0].item_revision_id
                )
                if more
                else None,
                more,
            )

    def past_exam_db_entries(
        self,
        *,
        source_read_permitted: bool,
        curriculum_unit_key: str | None,
        administration_year: int | None,
        administration_month: int | None,
        item_number: int | None,
        approval_state: str | None,
        usage_filter: ContentUsageFilter | None,
        limit: int,
        cursor: str | None,
        exact_item: tuple[str, str] | None = None,
    ) -> PageResult[PastExamItemDbEntryView]:
        from eom_api.services.external_item_db_read import registration_view

        with self.sessions() as session:
            snapshot_id = self._current_assessment_snapshot_id(session)
            if snapshot_id is None:
                return PageResult((), None, False)
            original = read_past_exam_original_units(
                session, snapshot_id, source_read_permitted=source_read_permitted
            )
            restored = (
                graph_printed_score_successors(session, snapshot_id) if exact_item is None else {}
            )
            operating = (
                {
                    rev.item_revision_id: registration_view(rev)
                    for rev in session.scalars(
                        select(ItemRevisionRecord).where(
                            ItemRevisionRecord.item_revision_id.in_(tuple(restored.values())),
                            ItemRevisionRecord.revision_state == "APPROVED",
                        )
                    )
                }
                if restored
                else {}
            )
        page = self.production_item_candidates(
            curriculum_unit_key=curriculum_unit_key,
            source_class="PAST_EXAM",
            content_profile=None,
            eligible=None,
            item_type_key=None,
            difficulty_band=None,
            limit=limit,
            cursor=cursor,
            administration_year=administration_year,
            administration_month=administration_month,
            item_number=item_number,
            selected_revision_id=exact_item[0] if exact_item else None,
            approval_state=approval_state,
            usage_filter=usage_filter,
            _past_exam_units=original,
            _operating_score_bases=tuple(
                sorted(prior for prior, current in restored.items() if current in operating)
            ),
        )
        entries = []
        for candidate in page.data:
            if exact_item is not None and candidate.item_manifest_sha256 != exact_item[1]:
                raise ApiError(
                    409,
                    "ITEM_DB_PAST_EXAM_PIN_MISMATCH",
                    "Past exam revision changed",
                    "The selected Item manifest does not match the requested revision.",
                )
            unit = original.by_analysis.get(candidate.analysis_run_id)
            entries.append(
                PastExamItemDbEntryView(
                    candidate=candidate,
                    operating_revision=operating.get(restored.get(candidate.item_revision_id, "")),
                    original_unit=PastExamOriginalUnitView(
                        source_revision_id=unit.source_revision_id,
                        observation_sha256=unit.observation_sha256,
                        major_unit=unit.major_unit,
                        middle_unit=unit.middle_unit,
                        reviewed=unit.reviewed,
                    )
                    if unit is not None
                    else None,
                )
            )
        return PageResult(tuple(entries), page.next_cursor, page.has_more)

    def printed_score_graph_predecessor(
        self, revision_id: str, manifest_sha256: str
    ) -> tuple[str, str] | None:
        """Reauthorize the requested exact Item before reading its pinned Graph evidence."""
        with self.sessions() as session:
            corrected = session.get(ItemRevisionRecord, revision_id)
            if corrected is None or corrected.manifest_sha256 != manifest_sha256:
                return None
            prior_id = printed_score_predecessors(session, (revision_id,)).get(revision_id)
            if prior_id is None:
                return None
            prior = session.get(ItemRevisionRecord, prior_id)
            if prior is None:
                return None
            return prior.item_revision_id, prior.manifest_sha256

    def production_item_candidates(
        self,
        *,
        curriculum_unit_key: str | None,
        source_class: Literal["APPROVED_ITEM", "PAST_EXAM"] | None,
        content_profile: ProductionContentProfileV2 | None,
        eligible: bool | None,
        item_type_key: str | None,
        difficulty_band: str | None,
        limit: int,
        cursor: str | None,
        administration_year: int | None = None,
        administration_month: int | None = None,
        item_number: int | None = None,
        selected_item_revisions: tuple[PopulationSource, ...] | None = None,
        selected_revision_id: str | None = None,
        approval_state: str | None = None,
        usage_filter: ContentUsageFilter | None = None,
        _past_exam_units: PastExamOriginalUnits | None = None,
        _operating_score_bases: tuple[str, ...] = (),
    ) -> PageResult[ProductionItemCandidateViewContract]:
        """List Graph-accepted Item revisions without inventing examination placement data."""

        filters = {
            "curriculum_unit_key": curriculum_unit_key,
            "source_class": source_class,
            "content_profile": content_profile,
            "eligible": eligible,
            "item_type_key": item_type_key,
            "difficulty_band": difficulty_band,
            "administration_year": administration_year,
            "administration_month": administration_month,
            "item_number": item_number,
            **({"usage_filter": usage_filter.model_dump(mode="json")} if usage_filter else {}),
            **({"selected_revision_id": selected_revision_id} if selected_revision_id else {}),
            **({"approval_state": approval_state} if approval_state else {}),
            **(
                {"operating_score_bases": _operating_score_bases}
                if approval_state and _operating_score_bases
                else {}
            ),
            **(
                {"original_curriculum_sha256": _past_exam_units.cursor_sha256()}
                if _past_exam_units is not None
                else {}
            ),
        }
        expected_units = integrated_science_curriculum_units()
        expected_by_id = {unit.curriculum_unit_id: unit for unit in expected_units}
        with self.sessions() as session:
            snapshot_id = (
                _past_exam_units.snapshot_id
                if _past_exam_units is not None
                else self._current_assessment_snapshot_id(session)
            )
            if snapshot_id is None:
                return PageResult((), None, False)
            snapshot = session.get(KnowledgeGraphSnapshotRecord, snapshot_id)
            if snapshot is None:
                return PageResult((), None, False)
            aggregate = _graph_cursor_scope(filters, snapshot_id)
            offset = (
                self.cursors.decode_ordinal(cursor, "production-item-candidate", aggregate)
                if cursor
                else 0
            )

            source_pointer_exists = (
                select(literal(1))
                .select_from(KnowledgeNodeSourcePointerRecord)
                .where(
                    KnowledgeNodeSourcePointerRecord.graph_snapshot_revision_id == snapshot_id,
                    KnowledgeNodeSourcePointerRecord.node_id == KnowledgeNodeRecord.node_id,
                    KnowledgeNodeSourcePointerRecord.analysis_run_id
                    == KnowledgeSnapshotAnalysisRecord.analysis_run_id,
                    KnowledgeNodeSourcePointerRecord.source_revision_id
                    == KnowledgeSnapshotAnalysisRecord.source_revision_id,
                )
                .exists()
            )
            conditions = [
                KnowledgeSnapshotAnalysisRecord.graph_snapshot_revision_id == snapshot_id,
                KnowledgeSnapshotAnalysisRecord.source_kind == "APPROVED_ITEM_REVISION",
                source_pointer_exists,
            ]
            if usage_filter is not None:
                conditions.append(content_usage_condition(usage_filter, target_kind="ITEM"))
            if selected_item_revisions is not None:
                if not 1 <= len(selected_item_revisions) <= 64 or len(
                    {pin.item_revision_id for pin in selected_item_revisions}
                ) != len(selected_item_revisions):
                    raise ValueError("selected Item revisions must be bounded and unique")
                conditions.append(
                    ItemRevisionRecord.item_revision_id.in_(
                        pin.item_revision_id for pin in selected_item_revisions
                    )
                )
            if selected_revision_id is not None:
                conditions.append(ItemRevisionRecord.item_revision_id == selected_revision_id)
            if approval_state is not None:
                exact_state = ItemRevisionRecord.revision_state == approval_state
                if _operating_score_bases:
                    operating = ItemRevisionRecord.item_revision_id.in_(_operating_score_bases)
                    if approval_state == "APPROVED":
                        exact_state = or_(exact_state, operating)
                    elif approval_state == "SUPERSEDED":
                        exact_state = and_(exact_state, ~operating)
                conditions.append(exact_state)
            if source_class is not None:
                conditions.append(
                    select(literal(1))
                    .select_from(KnowledgeNodeSourcePointerRecord)
                    .where(
                        KnowledgeNodeSourcePointerRecord.graph_snapshot_revision_id == snapshot_id,
                        KnowledgeNodeSourcePointerRecord.node_id == KnowledgeNodeRecord.node_id,
                        KnowledgeNodeSourcePointerRecord.analysis_run_id
                        == KnowledgeSnapshotAnalysisRecord.analysis_run_id,
                        KnowledgeNodeSourcePointerRecord.source_revision_id
                        == KnowledgeSnapshotAnalysisRecord.source_revision_id,
                        KnowledgeNodeSourcePointerRecord.source_class == source_class,
                    )
                    .exists()
                )
            if any(
                value is not None
                for value in (administration_year, administration_month, item_number)
            ):
                occurrence_conditions = [
                    AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id
                    == snapshot_id,
                    AssessmentItemOccurrenceReferenceRecord.analysis_run_id
                    == KnowledgeSnapshotAnalysisRecord.analysis_run_id,
                ]
                if administration_year is not None:
                    occurrence_conditions.append(
                        AssessmentItemOccurrenceReferenceRecord.administration_year
                        == administration_year
                    )
                if administration_month is not None:
                    occurrence_conditions.append(
                        AssessmentItemOccurrenceReferenceRecord.administration_month
                        == administration_month
                    )
                if item_number is not None:
                    occurrence_conditions.append(
                        AssessmentItemOccurrenceReferenceRecord.item_number == item_number
                    )
                conditions.append(
                    select(literal(1))
                    .select_from(AssessmentItemOccurrenceReferenceRecord)
                    .where(*occurrence_conditions)
                    .exists()
                )
            if item_type_key is not None:
                conditions.append(ItemRevisionRecord.item_type_key == item_type_key)
            if difficulty_band is not None:
                conditions.append(ItemRevisionRecord.difficulty_band == difficulty_band)

            legacy_profile = and_(
                ItemComponentRecord.item_component_id.is_not(None),
                ItemComponentRecord.media_type == "application/json",
                ItemComponentRecord.schema_ref.in_(_LEGACY_ITEM_CONTENT_SCHEMA_REFS),
            )
            content_team_v2_profile = and_(
                ItemComponentRecord.item_component_id.is_not(None),
                ItemComponentRecord.media_type == "application/json",
                ItemComponentRecord.schema_ref.in_(_CONTENT_TEAM_ITEM_CONTENT_V2_SCHEMA_REFS),
            )
            content_team_v3_profile = and_(
                ItemComponentRecord.item_component_id.is_not(None),
                ItemComponentRecord.media_type == "application/json",
                ItemComponentRecord.schema_ref.in_(_CONTENT_TEAM_ITEM_CONTENT_V3_SCHEMA_REFS),
            )
            content_team_profile = or_(content_team_v2_profile, content_team_v3_profile)
            if content_profile == "LEGACY_ITEM_CONTENT_V1":
                conditions.append(legacy_profile)
            elif content_profile == "CONTENT_TEAM_ITEM_CONTENT_V2":
                conditions.append(content_team_v2_profile)
            elif content_profile == "CONTENT_TEAM_ITEM_CONTENT_V3":
                conditions.append(content_team_v3_profile)
            elif content_profile == "UNSUPPORTED":
                conditions.append(
                    or_(
                        ItemComponentRecord.item_component_id.is_(None),
                        ~or_(legacy_profile, content_team_profile),
                    )
                )

            editorial_pointer = and_(
                ItemComponentRecord.metadata_json["editorial_markdown_member"].as_string()
                == "content-team-item.md",
                ItemComponentRecord.metadata_json["editorial_markdown_sha256"]
                .as_string()
                .op("~")(_SHA256_PATTERN),
            )
            structurally_supported_content = or_(
                and_(content_team_v2_profile, editorial_pointer),
                and_(
                    content_team_v3_profile,
                    editorial_pointer,
                    ItemComponentRecord.metadata_json["editorial_markdown_schema_ref"].as_string()
                    == "eom://schemas/hwpx/content-team-editorial-markdown/2.0",
                ),
            )
            structural_eligibility = and_(
                ItemRecord.lifecycle_state == "ACTIVE",
                ItemRevisionRecord.revision_state.in_(("APPROVED", "SUPERSEDED")),
                structurally_supported_content,
            )
            if eligible is not None:
                conditions.append(func.coalesce(structural_eligibility, False).is_(eligible))

            if curriculum_unit_key is not None:
                descendant_node_ids = self._curriculum_descendant_node_ids(
                    session, snapshot_id, curriculum_unit_key
                )
                if descendant_node_ids is None:
                    return PageResult((), None, False)
                direct_alignment = (
                    select(literal(1))
                    .select_from(KnowledgeEdgeRecord)
                    .where(
                        KnowledgeEdgeRecord.graph_snapshot_revision_id == snapshot_id,
                        KnowledgeEdgeRecord.from_node_id == KnowledgeNodeRecord.node_id,
                        KnowledgeEdgeRecord.to_node_id.in_(descendant_node_ids),
                        KnowledgeEdgeRecord.edge_type == "ALIGNS_WITH_CURRICULUM",
                    )
                    .exists()
                )
                occurrence_alignment = (
                    select(literal(1))
                    .select_from(AssessmentItemOccurrenceReferenceRecord)
                    .join(
                        KnowledgeEdgeRecord,
                        and_(
                            KnowledgeEdgeRecord.graph_snapshot_revision_id
                            == AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id,
                            KnowledgeEdgeRecord.from_node_id
                            == AssessmentItemOccurrenceReferenceRecord.placement_node_id,
                        ),
                    )
                    .where(
                        AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id
                        == snapshot_id,
                        AssessmentItemOccurrenceReferenceRecord.analysis_run_id
                        == KnowledgeSnapshotAnalysisRecord.analysis_run_id,
                        KnowledgeEdgeRecord.to_node_id.in_(descendant_node_ids),
                        KnowledgeEdgeRecord.edge_type == "ALIGNS_WITH_CURRICULUM",
                    )
                    .exists()
                )
                graph_alignment = or_(direct_alignment, occurrence_alignment)
                if _past_exam_units is not None and _past_exam_units.by_analysis:
                    key = KnowledgeSnapshotAnalysisRecord.analysis_run_id
                    conditions.append(
                        or_(
                            key.in_(_past_exam_units.matching_analyses(curriculum_unit_key)),
                            and_(key.not_in(tuple(_past_exam_units.by_analysis)), graph_alignment),
                        )
                    )
                else:
                    conditions.append(graph_alignment)

            statement = (
                select(
                    KnowledgeSnapshotAnalysisRecord,
                    KnowledgeNodeRecord,
                    ItemRevisionRecord,
                    ItemRecord,
                    ItemComponentRecord,
                )
                .join(
                    ItemRevisionRecord,
                    ItemRevisionRecord.item_revision_id
                    == KnowledgeSnapshotAnalysisRecord.source_revision_id,
                )
                .join(ItemRecord, ItemRecord.item_id == ItemRevisionRecord.item_id)
                .join(
                    KnowledgeNodeRecord,
                    and_(
                        KnowledgeNodeRecord.graph_snapshot_revision_id == snapshot_id,
                        KnowledgeNodeRecord.node_type == "ITEM_REVISION",
                        KnowledgeNodeRecord.stable_key
                        == literal("item-revision:") + ItemRevisionRecord.item_revision_id,
                    ),
                )
                .outerjoin(
                    ItemComponentRecord,
                    and_(
                        ItemComponentRecord.item_revision_id == ItemRevisionRecord.item_revision_id,
                        ItemComponentRecord.component_type == "ITEM_CONTENT",
                        ItemComponentRecord.ordinal == 0,
                    ),
                )
            )
            rows = tuple(
                session.execute(
                    statement.where(*conditions)
                    .order_by(
                        ItemRevisionRecord.created_at.desc(),
                        ItemRevisionRecord.item_revision_id,
                        KnowledgeSnapshotAnalysisRecord.analysis_run_id,
                    )
                    .offset(offset)
                    .limit(limit + 1)
                ).all()
            )
            page_rows = rows[:limit]
            run_ids = {analysis.analysis_run_id for analysis, *_rest in page_rows}
            node_ids = {node.node_id for _analysis, node, *_rest in page_rows}
            source_pointer_keys = {
                (analysis.analysis_run_id, node.node_id, analysis.source_revision_id)
                for analysis, node, *_rest in page_rows
            }
            source_classes_by_run: dict[str, set[str]] = {}
            if run_ids and node_ids:
                for run_id, node_id, source_revision_id, observed_source_class in session.execute(
                    select(
                        KnowledgeNodeSourcePointerRecord.analysis_run_id,
                        KnowledgeNodeSourcePointerRecord.node_id,
                        KnowledgeNodeSourcePointerRecord.source_revision_id,
                        KnowledgeNodeSourcePointerRecord.source_class,
                    )
                    .where(
                        KnowledgeNodeSourcePointerRecord.graph_snapshot_revision_id == snapshot_id,
                        KnowledgeNodeSourcePointerRecord.analysis_run_id.in_(run_ids),
                        KnowledgeNodeSourcePointerRecord.node_id.in_(node_ids),
                    )
                    .distinct()
                ):
                    if (run_id, node_id, source_revision_id) not in source_pointer_keys:
                        continue
                    source_classes_by_run.setdefault(run_id, set()).add(observed_source_class)

            occurrences_by_run = {
                row.analysis_run_id: row
                for row in session.scalars(
                    select(AssessmentItemOccurrenceReferenceRecord).where(
                        AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id
                        == snapshot_id,
                        AssessmentItemOccurrenceReferenceRecord.analysis_run_id.in_(run_ids),
                    )
                )
            }
            placement_ids = {row.placement_node_id for row in occurrences_by_run.values()}
            from_node_ids = node_ids | placement_ids
            unit_ids_by_node: dict[str, set[str]] = {}
            if from_node_ids:
                for from_node_id, unit in session.execute(
                    select(KnowledgeEdgeRecord.from_node_id, CurriculumUnitRecord)
                    .join(
                        CurriculumUnitRecord,
                        and_(
                            CurriculumUnitRecord.graph_snapshot_revision_id
                            == KnowledgeEdgeRecord.graph_snapshot_revision_id,
                            CurriculumUnitRecord.node_id == KnowledgeEdgeRecord.to_node_id,
                        ),
                    )
                    .where(
                        KnowledgeEdgeRecord.graph_snapshot_revision_id == snapshot_id,
                        KnowledgeEdgeRecord.from_node_id.in_(from_node_ids),
                        KnowledgeEdgeRecord.edge_type == "ALIGNS_WITH_CURRICULUM",
                    )
                ):
                    expected = expected_by_id.get(unit.curriculum_unit_id)
                    if (
                        expected is None
                        or unit.framework_revision_id != expected.framework_revision_id
                        or unit.parent_unit_id != expected.parent_unit_id
                        or unit.unit_level != expected.unit_level
                        or unit.ordinal != expected.ordinal
                    ):
                        raise ApiError(
                            500,
                            "PRODUCTION_ITEM_CURRICULUM_POINTER_INVALID",
                            "Production Item curriculum pointer invalid",
                            "A production Item points outside the reviewed curriculum outline.",
                        )
                    unit_ids_by_node.setdefault(from_node_id, set()).add(unit.curriculum_unit_id)

            values: list[ProductionItemCandidateViewContract] = []
            for analysis, node, revision, item, component in page_rows:
                classes = source_classes_by_run.get(analysis.analysis_run_id, set())
                if len(classes) != 1 or not classes.issubset({"APPROVED_ITEM", "PAST_EXAM"}):
                    raise ApiError(
                        500,
                        "PRODUCTION_ITEM_SOURCE_POINTER_INVALID",
                        "Production Item source pointer invalid",
                        "A production Item does not have one coherent Graph source class.",
                    )
                observed_source_class = next(iter(classes))
                occurrence = occurrences_by_run.get(analysis.analysis_run_id)
                if (observed_source_class == "PAST_EXAM") != (occurrence is not None):
                    raise ApiError(
                        500,
                        "PRODUCTION_ITEM_SOURCE_CONTEXT_INVALID",
                        "Production Item source context invalid",
                        "A production Item source differs from its typed examination context.",
                    )
                if revision.item_id != item.item_id:
                    raise ApiError(
                        500,
                        "PRODUCTION_ITEM_POINTER_INVALID",
                        "Production Item pointer invalid",
                        "A Graph Item pointer does not resolve to its logical Item.",
                    )
                direct_units = unit_ids_by_node.get(node.node_id, set())
                occurrence_units = (
                    unit_ids_by_node.get(occurrence.placement_node_id, set())
                    if occurrence is not None
                    else set()
                )
                if direct_units and occurrence_units and direct_units != occurrence_units:
                    raise ApiError(
                        500,
                        "PRODUCTION_ITEM_CURRICULUM_POINTER_INVALID",
                        "Production Item curriculum pointer invalid",
                        "Canonical Item and examination placement curriculum pointers differ.",
                    )
                unit_ids = direct_units or occurrence_units
                if not unit_ids:
                    raise ApiError(
                        500,
                        "PRODUCTION_ITEM_CURRICULUM_POINTER_INVALID",
                        "Production Item curriculum pointer invalid",
                        "A production Item has no reviewed curriculum unit.",
                    )
                linked_units = tuple(
                    ItemBankCurriculumUnitView(
                        curriculum_unit_id=expected_by_id[unit_id].curriculum_unit_id,
                        unit_key=expected_by_id[unit_id].unit_key,
                        unit_code=expected_by_id[unit_id].unit_code,
                        label=expected_by_id[unit_id].label,
                        unit_level=expected_by_id[unit_id].unit_level,
                        parent_unit_id=expected_by_id[unit_id].parent_unit_id,
                    )
                    for unit_id in sorted(
                        unit_ids, key=lambda value: expected_by_id[value].unit_key
                    )
                )

                component_view: (
                    ProductionItemContentComponentView | ProductionItemContentComponentViewV2 | None
                ) = None
                observed_profile: ProductionContentProfileV2 = "UNSUPPORTED"
                if component is not None:
                    observed_profile = _production_content_profile(
                        component.media_type, component.schema_ref
                    )
                    metadata = component.metadata_json
                    markdown_member = metadata.get("editorial_markdown_member")
                    markdown_sha256 = metadata.get("editorial_markdown_sha256")
                    markdown_schema_ref = metadata.get("editorial_markdown_schema_ref")
                    if not (
                        markdown_member == "content-team-item.md"
                        and isinstance(markdown_sha256, str)
                        and _SHA256_RE.fullmatch(markdown_sha256)
                    ):
                        markdown_member = None
                        markdown_sha256 = None
                        markdown_schema_ref = None
                    elif (
                        markdown_schema_ref
                        != "eom://schemas/hwpx/content-team-editorial-markdown/2.0"
                    ):
                        markdown_schema_ref = None
                    component_type = (
                        ProductionItemContentComponentViewV2
                        if observed_profile == "CONTENT_TEAM_ITEM_CONTENT_V3"
                        else ProductionItemContentComponentView
                    )
                    component_kwargs: dict[str, Any] = {
                        "item_component_id": component.item_component_id,
                        "artifact_id": component.artifact_id,
                        "artifact_revision_id": component.artifact_revision_id,
                        "sha256": component.sha256,
                        "schema_ref": component.schema_ref,
                        "media_type": component.media_type,
                        "logical_name": component.logical_name,
                        "editorial_markdown_member": markdown_member,
                        "editorial_markdown_sha256": markdown_sha256,
                    }
                    if component_type is ProductionItemContentComponentViewV2:
                        component_kwargs["editorial_markdown_schema_ref"] = markdown_schema_ref
                    component_view = component_type(
                        **component_kwargs,
                    )

                reasons: list[ProductionIneligibilityReason] = []
                if item.lifecycle_state != "ACTIVE":
                    reasons.append("ITEM_NOT_ACTIVE")
                if revision.revision_state not in {"APPROVED", "SUPERSEDED"}:
                    reasons.append("ITEM_REVISION_NOT_ELIGIBLE")
                if component_view is None:
                    reasons.append("ITEM_CONTENT_COMPONENT_MISSING")
                elif observed_profile == "LEGACY_ITEM_CONTENT_V1":
                    reasons.append("CONTENT_TEAM_ITEM_V2_REQUIRED")
                elif observed_profile in {
                    "CONTENT_TEAM_ITEM_CONTENT_V2",
                    "CONTENT_TEAM_ITEM_CONTENT_V3",
                }:
                    if component_view.editorial_markdown_member is None or (
                        observed_profile == "CONTENT_TEAM_ITEM_CONTENT_V3"
                        and isinstance(component_view, ProductionItemContentComponentViewV2)
                        and component_view.editorial_markdown_schema_ref
                        != "eom://schemas/hwpx/content-team-editorial-markdown/2.0"
                    ):
                        reasons.append("CONTENT_TEAM_EDITORIAL_MARKDOWN_POINTER_REQUIRED")
                else:
                    reasons.append("ITEM_CONTENT_SCHEMA_UNSUPPORTED")
                ordered_reasons = tuple(sorted(reasons))
                is_eligible = not ordered_reasons
                past_exam_context = (
                    ProductionPastExamContextView(
                        graph_placement_node_id=occurrence.placement_node_id,
                        assessment_occurrence_id=occurrence.assessment_occurrence_id,
                        assessment_occurrence_revision_id=(
                            occurrence.assessment_occurrence_revision_id
                        ),
                        assessment_occurrence_revision_sha256=(
                            occurrence.assessment_occurrence_revision_sha256
                        ),
                        occurrence_display_label=occurrence.occurrence_display_label,
                        administration_year=occurrence.administration_year,
                        administration_month=occurrence.administration_month,
                        target_school_level=cast(
                            Literal["ELEMENTARY", "MIDDLE_SCHOOL", "HIGH_SCHOOL"],
                            occurrence.target_school_level,
                        ),
                        target_grade=occurrence.target_grade,
                        subject_key=occurrence.subject_key,
                        item_number=occurrence.item_number,
                        placement_sha256=occurrence.placement_sha256,
                    )
                    if occurrence is not None
                    else None
                )
                display_label = (
                    f"{occurrence.occurrence_display_label} {occurrence.item_number}번"
                    if occurrence is not None
                    else item.human_reference_code or revision.item_revision_id
                )
                candidate_kwargs: dict[str, Any] = {
                    "graph_snapshot_revision_id": snapshot_id,
                    "snapshot_sha256": snapshot.snapshot_sha256,
                    "analysis_run_id": analysis.analysis_run_id,
                    "graph_item_node_id": node.node_id,
                    "source_class": cast(
                        Literal["APPROVED_ITEM", "PAST_EXAM"], observed_source_class
                    ),
                    "source_display_label": display_label,
                    "past_exam_context": past_exam_context,
                    "item_id": item.item_id,
                    "item_revision_id": revision.item_revision_id,
                    "item_revision_state": revision.revision_state,
                    "item_lifecycle_state": item.lifecycle_state,
                    "item_current_revision": item.current_revision_id == revision.item_revision_id,
                    "item_type_key": revision.item_type_key,
                    "difficulty_band": revision.difficulty_band,
                    "item_manifest_sha256": revision.manifest_sha256,
                    "curriculum_units": linked_units,
                    "content_profile": observed_profile,
                    "content_component": component_view,
                    "mock_exam_assembly_eligible": is_eligible,
                    "hwpx_exam_eligible": is_eligible,
                    "ineligibility_reasons": ordered_reasons,
                }
                if observed_profile == "CONTENT_TEAM_ITEM_CONTENT_V3":
                    values.append(ProductionItemCandidateViewV2(**candidate_kwargs))
                else:
                    values.append(ProductionItemCandidateView(**candidate_kwargs))
            has_more = len(rows) > limit
            next_cursor = (
                self.cursors.encode_ordinal(
                    "production-item-candidate", aggregate, offset + len(values)
                )
                if has_more
                else None
            )
            return PageResult(tuple(values), next_cursor, has_more)

    def selected_production_item_candidates(
        self,
        selections: tuple[PopulationSource, ...],
    ) -> tuple[ProductionItemCandidateViewContract, ...]:
        """One bounded existing Graph projection for navigation, never a second ranking.

        The search retains its original indexed Graph. Navigation resolves the same
        immutable Item/hash in the current Graph so existing assembly admission works.
        Absence or a different revision is explicit, not a latest Item substitution.
        """
        return read_selected_item_candidates(
            selections,
            lambda pins: (
                self.production_item_candidates(
                    curriculum_unit_key=None,
                    source_class=None,
                    content_profile=None,
                    eligible=None,
                    item_type_key=None,
                    difficulty_band=None,
                    limit=len(pins),
                    cursor=None,
                    selected_item_revisions=pins,
                ).data
            ),
        )

    def original_item_units(
        self, entries: tuple[ProductionItemCandidateViewContract, ...]
    ) -> dict[str, tuple[str, ...]]:
        """Use the same pinned Catalog source read as DB detail, in one batch."""
        from eom_catalog_service.external_item_read_service import (
            ExternalItemReadError,
            read_creative_registration_sources,
        )
        from eom_catalog_service.material_native_item_read import (
            MaterialNativeItemReadError,
            read_native_material_original_metadata,
        )

        try:
            with self.sessions() as session:
                sources = read_creative_registration_sources(
                    session,
                    item_manifests={
                        entry.item_revision_id: entry.item_manifest_sha256 for entry in entries
                    },
                    source_namespace="notion-integrated-science",
                )
                native_pins = {
                    entry.item_revision_id: entry.item_manifest_sha256
                    for entry in entries
                    if entry.item_type_key == "uploaded-material-item"
                }
                native_sources = (
                    read_native_material_original_metadata(session, item_manifests=native_pins)
                    if native_pins
                    else {}
                )
        except (ExternalItemReadError, MaterialNativeItemReadError) as exc:
            status = 404 if exc.code == "ITEM_DB_SOURCE_NOT_FOUND" else 409
            raise ApiError(status, exc.code, "Original source unavailable", str(exc)) from exc
        units = {
            revision_id: tuple(
                value for value in (source.major_unit, source.minor_unit) if value and value.strip()
            )
            if source is not None
            else ()
            for revision_id, source in sources.items()
        }
        units.update(
            {
                revision_id: (value.metadata.original_unit,)
                if value.metadata.original_unit and value.metadata.original_unit.strip()
                else ()
                for revision_id, value in native_sources.items()
            }
        )
        return units

    @staticmethod
    def _current_assessment_snapshot_id(session: Session) -> str | None:
        corpus = session.scalar(
            select(KnowledgeCorpusRecord).where(
                KnowledgeCorpusRecord.corpus_key == INTEGRATED_SCIENCE_TEXTBOOK_CORPUS_KEY,
                KnowledgeCorpusRecord.lifecycle_state == "ACTIVE",
            )
        )
        if corpus is None or corpus.current_graph_snapshot_revision_id is None:
            return None
        snapshot = session.get(
            KnowledgeGraphSnapshotRecord, corpus.current_graph_snapshot_revision_id
        )
        if (
            snapshot is None
            or snapshot.state != "PUBLISHED"
            or snapshot.graph_id != corpus.graph_id
            or snapshot.ontology_version != "education-knowledge-graph/1.1"
        ):
            return None
        return snapshot.graph_snapshot_revision_id

    @staticmethod
    def _curriculum_descendant_node_ids(
        session: Session, snapshot_id: str, curriculum_unit_key: str
    ) -> tuple[str, ...] | None:
        expected_units = integrated_science_curriculum_units()
        expected_by_key = {unit.unit_key: unit for unit in expected_units}
        expected_by_id = {unit.curriculum_unit_id: unit for unit in expected_units}
        expected_unit = expected_by_key.get(curriculum_unit_key)
        if expected_unit is None:
            return None
        observed_unit = session.get(
            CurriculumUnitRecord,
            (snapshot_id, expected_unit.curriculum_unit_id),
        )
        observed_node = (
            session.get(KnowledgeNodeRecord, (snapshot_id, observed_unit.node_id))
            if observed_unit is not None
            else None
        )
        if (
            observed_unit is None
            or observed_node is None
            or observed_unit.framework_revision_id != expected_unit.framework_revision_id
            or observed_unit.parent_unit_id != expected_unit.parent_unit_id
            or observed_unit.unit_level != expected_unit.unit_level
            or observed_unit.ordinal != expected_unit.ordinal
            or observed_node.stable_key != expected_unit.node_stable_key
        ):
            return None
        descendant_ids = tuple(
            session.scalars(
                select(CurriculumUnitClosureRecord.descendant_unit_id)
                .where(
                    CurriculumUnitClosureRecord.graph_snapshot_revision_id == snapshot_id,
                    CurriculumUnitClosureRecord.framework_revision_id
                    == expected_unit.framework_revision_id,
                    CurriculumUnitClosureRecord.ancestor_unit_id
                    == expected_unit.curriculum_unit_id,
                )
                .order_by(CurriculumUnitClosureRecord.descendant_unit_id)
            )
        )
        expected_descendant_ids: set[str] = set()
        for candidate in expected_units:
            current = candidate
            while True:
                if current.curriculum_unit_id == expected_unit.curriculum_unit_id:
                    expected_descendant_ids.add(candidate.curriculum_unit_id)
                    break
                if current.parent_unit_id is None:
                    break
                current = expected_by_id[current.parent_unit_id]
        if set(descendant_ids) != expected_descendant_ids:
            return None
        descendant_node_ids = tuple(
            session.scalars(
                select(CurriculumUnitRecord.node_id).where(
                    CurriculumUnitRecord.graph_snapshot_revision_id == snapshot_id,
                    CurriculumUnitRecord.curriculum_unit_id.in_(descendant_ids),
                )
            )
        )
        if len(descendant_node_ids) != len(descendant_ids):
            return None
        return descendant_node_ids

    def _assessment_item_page(
        self,
        session: Session,
        rows: tuple[AssessmentItemOccurrenceReferenceRecord, ...],
        *,
        limit: int,
        offset: int,
        cursor_resource: str,
        cursor_aggregate: str,
    ) -> PageResult[AssessmentItemOccurrenceViewV2]:
        page_rows = rows[:limit]
        placement_ids = {row.placement_node_id for row in page_rows}
        units_by_placement: dict[str, list[str]] = {}
        if placement_ids:
            for placement_node_id, curriculum_unit_id in session.execute(
                select(KnowledgeEdgeRecord.from_node_id, CurriculumUnitRecord.curriculum_unit_id)
                .join(
                    CurriculumUnitRecord,
                    and_(
                        CurriculumUnitRecord.graph_snapshot_revision_id
                        == KnowledgeEdgeRecord.graph_snapshot_revision_id,
                        CurriculumUnitRecord.node_id == KnowledgeEdgeRecord.to_node_id,
                    ),
                )
                .where(
                    KnowledgeEdgeRecord.graph_snapshot_revision_id
                    == page_rows[0].graph_snapshot_revision_id,
                    KnowledgeEdgeRecord.from_node_id.in_(placement_ids),
                    KnowledgeEdgeRecord.edge_type == "ALIGNS_WITH_CURRICULUM",
                )
                .order_by(
                    KnowledgeEdgeRecord.from_node_id,
                    CurriculumUnitRecord.curriculum_unit_id,
                )
            ):
                units_by_placement.setdefault(placement_node_id, []).append(curriculum_unit_id)
        values = tuple(
            AssessmentItemOccurrenceViewV2(
                graph_snapshot_revision_id=row.graph_snapshot_revision_id,
                placement_node_id=row.placement_node_id,
                occurrence_node_id=row.occurrence_node_id,
                item_node_id=row.item_node_id,
                analysis_run_id=row.analysis_run_id,
                assessment_occurrence_id=row.assessment_occurrence_id,
                assessment_occurrence_revision_id=row.assessment_occurrence_revision_id,
                assessment_occurrence_revision_sha256=(row.assessment_occurrence_revision_sha256),
                occurrence_display_label=row.occurrence_display_label,
                administration_year=row.administration_year,
                administration_month=row.administration_month,
                target_school_level=cast(
                    Literal["ELEMENTARY", "MIDDLE_SCHOOL", "HIGH_SCHOOL"],
                    row.target_school_level,
                ),
                target_grade=row.target_grade,
                subject_key=row.subject_key,
                item_number=row.item_number,
                item_id=row.item_id,
                item_revision_id=row.item_revision_id,
                curriculum_unit_ids=tuple(units_by_placement.get(row.placement_node_id, ())),
                placement_sha256=row.placement_sha256,
            )
            for row in page_rows
        )
        has_more = len(rows) > limit
        next_cursor = (
            self.cursors.encode_ordinal(cursor_resource, cursor_aggregate, offset + len(page_rows))
            if has_more
            else None
        )
        return PageResult(values, next_cursor, has_more)

    @staticmethod
    def _unavailable_curriculum_graph(
        reason: Literal[
            "CORPUS_UNAVAILABLE",
            "SNAPSHOT_UNAVAILABLE",
            "CURRICULUM_MAPPING_INCOMPLETE",
            "CURRENT_POINTER_CHANGED",
        ],
        *,
        unit_count: int = 0,
        closure_count: int = 0,
    ) -> CurriculumGraphCapabilityView:
        return CurriculumGraphCapabilityView(
            outline_sha256=INTEGRATED_SCIENCE_EDITORIAL_OUTLINE_SHA256,
            capability_state="UNAVAILABLE",
            graph_grounding_available=False,
            reason=reason,
            graph_snapshot_revision_id=None,
            snapshot_sha256=None,
            framework_revision_id=None,
            unit_count=unit_count,
            closure_count=closure_count,
        )

    def list_hwpx_builds(
        self, *, limit: int, cursor: str | None, state: str | None = None
    ) -> PageResult[HwpxBuildView]:
        with self.sessions() as session:
            statement = select(HwpxApplicationBuildRecord)
            if state:
                statement = statement.where(HwpxApplicationBuildRecord.state == state)
            rows, next_cursor, more = self._page(
                session,
                statement,
                HwpxApplicationBuildRecord.created_at,
                HwpxApplicationBuildRecord.build_id,
                "hwpx-build",
                limit,
                cursor,
            )
            return PageResult(
                tuple(project_hwpx_build(row) for row in rows),
                next_cursor,
                more,
            )

    def latest_valid_hwpx_build(self, item_revision_id: str) -> HwpxBuildView | None:
        """Resolve the newest validated build through the revision-history index."""

        with self.sessions() as session:
            record = session.scalar(
                select(HwpxApplicationBuildRecord)
                .where(
                    HwpxApplicationBuildRecord.item_revision_id == item_revision_id,
                    HwpxApplicationBuildRecord.state == "SUCCEEDED",
                    HwpxApplicationBuildRecord.validation_state == "PASS",
                )
                .order_by(
                    HwpxApplicationBuildRecord.created_at.desc(),
                    HwpxApplicationBuildRecord.build_id.desc(),
                )
                .limit(1)
            )
            return project_hwpx_build(record) if record is not None else None

    def list_knowledge_analyses(
        self, *, limit: int, cursor: str | None, state: str | None = None
    ) -> PageResult[KnowledgeAnalysisRunView]:
        with self.sessions() as session:
            statement = select(KnowledgeAnalysisRunRecord)
            if state:
                statement = statement.where(KnowledgeAnalysisRunRecord.state == state)
            rows, next_cursor, more = self._page(
                session,
                statement,
                KnowledgeAnalysisRunRecord.created_at,
                KnowledgeAnalysisRunRecord.analysis_run_id,
                "knowledge-analysis",
                limit,
                cursor,
            )
            return PageResult(
                tuple(self._knowledge_analysis(row) for row in rows), next_cursor, more
            )

    def knowledge_analysis(self, analysis_run_id: str) -> KnowledgeAnalysisRunView:
        with self.sessions() as session:
            row = session.get(KnowledgeAnalysisRunRecord, analysis_run_id)
            if row is None:
                self._not_found("KNOWLEDGE_ANALYSIS_RUN_NOT_FOUND")
            return self._knowledge_analysis(row)

    def knowledge_analysis_events(self, analysis_run_id: str) -> tuple[EventView, ...]:
        with self.sessions() as session:
            if session.get(KnowledgeAnalysisRunRecord, analysis_run_id) is None:
                self._not_found("KNOWLEDGE_ANALYSIS_RUN_NOT_FOUND")
            rows = session.scalars(
                select(KnowledgeAnalysisEventRecord)
                .where(KnowledgeAnalysisEventRecord.analysis_run_id == analysis_run_id)
                .order_by(KnowledgeAnalysisEventRecord.sequence)
            )
            return tuple(
                self._event(
                    "knowledge_analysis",
                    row.analysis_run_id,
                    str(row.event_id),
                    row.event_type,
                    row.prior_state,
                    row.new_state,
                    row.actor_id,
                    row.created_at,
                )
                for row in rows
            )

    def list_knowledge_analysis_batches(
        self, *, limit: int, cursor: str | None, state: str | None = None
    ) -> PageResult[KnowledgeAnalysisBatchView]:
        with self.sessions() as session:
            statement = select(KnowledgeAnalysisBatchRecord)
            if state:
                statement = statement.where(KnowledgeAnalysisBatchRecord.state == state)
            rows, next_cursor, more = self._page(
                session,
                statement,
                KnowledgeAnalysisBatchRecord.created_at,
                KnowledgeAnalysisBatchRecord.batch_id,
                "knowledge-analysis-batch",
                limit,
                cursor,
            )
            counts = self._knowledge_analysis_batch_counts(
                session, tuple(row.batch_id for row in rows)
            )
            return PageResult(
                tuple(
                    self._knowledge_analysis_batch(
                        row,
                        counts.get(row.batch_id, (0, 0)),
                    )
                    for row in rows
                ),
                next_cursor,
                more,
            )

    def list_assessment_learning_batches(
        self, *, limit: int, cursor: str | None, state: str | None = None
    ) -> PageResult[AssessmentLearningBatchView]:
        """Project archive extraction through current-Graph publication without side effects."""

        with self.sessions() as session:
            statement = select(LegacyItemExtractionBatchRecord)
            if state:
                statement = statement.where(LegacyItemExtractionBatchRecord.state == state)
            rows, next_cursor, more = self._page(
                session,
                statement,
                LegacyItemExtractionBatchRecord.created_at,
                LegacyItemExtractionBatchRecord.extraction_batch_id,
                "assessment-learning-batch",
                limit,
                cursor,
            )
            aggregates, graph_snapshot_revision_id = self._assessment_learning_aggregates(
                session, tuple(row.extraction_batch_id for row in rows)
            )
            by_batch: dict[str, list[_AssessmentLearningExamAggregate]] = {}
            for aggregate in aggregates.values():
                by_batch.setdefault(aggregate.batch_id, []).append(aggregate)
            values = tuple(
                self._assessment_learning_batch(
                    row,
                    by_batch.get(row.extraction_batch_id, []),
                    graph_snapshot_revision_id,
                )
                for row in rows
            )
            return PageResult(values, next_cursor, more)

    def assessment_learning_corpus(self) -> AssessmentLearningCorpusViewV2:
        """Project the deduplicated PDF corpus from the current immutable Graph revision."""

        with self.sessions() as session:
            projection = self._assessment_learning_corpus_projection(session)
            occurrence_ids = {
                row.assessment_occurrence_revision_id for row in projection.placements
            }
            item_revision_ids = {row.item_revision_id for row in projection.placements}
            reports = self._assessment_learning_solution_report_progress(
                session,
                graph_snapshot_revision_id=projection.snapshot.graph_snapshot_revision_id,
                item_revision_ids=item_revision_ids,
            )
            source_pointers = {
                (member.source_artifact_revision_id, member.source_member_path)
                for members in projection.source_members_by_bundle.values()
                for member in members
            }
            return AssessmentLearningCorpusViewV2(
                corpus_id=projection.corpus.corpus_id,
                corpus_revision_id=projection.snapshot.corpus_revision_id,
                display_name=projection.corpus.display_name,
                graph_snapshot_revision_id=projection.snapshot.graph_snapshot_revision_id,
                graph_snapshot_sha256=projection.snapshot.snapshot_sha256,
                graph_revision_number=projection.snapshot.revision_number,
                source_pdf_count=len(source_pointers),
                exam_count=len(occurrence_ids),
                approved_item_count=len(item_revision_ids),
                solution_report_total_count=reports.total,
                solution_report_completed_count=reports.completed,
                solution_report_active_count=reports.active,
                solution_report_failed_count=reports.failed,
                solution_report_pending_count=reports.pending,
                solution_report_status=reports.status,
                solution_report_updated_at=reports.updated_at,
                updated_at=projection.snapshot.created_at,
            )

    def _assessment_learning_solution_report_progress(
        self,
        session: Session,
        *,
        graph_snapshot_revision_id: str,
        item_revision_ids: set[str],
    ) -> _SolutionReportProgress:
        """Classify one additive successor per current-Graph V9 analysis in two queries."""

        base_rows = tuple(
            session.execute(
                select(
                    KnowledgeSnapshotAnalysisRecord.analysis_run_id,
                    KnowledgeSnapshotAnalysisRecord.source_revision_id,
                )
                .join(
                    KnowledgeAnalysisRunRecord,
                    KnowledgeAnalysisRunRecord.analysis_run_id
                    == KnowledgeSnapshotAnalysisRecord.analysis_run_id,
                )
                .where(
                    KnowledgeSnapshotAnalysisRecord.graph_snapshot_revision_id
                    == graph_snapshot_revision_id,
                    KnowledgeSnapshotAnalysisRecord.source_kind == "APPROVED_ITEM_REVISION",
                    KnowledgeSnapshotAnalysisRecord.source_revision_id.in_(item_revision_ids),
                    KnowledgeAnalysisRunRecord.state == "ACCEPTED",
                    KnowledgeAnalysisRunRecord.canonical_request["schema_version"].astext
                    == "knowledge-analysis-request/9.0",
                )
            )
        )
        base_by_item: dict[str, str] = {}
        for row in base_rows:
            item_revision_id = str(row.source_revision_id)
            if item_revision_id in base_by_item:
                self._assessment_learning_projection_invalid()
            base_by_item[item_revision_id] = str(row.analysis_run_id)
        if set(base_by_item) != item_revision_ids:
            self._assessment_learning_projection_invalid()

        base_run_ids = set(base_by_item.values())
        if len(base_run_ids) != len(item_revision_ids):
            self._assessment_learning_projection_invalid()
        successor_rows = tuple(
            session.execute(
                select(
                    KnowledgeAnalysisRunRecord.predecessor_analysis_run_id,
                    KnowledgeAnalysisRunRecord.state,
                    KnowledgeAnalysisRunRecord.created_at,
                    KnowledgeAnalysisRunRecord.started_at,
                    KnowledgeAnalysisRunRecord.completed_at,
                ).where(
                    KnowledgeAnalysisRunRecord.predecessor_analysis_run_id.in_(base_run_ids),
                    KnowledgeAnalysisRunRecord.canonical_request["schema_version"].astext
                    == "knowledge-analysis-request/10.0",
                )
            )
        )
        return self._classify_solution_report_progress(base_run_ids, successor_rows)

    @staticmethod
    def _classify_solution_report_progress(
        base_run_ids: set[str], successor_rows: tuple[Any, ...]
    ) -> _SolutionReportProgress:
        """Reduce bounded successor history by predecessor without repeated scans."""

        by_base: dict[str, list[Any]] = {}
        updated_at: datetime | None = None
        for row in successor_rows:
            predecessor = str(row.predecessor_analysis_run_id)
            if predecessor not in base_run_ids:
                QueryAdapter._assessment_learning_projection_invalid()
            by_base.setdefault(predecessor, []).append(row)
            observed_at = row.completed_at or row.started_at or row.created_at
            if updated_at is None or observed_at > updated_at:
                updated_at = observed_at

        completed = 0
        active = 0
        failed = 0
        pending = 0
        active_states = _ACTIVE_KNOWLEDGE_ANALYSIS_STATES
        terminal_states = frozenset({"FAILED", "REJECTED", "CANCELLED"})
        for base_run_id in base_run_ids:
            rows = by_base.get(base_run_id, [])
            states = [str(row.state) for row in rows]
            if states.count("ACCEPTED") > 1 or sum(state in active_states for state in states) > 1:
                QueryAdapter._assessment_learning_projection_invalid()
            if "ACCEPTED" in states:
                completed += 1
            elif any(state in active_states for state in states):
                active += 1
            elif any(state in terminal_states for state in states):
                failed += 1
            elif states:
                QueryAdapter._assessment_learning_projection_invalid()
            else:
                pending += 1

        status: Literal["NOT_STARTED", "RUNNING", "COMPLETED", "BLOCKED"]
        if failed:
            status = "BLOCKED"
        elif completed == len(base_run_ids):
            status = "COMPLETED"
        elif pending == len(base_run_ids):
            status = "NOT_STARTED"
        else:
            status = "RUNNING"
        return _SolutionReportProgress(
            total=len(base_run_ids),
            completed=completed,
            active=active,
            failed=failed,
            pending=pending,
            status=status,
            updated_at=updated_at,
        )

    def assessment_learning_corpus_exams(
        self,
        *,
        limit: int,
        cursor: str | None,
    ) -> PageResult[AssessmentLearningExamViewV2]:
        """Return one row per immutable exam occurrence in the current Graph revision."""

        with self.sessions() as session:
            projection = self._assessment_learning_corpus_projection(session)
            by_occurrence: dict[str, list[AssessmentItemOccurrenceReferenceRecord]] = {}
            for row in projection.placements:
                by_occurrence.setdefault(row.assessment_occurrence_revision_id, []).append(row)
            ordered = sorted(
                by_occurrence.values(),
                key=lambda rows: (
                    rows[0].administration_year,
                    rows[0].administration_month,
                    rows[0].occurrence_display_label,
                    rows[0].assessment_occurrence_revision_id,
                ),
            )
            snapshot_id = projection.snapshot.graph_snapshot_revision_id
            offset = (
                self.cursors.decode_ordinal(cursor, "assessment-learning-corpus-exam", snapshot_id)
                if cursor
                else 0
            )
            if offset > len(ordered):
                raise ApiError(
                    400,
                    "API_CURSOR_INVALID",
                    "Invalid cursor",
                    "The pagination cursor is outside the current assessment corpus.",
                )
            page = ordered[offset : offset + limit + 1]
            more = len(page) > limit
            page = page[:limit]
            values = tuple(self._assessment_learning_corpus_exam(projection, rows) for rows in page)
            next_offset = offset + len(values)
            next_cursor = (
                self.cursors.encode_ordinal(
                    "assessment-learning-corpus-exam", snapshot_id, next_offset
                )
                if more
                else None
            )
            return PageResult(values, next_cursor, more)

    def assessment_learning_corpus_source_locator(self, occurrence_revision_id: str) -> str:
        """Resolve a public occurrence revision to a private accepted batch locator."""

        with self.sessions() as session:
            projection = self._assessment_learning_corpus_projection(session)
            bundle_ids = {
                row.assessment_source_bundle_revision_id
                for row in projection.placements
                if row.assessment_occurrence_revision_id == occurrence_revision_id
            }
            if not bundle_ids:
                self._not_found("ASSESSMENT_EXAM_NOT_FOUND")
            if len(bundle_ids) != 1:
                self._assessment_learning_projection_invalid()
            bundle_revision_id = next(iter(bundle_ids))
            batch_id = session.scalar(
                select(LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id)
                .join(
                    LegacyItemExtractionBatchRecord,
                    LegacyItemExtractionBatchRecord.extraction_batch_id
                    == LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id,
                )
                .where(
                    LegacyItemExtractionBatchWorkUnitRecord.assessment_source_bundle_revision_id
                    == bundle_revision_id,
                    LegacyItemExtractionBatchWorkUnitRecord.state == "ACCEPTED",
                    LegacyItemExtractionBatchRecord.state.in_(("SUCCEEDED", "COMPLETED_WITH_GAPS")),
                )
                .order_by(
                    LegacyItemExtractionBatchWorkUnitRecord.updated_at.desc(),
                    LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id,
                )
                .limit(1)
            )
            if batch_id is None:
                self._assessment_learning_projection_invalid()
            return batch_id

    def assessment_learning_exams(
        self,
        batch_id: str,
        *,
        limit: int,
        cursor: str | None,
    ) -> PageResult[AssessmentLearningExamView]:
        """Return deterministic exam-level progress for one archive-learning batch."""

        with self.sessions() as session:
            if session.get(LegacyItemExtractionBatchRecord, batch_id) is None:
                self._not_found("ASSESSMENT_LEARNING_BATCH_NOT_FOUND")
            aggregates, _ = self._assessment_learning_aggregates(session, (batch_id,))
            ordered = sorted(
                aggregates.values(),
                key=lambda value: (
                    value.occurrence.administration_year,
                    value.occurrence.administration_month or 0,
                    value.occurrence.display_label,
                    value.bundle_revision_id,
                ),
            )
            offset = (
                self.cursors.decode_ordinal(cursor, "assessment-learning-exam", batch_id)
                if cursor
                else 0
            )
            if offset > len(ordered):
                raise ApiError(
                    400,
                    "API_CURSOR_INVALID",
                    "Invalid cursor",
                    "The pagination cursor is outside this assessment-learning batch.",
                )
            page = ordered[offset : offset + limit + 1]
            more = len(page) > limit
            page = page[:limit]
            next_offset = offset + len(page)
            next_cursor = (
                self.cursors.encode_ordinal("assessment-learning-exam", batch_id, next_offset)
                if more
                else None
            )
            return PageResult(
                tuple(self._assessment_learning_exam(value) for value in page),
                next_cursor,
                more,
            )

    def _assessment_learning_corpus_projection(
        self, session: Session
    ) -> _AssessmentLearningCorpusProjection:
        corpus = session.scalar(
            select(KnowledgeCorpusRecord).where(
                KnowledgeCorpusRecord.corpus_key == INTEGRATED_SCIENCE_TEXTBOOK_CORPUS_KEY,
                KnowledgeCorpusRecord.lifecycle_state == "ACTIVE",
            )
        )
        snapshot = (
            session.get(KnowledgeGraphSnapshotRecord, corpus.current_graph_snapshot_revision_id)
            if corpus is not None and corpus.current_graph_snapshot_revision_id is not None
            else None
        )
        if (
            corpus is None
            or corpus.current_corpus_revision_id is None
            or snapshot is None
            or snapshot.state != "PUBLISHED"
            or snapshot.graph_id != corpus.graph_id
            or snapshot.corpus_revision_id != corpus.current_corpus_revision_id
        ):
            self._assessment_learning_projection_invalid()
        placements = tuple(
            session.scalars(
                select(AssessmentItemOccurrenceReferenceRecord)
                .where(
                    AssessmentItemOccurrenceReferenceRecord.graph_snapshot_revision_id
                    == snapshot.graph_snapshot_revision_id
                )
                .order_by(
                    AssessmentItemOccurrenceReferenceRecord.administration_year,
                    AssessmentItemOccurrenceReferenceRecord.administration_month,
                    AssessmentItemOccurrenceReferenceRecord.assessment_occurrence_revision_id,
                    AssessmentItemOccurrenceReferenceRecord.item_number,
                )
            )
        )
        if not placements or len({row.item_revision_id for row in placements}) != len(placements):
            self._assessment_learning_projection_invalid()
        bundles_by_occurrence: dict[str, set[str]] = {}
        for row in placements:
            bundles_by_occurrence.setdefault(row.assessment_occurrence_revision_id, set()).add(
                row.assessment_source_bundle_revision_id
            )
        if any(len(bundle_ids) != 1 for bundle_ids in bundles_by_occurrence.values()):
            self._assessment_learning_projection_invalid()
        bundle_ids = {
            bundle_id for values in bundles_by_occurrence.values() for bundle_id in values
        }
        members_by_bundle: dict[str, list[AssessmentSourceBundleMemberRecord]] = {}
        members = session.scalars(
            select(AssessmentSourceBundleMemberRecord)
            .where(
                AssessmentSourceBundleMemberRecord.assessment_source_bundle_revision_id.in_(
                    bundle_ids
                ),
                AssessmentSourceBundleMemberRecord.role.in_(
                    ("PROBLEM_DOCUMENT", "ANSWER_EXPLANATION_DOCUMENT")
                ),
            )
            .order_by(
                AssessmentSourceBundleMemberRecord.assessment_source_bundle_revision_id,
                AssessmentSourceBundleMemberRecord.role,
                AssessmentSourceBundleMemberRecord.ordinal,
            )
        )
        for member in members:
            members_by_bundle.setdefault(member.assessment_source_bundle_revision_id, []).append(
                member
            )
        expected_roles = {"PROBLEM_DOCUMENT", "ANSWER_EXPLANATION_DOCUMENT"}
        if set(members_by_bundle) != bundle_ids or any(
            len(values) != 2
            or {value.role for value in values} != expected_roles
            or len(
                {(value.source_artifact_revision_id, value.source_member_path) for value in values}
            )
            != 2
            for values in members_by_bundle.values()
        ):
            self._assessment_learning_projection_invalid()
        frozen_members = {key: tuple(values) for key, values in members_by_bundle.items()}
        return _AssessmentLearningCorpusProjection(
            corpus=corpus,
            snapshot=snapshot,
            placements=placements,
            source_members_by_bundle=frozen_members,
        )

    def _assessment_learning_corpus_exam(
        self,
        projection: _AssessmentLearningCorpusProjection,
        rows: list[AssessmentItemOccurrenceReferenceRecord],
    ) -> AssessmentLearningExamViewV2:
        first = rows[0]
        identity = (
            first.assessment_occurrence_id,
            first.assessment_occurrence_revision_id,
            first.assessment_occurrence_revision_sha256,
            first.occurrence_display_label,
            first.administration_year,
            first.administration_month,
            first.target_school_level,
            first.target_grade,
            first.subject_key,
            first.assessment_source_bundle_revision_id,
        )
        if any(
            (
                row.assessment_occurrence_id,
                row.assessment_occurrence_revision_id,
                row.assessment_occurrence_revision_sha256,
                row.occurrence_display_label,
                row.administration_year,
                row.administration_month,
                row.target_school_level,
                row.target_grade,
                row.subject_key,
                row.assessment_source_bundle_revision_id,
            )
            != identity
            for row in rows
        ):
            self._assessment_learning_projection_invalid()
        members = projection.source_members_by_bundle.get(
            first.assessment_source_bundle_revision_id
        )
        if members is None or len(members) != 2:
            self._assessment_learning_projection_invalid()
        return AssessmentLearningExamViewV2(
            graph_snapshot_revision_id=projection.snapshot.graph_snapshot_revision_id,
            assessment_occurrence_id=first.assessment_occurrence_id,
            assessment_occurrence_revision_id=first.assessment_occurrence_revision_id,
            assessment_occurrence_revision_sha256=first.assessment_occurrence_revision_sha256,
            display_label=first.occurrence_display_label,
            administration_year=first.administration_year,
            administration_month=first.administration_month,
            target_school_level=cast(
                Literal["ELEMENTARY", "MIDDLE_SCHOOL", "HIGH_SCHOOL"],
                first.target_school_level,
            ),
            target_grade=first.target_grade,
            subject_key=first.subject_key,
            source_pdf_count=2,
            approved_item_count=len({row.item_revision_id for row in rows}),
        )

    def knowledge_analysis_batch(self, batch_id: str) -> KnowledgeAnalysisBatchView:
        with self.sessions() as session:
            row = session.get(KnowledgeAnalysisBatchRecord, batch_id)
            if row is None:
                self._not_found("KNOWLEDGE_ANALYSIS_BATCH_NOT_FOUND")
            counts = self._knowledge_analysis_batch_counts(session, (batch_id,))
            return self._knowledge_analysis_batch(row, counts.get(batch_id, (0, 0)))

    def knowledge_analysis_batch_ranges(
        self,
        batch_id: str,
        *,
        limit: int,
        cursor: str | None,
    ) -> PageResult[KnowledgeAnalysisBatchRangeView]:
        with self.sessions() as session:
            if session.get(KnowledgeAnalysisBatchRecord, batch_id) is None:
                self._not_found("KNOWLEDGE_ANALYSIS_BATCH_NOT_FOUND")
            statement = select(KnowledgeAnalysisBatchRangeRecord).where(
                KnowledgeAnalysisBatchRangeRecord.batch_id == batch_id
            )
            if cursor:
                ordinal = self.cursors.decode_ordinal(
                    cursor,
                    "knowledge-analysis-batch-range",
                    batch_id,
                )
                statement = statement.where(KnowledgeAnalysisBatchRangeRecord.ordinal > ordinal)
            rows = list(
                session.scalars(
                    statement.order_by(KnowledgeAnalysisBatchRangeRecord.ordinal).limit(limit + 1)
                )
            )
            more = len(rows) > limit
            rows = rows[:limit]
            next_cursor = (
                self.cursors.encode_ordinal(
                    "knowledge-analysis-batch-range",
                    batch_id,
                    rows[-1].ordinal,
                )
                if more and rows
                else None
            )
            return PageResult(
                tuple(self._knowledge_analysis_batch_range(row) for row in rows),
                next_cursor,
                more,
            )

    def evidence_bundle(self, evidence_bundle_id: str) -> EvidenceBundleView:
        with self.sessions() as session:
            bundle = session.get(EvidenceBundleRecord, evidence_bundle_id)
            if bundle is None or bundle.current_revision_id is None:
                self._not_found("EVIDENCE_BUNDLE_NOT_FOUND")
            revision = session.get(EvidenceBundleRevisionRecord, bundle.current_revision_id)
            request = (
                session.get(EducationRetrievalRequestRecord, revision.retrieval_request_id)
                if revision is not None
                else None
            )
            manifest_artifact = (
                session.get(ArtifactRevisionRecord, revision.manifest_artifact_revision_id)
                if revision is not None
                else None
            )
            context_artifact = (
                session.get(ArtifactRevisionRecord, revision.context_artifact_revision_id)
                if revision is not None
                else None
            )
            if (
                revision is None
                or request is None
                or manifest_artifact is None
                or context_artifact is None
                or revision.evidence_bundle_id != bundle.evidence_bundle_id
                or revision.retrieval_request_id != bundle.retrieval_request_id
                or request.retrieval_request_id != bundle.retrieval_request_id
                or not manifest_artifact.approved
                or manifest_artifact.logical_artifact_id != revision.manifest_artifact_id
                or not context_artifact.approved
                or context_artifact.logical_artifact_id != revision.context_artifact_id
                or context_artifact.content_hash != revision.context_sha256
            ):
                self._not_found("EVIDENCE_BUNDLE_POINTER_INVALID")
            return EvidenceBundleView(
                evidence_bundle_id=bundle.evidence_bundle_id,
                evidence_bundle_revision_id=revision.evidence_bundle_revision_id,
                revision_number=revision.revision_number,
                state=revision.state,  # type: ignore[arg-type]
                retrieval_request_id=request.retrieval_request_id,
                retrieval_request_sha256=request.request_sha256,
                graph_snapshot_revision_id=revision.graph_snapshot_revision_id,
                access_policy_revision_id=revision.access_policy_revision_id,
                requester_permissions_sha256=revision.requester_permissions_sha256,
                context_artifact_id=revision.context_artifact_id,
                context_artifact_revision_id=revision.context_artifact_revision_id,
                context_sha256=revision.context_sha256,
                manifest_artifact_id=revision.manifest_artifact_id,
                manifest_artifact_revision_id=revision.manifest_artifact_revision_id,
                manifest_artifact_sha256=manifest_artifact.content_hash,
                manifest_sha256=revision.manifest_sha256,
                budget=EvidenceBundleBudgetView(
                    document_count=revision.document_count,
                    item_revision_count=revision.item_revision_count,
                    graph_node_count=revision.graph_node_count,
                    claim_count=revision.claim_count,
                    estimated_context_tokens=revision.estimated_context_tokens,
                ),
                created_by_operator_id=revision.created_by_operator_id,
                created_at=revision.created_at,
            )

    def list_intakes(
        self, *, limit: int, cursor: str | None, state: str | None = None
    ) -> PageResult[ContentIntakeSummary]:
        with self.sessions() as session:
            statement = select(ContentIntakeBatchRecord)
            if state:
                statement = statement.where(ContentIntakeBatchRecord.state == state)
            rows, next_cursor, more = self._page(
                session,
                statement,
                ContentIntakeBatchRecord.created_at,
                ContentIntakeBatchRecord.intake_batch_id,
                "content-intake",
                limit,
                cursor,
            )
            return PageResult(tuple(self._intake(row) for row in rows), next_cursor, more)

    def intake(self, intake_id: str) -> IntakeDetail:
        with self.sessions() as session:
            row = session.get(ContentIntakeBatchRecord, intake_id)
            if row is None:
                self._not_found("CONTENT_INTAKE_NOT_FOUND")
            sources = session.scalars(
                select(ContentIntakeSourceFileRecord)
                .where(ContentIntakeSourceFileRecord.intake_batch_id == intake_id)
                .order_by(ContentIntakeSourceFileRecord.relative_path)
            )
            return IntakeDetail(
                intake=self._intake(row),
                source_files=tuple(self._source(source) for source in sources),
            )

    def intake_events(self, intake_id: str) -> tuple[EventView, ...]:
        with self.sessions() as session:
            rows = session.scalars(
                select(ContentIntakeEventRecord)
                .where(ContentIntakeEventRecord.intake_batch_id == intake_id)
                .order_by(ContentIntakeEventRecord.sequence)
            )
            return tuple(
                self._event(
                    "content_intake",
                    row.intake_batch_id,
                    row.event_id,
                    row.event_type,
                    row.prior_state,
                    row.new_state,
                    row.actor_id,
                    row.created_at,
                )
                for row in rows
            )

    def list_pack_releases(
        self, *, limit: int, cursor: str | None, pack_key: str | None = None
    ) -> PageResult[ContentPackReleaseView]:
        with self.sessions() as session:
            statement = select(ContentPackReleaseRecord, ContentPackRecord).join(
                ContentPackRecord,
                ContentPackRecord.content_pack_id == ContentPackReleaseRecord.content_pack_id,
            )
            if pack_key:
                statement = statement.where(ContentPackRecord.pack_key == pack_key)
            rows, next_cursor, more = self._page_joined(
                session,
                statement,
                ContentPackReleaseRecord.created_at,
                ContentPackReleaseRecord.content_pack_release_id,
                "content-pack-release",
                limit,
                cursor,
            )
            return PageResult(
                tuple(self._pack_release(release, pack) for release, pack in rows),
                next_cursor,
                more,
            )

    def pack_release(self, release_id: str) -> ContentPackReleaseView:
        with self.sessions() as session:
            row = session.execute(
                select(ContentPackReleaseRecord, ContentPackRecord)
                .join(ContentPackRecord)
                .where(ContentPackReleaseRecord.content_pack_release_id == release_id)
            ).one_or_none()
            if row is None:
                self._not_found("CONTENT_PACK_NOT_FOUND")
            return self._pack_release(row[0], row[1])

    def list_activations(
        self, *, active_only: bool = False
    ) -> tuple[ContentPackActivationView, ...]:
        with self.sessions() as session:
            statement = select(ContentPackActivationRecord).order_by(
                ContentPackActivationRecord.activated_at.desc(),
                ContentPackActivationRecord.activation_id,
            )
            if active_only:
                statement = statement.where(ContentPackActivationRecord.active.is_(True))
            return tuple(self._activation(row) for row in session.scalars(statement).all())

    def list_workflows(
        self, *, limit: int, cursor: str | None, state: str | None = None
    ) -> PageResult[WorkflowView]:
        with self.sessions() as session:
            statement = select(WorkflowInstanceRecord, ResolvedExecutionPlanRecord).outerjoin(
                ResolvedExecutionPlanRecord,
                ResolvedExecutionPlanRecord.workflow_id == WorkflowInstanceRecord.workflow_id,
            )
            if state:
                statement = statement.where(WorkflowInstanceRecord.state == state)
            if cursor:
                timestamp, resource_id = self.cursors.decode(cursor, "workflow")
                statement = statement.where(
                    or_(
                        WorkflowInstanceRecord.created_at < timestamp,
                        and_(
                            WorkflowInstanceRecord.created_at == timestamp,
                            WorkflowInstanceRecord.workflow_id < resource_id,
                        ),
                    )
                )
            rows = list(
                session.execute(
                    statement.order_by(
                        WorkflowInstanceRecord.created_at.desc(),
                        WorkflowInstanceRecord.workflow_id.desc(),
                    ).limit(limit + 1)
                )
            )
            more = len(rows) > limit
            rows = rows[:limit]
            next_cursor = (
                self.cursors.encode("workflow", rows[-1][0].created_at, rows[-1][0].workflow_id)
                if more and rows
                else None
            )
            return PageResult(
                tuple(self._workflow(workflow, plan) for workflow, plan in rows),
                next_cursor,
                more,
            )

    def list_customer_support_cases(
        self,
        *,
        actor_id: str,
        limit: int,
        cursor: str | None,
    ) -> PageResult[CustomerSupportCaseView]:
        """List only the authenticated operator's support Workflows."""

        with self.sessions() as session:
            statement = select(WorkflowInstanceRecord).where(
                WorkflowInstanceRecord.definition_key == "customer-support",
                WorkflowInstanceRecord.created_actor_type == "human",
                WorkflowInstanceRecord.created_actor_id == actor_id,
            )
            if cursor:
                timestamp, resource_id = self.cursors.decode(cursor, "customer-support")
                statement = statement.where(
                    or_(
                        WorkflowInstanceRecord.created_at < timestamp,
                        and_(
                            WorkflowInstanceRecord.created_at == timestamp,
                            WorkflowInstanceRecord.workflow_id < resource_id,
                        ),
                    )
                )
            workflows = list(
                session.scalars(
                    statement.order_by(
                        WorkflowInstanceRecord.created_at.desc(),
                        WorkflowInstanceRecord.workflow_id.desc(),
                    ).limit(limit + 1)
                )
            )
            more = len(workflows) > limit
            workflows = workflows[:limit]
            results = self._customer_support_results(session, workflows)
            next_cursor = (
                self.cursors.encode(
                    "customer-support",
                    workflows[-1].created_at,
                    workflows[-1].workflow_id,
                )
                if more and workflows
                else None
            )
            return PageResult(
                tuple(
                    self._customer_support_case(workflow, results.get(workflow.workflow_id))
                    for workflow in workflows
                ),
                next_cursor,
                more,
            )

    def customer_support_case(
        self,
        *,
        actor_id: str,
        workflow_id: str,
    ) -> CustomerSupportCaseView:
        """Resolve one owned support Workflow without exposing another operator's case."""

        with self.sessions() as session:
            workflow = session.scalar(
                select(WorkflowInstanceRecord).where(
                    WorkflowInstanceRecord.workflow_id == workflow_id,
                    WorkflowInstanceRecord.definition_key == "customer-support",
                    WorkflowInstanceRecord.created_actor_type == "human",
                    WorkflowInstanceRecord.created_actor_id == actor_id,
                )
            )
            if workflow is None:
                self._not_found("CUSTOMER_SUPPORT_CASE_NOT_FOUND")
            results = self._customer_support_results(session, [workflow])
            return self._customer_support_case(workflow, results.get(workflow.workflow_id))

    @staticmethod
    def _customer_support_results(
        session: Session,
        workflows: list[WorkflowInstanceRecord],
    ) -> dict[str, CustomerSupportRoleResult]:
        if not workflows:
            return {}
        workflow_by_id = {workflow.workflow_id: workflow for workflow in workflows}
        step_rows = list(
            session.scalars(
                select(WorkflowStepRunRecord)
                .where(
                    WorkflowStepRunRecord.workflow_id.in_(tuple(workflow_by_id)),
                    WorkflowStepRunRecord.step_key == "diagnose",
                    WorkflowStepRunRecord.state != "SUPERSEDED",
                )
                .order_by(
                    WorkflowStepRunRecord.workflow_id,
                    WorkflowStepRunRecord.attempt.desc(),
                )
            )
        )
        step_by_workflow: dict[str, WorkflowStepRunRecord] = {}
        for step in step_rows:
            step_by_workflow.setdefault(step.workflow_id, step)
        pointers: dict[str, WorkflowArtifactPointer] = {}
        for workflow_id, step in step_by_workflow.items():
            if step.output_pointer_manifest is None:
                continue
            try:
                pointer = WorkflowArtifactPointer.model_validate(step.output_pointer_manifest)
            except ValueError as exc:
                raise ApiError(
                    500,
                    "CUSTOMER_SUPPORT_RESULT_INVALID",
                    "Customer support result invalid",
                    "The stored support result pointer is invalid.",
                ) from exc
            if (
                pointer.step_key != "diagnose"
                or pointer.attempt != step.attempt
                or pointer.job_id != step.platform_job_id
                or pointer.result_schema != "customer-support-result@1.0"
            ):
                raise ApiError(
                    500,
                    "CUSTOMER_SUPPORT_RESULT_INVALID",
                    "Customer support result invalid",
                    "The stored support result pointer does not match its Workflow step.",
                )
            pointers[workflow_id] = pointer
        revision_ids = tuple(pointer.revision_id for pointer in pointers.values())
        revisions = (
            {
                revision.revision_id: revision
                for revision in session.scalars(
                    select(ArtifactRevisionRecord).where(
                        ArtifactRevisionRecord.revision_id.in_(revision_ids)
                    )
                )
            }
            if revision_ids
            else {}
        )
        job_ids = tuple(pointer.job_id for pointer in pointers.values())
        jobs = (
            {
                job.job_id: job
                for job in session.scalars(select(JobRecord).where(JobRecord.job_id.in_(job_ids)))
            }
            if job_ids
            else {}
        )
        artifact_ids = tuple(pointer.logical_artifact_id for pointer in pointers.values())
        artifacts = (
            {
                artifact.logical_artifact_id: artifact
                for artifact in session.scalars(
                    select(ArtifactRecord).where(
                        ArtifactRecord.logical_artifact_id.in_(artifact_ids)
                    )
                )
            }
            if artifact_ids
            else {}
        )
        committed_events: dict[str, list[JobEventRecord]] = {}
        if job_ids:
            for event in session.scalars(
                select(JobEventRecord)
                .where(
                    JobEventRecord.job_id.in_(job_ids),
                    JobEventRecord.event == "ARTIFACT_COMMITTED",
                )
                .order_by(JobEventRecord.job_id, JobEventRecord.sequence)
            ):
                committed_events.setdefault(event.job_id, []).append(event)
        results: dict[str, CustomerSupportRoleResult] = {}
        for workflow_id, pointer in pointers.items():
            step = step_by_workflow[workflow_id]
            revision = revisions.get(pointer.revision_id)
            events = committed_events.get(pointer.job_id, [])
            results[workflow_id] = QueryAdapter._validated_customer_support_result(
                workflow_id=workflow_id,
                step=step,
                pointer=pointer,
                job=jobs.get(pointer.job_id),
                artifact=artifacts.get(pointer.logical_artifact_id),
                revision=revision,
                event=events[0] if len(events) == 1 else None,
            )
        for workflow in workflows:
            if workflow.state == "COMPLETED" and workflow.workflow_id not in results:
                raise ApiError(
                    500,
                    "CUSTOMER_SUPPORT_RESULT_MISSING",
                    "Customer support result missing",
                    "The completed support Workflow has no validated answer Artifact.",
                )
        return results

    @staticmethod
    def _validated_customer_support_result(
        *,
        workflow_id: str,
        step: WorkflowStepRunRecord,
        pointer: WorkflowArtifactPointer,
        job: JobRecord | None,
        artifact: ArtifactRecord | None,
        revision: ArtifactRevisionRecord | None,
        event: JobEventRecord | None,
    ) -> CustomerSupportRoleResult:
        try:
            manifest = (
                ArtifactManifest.model_validate(revision.manifest) if revision is not None else None
            )
            result = (
                CustomerSupportRoleResult.model_validate(revision.result)
                if revision is not None
                else None
            )
        except ValueError as exc:
            raise ApiError(
                500,
                "CUSTOMER_SUPPORT_RESULT_INVALID",
                "Customer support result invalid",
                "The stored support result contract or manifest is invalid.",
            ) from exc
        expected_event_data = {
            "logical_artifact_id": pointer.logical_artifact_id,
            "revision_id": pointer.revision_id,
            "content_hash": pointer.content_hash,
        }
        if (
            job is None
            or artifact is None
            or revision is None
            or manifest is None
            or result is None
            or event is None
            or step.workflow_id != workflow_id
            or step.step_key != "diagnose"
            or step.worker_role != "support"
            or step.result_schema != "customer-support-result@1.0"
            or step.state != "SUCCEEDED"
            or step.platform_job_id != pointer.job_id
            or pointer.step_key != "diagnose"
            or pointer.attempt != step.attempt
            or pointer.result_schema != "customer-support-result@1.0"
            or job.job_id != pointer.job_id
            or job.status != "SUCCEEDED"
            or job.completed_at is None
            or job.protocol_version != "workflow-role/1.22.0"
            or job.task_type != "workflow_support"
            or job.logical_artifact_id != pointer.logical_artifact_id
            or job.revision_id != pointer.revision_id
            or job.worker_slot_id != "06"
            or artifact.logical_artifact_id != pointer.logical_artifact_id
            or artifact.job_id != pointer.job_id
            or artifact.artifact_type != "workflow_support"
            or not artifact.approved
            or revision.revision_id != pointer.revision_id
            or revision.logical_artifact_id != pointer.logical_artifact_id
            or revision.job_id != pointer.job_id
            or revision.content_hash != pointer.content_hash
            or revision.content_hash != content_sha256(revision.result)
            or revision.manifest_hash != content_sha256(revision.manifest)
            or revision.content_bytes != len(canonical_json_bytes(revision.result))
            or revision.content_bytes != manifest.content_bytes
            or not revision.approved
            or manifest.job_id != pointer.job_id
            or manifest.logical_artifact_id != pointer.logical_artifact_id
            or manifest.revision_id != pointer.revision_id
            or manifest.content_hash != pointer.content_hash
            or manifest.file_name != "result.json"
            or manifest.media_type != "application/json"
            or manifest.worker_slot != "06"
            or event.job_id != pointer.job_id
            or event.from_state != "COMMITTING"
            or event.to_state != "SUCCEEDED"
            or event.event != "ARTIFACT_COMMITTED"
            or event.data != expected_event_data
            or result.workflow_id != workflow_id
            or result.step_run_id != step.step_run_id
            or result.job_id != pointer.job_id
            or result.artifact.logical_artifact_id != pointer.logical_artifact_id
            or result.artifact.revision_id != pointer.revision_id
            or result.artifact.file_name != "result.json"
            or result.artifact.media_type != "application/json"
        ):
            raise ApiError(
                500,
                "CUSTOMER_SUPPORT_RESULT_INVALID",
                "Customer support result invalid",
                "The stored support result pointer, lifecycle, or Artifact differs.",
            )
        return result

    @staticmethod
    def _customer_support_case(
        workflow: WorkflowInstanceRecord,
        result: CustomerSupportRoleResult | None,
    ) -> CustomerSupportCaseView:
        try:
            request = load_persisted_workflow_request(workflow.initial_request)
            if not isinstance(request, WorkflowRequest):
                raise ValueError("stored Workflow purpose differs")
        except ValueError as exc:
            raise ApiError(
                500,
                "CUSTOMER_SUPPORT_REQUEST_INVALID",
                "Customer support request invalid",
                "The stored support request does not match its contract.",
            ) from exc
        case = request.customer_support_case
        if request.request_name != "CUSTOMER_SUPPORT_REQUEST" or case is None:
            raise ApiError(
                500,
                "CUSTOMER_SUPPORT_REQUEST_INVALID",
                "Customer support request invalid",
                "The stored Workflow is not a customer-support case.",
            )
        state_by_workflow: dict[
            str,
            Literal["SUBMITTED", "DIAGNOSING", "ANSWERED", "FAILED"],
        ] = {
            "REQUESTED": "SUBMITTED",
            "RUNNING": "DIAGNOSING",
            "COMPLETED": "ANSWERED",
            "FAILED": "FAILED",
            "CANCELLED": "FAILED",
        }
        try:
            state = state_by_workflow[workflow.state]
        except KeyError as exc:
            raise ApiError(
                500,
                "CUSTOMER_SUPPORT_STATE_INVALID",
                "Customer support state invalid",
                "The support Workflow entered an unsupported state.",
            ) from exc
        # A committed step Artifact can briefly precede the Workflow terminal transition.
        # Do not expose a partial answer until the canonical case lifecycle is ANSWERED.
        output = result.output if state == "ANSWERED" and result is not None else None
        return CustomerSupportCaseView(
            workflow_id=workflow.workflow_id,
            category=case.category,
            subject=case.subject,
            question=case.question,
            state=state,
            classification=output.classification if output is not None else None,
            answer_text=output.answer_text if output is not None else None,
            recommended_actions=(
                tuple(
                    CustomerSupportActionView(
                        title=action.title,
                        instruction=action.instruction,
                    )
                    for action in output.recommended_actions
                )
                if output is not None
                else ()
            ),
            needs_operator=output.needs_operator if output is not None else False,
            failure_code=workflow.failure_code,
            created_at=workflow.created_at,
            updated_at=workflow.updated_at,
            resource_version=workflow.lock_version,
        )

    def list_pdf_document_reviews(
        self,
        *,
        actor_id: str,
        limit: int,
        cursor: str | None,
    ) -> PageResult[PdfDocumentReviewView | PairedDocumentReviewView]:
        """List the authenticated operator's PDF review Workflows with batched results."""

        with self.sessions() as session:
            statement = select(WorkflowInstanceRecord).where(
                WorkflowInstanceRecord.definition_key == "pdf-document-review",
                WorkflowInstanceRecord.created_actor_type == "human",
                WorkflowInstanceRecord.created_actor_id == actor_id,
            )
            if cursor:
                timestamp, resource_id = self.cursors.decode(cursor, "pdf-document-review")
                statement = statement.where(
                    or_(
                        WorkflowInstanceRecord.created_at < timestamp,
                        and_(
                            WorkflowInstanceRecord.created_at == timestamp,
                            WorkflowInstanceRecord.workflow_id < resource_id,
                        ),
                    )
                )
            workflows = list(
                session.scalars(
                    statement.order_by(
                        WorkflowInstanceRecord.created_at.desc(),
                        WorkflowInstanceRecord.workflow_id.desc(),
                    ).limit(limit + 1)
                )
            )
            more = len(workflows) > limit
            workflows = workflows[:limit]
            single_workflows = [
                workflow
                for workflow in workflows
                if workflow.initial_request.get("request_name") == "PDF_DOCUMENT_REVIEW_REQUEST"
            ]
            paired_workflows = [
                workflow
                for workflow in workflows
                if workflow.initial_request.get("request_name") == "PAIRED_DOCUMENT_REVIEW_REQUEST"
            ]
            if len(single_workflows) + len(paired_workflows) != len(workflows):
                raise ApiError(
                    500,
                    "PDF_DOCUMENT_REVIEW_REQUEST_INVALID",
                    "Document review request invalid",
                    "A document-review Workflow has an unsupported request family.",
                )
            results = self._pdf_document_review_results(session, single_workflows)
            paired_results = self._paired_document_review_results(session, paired_workflows)
            workflow_ids = tuple(workflow.workflow_id for workflow in workflows)
            sources = {
                row.workflow_id: row
                for row in session.scalars(
                    select(PdfDocumentReviewUploadIntentRecord).where(
                        PdfDocumentReviewUploadIntentRecord.workflow_id.in_(workflow_ids)
                    )
                )
                if row.workflow_id is not None
            }
            paired_sets = {
                row.workflow_id: row
                for row in session.scalars(
                    select(DocumentReviewSetRecord).where(
                        DocumentReviewSetRecord.workflow_id.in_(workflow_ids)
                    )
                )
                if row.workflow_id is not None
            }
            if set(paired_sets) != {workflow.workflow_id for workflow in paired_workflows}:
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_SET_MISSING",
                    "Paired document review set missing",
                    "A paired Workflow lost its immutable upload-set pointer.",
                )
            paired_set_ids = tuple(value.review_set_id for value in paired_sets.values())
            paired_members_by_set: dict[str, list[DocumentReviewSetMemberRecord]] = {}
            if paired_set_ids:
                for member in session.scalars(
                    select(DocumentReviewSetMemberRecord).where(
                        DocumentReviewSetMemberRecord.review_set_id.in_(paired_set_ids)
                    )
                ):
                    paired_members_by_set.setdefault(member.review_set_id, []).append(member)
            next_cursor = (
                self.cursors.encode(
                    "pdf-document-review",
                    workflows[-1].created_at,
                    workflows[-1].workflow_id,
                )
                if more and workflows
                else None
            )
            return PageResult(
                tuple(
                    (
                        self._paired_document_review(
                            workflow,
                            paired_results.get(workflow.workflow_id),
                            paired_members_by_set.get(
                                paired_sets[workflow.workflow_id].review_set_id,
                                [],
                            ),
                        )
                        if workflow.workflow_id in paired_sets
                        else self._pdf_document_review(
                            workflow,
                            results.get(workflow.workflow_id),
                            sources.get(workflow.workflow_id),
                        )
                    )
                    for workflow in workflows
                ),
                next_cursor,
                more,
            )

    def pdf_document_review(
        self,
        *,
        actor_id: str,
        workflow_id: str,
    ) -> PdfDocumentReviewView | PairedDocumentReviewView:
        """Resolve one owned PDF review without exposing another operator's document."""

        with self.sessions() as session:
            workflow = self._owned_pdf_document_review(session, actor_id, workflow_id)
            if workflow.initial_request.get("request_name") == "PAIRED_DOCUMENT_REVIEW_REQUEST":
                paired_results = self._paired_document_review_results(session, [workflow])
                review_set = session.scalar(
                    select(DocumentReviewSetRecord).where(
                        DocumentReviewSetRecord.workflow_id == workflow.workflow_id
                    )
                )
                if review_set is None:
                    raise ApiError(
                        500,
                        "PAIRED_DOCUMENT_REVIEW_SET_MISSING",
                        "Paired document review set missing",
                        "The paired Workflow lost its immutable upload-set pointer.",
                    )
                members = list(
                    session.scalars(
                        select(DocumentReviewSetMemberRecord).where(
                            DocumentReviewSetMemberRecord.review_set_id == review_set.review_set_id
                        )
                    )
                )
                return self._paired_document_review(
                    workflow,
                    paired_results.get(workflow.workflow_id),
                    members,
                )
            results = self._pdf_document_review_results(session, [workflow])
            source = session.scalar(
                select(PdfDocumentReviewUploadIntentRecord).where(
                    PdfDocumentReviewUploadIntentRecord.workflow_id == workflow.workflow_id
                )
            )
            return self._pdf_document_review(
                workflow,
                results.get(workflow.workflow_id),
                source,
            )

    def pdf_document_review_result_pointer(
        self,
        *,
        actor_id: str,
        workflow_id: str,
    ) -> PdfDocumentReviewResultMemberPointer:
        """Return the exact validated role-result member for a completed owned review."""

        with self.sessions() as session:
            workflow = self._owned_pdf_document_review(session, actor_id, workflow_id)
            result = self._pdf_document_review_results(session, [workflow]).get(workflow_id)
            if workflow.state != "COMPLETED" or result is None:
                raise ApiError(
                    409,
                    "REVIEW_NOT_COMPLETED",
                    "Document review result is unavailable",
                    "The immutable review result has not completed and committed yet.",
                )
            revision = session.get(ArtifactRevisionRecord, result.artifact.revision_id)
            expected_sha256 = content_sha256(result.model_dump(mode="json"))
            if (
                revision is None
                or revision.logical_artifact_id != result.artifact.logical_artifact_id
                or revision.content_hash != expected_sha256
                or not revision.approved
            ):
                raise ApiError(
                    500,
                    "PDF_DOCUMENT_REVIEW_RESULT_INVALID",
                    "Document review result pointer is invalid",
                    "The committed review result differs from its immutable Artifact revision.",
                )
            pointer_model = (
                PdfDocumentReviewResultMemberPointerV3
                if isinstance(result, PdfDocumentReviewRoleResultV5)
                else PdfDocumentReviewResultMemberPointerV2
                if isinstance(result, PdfDocumentReviewRoleResultV4)
                else PdfDocumentReviewResultMemberPointer
            )
            schema_ref = single_document_review_contract_for_definition(
                workflow.definition_version
            ).schema_ref
            return pointer_model.model_validate(
                {
                    "artifact_id": result.artifact.logical_artifact_id,
                    "artifact_revision_id": result.artifact.revision_id,
                    "sha256": expected_sha256,
                    "content_length": revision.content_bytes,
                    "schema_ref": schema_ref,
                }
            )

    def document_review_annotation_inputs(
        self,
        *,
        actor_id: str,
        workflow_id: str,
    ) -> tuple[
        (
            DocumentReviewResultMemberPointer
            | GraphGroundedDocumentReviewResultMemberPointer
            | TextbookGroundedPairedReviewResultMemberPointer
        ),
        tuple[tuple[str, PdfReviewDocumentPointer], ...],
        (
            PdfDocumentReviewRoleResult
            | PairedDocumentReviewRoleResultV3
            | PairedDocumentReviewRoleResultV4
            | PairedDocumentReviewRoleResult
        ),
    ]:
        """Resolve exact review result and source revisions for annotation materialization."""

        with self.sessions() as session:
            workflow = self._owned_pdf_document_review(session, actor_id, workflow_id)
            paired = (
                workflow.initial_request.get("request_name") == "PAIRED_DOCUMENT_REVIEW_REQUEST"
            )
            result: (
                PdfDocumentReviewRoleResult
                | PairedDocumentReviewRoleResultV3
                | PairedDocumentReviewRoleResultV4
                | PairedDocumentReviewRoleResult
                | None
            )
            sources: tuple[tuple[str, PdfReviewDocumentPointer], ...]
            schema_ref: Literal[
                "https://eom.local/schemas/workflow/roles/pdf-document-review-result-v1.schema.json",
                "https://eom.local/schemas/workflow/roles/pdf-document-review-result-v4.schema.json",
                "https://eom.local/schemas/workflow/roles/pdf-document-review-result-v5.schema.json",
                "https://eom.local/schemas/workflow/roles/pdf-document-review-result-v7.schema.json",
                "https://eom.local/schemas/workflow/roles/paired-document-review-result-v2.schema.json",
                "https://eom.local/schemas/workflow/roles/paired-document-review-result-v3.schema.json",
                "https://eom.local/schemas/workflow/roles/paired-document-review-result-v4.schema.json",
            ]
            if paired:
                result = self._paired_document_review_results(session, [workflow]).get(workflow_id)
                request = self._paired_document_review_request(workflow)
                sources = tuple((value.role, value.document) for value in request.documents)
                schema_ref = (
                    "https://eom.local/schemas/workflow/roles/paired-document-review-result-v4.schema.json"
                    if isinstance(result, PairedDocumentReviewRoleResultV4)
                    else "https://eom.local/schemas/workflow/roles/paired-document-review-result-v3.schema.json"
                    if isinstance(result, PairedDocumentReviewRoleResultV3)
                    else "https://eom.local/schemas/workflow/roles/paired-document-review-result-v2.schema.json"
                )
            else:
                result = self._pdf_document_review_results(session, [workflow]).get(workflow_id)
                request_v1 = self._pdf_document_review_request(workflow)
                sources = (("DOCUMENT", request_v1.document),)
                schema_ref = single_document_review_contract_for_definition(
                    workflow.definition_version
                ).schema_ref
            if workflow.state != "COMPLETED" or result is None:
                raise ApiError(
                    409,
                    "REVIEW_NOT_COMPLETED",
                    "Document review annotation is unavailable",
                    "The immutable review result has not completed and committed yet.",
                )
            revision = session.get(ArtifactRevisionRecord, result.artifact.revision_id)
            expected_sha256 = content_sha256(result.model_dump(mode="json"))
            if (
                revision is None
                or revision.logical_artifact_id != result.artifact.logical_artifact_id
                or revision.content_hash != expected_sha256
                or revision.content_bytes != len(canonical_json_bytes(revision.result))
                or not revision.approved
            ):
                raise ApiError(
                    500,
                    "DOCUMENT_REVIEW_ANNOTATION_RESULT_INVALID",
                    "Document review annotation source is invalid",
                    "The committed review result differs from its immutable Artifact revision.",
                )
            pointer = (
                TextbookGroundedPairedReviewResultMemberPointer(
                    artifact_id=result.artifact.logical_artifact_id,
                    artifact_revision_id=result.artifact.revision_id,
                    sha256=expected_sha256,
                    content_length=revision.content_bytes,
                )
                if isinstance(result, PairedDocumentReviewRoleResultV4)
                else GraphGroundedDocumentReviewResultMemberPointer(
                    artifact_id=result.artifact.logical_artifact_id,
                    artifact_revision_id=result.artifact.revision_id,
                    sha256=expected_sha256,
                    content_length=revision.content_bytes,
                )
                if isinstance(
                    result, (PairedDocumentReviewRoleResultV3, PairedDocumentReviewRoleResultV4)
                )
                else DocumentReviewResultMemberPointerV3(
                    artifact_id=result.artifact.logical_artifact_id,
                    artifact_revision_id=result.artifact.revision_id,
                    sha256=expected_sha256,
                    content_length=revision.content_bytes,
                    schema_ref=cast(
                        Literal[
                            "https://eom.local/schemas/workflow/roles/pdf-document-review-result-v5.schema.json",
                            "https://eom.local/schemas/workflow/roles/pdf-document-review-result-v7.schema.json",
                        ],
                        schema_ref,
                    ),
                )
                if isinstance(result, PdfDocumentReviewRoleResultV5)
                else DocumentReviewResultMemberPointerV2(
                    artifact_id=result.artifact.logical_artifact_id,
                    artifact_revision_id=result.artifact.revision_id,
                    sha256=expected_sha256,
                    content_length=revision.content_bytes,
                    schema_ref="https://eom.local/schemas/workflow/roles/pdf-document-review-result-v4.schema.json",
                )
                if isinstance(result, PdfDocumentReviewRoleResultV4)
                else DocumentReviewResultMemberPointer(
                    artifact_id=result.artifact.logical_artifact_id,
                    artifact_revision_id=result.artifact.revision_id,
                    sha256=expected_sha256,
                    content_length=revision.content_bytes,
                    schema_ref=cast(
                        Literal[
                            "https://eom.local/schemas/workflow/roles/pdf-document-review-result-v1.schema.json",
                            "https://eom.local/schemas/workflow/roles/paired-document-review-result-v2.schema.json",
                        ],
                        schema_ref,
                    ),
                )
            )
            return pointer, sources, result

    def pdf_document_review_page_pointer(
        self,
        *,
        actor_id: str,
        workflow_id: str,
        page_number: int,
    ) -> tuple[PdfReviewDocumentPointer, PdfReviewPagePointer]:
        """Resolve a browser page number to its owned immutable Catalog pointer."""

        with self.sessions() as session:
            workflow = self._owned_pdf_document_review(session, actor_id, workflow_id)
            request = self._pdf_document_review_request(workflow)
            if not 1 <= page_number <= request.document.page_count:
                self._not_found("PDF_DOCUMENT_REVIEW_PAGE_NOT_FOUND")
            page = request.document.pages[page_number - 1]
            if page.page_number != page_number:
                raise ApiError(
                    500,
                    "PDF_DOCUMENT_REVIEW_REQUEST_INVALID",
                    "PDF document review request invalid",
                    "The stored PDF page order differs from its immutable request.",
                )
            return request.document, page

    @staticmethod
    def _owned_pdf_document_review(
        session: Session,
        actor_id: str,
        workflow_id: str,
    ) -> WorkflowInstanceRecord:
        workflow = session.scalar(
            select(WorkflowInstanceRecord).where(
                WorkflowInstanceRecord.workflow_id == workflow_id,
                WorkflowInstanceRecord.definition_key == "pdf-document-review",
                WorkflowInstanceRecord.created_actor_type == "human",
                WorkflowInstanceRecord.created_actor_id == actor_id,
            )
        )
        if workflow is None:
            QueryAdapter._not_found("PDF_DOCUMENT_REVIEW_NOT_FOUND")
        return workflow

    @staticmethod
    def _pdf_document_review_request(
        workflow: WorkflowInstanceRecord,
    ) -> PdfDocumentReviewRequest:
        try:
            request = load_persisted_workflow_request(workflow.initial_request)
            if not isinstance(request, WorkflowRequest):
                raise ValueError("stored Workflow purpose differs")
        except ValueError as exc:
            raise ApiError(
                500,
                "PDF_DOCUMENT_REVIEW_REQUEST_INVALID",
                "PDF document review request invalid",
                "The stored PDF review request does not match its contract.",
            ) from exc
        review_request = request.pdf_document_review_request
        if request.request_name != "PDF_DOCUMENT_REVIEW_REQUEST" or review_request is None:
            raise ApiError(
                500,
                "PDF_DOCUMENT_REVIEW_REQUEST_INVALID",
                "PDF document review request invalid",
                "The stored Workflow is not a PDF document review.",
            )
        return review_request

    @staticmethod
    def _paired_document_review_request(
        workflow: WorkflowInstanceRecord,
    ) -> PairedDocumentReviewRequestV2 | PairedDocumentReviewRequest:
        try:
            request = load_persisted_workflow_request(workflow.initial_request)
            if not isinstance(request, WorkflowRequest):
                raise ValueError("stored Workflow purpose differs")
        except ValueError as exc:
            raise ApiError(
                500,
                "PAIRED_DOCUMENT_REVIEW_REQUEST_INVALID",
                "Paired document review request invalid",
                "The stored paired review request does not match its contract.",
            ) from exc
        review_request = request.paired_document_review_request
        if request.request_name != "PAIRED_DOCUMENT_REVIEW_REQUEST" or review_request is None:
            raise ApiError(
                500,
                "PAIRED_DOCUMENT_REVIEW_REQUEST_INVALID",
                "Paired document review request invalid",
                "The stored Workflow is not a paired document review.",
            )
        return review_request

    def paired_document_review_page_pointer(
        self,
        *,
        actor_id: str,
        workflow_id: str,
        document_role: Literal["QUESTION", "SOLUTION"],
        page_number: int,
    ) -> tuple[PdfReviewDocumentPointer, PdfReviewPagePointer]:
        """Resolve one role-addressed paired page to its immutable Catalog pointer."""

        with self.sessions() as session:
            workflow = self._owned_pdf_document_review(session, actor_id, workflow_id)
            request = self._paired_document_review_request(workflow)
            document = next(
                value.document for value in request.documents if value.role == document_role
            )
            if not 1 <= page_number <= document.page_count:
                self._not_found("PAIRED_DOCUMENT_REVIEW_PAGE_NOT_FOUND")
            page = document.pages[page_number - 1]
            if page.page_number != page_number:
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_REQUEST_INVALID",
                    "Paired document review request invalid",
                    "The stored page order differs from its immutable request.",
                )
            return document, page

    @staticmethod
    def _pdf_document_review_results(
        session: Session,
        workflows: list[WorkflowInstanceRecord],
    ) -> dict[str, PdfDocumentReviewRoleResult]:
        if not workflows:
            return {}
        workflow_by_id = {workflow.workflow_id: workflow for workflow in workflows}
        step_rows = list(
            session.scalars(
                select(WorkflowStepRunRecord)
                .where(
                    WorkflowStepRunRecord.workflow_id.in_(tuple(workflow_by_id)),
                    WorkflowStepRunRecord.step_key == "review_document",
                    WorkflowStepRunRecord.state != "SUPERSEDED",
                )
                .order_by(
                    WorkflowStepRunRecord.workflow_id,
                    WorkflowStepRunRecord.attempt.desc(),
                )
            )
        )
        step_by_workflow: dict[str, WorkflowStepRunRecord] = {}
        for step in step_rows:
            step_by_workflow.setdefault(step.workflow_id, step)
        pointers: dict[str, WorkflowArtifactPointer] = {}
        for workflow_id, step in step_by_workflow.items():
            if step.output_pointer_manifest is None:
                continue
            try:
                pointer = WorkflowArtifactPointer.model_validate(step.output_pointer_manifest)
            except ValueError as exc:
                raise ApiError(
                    500,
                    "PDF_DOCUMENT_REVIEW_RESULT_INVALID",
                    "PDF document review result invalid",
                    "The stored PDF review result pointer is invalid.",
                ) from exc
            contract = single_document_review_contract_for_definition(
                workflow_by_id[workflow_id].definition_version
            )
            if (
                pointer.step_key != "review_document"
                or pointer.attempt != step.attempt
                or pointer.job_id != step.platform_job_id
                or pointer.result_schema != contract.result_schema
                or step.result_schema != contract.result_schema
            ):
                raise ApiError(
                    500,
                    "PDF_DOCUMENT_REVIEW_RESULT_INVALID",
                    "PDF document review result invalid",
                    "The stored result pointer differs from its Workflow step.",
                )
            pointers[workflow_id] = pointer
        revision_ids = tuple(pointer.revision_id for pointer in pointers.values())
        revisions = (
            {
                revision.revision_id: revision
                for revision in session.scalars(
                    select(ArtifactRevisionRecord).where(
                        ArtifactRevisionRecord.revision_id.in_(revision_ids)
                    )
                )
            }
            if revision_ids
            else {}
        )
        job_ids = tuple(pointer.job_id for pointer in pointers.values())
        jobs = (
            {
                job.job_id: job
                for job in session.scalars(select(JobRecord).where(JobRecord.job_id.in_(job_ids)))
            }
            if job_ids
            else {}
        )
        artifact_ids = tuple(pointer.logical_artifact_id for pointer in pointers.values())
        artifacts = (
            {
                artifact.logical_artifact_id: artifact
                for artifact in session.scalars(
                    select(ArtifactRecord).where(
                        ArtifactRecord.logical_artifact_id.in_(artifact_ids)
                    )
                )
            }
            if artifact_ids
            else {}
        )
        events_by_job: dict[str, list[JobEventRecord]] = {}
        if job_ids:
            for event in session.scalars(
                select(JobEventRecord)
                .where(
                    JobEventRecord.job_id.in_(job_ids),
                    JobEventRecord.event == "ARTIFACT_COMMITTED",
                )
                .order_by(JobEventRecord.job_id, JobEventRecord.sequence)
            ):
                events_by_job.setdefault(event.job_id, []).append(event)
        results: dict[str, PdfDocumentReviewRoleResult] = {}
        for workflow_id, pointer in pointers.items():
            step = step_by_workflow[workflow_id]
            events = events_by_job.get(pointer.job_id, [])
            review_request = QueryAdapter._pdf_document_review_request(workflow_by_id[workflow_id])
            results[workflow_id] = QueryAdapter._validated_pdf_document_review_result(
                workflow=workflow_by_id[workflow_id],
                workflow_id=workflow_id,
                definition_version=workflow_by_id[workflow_id].definition_version,
                review_request=review_request,
                step=step,
                pointer=pointer,
                job=jobs.get(pointer.job_id),
                artifact=artifacts.get(pointer.logical_artifact_id),
                revision=revisions.get(pointer.revision_id),
                event=events[0] if len(events) == 1 else None,
            )
        for workflow in workflows:
            if workflow.state == "COMPLETED" and workflow.workflow_id not in results:
                raise ApiError(
                    500,
                    "PDF_DOCUMENT_REVIEW_RESULT_MISSING",
                    "PDF document review result missing",
                    "The completed PDF review has no validated result Artifact.",
                )
        return results

    @staticmethod
    def _validated_pdf_document_review_result(
        *,
        workflow: WorkflowInstanceRecord,
        workflow_id: str,
        definition_version: str,
        review_request: PdfDocumentReviewRequest,
        step: WorkflowStepRunRecord,
        pointer: WorkflowArtifactPointer,
        job: JobRecord | None,
        artifact: ArtifactRecord | None,
        revision: ArtifactRevisionRecord | None,
        event: JobEventRecord | None,
    ) -> PdfDocumentReviewRoleResult:
        try:
            contract = single_document_review_contract_for_definition(definition_version)
            manifest = (
                ArtifactManifest.model_validate(revision.manifest) if revision is not None else None
            )
            result = (
                validate_role_result(revision.result, "support", contract.result_schema)
                if revision is not None
                else None
            )
            worker_input = RoleWorkerInput.model_validate(job.request) if job is not None else None
            if result is not None:
                if not isinstance(result, PdfDocumentReviewRoleResult):
                    raise ValueError("single document review result type differs")
                validate_pdf_document_review_output_against_request(
                    result.output,
                    review_request,
                )
        except ValueError as exc:
            raise ApiError(
                500,
                "PDF_DOCUMENT_REVIEW_RESULT_INVALID",
                "PDF document review result invalid",
                "The stored PDF review result contract or manifest is invalid.",
            ) from exc
        expected_event_data: dict[str, object] = {
            "logical_artifact_id": pointer.logical_artifact_id,
            "revision_id": pointer.revision_id,
            "content_hash": pointer.content_hash,
        }
        worker_request = worker_input.request if worker_input is not None else None
        if contract.textbook_grounded:
            try:
                if not isinstance(result, PdfDocumentReviewRoleResultV5) or not isinstance(
                    worker_request, PdfDocumentReviewWorkerRequestV5
                ):
                    raise ValueError("textbook review result types differ")
                stored = load_persisted_workflow_request(workflow.initial_request)
                if not isinstance(stored, WorkflowRequest):
                    raise ValueError("stored Workflow purpose differs")
                binding = stored.document_review_textbook_evidence
                receipt = ReviewTextbookValidationReceipt.model_validate(
                    event.data.get("review_textbook_validation_receipt")
                    if event is not None
                    else None
                )
                execution_plan = workflow.runtime_context.get("execution_plan")
            except ValueError as exc:
                raise ApiError(
                    500,
                    "PDF_DOCUMENT_REVIEW_TEXTBOOK_RECEIPT_INVALID",
                    "PDF document review evidence receipt invalid",
                    "The stored textbook review receipt is invalid.",
                ) from exc
            publication = binding.publication if binding is not None else None
            if (
                publication is None
                or worker_request.textbook_evidence != binding
                or not isinstance(execution_plan, dict)
                or execution_plan.get("plan_id") != receipt.plan_id
                or execution_plan.get("plan_sha256") != receipt.plan_sha256
                or receipt.workflow_id != workflow_id
                or receipt.step_run_id != step.step_run_id
                or receipt.job_id != pointer.job_id
                or receipt.attempt != step.attempt
                or receipt.review_input_sha256 != review_request.request_sha256
                or receipt.binding_sha256 != binding.binding_sha256
                or receipt.graph_snapshot_revision_id
                != publication.graph_snapshot.graph_snapshot_revision_id
                or receipt.evidence_bundle_revision_id != publication.evidence_bundle_revision_id
                or receipt.evidence_manifest_artifact != publication.manifest_artifact
                or receipt.evidence_manifest_sha256 != publication.manifest_sha256
                or receipt.evidence_context_artifact != publication.context_artifact
                or receipt.usage_sha256 != result.output.textbook_usage.usage_sha256
                or receipt.result_artifact_id != pointer.logical_artifact_id
                or receipt.result_artifact_revision_id != pointer.revision_id
                or receipt.result_content_sha256 != pointer.content_hash
            ):
                raise ApiError(
                    500,
                    "PDF_DOCUMENT_REVIEW_TEXTBOOK_RECEIPT_INVALID",
                    "PDF document review evidence receipt invalid",
                    "The textbook evidence receipt differs from the exact review result.",
                )
            expected_event_data["review_textbook_validation_receipt"] = receipt.model_dump(
                mode="json"
            )
        expected_request_hash = (
            content_sha256(
                {
                    "protocol_version": job.protocol_version,
                    "task_type": job.task_type,
                    "request": job.request,
                }
            )
            if job is not None
            else None
        )
        if (
            job is None
            or artifact is None
            or revision is None
            or manifest is None
            or result is None
            or worker_input is None
            or event is None
            or not isinstance(worker_request, PdfDocumentReviewWorkerRequest)
            or worker_request.review_request != review_request
            or step.workflow_id != workflow_id
            or step.step_key != "review_document"
            or step.worker_role != "support"
            or step.result_schema != contract.result_schema
            or step.state != "SUCCEEDED"
            or step.platform_job_id != pointer.job_id
            or pointer.step_key != "review_document"
            or pointer.attempt != step.attempt
            or pointer.result_schema != contract.result_schema
            or job.job_id != pointer.job_id
            or job.status != "SUCCEEDED"
            or job.completed_at is None
            or job.protocol_version != contract.protocol_version
            or job.task_type != "workflow_support"
            or job.request_hash != expected_request_hash
            or job.logical_artifact_id != pointer.logical_artifact_id
            or job.revision_id != pointer.revision_id
            or job.worker_slot_id is None
            or (not contract.textbook_grounded and job.worker_slot_id != "06")
            or worker_input.protocol_version != job.protocol_version
            or worker_input.workflow_id != workflow_id
            or worker_input.step_run_id != step.step_run_id
            or worker_input.attempt != step.attempt
            or worker_input.job_id != pointer.job_id
            or worker_input.role != "support"
            or worker_input.artifact.logical_artifact_id != pointer.logical_artifact_id
            or worker_input.artifact.revision_id != pointer.revision_id
            or artifact.logical_artifact_id != pointer.logical_artifact_id
            or artifact.job_id != pointer.job_id
            or artifact.artifact_type != "workflow_support"
            or not artifact.approved
            or revision.revision_id != pointer.revision_id
            or revision.logical_artifact_id != pointer.logical_artifact_id
            or revision.job_id != pointer.job_id
            or revision.content_hash != pointer.content_hash
            or revision.content_hash != content_sha256(revision.result)
            or revision.manifest_hash != content_sha256(revision.manifest)
            or revision.content_bytes != len(canonical_json_bytes(revision.result))
            or revision.content_bytes != manifest.content_bytes
            or not revision.approved
            or manifest.job_id != pointer.job_id
            or manifest.logical_artifact_id != pointer.logical_artifact_id
            or manifest.revision_id != pointer.revision_id
            or manifest.content_hash != pointer.content_hash
            or manifest.file_name != "result.json"
            or manifest.media_type != "application/json"
            or manifest.worker_slot != job.worker_slot_id
            or event.job_id != pointer.job_id
            or event.from_state != "COMMITTING"
            or event.to_state != "SUCCEEDED"
            or event.event != "ARTIFACT_COMMITTED"
            or event.data != expected_event_data
            or result.workflow_id != workflow_id
            or result.step_run_id != step.step_run_id
            or result.job_id != pointer.job_id
            or result.artifact.logical_artifact_id != pointer.logical_artifact_id
            or result.artifact.revision_id != pointer.revision_id
            or result.artifact.file_name != "result.json"
            or result.artifact.media_type != "application/json"
        ):
            raise ApiError(
                500,
                "PDF_DOCUMENT_REVIEW_RESULT_INVALID",
                "PDF document review result invalid",
                "The stored PDF review pointer, lifecycle, or Artifact differs.",
            )
        return result

    @staticmethod
    def _paired_document_review_results(
        session: Session,
        workflows: list[WorkflowInstanceRecord],
    ) -> dict[
        str,
        PairedDocumentReviewRoleResultV4
        | PairedDocumentReviewRoleResultV3
        | PairedDocumentReviewRoleResult,
    ]:
        if not workflows:
            return {}
        workflow_by_id = {workflow.workflow_id: workflow for workflow in workflows}
        step_rows = list(
            session.scalars(
                select(WorkflowStepRunRecord)
                .where(
                    WorkflowStepRunRecord.workflow_id.in_(tuple(workflow_by_id)),
                    WorkflowStepRunRecord.step_key == "review_document",
                    WorkflowStepRunRecord.state != "SUPERSEDED",
                )
                .order_by(
                    WorkflowStepRunRecord.workflow_id,
                    WorkflowStepRunRecord.attempt.desc(),
                )
            )
        )
        step_by_workflow: dict[str, WorkflowStepRunRecord] = {}
        for step in step_rows:
            step_by_workflow.setdefault(step.workflow_id, step)
        pointers: dict[str, WorkflowArtifactPointer] = {}
        for workflow_id, step in step_by_workflow.items():
            if step.output_pointer_manifest is None:
                continue
            try:
                pointer = WorkflowArtifactPointer.model_validate(step.output_pointer_manifest)
            except ValueError as exc:
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_RESULT_INVALID",
                    "Paired document review result invalid",
                    "The stored paired result pointer is invalid.",
                ) from exc
            if (
                pointer.step_key != "review_document"
                or pointer.attempt != step.attempt
                or pointer.job_id != step.platform_job_id
                or pointer.result_schema
                not in {
                    "pdf-document-review-result@2.0",
                    "pdf-document-review-result@3.0",
                    "pdf-document-review-result@6.0",
                }
            ):
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_RESULT_INVALID",
                    "Paired document review result invalid",
                    "The stored paired result pointer differs from its Workflow step.",
                )
            pointers[workflow_id] = pointer
        revision_ids = tuple(pointer.revision_id for pointer in pointers.values())
        revisions = (
            {
                revision.revision_id: revision
                for revision in session.scalars(
                    select(ArtifactRevisionRecord).where(
                        ArtifactRevisionRecord.revision_id.in_(revision_ids)
                    )
                )
            }
            if revision_ids
            else {}
        )
        job_ids = tuple(pointer.job_id for pointer in pointers.values())
        jobs = (
            {
                job.job_id: job
                for job in session.scalars(select(JobRecord).where(JobRecord.job_id.in_(job_ids)))
            }
            if job_ids
            else {}
        )
        artifact_ids = tuple(pointer.logical_artifact_id for pointer in pointers.values())
        artifacts = (
            {
                artifact.logical_artifact_id: artifact
                for artifact in session.scalars(
                    select(ArtifactRecord).where(
                        ArtifactRecord.logical_artifact_id.in_(artifact_ids)
                    )
                )
            }
            if artifact_ids
            else {}
        )
        events_by_job: dict[str, list[JobEventRecord]] = {}
        if job_ids:
            for event in session.scalars(
                select(JobEventRecord)
                .where(
                    JobEventRecord.job_id.in_(job_ids),
                    JobEventRecord.event == "ARTIFACT_COMMITTED",
                )
                .order_by(JobEventRecord.job_id, JobEventRecord.sequence)
            ):
                events_by_job.setdefault(event.job_id, []).append(event)
        results: dict[
            str,
            PairedDocumentReviewRoleResultV4
            | PairedDocumentReviewRoleResultV3
            | PairedDocumentReviewRoleResult,
        ] = {}
        for workflow_id, pointer in pointers.items():
            step = step_by_workflow[workflow_id]
            events = events_by_job.get(pointer.job_id, [])
            review_request = QueryAdapter._paired_document_review_request(
                workflow_by_id[workflow_id]
            )
            results[workflow_id] = QueryAdapter._validated_paired_document_review_result(
                workflow=workflow_by_id[workflow_id],
                review_request=review_request,
                step=step,
                pointer=pointer,
                job=jobs.get(pointer.job_id),
                artifact=artifacts.get(pointer.logical_artifact_id),
                revision=revisions.get(pointer.revision_id),
                event=events[0] if len(events) == 1 else None,
            )
        for workflow in workflows:
            if workflow.state == "COMPLETED" and workflow.workflow_id not in results:
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_RESULT_MISSING",
                    "Paired document review result missing",
                    "The completed paired review has no validated result Artifact.",
                )
        return results

    @staticmethod
    def _validated_paired_document_review_result(
        *,
        workflow: WorkflowInstanceRecord,
        review_request: PairedDocumentReviewRequestV2 | PairedDocumentReviewRequest,
        step: WorkflowStepRunRecord,
        pointer: WorkflowArtifactPointer,
        job: JobRecord | None,
        artifact: ArtifactRecord | None,
        revision: ArtifactRevisionRecord | None,
        event: JobEventRecord | None,
    ) -> (
        PairedDocumentReviewRoleResultV4
        | PairedDocumentReviewRoleResultV3
        | PairedDocumentReviewRoleResult
    ):
        workflow_id = workflow.workflow_id
        grounded = isinstance(review_request, PairedDocumentReviewRequestV2)
        textbook = workflow.definition_version == "1.5.0"
        expected_result_schema = (
            "pdf-document-review-result@6.0"
            if textbook
            else "pdf-document-review-result@3.0"
            if grounded
            else "pdf-document-review-result@2.0"
        )
        expected_protocol = (
            "workflow-role/1.32.0"
            if textbook
            else "workflow-role/1.27.0"
            if grounded
            else "workflow-role/1.26.0"
        )
        try:
            manifest = (
                ArtifactManifest.model_validate(revision.manifest) if revision is not None else None
            )
            result = None
            if revision is not None:
                result = (
                    PairedDocumentReviewRoleResultV4.model_validate(revision.result)
                    if textbook
                    else PairedDocumentReviewRoleResultV3.model_validate(revision.result)
                    if grounded
                    else PairedDocumentReviewRoleResult.model_validate(revision.result)
                )
            worker_input = RoleWorkerInput.model_validate(job.request) if job is not None else None
            if result is not None:
                if isinstance(
                    result, (PairedDocumentReviewRoleResultV3, PairedDocumentReviewRoleResultV4)
                ):
                    validate_paired_document_review_v3_output_against_request(
                        result.output,
                        review_request,
                    )
                else:
                    validate_paired_document_review_output_against_request(
                        result.output,
                        review_request,
                    )
        except ValueError as exc:
            raise ApiError(
                500,
                "PAIRED_DOCUMENT_REVIEW_RESULT_INVALID",
                "Paired document review result invalid",
                "The stored paired result contract or manifest is invalid.",
            ) from exc
        expected_event_data: dict[str, object] = {
            "logical_artifact_id": pointer.logical_artifact_id,
            "revision_id": pointer.revision_id,
            "content_hash": pointer.content_hash,
        }
        if grounded:
            try:
                if not isinstance(review_request, PairedDocumentReviewRequestV2) or not isinstance(
                    result, PairedDocumentReviewRoleResultV3
                ):
                    raise ValueError("grounded review result types differ")
                receipt = DocumentReviewEvidenceValidationReceipt.model_validate(
                    event.data.get("document_review_evidence_validation_receipt")
                    if event is not None
                    else None
                )
                publication = review_request.evidence_plan.publication
                execution_plan = workflow.runtime_context.get("execution_plan")
                citation_set_sha256 = content_sha256(
                    {
                        "schema_version": "document-review-evidence-citation-set/1.0",
                        "citations": [
                            value.model_dump(mode="json")
                            for value in result.output.evidence_usage.citations
                        ],
                    }
                )
            except ValueError as exc:
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_EVIDENCE_RECEIPT_INVALID",
                    "Paired document review evidence receipt invalid",
                    "The stored Graph evidence validation receipt is invalid.",
                ) from exc
            if (
                receipt.workflow_id != workflow_id
                or not isinstance(execution_plan, dict)
                or execution_plan.get("plan_id") != receipt.plan_id
                or execution_plan.get("plan_sha256") != receipt.plan_sha256
                or receipt.step_run_id != step.step_run_id
                or receipt.job_id != pointer.job_id
                or receipt.attempt != step.attempt
                or receipt.review_request_sha256 != review_request.request_sha256
                or receipt.evidence_plan_sha256 != review_request.evidence_plan.plan_sha256
                or receipt.retrieval_request_id != publication.retrieval_request_id
                or receipt.graph_snapshot_revision_id
                != publication.graph_snapshot.graph_snapshot_revision_id
                or receipt.evidence_bundle_id != publication.evidence_bundle_id
                or receipt.evidence_bundle_revision_id != publication.evidence_bundle_revision_id
                or receipt.evidence_manifest_artifact != publication.manifest_artifact
                or receipt.evidence_manifest_sha256 != publication.manifest_sha256
                or receipt.evidence_context_artifact != publication.context_artifact
                or receipt.result_artifact_id != pointer.logical_artifact_id
                or receipt.result_artifact_revision_id != pointer.revision_id
                or receipt.result_content_sha256 != pointer.content_hash
                or receipt.citation_set_sha256 != citation_set_sha256
            ):
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_EVIDENCE_RECEIPT_INVALID",
                    "Paired document review evidence receipt invalid",
                    "The Graph evidence receipt differs from the exact result Artifact.",
                )
            expected_event_data["document_review_evidence_validation_receipt"] = receipt.model_dump(
                mode="json"
            )
        binding = None
        if textbook:
            try:
                if not isinstance(result, PairedDocumentReviewRoleResultV4):
                    raise ValueError("paired textbook result type differs")
                stored = load_persisted_workflow_request(workflow.initial_request)
                if not isinstance(stored, WorkflowRequest):
                    raise ValueError("stored Workflow purpose differs")
                binding = stored.document_review_textbook_evidence
                textbook_receipt = ReviewTextbookValidationReceipt.model_validate(
                    event.data.get("review_textbook_validation_receipt")
                    if event is not None
                    else None
                )
                execution_plan = workflow.runtime_context.get("execution_plan")
            except ValueError as exc:
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_TEXTBOOK_RECEIPT_INVALID",
                    "Paired review textbook receipt invalid",
                    "The stored textbook receipt is invalid.",
                ) from exc
            textbook_publication = binding.publication if binding is not None else None
            if (
                binding is None
                or textbook_publication is None
                or not isinstance(execution_plan, dict)
                or execution_plan.get("plan_id") != textbook_receipt.plan_id
                or execution_plan.get("plan_sha256") != textbook_receipt.plan_sha256
                or textbook_receipt.workflow_id != workflow_id
                or textbook_receipt.step_run_id != step.step_run_id
                or textbook_receipt.job_id != pointer.job_id
                or textbook_receipt.attempt != step.attempt
                or textbook_receipt.review_input_sha256 != review_request.request_sha256
                or textbook_receipt.binding_sha256 != binding.binding_sha256
                or textbook_receipt.graph_snapshot_revision_id
                != textbook_publication.graph_snapshot.graph_snapshot_revision_id
                or textbook_receipt.evidence_bundle_revision_id
                != textbook_publication.evidence_bundle_revision_id
                or textbook_receipt.evidence_manifest_artifact
                != textbook_publication.manifest_artifact
                or textbook_receipt.evidence_manifest_sha256 != textbook_publication.manifest_sha256
                or textbook_receipt.evidence_context_artifact
                != textbook_publication.context_artifact
                or textbook_receipt.usage_sha256 != result.output.textbook_usage.usage_sha256
                or textbook_receipt.result_artifact_id != pointer.logical_artifact_id
                or textbook_receipt.result_artifact_revision_id != pointer.revision_id
                or textbook_receipt.result_content_sha256 != pointer.content_hash
            ):
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_TEXTBOOK_RECEIPT_INVALID",
                    "Paired review textbook receipt invalid",
                    "The textbook receipt differs from the exact review result.",
                )
            expected_event_data["review_textbook_validation_receipt"] = textbook_receipt.model_dump(
                mode="json"
            )
        worker_request = worker_input.request if worker_input is not None else None
        expected_request_hash = (
            content_sha256(
                {
                    "protocol_version": job.protocol_version,
                    "task_type": job.task_type,
                    "request": job.request,
                }
            )
            if job is not None
            else None
        )
        if (
            job is None
            or artifact is None
            or revision is None
            or manifest is None
            or result is None
            or worker_input is None
            or event is None
            or not isinstance(
                worker_request,
                (
                    PairedDocumentReviewWorkerRequestV3
                    if textbook
                    else PairedDocumentReviewWorkerRequestV2
                    if grounded
                    else PairedDocumentReviewWorkerRequest
                ),
            )
            or worker_request.review_request != review_request
            or (
                textbook
                and (
                    not isinstance(worker_request, PairedDocumentReviewWorkerRequestV3)
                    or worker_request.textbook_evidence != binding
                )
            )
            or step.workflow_id != workflow_id
            or step.step_key != "review_document"
            or step.worker_role != "support"
            or step.result_schema != expected_result_schema
            or step.state != "SUCCEEDED"
            or step.platform_job_id != pointer.job_id
            or pointer.step_key != "review_document"
            or pointer.attempt != step.attempt
            or pointer.result_schema != expected_result_schema
            or job.job_id != pointer.job_id
            or job.status != "SUCCEEDED"
            or job.completed_at is None
            or job.protocol_version != expected_protocol
            or job.task_type != "workflow_support"
            or job.request_hash != expected_request_hash
            or job.logical_artifact_id != pointer.logical_artifact_id
            or job.revision_id != pointer.revision_id
            or job.worker_slot_id != "06"
            or worker_input.protocol_version != job.protocol_version
            or worker_input.workflow_id != workflow_id
            or worker_input.step_run_id != step.step_run_id
            or worker_input.attempt != step.attempt
            or worker_input.job_id != pointer.job_id
            or worker_input.role != "support"
            or worker_input.artifact.logical_artifact_id != pointer.logical_artifact_id
            or worker_input.artifact.revision_id != pointer.revision_id
            or artifact.logical_artifact_id != pointer.logical_artifact_id
            or artifact.job_id != pointer.job_id
            or artifact.artifact_type != "workflow_support"
            or not artifact.approved
            or revision.revision_id != pointer.revision_id
            or revision.logical_artifact_id != pointer.logical_artifact_id
            or revision.job_id != pointer.job_id
            or revision.content_hash != pointer.content_hash
            or revision.content_hash != content_sha256(revision.result)
            or revision.manifest_hash != content_sha256(revision.manifest)
            or revision.content_bytes != len(canonical_json_bytes(revision.result))
            or revision.content_bytes != manifest.content_bytes
            or not revision.approved
            or manifest.job_id != pointer.job_id
            or manifest.logical_artifact_id != pointer.logical_artifact_id
            or manifest.revision_id != pointer.revision_id
            or manifest.content_hash != pointer.content_hash
            or manifest.file_name != "result.json"
            or manifest.media_type != "application/json"
            or manifest.worker_slot != "06"
            or event.job_id != pointer.job_id
            or event.from_state != "COMMITTING"
            or event.to_state != "SUCCEEDED"
            or event.event != "ARTIFACT_COMMITTED"
            or event.data != expected_event_data
            or result.workflow_id != workflow_id
            or result.step_run_id != step.step_run_id
            or result.job_id != pointer.job_id
            or result.artifact.logical_artifact_id != pointer.logical_artifact_id
            or result.artifact.revision_id != pointer.revision_id
            or result.artifact.file_name != "result.json"
            or result.artifact.media_type != "application/json"
        ):
            raise ApiError(
                500,
                "PAIRED_DOCUMENT_REVIEW_RESULT_INVALID",
                "Paired document review result invalid",
                "The stored paired review pointer, lifecycle, or Artifact differs.",
            )
        return result

    @staticmethod
    def _pdf_document_review(
        workflow: WorkflowInstanceRecord,
        result: PdfDocumentReviewRoleResult | None,
        source: PdfDocumentReviewUploadIntentRecord | None = None,
    ) -> PdfDocumentReviewView:
        request = QueryAdapter._pdf_document_review_request(workflow)
        state_by_workflow: dict[str, Literal["SUBMITTED", "REVIEWING", "COMPLETED", "FAILED"]] = {
            "REQUESTED": "SUBMITTED",
            "RUNNING": "REVIEWING",
            "COMPLETED": "COMPLETED",
            "FAILED": "FAILED",
            "CANCELLED": "FAILED",
        }
        try:
            state = state_by_workflow[workflow.state]
        except KeyError as exc:
            raise ApiError(
                500,
                "PDF_DOCUMENT_REVIEW_STATE_INVALID",
                "PDF document review state invalid",
                "The PDF review Workflow entered an unsupported state.",
            ) from exc
        exposed_result = result.output if state == "COMPLETED" and result is not None else None
        result_artifact = (
            PdfDocumentReviewResultArtifactView(
                artifact_id=result.artifact.logical_artifact_id,
                artifact_revision_id=result.artifact.revision_id,
                sha256=content_sha256(result.model_dump(mode="json")),
            )
            if state == "COMPLETED" and result is not None
            else None
        )
        failure_code = workflow.failure_code or "WORKFLOW_CANCELLED" if state == "FAILED" else None
        return PdfDocumentReviewView(
            workflow_id=workflow.workflow_id,
            state=state,
            document_id=request.document.document_id,
            document_revision_id=request.document.document_revision_id,
            original_filename=(
                source.original_filename
                if source is not None
                else request.document.original_filename
            ),
            source_format=(
                cast(Literal["PDF", "HWP", "HWPX"], source.source_format)
                if source is not None
                else "PDF"
            ),
            source_pdf_sha256=request.document.source_pdf.sha256,
            page_count=request.document.page_count,
            pages=tuple(
                PdfDocumentReviewPageView(
                    page_number=page.page_number,
                    width_px=page.width_px,
                    height_px=page.height_px,
                    rotation_degrees=page.rotation_degrees,
                    image_sha256=page.page_image.sha256,
                    image_content_length=page.page_image.content_length,
                    image_url=(
                        f"/api/v1/pdf-document-reviews/{workflow.workflow_id}/pages/"
                        f"{page.page_number}/image"
                    ),
                )
                for page in request.document.pages
            ),
            preset_key=request.preset.preset_key,
            preset_display_name=request.preset.display_name,
            additional_guidance_sha256=request.additional_guidance_sha256,
            result_artifact=result_artifact,
            result=exposed_result,
            failure_code=failure_code,
            created_at=workflow.created_at,
            updated_at=workflow.updated_at,
            resource_version=workflow.lock_version,
        )

    @staticmethod
    def _paired_document_review(
        workflow: WorkflowInstanceRecord,
        result: (
            PairedDocumentReviewRoleResultV4
            | PairedDocumentReviewRoleResultV3
            | PairedDocumentReviewRoleResult
            | None
        ),
        members: list[DocumentReviewSetMemberRecord],
    ) -> PairedDocumentReviewView:
        request = QueryAdapter._paired_document_review_request(workflow)
        member_by_role = {member.document_role: member for member in members}
        if set(member_by_role) != {"QUESTION", "SOLUTION"}:
            raise ApiError(
                500,
                "PAIRED_DOCUMENT_REVIEW_SET_INVALID",
                "Paired document review set invalid",
                "The paired Workflow does not have exactly two role-addressed source members.",
            )
        state_by_workflow: dict[str, Literal["SUBMITTED", "REVIEWING", "COMPLETED", "FAILED"]] = {
            "REQUESTED": "SUBMITTED",
            "RUNNING": "REVIEWING",
            "COMPLETED": "COMPLETED",
            "FAILED": "FAILED",
            "CANCELLED": "FAILED",
        }
        try:
            state = state_by_workflow[workflow.state]
        except KeyError as exc:
            raise ApiError(
                500,
                "PAIRED_DOCUMENT_REVIEW_STATE_INVALID",
                "Paired document review state invalid",
                "The paired review Workflow entered an unsupported state.",
            ) from exc
        exposed_result = result.output if state == "COMPLETED" and result is not None else None
        result_artifact = (
            PdfDocumentReviewResultArtifactView(
                artifact_id=result.artifact.logical_artifact_id,
                artifact_revision_id=result.artifact.revision_id,
                sha256=content_sha256(result.model_dump(mode="json")),
            )
            if state == "COMPLETED" and result is not None
            else None
        )
        failure_code = workflow.failure_code or "WORKFLOW_CANCELLED" if state == "FAILED" else None
        documents: list[PairedDocumentReviewDocumentView] = []
        for review_document in request.documents:
            document = review_document.document
            member = member_by_role[review_document.role]
            if (
                member.document_id != document.document_id
                or member.document_revision_id != document.document_revision_id
                or member.source_pdf_sha256 != document.source_pdf.sha256
                or member.state != "COMMITTED"
            ):
                raise ApiError(
                    500,
                    "PAIRED_DOCUMENT_REVIEW_SET_INVALID",
                    "Paired document review set invalid",
                    "A stored source member differs from the pinned Workflow request.",
                )
            documents.append(
                PairedDocumentReviewDocumentView(
                    role=review_document.role,
                    document_id=document.document_id,
                    document_revision_id=document.document_revision_id,
                    original_filename=member.original_filename,
                    source_format=cast(
                        Literal["PDF", "HWP", "HWPX"],
                        member.source_format,
                    ),
                    source_pdf_sha256=document.source_pdf.sha256,
                    page_count=document.page_count,
                    pages=tuple(
                        PairedDocumentReviewPageView(
                            document_role=review_document.role,
                            page_number=page.page_number,
                            width_px=page.width_px,
                            height_px=page.height_px,
                            rotation_degrees=page.rotation_degrees,
                            image_sha256=page.page_image.sha256,
                            image_content_length=page.page_image.content_length,
                            image_url=(
                                f"/api/v1/pdf-document-reviews/{workflow.workflow_id}/documents/"
                                f"{review_document.role}/pages/{page.page_number}/image"
                            ),
                        )
                        for page in document.pages
                    ),
                )
            )
        return PairedDocumentReviewView(
            workflow_id=workflow.workflow_id,
            state=state,
            documents=(documents[0], documents[1]),
            preset_key=request.preset.preset_key,
            preset_display_name=request.preset.display_name,
            additional_guidance_sha256=request.additional_guidance_sha256,
            result_artifact=result_artifact,
            result=exposed_result,
            failure_code=failure_code,
            created_at=workflow.created_at,
            updated_at=workflow.updated_at,
            resource_version=workflow.lock_version,
        )

    def workflow(self, workflow_id: str) -> WorkflowView:
        with self.sessions() as session:
            row = session.execute(
                select(WorkflowInstanceRecord, ResolvedExecutionPlanRecord)
                .outerjoin(
                    ResolvedExecutionPlanRecord,
                    ResolvedExecutionPlanRecord.workflow_id == WorkflowInstanceRecord.workflow_id,
                )
                .where(WorkflowInstanceRecord.workflow_id == workflow_id)
            ).one_or_none()
            if row is None:
                self._not_found("WORKFLOW_NOT_FOUND")
            return self._workflow(row[0], row[1])

    def workflow_steps(self, workflow_id: str) -> tuple[WorkflowStepView, ...]:
        with self.sessions() as session:
            self._require(session, WorkflowInstanceRecord, workflow_id, "WORKFLOW_NOT_FOUND")
            rows = session.scalars(
                select(WorkflowStepRunRecord)
                .where(WorkflowStepRunRecord.workflow_id == workflow_id)
                .order_by(WorkflowStepRunRecord.attempt, WorkflowStepRunRecord.step_run_id)
            )
            return tuple(self._workflow_step(row) for row in rows)

    def workflow_events(self, workflow_id: str) -> tuple[EventView, ...]:
        with self.sessions() as session:
            self._require(session, WorkflowInstanceRecord, workflow_id, "WORKFLOW_NOT_FOUND")
            rows = session.scalars(
                select(WorkflowEventRecord)
                .where(WorkflowEventRecord.workflow_id == workflow_id)
                .order_by(WorkflowEventRecord.sequence)
            )
            return tuple(
                self._event(
                    "workflow",
                    row.workflow_id,
                    row.event_id,
                    row.event_type,
                    row.prior_state,
                    row.new_state,
                    row.actor_id,
                    row.created_at,
                )
                for row in rows
            )

    def list_items(
        self, *, limit: int, cursor: str | None, state: str | None = None
    ) -> PageResult[ItemView]:
        with self.sessions() as session:
            statement = select(ItemRecord)
            if state:
                statement = statement.where(ItemRecord.lifecycle_state == state)
            rows, next_cursor, more = self._page(
                session,
                statement,
                ItemRecord.created_at,
                ItemRecord.item_id,
                "item",
                limit,
                cursor,
            )
            revisions = self._current_item_revisions(session, rows)
            approval_events = self._approval_events(
                session,
                tuple(row.item_id for row in rows),
            )
            return PageResult(
                tuple(
                    self._item(
                        row,
                        revisions.get(str(row.current_revision_id)),
                        approval_events,
                    )
                    for row in rows
                ),
                next_cursor,
                more,
            )

    def item(self, item_id: str) -> ItemView:
        with self.sessions() as session:
            row = self._require(session, ItemRecord, item_id, "ITEM_NOT_FOUND")
            revision = (
                session.get(ItemRevisionRecord, row.current_revision_id)
                if row.current_revision_id is not None
                else None
            )
            events = self._approval_events(session, (row.item_id,))
            return self._item(row, revision, events)

    def item_revisions(self, item_id: str) -> tuple[ItemRevisionView, ...]:
        with self.sessions() as session:
            self._require(session, ItemRecord, item_id, "ITEM_NOT_FOUND")
            rows = tuple(
                session.scalars(
                    select(ItemRevisionRecord)
                    .where(ItemRevisionRecord.item_id == item_id)
                    .order_by(ItemRevisionRecord.revision_number)
                )
            )
            events = self._approval_events(session, (item_id,))
            return tuple(self._revision(row, events.get(row.item_revision_id)) for row in rows)

    def item_revision_views(
        self, session: Session, rows: tuple[ItemRevisionRecord, ...]
    ) -> dict[str, ItemRevisionView]:
        """Public batch projection; all consumers share the official approval receipt rule."""
        events = self._approval_events(session, tuple(sorted({row.item_id for row in rows})))
        return {
            row.item_revision_id: self._revision(row, events.get(row.item_revision_id))
            for row in rows
        }

    def revision(self, revision_id: str) -> ItemRevisionView:
        with self.sessions() as session:
            row = self._require(session, ItemRevisionRecord, revision_id, "ITEM_REVISION_NOT_FOUND")
            events = self._approval_events(session, (row.item_id,))
            return self._revision(row, events.get(revision_id))

    def require_variation_targets(self, targets: tuple[ItemVariationTarget, ...]) -> None:
        """Validate the bounded Item read projection in one query, not N full previews."""
        with self.sessions() as session:
            rows = session.execute(
                select(
                    ItemRevisionRecord.item_revision_id,
                    ItemRevisionRecord.item_id,
                    ItemRevisionRecord.manifest_sha256,
                )
                .join(ItemRecord, ItemRecord.item_id == ItemRevisionRecord.item_id)
                .join(
                    ItemComponentRecord,
                    and_(
                        ItemComponentRecord.item_revision_id == ItemRevisionRecord.item_revision_id,
                        ItemComponentRecord.component_type == "ITEM_CONTENT",
                        ItemComponentRecord.ordinal == 0,
                        ItemComponentRecord.media_type == "application/json",
                    ),
                )
                .where(
                    ItemRevisionRecord.item_revision_id.in_(
                        [target.item_revision_id for target in targets]
                    ),
                    ItemRecord.lifecycle_state.not_in(("RETIRED", "DELETED_SOFT")),
                    or_(
                        ItemRevisionRecord.revision_state.in_(("APPROVED", "SUPERSEDED")),
                        and_(
                            ItemRevisionRecord.revision_state == "IN_REVIEW",
                            ItemRevisionRecord.workflow_definition_version == "1.16.0",
                        ),
                    ),
                )
            )
            accessible = {(revision, item, sha) for revision, item, sha in rows}
        if any(
            (target.item_revision_id, target.item_id, target.item_manifest_sha256) not in accessible
            for target in targets
        ):
            raise ApiError(
                409,
                "ITEM_VARIATION_TARGET_UNAVAILABLE",
                "Variation target unavailable",
                "One or more references do not resolve to the selected registered Item revisions.",
            )

    def components(self, revision_id: str) -> tuple[ItemComponentView, ...]:
        with self.sessions() as session:
            self._require(session, ItemRevisionRecord, revision_id, "ITEM_REVISION_NOT_FOUND")
            rows = session.scalars(
                select(ItemComponentRecord)
                .where(ItemComponentRecord.item_revision_id == revision_id)
                .order_by(ItemComponentRecord.component_type, ItemComponentRecord.ordinal)
            )
            return tuple(self._component(row) for row in rows)

    def relationships(self, item_id: str) -> tuple[ItemRelationshipView, ...]:
        with self.sessions() as session:
            self._require(session, ItemRecord, item_id, "ITEM_NOT_FOUND")
            rows = session.scalars(
                select(ItemRelationshipRecord)
                .where(
                    or_(
                        ItemRelationshipRecord.source_item_id == item_id,
                        ItemRelationshipRecord.target_item_id == item_id,
                    )
                )
                .order_by(ItemRelationshipRecord.created_at)
            )
            return tuple(
                ItemRelationshipView.model_validate(row, from_attributes=True) for row in rows
            )

    def list_deliverables(self) -> tuple[DeliverableView, ...]:
        with self.sessions() as session:
            rows = session.execute(
                select(DeliverableRecord, DeliverableRevisionRecord)
                .outerjoin(
                    DeliverableRevisionRecord,
                    and_(
                        DeliverableRevisionRecord.deliverable_id
                        == DeliverableRecord.deliverable_id,
                        DeliverableRevisionRecord.revision_number == 1,
                    ),
                )
                .order_by(DeliverableRecord.created_at.desc())
                .limit(200)
            )
            return tuple(self._deliverable(row, revision) for row, revision in rows)

    def deliverable(self, deliverable_id: str) -> DeliverableView:
        with self.sessions() as session:
            row = session.execute(
                select(DeliverableRecord, DeliverableRevisionRecord)
                .outerjoin(
                    DeliverableRevisionRecord,
                    DeliverableRevisionRecord.deliverable_id == DeliverableRecord.deliverable_id,
                )
                .where(DeliverableRecord.deliverable_id == deliverable_id)
                .order_by(DeliverableRevisionRecord.revision_number.desc())
                .limit(1)
            ).one_or_none()
            if row is None:
                self._not_found("DELIVERABLE_NOT_FOUND")
            return self._deliverable(row[0], row[1])

    def list_usage_plans(self) -> tuple[UsagePlanView, ...]:
        with self.sessions() as session:
            return tuple(
                self._usage_plan(row)
                for row in session.scalars(
                    select(UsagePlanRecord).order_by(UsagePlanRecord.created_at.desc()).limit(200)
                )
            )

    def usage_plan(self, plan_id: str) -> UsagePlanView:
        with self.sessions() as session:
            return self._usage_plan(
                self._require(session, UsagePlanRecord, plan_id, "USAGE_PLAN_NOT_FOUND")
            )

    def list_usage_records(self, *, item_id: str | None = None) -> tuple[UsageRecordView, ...]:
        with self.sessions() as session:
            statement = select(UsageRecord).order_by(UsageRecord.recorded_at.desc()).limit(200)
            if item_id:
                statement = statement.where(UsageRecord.item_id == item_id)
            return tuple(self._usage_record(row) for row in session.scalars(statement))

    def usage_record(self, record_id: str) -> UsageRecordView:
        with self.sessions() as session:
            return self._usage_record(
                self._require(session, UsageRecord, record_id, "USAGE_RECORD_NOT_FOUND")
            )

    def events(self, *, limit: int) -> tuple[EventView, ...]:
        projected: list[tuple[int, EventView]] = []
        with self.sessions() as session:
            sources: tuple[tuple[int, str, Any, Any, Any], ...] = (
                (0, "workflow", WorkflowEventRecord, WorkflowEventRecord.workflow_id, None),
                (1, "item", ItemEventRecord, ItemEventRecord.item_id, None),
                (
                    2,
                    "content_intake",
                    ContentIntakeEventRecord,
                    ContentIntakeEventRecord.intake_batch_id,
                    None,
                ),
                (
                    3,
                    "content_pack",
                    ContentPackEventRecord,
                    ContentPackEventRecord.content_pack_release_id,
                    None,
                ),
                (4, "operator", OperatorEventRecord, OperatorEventRecord.operator_id, None),
                (
                    5,
                    "deliverable",
                    DeliverableEventRecord,
                    DeliverableEventRecord.deliverable_id,
                    None,
                ),
            )
            for priority, aggregate_type, model, aggregate_column, _ in sources:
                rows = session.scalars(select(model).order_by(model.created_at.desc()).limit(limit))
                for row in rows:
                    projected.append(
                        (
                            priority,
                            self._event(
                                aggregate_type,
                                getattr(row, aggregate_column.key),
                                getattr(row, "event_id", getattr(row, "operator_event_id", "")),
                                row.event_type,
                                getattr(row, "prior_state", None),
                                getattr(row, "new_state", None),
                                row.actor_id,
                                row.created_at,
                            ),
                        )
                    )
        projected.sort(key=lambda pair: (pair[1].created_at, pair[0], pair[1].event_id))
        return tuple(view for _, view in projected[-limit:])

    def _assessment_learning_aggregates(
        self,
        session: Session,
        batch_ids: tuple[str, ...],
    ) -> tuple[dict[tuple[str, str], _AssessmentLearningExamAggregate], str | None]:
        if not batch_ids:
            return {}, self._current_graph_snapshot_revision_id(session)

        aggregates: dict[tuple[str, str], _AssessmentLearningExamAggregate] = {}
        source_rows = session.execute(
            select(
                LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id,
                LegacyItemExtractionBatchWorkUnitRecord.assessment_source_bundle_revision_id,
                AssessmentSourceBundleRevisionRecord,
                AssessmentOccurrenceRevisionRecord,
                AssessmentLayoutObservationRecord,
            )
            .join(
                AssessmentSourceBundleRevisionRecord,
                and_(
                    AssessmentSourceBundleRevisionRecord.assessment_source_bundle_revision_id
                    == LegacyItemExtractionBatchWorkUnitRecord.assessment_source_bundle_revision_id,
                    AssessmentSourceBundleRevisionRecord.assessment_source_bundle_id
                    == LegacyItemExtractionBatchWorkUnitRecord.assessment_source_bundle_id,
                    AssessmentSourceBundleRevisionRecord.bundle_manifest_sha256
                    == LegacyItemExtractionBatchWorkUnitRecord.bundle_manifest_sha256,
                ),
            )
            .join(
                AssessmentOccurrenceRevisionRecord,
                and_(
                    AssessmentOccurrenceRevisionRecord.assessment_occurrence_revision_id
                    == AssessmentSourceBundleRevisionRecord.assessment_occurrence_revision_id,
                    AssessmentOccurrenceRevisionRecord.assessment_occurrence_id
                    == AssessmentSourceBundleRevisionRecord.assessment_occurrence_id,
                    AssessmentOccurrenceRevisionRecord.revision_sha256
                    == AssessmentSourceBundleRevisionRecord.occurrence_revision_sha256,
                ),
            )
            .join(
                AssessmentLayoutObservationRecord,
                and_(
                    AssessmentLayoutObservationRecord.assessment_source_bundle_revision_id
                    == AssessmentSourceBundleRevisionRecord.assessment_source_bundle_revision_id,
                    AssessmentLayoutObservationRecord.assessment_source_bundle_id
                    == AssessmentSourceBundleRevisionRecord.assessment_source_bundle_id,
                    AssessmentLayoutObservationRecord.bundle_manifest_sha256
                    == AssessmentSourceBundleRevisionRecord.bundle_manifest_sha256,
                ),
            )
            .where(LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id.in_(batch_ids))
            .distinct()
        )
        for batch_id, bundle_revision_id, _bundle, occurrence, layout in source_rows:
            key = (batch_id, bundle_revision_id)
            aggregate = aggregates.get(key)
            if aggregate is None:
                aggregate = _AssessmentLearningExamAggregate(
                    batch_id=batch_id,
                    bundle_revision_id=bundle_revision_id,
                    occurrence=occurrence,
                )
                aggregates[key] = aggregate
            elif (
                aggregate.occurrence.assessment_occurrence_revision_id
                != occurrence.assessment_occurrence_revision_id
            ):
                self._assessment_learning_projection_invalid()
            aggregate.layout_ids.add(layout.assessment_layout_observation_id)
            aggregate.expected_item_counts.add(layout.expected_item_count)

        state_rows = session.execute(
            select(
                LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id,
                LegacyItemExtractionBatchWorkUnitRecord.assessment_source_bundle_revision_id,
                LegacyItemExtractionBatchWorkUnitRecord.state,
                func.count(),
                func.max(LegacyItemExtractionBatchWorkUnitRecord.updated_at),
            )
            .where(LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id.in_(batch_ids))
            .group_by(
                LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id,
                LegacyItemExtractionBatchWorkUnitRecord.assessment_source_bundle_revision_id,
                LegacyItemExtractionBatchWorkUnitRecord.state,
            )
        )
        for batch_id, bundle_revision_id, state, count, updated_at in state_rows:
            aggregate = aggregates.get((batch_id, bundle_revision_id))
            if aggregate is None or state in aggregate.work_unit_states:
                self._assessment_learning_projection_invalid()
            aggregate.work_unit_states[state] = int(count)
            if aggregate.progress_updated_at is None or updated_at > aggregate.progress_updated_at:
                aggregate.progress_updated_at = updated_at

        for aggregate in aggregates.values():
            # Layout observations are immutable evidence, so repeated observations for
            # one pinned bundle are valid. Their expected Item cardinality must agree.
            if not aggregate.layout_ids or len(aggregate.expected_item_counts) != 1:
                self._assessment_learning_projection_invalid()

        registration_key = (
            literal("legacy-item-promotion:")
            + LegacyItemExtractionDecisionRecord.acceptance_id
            + literal(":")
            + LegacyItemExtractionDecisionRecord.item_proposal_id
        )
        item_rows = session.execute(
            select(
                LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id,
                LegacyItemExtractionBatchWorkUnitRecord.assessment_source_bundle_revision_id,
                LegacyItemExtractionDecisionRecord.acceptance_id,
                LegacyItemExtractionDecisionRecord.item_proposal_id,
                ItemRevisionRecord.item_revision_id,
                ItemRevisionRecord.created_at,
            )
            .join(
                LegacyItemExtractionDecisionRecord,
                LegacyItemExtractionDecisionRecord.acceptance_id
                == LegacyItemExtractionBatchWorkUnitRecord.acceptance_id,
            )
            .outerjoin(ItemRevisionRecord, ItemRevisionRecord.registration_key == registration_key)
            .where(
                LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id.in_(batch_ids),
                LegacyItemExtractionDecisionRecord.decision.in_(("ACCEPT", "CORRECT_AND_ACCEPT")),
            )
        )
        item_owner: dict[str, _AssessmentLearningExamAggregate] = {}
        for (
            batch_id,
            bundle_revision_id,
            acceptance_id,
            proposal_id,
            item_revision_id,
            item_created_at,
        ) in item_rows:
            aggregate = aggregates.get((batch_id, bundle_revision_id))
            if aggregate is None:
                self._assessment_learning_projection_invalid()
            item_key = f"{acceptance_id}:{proposal_id}"
            if item_key in aggregate.accepted_item_keys:
                self._assessment_learning_projection_invalid()
            aggregate.accepted_item_keys.add(item_key)
            if item_revision_id is None:
                continue
            prior = item_owner.setdefault(item_revision_id, aggregate)
            if prior is not aggregate:
                self._assessment_learning_projection_invalid()
            aggregate.promoted_item_revision_ids.add(item_revision_id)
            if item_created_at is not None and (
                aggregate.progress_updated_at is None
                or item_created_at > aggregate.progress_updated_at
            ):
                aggregate.progress_updated_at = item_created_at

        promoted_ids = tuple(item_owner)
        latest_analysis: dict[str, tuple[datetime, str, str]] = {}
        if promoted_ids:
            analysis_rows = session.execute(
                select(
                    KnowledgeAnalysisRunRecord.item_revision_id,
                    KnowledgeAnalysisRunRecord.analysis_run_id,
                    KnowledgeAnalysisRunRecord.state,
                    KnowledgeAnalysisRunRecord.created_at,
                ).where(
                    KnowledgeAnalysisRunRecord.source_kind == "APPROVED_ITEM_REVISION",
                    KnowledgeAnalysisRunRecord.item_revision_id.in_(promoted_ids),
                )
            )
            for item_revision_id, analysis_run_id, state, created_at in analysis_rows:
                if item_revision_id is None:
                    self._assessment_learning_projection_invalid()
                aggregate = item_owner[item_revision_id]
                if state == "ACCEPTED":
                    aggregate.analysis_accepted_item_revision_ids.add(item_revision_id)
                candidate = (created_at, analysis_run_id, state)
                current = latest_analysis.get(item_revision_id)
                if current is None or candidate[:2] > current[:2]:
                    latest_analysis[item_revision_id] = candidate
                if (
                    aggregate.progress_updated_at is None
                    or created_at > aggregate.progress_updated_at
                ):
                    aggregate.progress_updated_at = created_at

        active_states = {
            "REQUESTED",
            "RESOLVED",
            "QUEUED",
            "RUNNING",
            "VALIDATING",
            "NEEDS_REVIEW",
        }
        failed_states = {"REJECTED", "FAILED", "CANCELLED"}
        for item_revision_id, (_created_at, _analysis_run_id, state) in latest_analysis.items():
            aggregate = item_owner[item_revision_id]
            if item_revision_id in aggregate.analysis_accepted_item_revision_ids:
                continue
            if state in active_states:
                aggregate.analysis_active_item_revision_ids.add(item_revision_id)
            elif state in failed_states:
                aggregate.analysis_failed_item_revision_ids.add(item_revision_id)
            else:
                self._assessment_learning_projection_invalid()

        graph_snapshot_revision_id = self._current_graph_snapshot_revision_id(session)
        if graph_snapshot_revision_id is not None and promoted_ids:
            graph_rows = session.execute(
                select(
                    KnowledgeAnalysisRunRecord.item_revision_id,
                    KnowledgeAnalysisRunRecord.state,
                )
                .join(
                    KnowledgeSnapshotAnalysisRecord,
                    KnowledgeSnapshotAnalysisRecord.analysis_run_id
                    == KnowledgeAnalysisRunRecord.analysis_run_id,
                )
                .where(
                    KnowledgeSnapshotAnalysisRecord.graph_snapshot_revision_id
                    == graph_snapshot_revision_id,
                    KnowledgeAnalysisRunRecord.source_kind == "APPROVED_ITEM_REVISION",
                    KnowledgeAnalysisRunRecord.item_revision_id.in_(promoted_ids),
                )
            )
            for item_revision_id, state in graph_rows:
                if item_revision_id is None or state != "ACCEPTED":
                    self._assessment_learning_projection_invalid()
                aggregate = item_owner[item_revision_id]
                aggregate.graph_item_revision_ids.add(item_revision_id)
                if item_revision_id not in aggregate.analysis_accepted_item_revision_ids:
                    self._assessment_learning_projection_invalid()

        return aggregates, graph_snapshot_revision_id

    @staticmethod
    def _current_graph_snapshot_revision_id(session: Session) -> str | None:
        corpus = session.scalar(
            select(KnowledgeCorpusRecord).where(
                KnowledgeCorpusRecord.corpus_key == INTEGRATED_SCIENCE_TEXTBOOK_CORPUS_KEY
            )
        )
        if corpus is None or corpus.lifecycle_state != "ACTIVE":
            return None
        return corpus.current_graph_snapshot_revision_id

    def _assessment_learning_batch(
        self,
        row: LegacyItemExtractionBatchRecord,
        exams: list[_AssessmentLearningExamAggregate],
        graph_snapshot_revision_id: str | None,
    ) -> AssessmentLearningBatchView:
        if not exams:
            self._assessment_learning_projection_invalid()
        work_unit_states = self._merge_work_unit_states(exams)
        item_counts = self._merge_item_counts(exams)
        expected_count = sum(self._expected_item_count(exam) for exam in exams)
        if item_counts.expected != expected_count:
            self._assessment_learning_projection_invalid()
        progress_updated_at = max(
            (exam.progress_updated_at for exam in exams if exam.progress_updated_at is not None),
            default=row.updated_at,
        )
        return AssessmentLearningBatchView(
            extraction_batch_id=row.extraction_batch_id,
            inventory_id=row.inventory_id,
            inventory_sha256=row.inventory_sha256,
            state=cast(
                Literal[
                    "QUEUED",
                    "RUNNING",
                    "AWAITING_REVIEW",
                    "SUCCEEDED",
                    "COMPLETED_WITH_GAPS",
                    "CANCELLED",
                ],
                row.state,
            ),
            exam_count=len(exams),
            total_work_unit_count=row.total_work_unit_count,
            image_required_work_unit_count=row.total_work_unit_count,
            work_units=work_unit_states,
            items=item_counts,
            current_graph_snapshot_revision_id=graph_snapshot_revision_id,
            resource_version=row.resource_version,
            created_at=row.created_at,
            started_at=row.started_at,
            completed_at=row.completed_at,
            updated_at=max(row.updated_at, progress_updated_at),
        )

    def _assessment_learning_exam(
        self, aggregate: _AssessmentLearningExamAggregate
    ) -> AssessmentLearningExamView:
        occurrence = aggregate.occurrence
        if (
            occurrence.administration_month is None
            or occurrence.target_school_level is None
            or occurrence.target_grade is None
        ):
            self._assessment_learning_projection_invalid()
        work_units = self._work_unit_counts(aggregate.work_unit_states)
        return AssessmentLearningExamView(
            extraction_batch_id=aggregate.batch_id,
            assessment_occurrence_id=occurrence.assessment_occurrence_id,
            assessment_occurrence_revision_id=occurrence.assessment_occurrence_revision_id,
            assessment_occurrence_revision_sha256=occurrence.revision_sha256,
            assessment_source_bundle_revision_id=aggregate.bundle_revision_id,
            display_label=occurrence.display_label,
            administration_year=occurrence.administration_year,
            administration_month=occurrence.administration_month,
            target_school_level=cast(
                Literal["ELEMENTARY", "MIDDLE_SCHOOL", "HIGH_SCHOOL"],
                occurrence.target_school_level,
            ),
            target_grade=occurrence.target_grade,
            subject_key=occurrence.subject_key,
            total_work_unit_count=work_units.total,
            image_required_work_unit_count=work_units.total,
            work_units=work_units,
            items=self._item_counts(aggregate),
        )

    def _merge_work_unit_states(
        self, exams: list[_AssessmentLearningExamAggregate]
    ) -> AssessmentLearningWorkUnitCounts:
        merged: dict[str, int] = {}
        for exam in exams:
            for state, count in exam.work_unit_states.items():
                merged[state] = merged.get(state, 0) + count
        return self._work_unit_counts(merged)

    @staticmethod
    def _work_unit_counts(states: dict[str, int]) -> AssessmentLearningWorkUnitCounts:
        allowed = {
            "PENDING",
            "CLAIMED",
            "SUBMITTED",
            "AWAITING_REVIEW",
            "ACCEPTED",
            "FAILED",
            "CANCELLED",
        }
        if not states.keys() <= allowed:
            QueryAdapter._assessment_learning_projection_invalid()
        return AssessmentLearningWorkUnitCounts(
            pending=states.get("PENDING", 0),
            claimed=states.get("CLAIMED", 0),
            submitted=states.get("SUBMITTED", 0),
            awaiting_review=states.get("AWAITING_REVIEW", 0),
            accepted=states.get("ACCEPTED", 0),
            failed=states.get("FAILED", 0),
            cancelled=states.get("CANCELLED", 0),
        )

    def _merge_item_counts(
        self, exams: list[_AssessmentLearningExamAggregate]
    ) -> AssessmentLearningItemCounts:
        return AssessmentLearningItemCounts(
            expected=sum(self._expected_item_count(exam) for exam in exams),
            accepted=sum(len(exam.accepted_item_keys) for exam in exams),
            promoted=sum(len(exam.promoted_item_revision_ids) for exam in exams),
            analysis_active=sum(len(exam.analysis_active_item_revision_ids) for exam in exams),
            analysis_accepted=sum(len(exam.analysis_accepted_item_revision_ids) for exam in exams),
            analysis_failed=sum(len(exam.analysis_failed_item_revision_ids) for exam in exams),
            graph_published=sum(len(exam.graph_item_revision_ids) for exam in exams),
        )

    def _item_counts(
        self, aggregate: _AssessmentLearningExamAggregate
    ) -> AssessmentLearningItemCounts:
        return AssessmentLearningItemCounts(
            expected=self._expected_item_count(aggregate),
            accepted=len(aggregate.accepted_item_keys),
            promoted=len(aggregate.promoted_item_revision_ids),
            analysis_active=len(aggregate.analysis_active_item_revision_ids),
            analysis_accepted=len(aggregate.analysis_accepted_item_revision_ids),
            analysis_failed=len(aggregate.analysis_failed_item_revision_ids),
            graph_published=len(aggregate.graph_item_revision_ids),
        )

    @staticmethod
    def _expected_item_count(aggregate: _AssessmentLearningExamAggregate) -> int:
        if len(aggregate.expected_item_counts) != 1:
            QueryAdapter._assessment_learning_projection_invalid()
        return next(iter(aggregate.expected_item_counts))

    @staticmethod
    def _assessment_learning_projection_invalid() -> Never:
        raise ApiError(
            500,
            "ASSESSMENT_LEARNING_PROJECTION_INVALID",
            "Assessment learning projection is invalid",
            "Canonical assessment-learning records are incomplete or inconsistent.",
        )

    def _page(
        self,
        session: Session,
        statement: Select[tuple[Any]],
        time_column: Any,
        id_column: Any,
        resource: str,
        limit: int,
        cursor: str | None,
    ) -> tuple[list[Any], str | None, bool]:
        if cursor:
            timestamp, resource_id = self.cursors.decode(cursor, resource)
            statement = statement.where(
                or_(
                    time_column < timestamp, and_(time_column == timestamp, id_column < resource_id)
                )
            )
        rows = list(
            session.scalars(
                statement.order_by(time_column.desc(), id_column.desc()).limit(limit + 1)
            )
        )
        more = len(rows) > limit
        rows = rows[:limit]
        next_cursor = (
            self.cursors.encode(
                resource, getattr(rows[-1], time_column.key), getattr(rows[-1], id_column.key)
            )
            if more and rows
            else None
        )
        return rows, next_cursor, more

    def _page_joined(
        self,
        session: Session,
        statement: Select[Any],
        time_column: Any,
        id_column: Any,
        resource: str,
        limit: int,
        cursor: str | None,
    ) -> tuple[list[Any], str | None, bool]:
        if cursor:
            timestamp, resource_id = self.cursors.decode(cursor, resource)
            statement = statement.where(
                or_(
                    time_column < timestamp, and_(time_column == timestamp, id_column < resource_id)
                )
            )
        rows = list(
            session.execute(
                statement.order_by(time_column.desc(), id_column.desc()).limit(limit + 1)
            )
        )
        more = len(rows) > limit
        rows = rows[:limit]
        next_cursor = (
            self.cursors.encode(
                resource, rows[-1][0].created_at, rows[-1][0].content_pack_release_id
            )
            if more and rows
            else None
        )
        return rows, next_cursor, more

    @staticmethod
    def _pointer(
        artifact_id: str,
        revision_id: str,
        sha256: str,
        schema_ref: str,
        media_type: str,
        artifact_member: str | None = None,
    ) -> ArtifactPointer:
        return ArtifactPointer(
            artifact_id=artifact_id,
            artifact_revision_id=revision_id,
            artifact_member=artifact_member,
            sha256=sha256,
            schema_ref=schema_ref,
            media_type=media_type,
            logical_uri=f"nas://artifacts/{artifact_id}/{revision_id}",
        )

    def _intake(self, row: ContentIntakeBatchRecord) -> ContentIntakeSummary:
        pointer = None
        if (
            row.source_manifest_artifact_id
            and row.source_manifest_artifact_revision_id
            and row.source_manifest_sha256
        ):
            pointer = self._pointer(
                row.source_manifest_artifact_id,
                row.source_manifest_artifact_revision_id,
                row.source_manifest_sha256,
                "urn:eom:schema:content-intake-manifest:1.0",
                "application/json",
            )
        return ContentIntakeSummary(
            intake_batch_id=row.intake_batch_id,
            batch_name=row.batch_name,
            state=row.state,
            purpose=row.purpose,
            received_by=row.received_by,
            resource_version=row.lock_version,
            created_at=row.created_at,
            updated_at=row.updated_at,
            source_manifest=pointer,
        )

    def _source(self, row: ContentIntakeSourceFileRecord) -> SourceFileView:
        return SourceFileView(
            source_file_id=row.source_file_id,
            filename=row.original_filename,
            media_type=row.media_type,
            size=row.size_bytes,
            sha256=row.sha256,
            artifact=self._pointer(
                row.artifact_id,
                row.artifact_revision_id,
                row.sha256,
                "urn:eom:schema:content-intake-source:1.0",
                row.media_type,
                row.relative_path,
            ),
            declared_role=row.declared_role,
        )

    def _pack_release(
        self, row: ContentPackReleaseRecord, pack: ContentPackRecord
    ) -> ContentPackReleaseView:
        return ContentPackReleaseView(
            content_pack_release_id=row.content_pack_release_id,
            content_pack_id=row.content_pack_id,
            pack_key=pack.pack_key,
            version=row.version,
            schema_version=row.schema_version,
            state=row.state,
            bundle=self._pointer(
                row.bundle_artifact_id,
                row.bundle_artifact_revision_id,
                row.bundle_sha256,
                "urn:eom:schema:content-pack-manifest:" + row.schema_version,
                "application/zip",
            ),
            resource_version=row.lock_version,
            created_at=row.created_at,
            released_at=row.released_at,
        )

    @staticmethod
    def _activation(row: ContentPackActivationRecord) -> ContentPackActivationView:
        return ContentPackActivationView(
            activation_id=row.activation_id,
            environment=row.environment,
            pack_key=row.pack_key,
            content_pack_release_id=row.content_pack_release_id,
            active=row.active,
            activated_by=row.activated_by,
            activated_at=row.activated_at,
            resource_version=row.lock_version,
        )

    @classmethod
    def _workflow(
        cls,
        row: WorkflowInstanceRecord,
        plan: ResolvedExecutionPlanRecord | None = None,
    ) -> WorkflowView:
        return WorkflowView(
            workflow_id=row.workflow_id,
            definition_key=row.definition_key,
            definition_version=row.definition_version,
            state=row.state,
            stage=row.stage,
            current_step_key=row.current_step_key,
            resource_version=row.lock_version,
            rework_cycle_count=row.rework_cycle_count,
            created_at=row.created_at,
            updated_at=row.updated_at,
            completed_at=row.completed_at,
            failure_code=row.failure_code,
            accepted_resolution=cls._accepted_resolution(row, plan),
            knowledge_provenance=cls._knowledge_provenance(row, plan),
            item_registration=cls._item_registration(row),
        )

    @staticmethod
    def _accepted_resolution(
        workflow: WorkflowInstanceRecord,
        record: ResolvedExecutionPlanRecord | None,
    ) -> WorkflowAcceptedResolutionView | None:
        value = workflow.runtime_context.get("accepted_resolution")
        if value is None:
            return None
        try:
            resolution = WorkflowAcceptedResolutionView.model_validate(value)
        except ValueError as exc:
            raise ApiError(
                500,
                "WORKFLOW_ACCEPTED_RESOLUTION_INVALID",
                "Workflow resolution invalid",
                "The accepted Workflow resolution failed contract validation.",
            ) from exc
        pack = workflow.runtime_context.get("content_pack")
        plan = record.canonical_document if record is not None else None
        if (
            not isinstance(pack, dict)
            or resolution.workflow_definition_key != workflow.definition_key
            or resolution.workflow_definition_version != workflow.definition_version
            or resolution.workflow_definition_sha256 != workflow.definition_hash
            or resolution.content_pack_release_id != pack.get("release_id")
            or resolution.content_pack_key != pack.get("pack_key")
            or resolution.content_pack_version != pack.get("version")
            or resolution.content_pack_bundle_sha256 != pack.get("release_sha256")
            or resolution.content_pack_source_tree_sha256 != pack.get("source_tree_sha256")
            or not isinstance(plan, dict)
            or resolution.workflow_definition_key != plan.get("workflow_definition_key")
            or resolution.workflow_definition_version != plan.get("workflow_definition_version")
            or resolution.workflow_definition_sha256 != plan.get("workflow_definition_sha256")
            or resolution.content_pack_release_id != plan.get("content_pack_release_id")
            or resolution.content_pack_bundle_sha256 != plan.get("content_pack_sha256")
            or resolution.execution_preset_id != plan.get("preset_id")
            or resolution.execution_preset_revision_id != plan.get("preset_revision_id")
            or resolution.execution_preset_content_sha256 != plan.get("preset_sha256")
        ):
            raise ApiError(
                500,
                "WORKFLOW_ACCEPTED_RESOLUTION_INVALID",
                "Workflow resolution invalid",
                "The Workflow, Content Pack, execution plan, and accepted resolution disagree.",
            )
        return resolution

    @staticmethod
    def _item_registration(
        workflow: WorkflowInstanceRecord,
    ) -> WorkflowItemRegistrationView | None:
        value = workflow.runtime_context.get("item_registration")
        if value is None:
            return None
        try:
            return WorkflowItemRegistrationView.model_validate(value)
        except ValueError as exc:
            raise ApiError(
                500,
                "WORKFLOW_ITEM_REGISTRATION_INVALID",
                "Workflow item registration invalid",
                "The registered Item Revision pointer failed contract validation.",
            ) from exc

    @staticmethod
    def _knowledge_provenance(
        workflow: WorkflowInstanceRecord,
        record: ResolvedExecutionPlanRecord | None,
    ) -> WorkflowKnowledgeProvenanceView | None:
        if record is None:
            return None
        schema_version = record.canonical_document.get("schema_version")
        plan_type: type[ResolvedExecutionPlanV3]
        if schema_version == "resolved-execution-plan/3.0":
            plan_type = ResolvedExecutionPlanV3
        elif schema_version == "resolved-execution-plan/11.0":
            plan_type = ResolvedExecutionPlanV11
        elif schema_version == "resolved-execution-plan/12.0":
            plan_type = ResolvedExecutionPlanV12
        elif schema_version == "resolved-execution-plan/16.0":
            plan_type = ResolvedExecutionPlanV16
        elif schema_version == "resolved-execution-plan/17.0":
            plan_type = ResolvedExecutionPlanV17
        elif schema_version == "resolved-execution-plan/19.0":
            plan_type = ResolvedExecutionPlanV19
        else:
            return None
        try:
            plan = plan_type.model_validate(record.canonical_document)
        except ValueError as exc:
            raise ApiError(
                500,
                "WORKFLOW_KNOWLEDGE_PROVENANCE_INVALID",
                "Workflow provenance invalid",
                "The pinned knowledge execution plan failed contract validation.",
            ) from exc
        if (
            plan.plan_id != record.plan_id
            or plan.workflow_id != workflow.workflow_id
            or plan.workflow_id != record.workflow_id
            or plan.preset_id != record.preset_id
            or plan.preset_revision_id != record.preset_revision_id
            or plan.capacity_policy_revision_id != record.capacity_policy_revision_id
            or plan.graph_snapshot.graph_snapshot_revision_id != record.graph_snapshot_revision_id
            or plan.evidence_bundle_revision_id != record.evidence_bundle_revision_id
            or plan.plan_sha256 != record.plan_sha256
            or plan.resolved_at != record.resolved_at
        ):
            raise ApiError(
                500,
                "WORKFLOW_KNOWLEDGE_PROVENANCE_INVALID",
                "Workflow provenance invalid",
                "The workflow and pinned knowledge execution plan do not agree.",
            )
        requirement = plan.retrieval_requirement
        return WorkflowKnowledgeProvenanceView(
            plan_id=plan.plan_id,
            plan_sha256=plan.plan_sha256,
            preset_revision_id=plan.preset_revision_id,
            corpus_key=requirement.corpus_key,
            query_kind=requirement.query_kind,
            curriculum_root_key=requirement.curriculum_root_key,
            required_item_elements=requirement.required_item_elements,
            source_classes=requirement.source_classes,
            graph_snapshot_revision_id=plan.graph_snapshot.graph_snapshot_revision_id,
            evidence_bundle_revision_id=plan.evidence_bundle_revision_id,
            retrieval_request_id=plan.retrieval_request_id,
            retrieval_request_sha256=plan.retrieval_request_sha256,
            access_policy_revision_id=plan.access_policy_revision_id,
            access_policy_sha256=plan.access_policy_sha256,
            evidence_manifest_sha256=plan.evidence_manifest_sha256,
            resolved_at=plan.resolved_at,
        )

    @staticmethod
    def _knowledge_analysis(row: KnowledgeAnalysisRunRecord) -> KnowledgeAnalysisRunView:
        return KnowledgeAnalysisRunView(
            analysis_run_id=row.analysis_run_id,
            analysis_request_id=row.analysis_request_id,
            request_sha256=row.request_sha256,
            predecessor_analysis_run_id=row.predecessor_analysis_run_id,
            source_kind=row.source_kind,  # type: ignore[arg-type]
            source_revision_id=row.source_revision_id,
            source_artifact_id=row.source_artifact_id,
            source_artifact_revision_id=row.source_artifact_revision_id,
            source_sha256=row.source_sha256,
            workflow_id=row.workflow_id,
            plan_id=row.plan_id,
            platform_job_id=row.platform_job_id,
            preset_id=row.preset_id,
            preset_revision_id=row.preset_revision_id,
            risk_policy_revision_id=row.risk_policy_revision_id,
            risk_policy_sha256=row.risk_policy_sha256,
            state=row.state,  # type: ignore[arg-type]
            proposal_artifact_id=row.proposal_artifact_id,
            proposal_artifact_revision_id=row.proposal_artifact_revision_id,
            proposal_content_set_sha256=row.proposal_content_set_sha256,
            accepted_result_artifact_id=row.accepted_result_artifact_id,
            accepted_result_artifact_revision_id=row.accepted_result_artifact_revision_id,
            accepted_result_sha256=row.accepted_result_sha256,
            counts=KnowledgeAnalysisCountsView(
                anchors=row.anchor_count,
                nodes=row.node_count,
                edges=row.edge_count,
                claims=row.claim_count,
                component_observations=row.component_count,
                ambiguities=row.ambiguity_count,
            ),
            resource_version=row.lock_version,
            created_by_operator_id=row.created_by_operator_id,
            created_at=row.created_at,
            started_at=row.started_at,
            completed_at=row.completed_at,
            error_code=row.error_code,
        )

    @staticmethod
    def _knowledge_analysis_batch_counts(
        session: Session,
        batch_ids: tuple[str, ...],
    ) -> dict[str, tuple[int, int]]:
        if not batch_ids:
            return {}
        rows = session.execute(
            select(
                KnowledgeAnalysisBatchRangeRecord.batch_id,
                func.count().filter(KnowledgeAnalysisBatchRangeRecord.state == "ACCEPTED"),
                func.count().filter(KnowledgeAnalysisBatchRangeRecord.state == "FAILED"),
            )
            .where(KnowledgeAnalysisBatchRangeRecord.batch_id.in_(batch_ids))
            .group_by(KnowledgeAnalysisBatchRangeRecord.batch_id)
        )
        return {
            batch_id: (int(accepted_count), int(failed_count))
            for batch_id, accepted_count, failed_count in rows
        }

    @staticmethod
    def _knowledge_analysis_batch(
        row: KnowledgeAnalysisBatchRecord,
        counts: tuple[int, int],
    ) -> KnowledgeAnalysisBatchView:
        return KnowledgeAnalysisBatchView(
            batch_id=row.batch_id,
            request_sha256=row.request_sha256,
            preset_id=row.preset_id,
            preset_revision_id=row.preset_revision_id,
            preset_sha256=row.preset_sha256,
            risk_policy_revision_id=row.risk_policy_revision_id,
            risk_policy_sha256=row.risk_policy_sha256,
            general_knowledge_mode=row.general_knowledge_mode,  # type: ignore[arg-type]
            review_policy=row.review_policy,  # type: ignore[arg-type]
            range_failure_policy=row.range_failure_policy,  # type: ignore[arg-type]
            scheduling_mode=row.scheduling_mode,  # type: ignore[arg-type]
            max_in_flight=row.max_in_flight,  # type: ignore[arg-type]
            authorized_by_operator_id=row.authorized_by_operator_id,
            authorized_at=row.authorized_at,
            state=row.state,  # type: ignore[arg-type]
            total_range_count=row.total_range_count,
            accepted_range_count=counts[0],
            failed_range_count=counts[1],
            failure_code=row.failure_code,
            resource_version=row.resource_version,
            created_at=row.created_at,
            started_at=row.started_at,
            completed_at=row.completed_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _knowledge_analysis_batch_range(
        row: KnowledgeAnalysisBatchRangeRecord,
    ) -> KnowledgeAnalysisBatchRangeView:
        return KnowledgeAnalysisBatchRangeView(
            range_id=row.range_id,
            batch_id=row.batch_id,
            ordinal=row.ordinal,
            document_id=row.document_id,
            document_revision_id=row.document_revision_id,
            first_physical_page=row.first_physical_page,
            last_physical_page=row.last_physical_page,
            curriculum_unit_keys=tuple(row.curriculum_unit_keys),
            source_artifact_id=row.source_artifact_id,
            source_artifact_revision_id=row.source_artifact_revision_id,
            source_sha256=row.source_sha256,
            source_media_type=row.source_media_type,  # type: ignore[arg-type]
            source_schema_ref=row.source_schema_ref,  # type: ignore[arg-type]
            analysis_artifact_id=row.analysis_artifact_id,
            analysis_artifact_revision_id=row.analysis_artifact_revision_id,
            analysis_manifest_sha256=row.analysis_manifest_sha256,
            analysis_media_type=row.analysis_media_type,  # type: ignore[arg-type]
            analysis_schema_ref=row.analysis_schema_ref,  # type: ignore[arg-type]
            rights_artifact_id=row.rights_artifact_id,
            rights_artifact_revision_id=row.rights_artifact_revision_id,
            rights_attestation_sha256=row.rights_attestation_sha256,
            rights_media_type=row.rights_media_type,  # type: ignore[arg-type]
            rights_schema_ref=row.rights_schema_ref,  # type: ignore[arg-type]
            execution_mode=row.execution_mode,  # type: ignore[arg-type]
            predecessor_analysis_run_id=row.predecessor_analysis_run_id,
            reuse_accepted_analysis_run_id=row.reuse_accepted_analysis_run_id,
            analysis_run_id=row.analysis_run_id,
            state=row.state,  # type: ignore[arg-type]
            submission_attempts=row.submission_attempts,
            error_code=row.error_code,
            resource_version=row.resource_version,
            created_at=row.created_at,
            submitted_at=row.submitted_at,
            completed_at=row.completed_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _workflow_step(row: WorkflowStepRunRecord) -> WorkflowStepView:
        return WorkflowStepView.model_validate(row, from_attributes=True)

    @staticmethod
    def _item(
        row: ItemRecord,
        revision: ItemRevisionRecord | None = None,
        approval_events: dict[str, ItemEventRecord] | None = None,
    ) -> ItemView:
        return ItemView(
            item_id=row.item_id,
            human_reference_code=row.human_reference_code,
            lifecycle_state=row.lifecycle_state,
            current_revision_id=row.current_revision_id,
            resource_version=row.lock_version,
            created_at=row.created_at,
            approval=(
                QueryAdapter._approval(
                    revision,
                    (approval_events or {}).get(revision.item_revision_id),
                )
                if revision is not None
                else None
            ),
        )

    def _revision(
        self,
        row: ItemRevisionRecord,
        approval_event: ItemEventRecord | None = None,
    ) -> ItemRevisionView:
        return ItemRevisionView(
            item_revision_id=row.item_revision_id,
            item_id=row.item_id,
            revision_number=row.revision_number,
            revision_state=row.revision_state,
            content_pack_release_id=row.content_pack_release_id,
            workflow_id=row.workflow_id,
            item_type_key=row.item_type_key,
            manifest=self._pointer(
                row.manifest_artifact_id,
                row.manifest_artifact_revision_id,
                row.manifest_sha256,
                (
                    "eom://schemas/item-registry/item-revision-manifest-v2"
                    if row.workflow_definition_version == "1.16.0"
                    else "urn:eom:schema:item-manifest:1.0"
                ),
                "application/json",
            ),
            resource_version=row.lock_version,
            created_at=row.created_at,
            approval=self._approval(row, approval_event),
        )

    @staticmethod
    def _approval(
        revision: ItemRevisionRecord,
        event: ItemEventRecord | None,
    ) -> ItemApprovalView:
        from eom_catalog_service.item_approval_projection import project_item_approval

        try:
            return project_item_approval(revision, event)
        except ValueError:
            QueryAdapter._item_approval_projection_invalid()

    @staticmethod
    def _item_approval_projection_invalid() -> Never:
        raise ApiError(
            500,
            "ITEM_APPROVAL_PROJECTION_INVALID",
            "Item approval projection is invalid",
            "Canonical Item approval state and receipt evidence are incomplete or inconsistent.",
        )

    @staticmethod
    def _current_item_revisions(
        session: Any,
        items: tuple[ItemRecord, ...] | list[ItemRecord],
    ) -> dict[str, ItemRevisionRecord]:
        revision_ids = tuple(
            str(item.current_revision_id) for item in items if item.current_revision_id is not None
        )
        if not revision_ids:
            return {}
        rows = session.scalars(
            select(ItemRevisionRecord).where(ItemRevisionRecord.item_revision_id.in_(revision_ids))
        )
        return {row.item_revision_id: row for row in rows}

    @staticmethod
    def _approval_events(
        session: Any,
        item_ids: tuple[str, ...],
    ) -> dict[str, ItemEventRecord]:
        if not item_ids:
            return {}
        rows = session.scalars(
            select(ItemEventRecord)
            .where(
                ItemEventRecord.item_id.in_(item_ids),
                ItemEventRecord.event_type == "ITEM_REVISION_APPROVED",
            )
            .order_by(ItemEventRecord.sequence)
        )
        events: dict[str, ItemEventRecord] = {}
        for row in rows:
            if row.item_revision_id is None:
                continue
            revision_id = str(row.item_revision_id)
            if revision_id in events:
                QueryAdapter._item_approval_projection_invalid()
            events[revision_id] = row
        return events

    def _component(self, row: ItemComponentRecord) -> ItemComponentView:
        return ItemComponentView(
            item_component_id=row.item_component_id,
            item_revision_id=row.item_revision_id,
            component_type=row.component_type,
            ordinal=row.ordinal,
            logical_name=row.logical_name,
            required=row.required,
            artifact=self._pointer(
                row.artifact_id,
                row.artifact_revision_id,
                row.sha256,
                row.schema_ref,
                row.media_type,
            ),
        )

    @staticmethod
    def _deliverable(
        row: DeliverableRecord, revision: DeliverableRevisionRecord | None
    ) -> DeliverableView:
        return DeliverableView(
            deliverable_id=row.deliverable_id,
            deliverable_key=row.deliverable_key,
            deliverable_type=row.deliverable_type,
            title=row.title,
            edition=row.edition,
            lifecycle_state=row.lifecycle_state,
            deliverable_revision_id=revision.deliverable_revision_id if revision else None,
            revision_number=revision.revision_number if revision else None,
            created_at=row.created_at,
        )

    @staticmethod
    def _usage_plan(row: UsagePlanRecord) -> UsagePlanView:
        return UsagePlanView(
            usage_plan_id=row.usage_plan_id,
            item_id=row.item_id,
            preferred_item_revision_id=row.preferred_item_revision_id,
            deliverable_id=row.deliverable_id,
            deliverable_revision_id=row.deliverable_revision_id,
            planned_section=row.planned_section,
            planned_sequence=row.planned_sequence,
            planned_points=row.planned_points,
            planned_role=row.planned_role,
            status=row.status,
            resource_version=row.lock_version,
            created_at=row.created_at,
        )

    @staticmethod
    def _usage_record(row: UsageRecord) -> UsageRecordView:
        return UsageRecordView.model_validate(row, from_attributes=True)

    @staticmethod
    def _event(
        aggregate_type: str,
        aggregate_id: str,
        event_id: int | str,
        event_type: str,
        prior_state: str | None,
        new_state: str | None,
        actor_id: str,
        created_at: datetime,
    ) -> EventView:
        return EventView(
            event_id=f"{aggregate_type}:{event_id}",
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            prior_state=prior_state,
            new_state=new_state,
            actor_id=actor_id,
            created_at=created_at,
            summary=event_type.replace("_", " ").title(),
        )

    @staticmethod
    def _require(session: Session, model: Any, identifier: str, code: str) -> Any:
        row = session.get(model, identifier)
        if row is None:
            QueryAdapter._not_found(code)
        return row

    @staticmethod
    def _not_found(code: str) -> Never:
        raise ApiError(404, code, "Resource not found", "The requested resource does not exist.")
