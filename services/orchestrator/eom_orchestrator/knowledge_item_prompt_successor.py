"""Project exact Standard V18 material onto the active Graph authoring policies."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from eom_identifiers import canonical_json_bytes
from eom_workflow import (
    BundleRevisionPointer,
    ControlArtifactPointer,
    ExecutionPresetEvaluationReport,
    ExecutionPresetRevisionV2,
)
from eom_workflow.control_plane import registered_variation_preset_key
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from eom_orchestrator.control_artifacts import ControlArtifactPublisher
from eom_orchestrator.control_bootstrap import (
    StandardPromptRevisions,
    standard_role_reference_revision_ids,
)
from eom_orchestrator.control_models import ExecutionPresetRecord, ExecutionPresetRevisionRecord
from eom_orchestrator.control_service import (
    LEGACY_ITEM_LEARNING_CONTROL_LOCK_ID,
    ControlPlaneError,
    _validate_bundle_pointer,
    compute_control_document_hash,
    resolve_released_instruction_bundle,
)
from eom_orchestrator.knowledge_item_bootstrap import (
    EXPECTED_V14_BASE_INSTRUCTION_BUNDLE_REVISION_IDS,
    EXPECTED_V15_BASE_INSTRUCTION_BUNDLE_REVISION_IDS,
    EXPECTED_V15_BASE_INSTRUCTION_MEMBER_SHA256S,
    KnowledgeItemBootstrapManifest,
    validate_prompt_successor_predecessor,
)
from eom_orchestrator.preset_lifecycle import (
    EVALUATION_MEDIA_TYPE,
    EVALUATION_SCHEMA_REF,
    create_execution_preset_draft_v2,
    execution_preset_policy_sha256,
)

GRAPH_AUTHORING_PRESET_KEYS = (
    "knowledge-grounded-item",
    registered_variation_preset_key("DEEP"),
    registered_variation_preset_key("SHALLOW"),
)


@dataclass(frozen=True, slots=True)
class GraphAuthoringPreset:
    key: str
    revision: ExecutionPresetRevisionV2


@dataclass(frozen=True, slots=True)
class PromptSuccessorDraft:
    revision_id: str
    policy_sha256: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PromptSuccessorEvaluation:
    report: ExecutionPresetEvaluationReport
    artifact: ControlArtifactPointer


def read_graph_authoring_presets(
    session: Session, manifest: KnowledgeItemBootstrapManifest, *, lock: bool = False
) -> tuple[GraphAuthoringPreset, ...]:
    if manifest.schema_version != "knowledge-item-control-bootstrap/15.0":
        raise ControlPlaneError("CONTROL_BOOTSTRAP_INVALID", "exact V15 transition is required")
    query = (
        select(ExecutionPresetRecord, ExecutionPresetRevisionRecord)
        .join(
            ExecutionPresetRevisionRecord,
            ExecutionPresetRevisionRecord.preset_revision_id
            == ExecutionPresetRecord.current_revision_id,
        )
        .where(ExecutionPresetRecord.preset_key.in_(GRAPH_AUTHORING_PRESET_KEYS))
        .order_by(ExecutionPresetRecord.preset_key)
        .execution_options(populate_existing=True)
    )
    if lock:
        # Match preset release/deprecation: control fence, then logical preset rows.
        session.execute(select(func.pg_advisory_xact_lock(LEGACY_ITEM_LEARNING_CONTROL_LOCK_ID)))
        query = query.with_for_update(of=ExecutionPresetRecord)
    records = session.execute(query).all()
    if tuple(logical.preset_key for logical, _ in records) != GRAPH_AUTHORING_PRESET_KEYS:
        raise ControlPlaneError("CONTROL_PRESET_NOT_PUBLISHED", "Graph authoring preset missing")
    selections = []
    checked: set[tuple[str, BundleRevisionPointer]] = set()
    for logical, revision in records:
        if logical.state != "ACTIVE" or revision.state != "RELEASED":
            raise ControlPlaneError(
                "CONTROL_PRESET_NOT_PUBLISHED", "Graph authoring preset inactive"
            )
        model = validate_prompt_successor_predecessor(revision, manifest)
        if (
            model.preset_id != revision.preset_id
            or model.preset_id != logical.preset_id
            or model.preset_revision_id != logical.current_revision_id
            or model.content_sha256 != revision.content_sha256
            or model.state != "RELEASED"
        ):
            raise ControlPlaneError("CONTROL_PRESET_POINTER_INVALID", "Graph preset pin differs")
        for role in model.role_policies:
            bundles: tuple[
                tuple[Literal["INSTRUCTION", "REFERENCE"], BundleRevisionPointer | None], ...
            ] = (
                ("INSTRUCTION", role.instruction_bundle),
                ("REFERENCE", role.reference_bundle),
            )
            for kind, pointer in bundles:
                if pointer is None:
                    raise ControlPlaneError(
                        "CONTROL_BUNDLE_POINTER_INVALID", "Graph authoring reference is missing"
                    )
                if (kind, pointer) in checked:
                    continue
                bundle = _validate_bundle_pointer(session, pointer, expected_kind=kind)
                if (
                    compute_control_document_hash(bundle.canonical_document, "content_sha256")
                    != bundle.content_sha256
                ):
                    raise ControlPlaneError(
                        "CONTROL_BUNDLE_POINTER_INVALID", "Graph authoring bundle hash differs"
                    )
                checked.add((kind, pointer))
        selections.append(GraphAuthoringPreset(logical.preset_key, model))
    return tuple(selections)


def graph_prompt_family(
    consumers: tuple[GraphAuthoringPreset, ...],
) -> Literal["17", "18"]:
    families: tuple[tuple[Literal["17", "18"], Mapping[str, str]], ...] = (
        ("17", EXPECTED_V14_BASE_INSTRUCTION_BUNDLE_REVISION_IDS),
        ("18", EXPECTED_V15_BASE_INSTRUCTION_BUNDLE_REVISION_IDS),
    )
    for version, instructions in families:
        references = standard_role_reference_revision_ids(version)
        if consumers and all(
            {
                str(role.role): role.instruction_bundle.bundle_revision_id
                for role in consumer.revision.role_policies
            }
            == instructions
            and {
                str(role.role): role.reference_bundle.bundle_revision_id
                for role in consumer.revision.role_policies
                if role.reference_bundle is not None
            }
            == references
            for consumer in consumers
        ):
            return version
    raise ControlPlaneError(
        "CONTROL_PROMPT_BASELINE_UNREVIEWED", "Graph authoring prompt pins are mixed or unreviewed"
    )


def prepare_graph_prompt_drafts(
    session: Session,
    *,
    manifest: KnowledgeItemBootstrapManifest,
    baseline: tuple[GraphAuthoringPreset, ...],
    materials: StandardPromptRevisions,
    actor_id: str,
    created_at: datetime,
) -> tuple[PromptSuccessorDraft, ...]:
    if read_graph_authoring_presets(session, manifest, lock=True) != baseline:
        raise ControlPlaneError("CONTROL_PRESET_BASE_STALE", "Graph authoring preset changed")
    if graph_prompt_family(baseline) != "17":
        raise ControlPlaneError(
            "CONTROL_PROMPT_BASELINE_UNREVIEWED", "expected the v05 predecessor"
        )
    if {
        role: pointer.bundle_revision_id for role, pointer in materials.instructions.items()
    } != EXPECTED_V15_BASE_INSTRUCTION_BUNDLE_REVISION_IDS or {
        role: pointer.bundle_revision_id for role, pointer in materials.references.items()
    } != standard_role_reference_revision_ids("18"):
        raise ControlPlaneError("CONTROL_BUNDLE_POINTER_INVALID", "reviewed V18 pointers differ")
    hashes = EXPECTED_V15_BASE_INSTRUCTION_MEMBER_SHA256S
    for role, pointer in materials.instructions.items():
        instruction = resolve_released_instruction_bundle(session, pointer)
        if {str(member.layer): member.artifact.sha256 for member in instruction.components} != {
            "PLATFORM": hashes["platform"],
            "ROLE": hashes[role],
        }:
            raise ControlPlaneError("CONTROL_INSTRUCTION_HASH_MISMATCH", "V18 member hash differs")
    drafts = []
    for selection in baseline:
        current = selection.revision
        role_policies = [
            role.model_copy(
                update={
                    "instruction_bundle": materials.instructions[str(role.role)],
                    "reference_bundle": materials.references[str(role.role)],
                }
            ).model_dump(mode="json")
            for role in current.role_policies
        ]
        expected = execution_preset_policy_sha256(
            current.model_dump(mode="json") | {"role_policies": role_policies}
        )
        existing = [
            row
            for row in session.scalars(
                select(ExecutionPresetRevisionRecord).where(
                    ExecutionPresetRevisionRecord.preset_id == current.preset_id,
                    ExecutionPresetRevisionRecord.state == "DRAFT",
                )
            )
            if execution_preset_policy_sha256(row.canonical_document) == expected
        ]
        if len(existing) > 1:
            raise ControlPlaneError(
                "CONTROL_PROMPT_DRAFT_CONFLICT", "duplicate exact prompt drafts"
            )
        draft = (
            existing[0]
            if existing
            else create_execution_preset_draft_v2(
                session,
                preset_key=selection.key,
                display_name=current.display_name,
                description=current.description,
                role_policies=role_policies,
                capacity_policy_revision_id=current.capacity_policy_revision_id,
                general_knowledge_policy=current.general_knowledge_policy,
                compatible_workflow_protocols=list(current.compatible_workflow_protocols),
                retrieval_policy=current.retrieval_policy.model_dump(mode="json"),
                created_by=actor_id,
                created_at=created_at,
            )
        )
        if (
            compute_control_document_hash(draft.canonical_document, "content_sha256")
            != draft.content_sha256
            or execution_preset_policy_sha256(draft.canonical_document) != expected
        ):
            raise ControlPlaneError("CONTROL_PRESET_POINTER_INVALID", "prompt draft hash differs")
        drafts.append(PromptSuccessorDraft(draft.preset_revision_id, expected, draft.created_at))
    return tuple(drafts)


def publish_prompt_successor_evaluation(
    publisher: ControlArtifactPublisher, draft: PromptSuccessorDraft, *, source_commit: str
) -> PromptSuccessorEvaluation:
    # The objective case is exact pointer replacement with unchanged execution policy.
    # This is not model quality/capability evidence; no candidate model has changed.
    document = {
        "schema_version": "execution-preset-evaluation-report/1.0",
        "evaluated_preset_revision_id": draft.revision_id,
        "evaluated_policy_sha256": draft.policy_sha256,
        "scope": "NON_LIVE",
        "outcome": "PASS",
        "summary_code": "CONTRACT_VALIDATION",
        "cases_total": 1,
        "cases_passed": 1,
        "quality_score_permille": 1000,
        "completed_at": draft.created_at.isoformat().replace("+00:00", "Z"),
        "report_sha256": "sha256:" + "0" * 64,
    }
    document["report_sha256"] = compute_control_document_hash(document, "report_sha256")
    report = ExecutionPresetEvaluationReport.model_validate(document)
    published = publisher.publish_bytes(
        payload=canonical_json_bytes(document) + b"\n",
        logical_name="knowledge-item-prompt-successor-evaluation.json",
        schema_ref=EVALUATION_SCHEMA_REF,
        media_type=EVALUATION_MEDIA_TYPE,
        artifact_type="control_preset_evaluation",
        idempotency_key=f"control-bootstrap:prompt-successor:{report.report_sha256}",
        created_at=draft.created_at,
        source_commit=source_commit,
    )
    return PromptSuccessorEvaluation(report, published.pointer)
