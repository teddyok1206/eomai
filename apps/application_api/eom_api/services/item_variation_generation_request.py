"""Build one ordinary authoring call from an immutable variation occurrence."""

from eom_api_contracts.item_variation_lists import (
    ItemAuthoringSettings,
    ItemProductionMode,
    VariationLevel,
)
from eom_api_contracts.workflows import (
    ContentTeamItemBriefRequestV5,
    EducationalRetrievalIntentRequest,
    WorkflowExpectedResolutionV1,
    WorkflowProductionOccurrenceV1,
    WorkflowStartRequest,
)
from eom_catalog_contracts import (
    INTEGRATED_SCIENCE_TEXTBOOK_CORPUS_KEY,
    ContentTeamMaterialRequirementV2,
    KnowledgeSourceClass,
    load_integrated_science_editorial_outline,
    resolve_integrated_science_curriculum_scope,
)
from eom_identifiers import content_sha256, sha256_bytes
from eom_workflow.control_plane import registered_variation_preset_key

_GUIDANCE = (
    "고정된 등록 원문과 변형 모드에 맞춰, "
    "같은 교육과정 안에서 독립적으로 풀 수 있는 문항을 설계한다."
)


def item_production_preset_key(mode: ItemProductionMode) -> str:
    return "knowledge-grounded-item" if mode == "NEW" else registered_variation_preset_key(mode)


def variation_occurrence(run_id: str, ordinal: int) -> WorkflowProductionOccurrenceV1:
    return WorkflowProductionOccurrenceV1(
        production_request_id="productionreq_" + content_sha256(run_id)[7:39],
        workflow_call_id="workflowcall_"
        + content_sha256({"run_id": run_id, "ordinal": ordinal})[7:39],
    )


def registered_variation_request(
    *,
    level: VariationLevel,
    unit_key: str,
    expected: WorkflowExpectedResolutionV1 | None = None,
    occurrence: WorkflowProductionOccurrenceV1 | None = None,
) -> WorkflowStartRequest:
    requirement = ContentTeamMaterialRequirementV2(
        form="AUTO", panel_count=None, image_supporting_data=None
    )
    return _production_request(
        mode=level,
        unit_key=unit_key,
        topic=None,
        task_type=requirement.form,
        difficulty="원문과 비슷하게",
        guidance=_GUIDANCE,
        original_sha256=content_sha256({"unit_key": unit_key, "level": level})[7:],
        requirement=requirement,
        corpus_key=INTEGRATED_SCIENCE_TEXTBOOK_CORPUS_KEY,
        expected=expected,
        occurrence=occurrence,
    )


def configured_item_production_request(
    *,
    mode: ItemProductionMode,
    settings: ItemAuthoringSettings,
    corpus_key: str,
    expected: WorkflowExpectedResolutionV1 | None = None,
    occurrence: WorkflowProductionOccurrenceV1 | None = None,
) -> WorkflowStartRequest:
    return _production_request(
        mode=mode,
        unit_key=settings.curriculum_unit_key,
        topic=settings.topic,
        task_type=settings.task_type,
        difficulty=settings.difficulty,
        guidance=settings.authoring_guidance,
        original_sha256=sha256_bytes(settings.authoring_guidance.encode("utf-8"))[7:],
        requirement=settings.material_requirement,
        corpus_key=corpus_key,
        expected=expected,
        occurrence=occurrence,
    )


def item_production_release_probe(mode: ItemProductionMode) -> WorkflowStartRequest:
    """Check the normal Pack/preset combination only; never dispatch this read-only probe."""
    units = load_integrated_science_editorial_outline().units
    return configured_item_production_request(
        mode=mode,
        settings=ItemAuthoringSettings(
            curriculum_unit_key=units[0].key,
            topic=None,
            task_type="conceptual",
            difficulty="medium",
            material_requirement=ContentTeamMaterialRequirementV2(
                form="AUTO", panel_count=None, image_supporting_data=None
            ),
            authoring_guidance="운영 출제 실행 설정 및 호환 콘텐츠 팩 확인 전용입니다.",
        ),
        corpus_key=INTEGRATED_SCIENCE_TEXTBOOK_CORPUS_KEY,
    )


def _production_request(
    *,
    mode: ItemProductionMode,
    unit_key: str,
    topic: str | None,
    task_type: str,
    difficulty: str,
    guidance: str,
    original_sha256: str,
    requirement: ContentTeamMaterialRequirementV2,
    corpus_key: str,
    expected: WorkflowExpectedResolutionV1 | None,
    occurrence: WorkflowProductionOccurrenceV1 | None,
) -> WorkflowStartRequest:
    scope = resolve_integrated_science_curriculum_scope(unit_key)
    form = requirement.form
    elements = (
        "choice",
        *(("image",) if form in {"IMAGE", "MIXED"} else ()),
        "paragraph",
        *(("table",) if form in {"TABLE", "MIXED"} else ()),
    )
    return WorkflowStartRequest(
        definition_key="generic-item-development",
        definition_version="1.16.0",
        request_name="GENERATED_KNOWLEDGE_ITEM_REQUEST",
        image_mode=requirement.image_mode,
        pack_key="generated-knowledge-item",
        execution_preset_key=item_production_preset_key(mode),
        item_brief=ContentTeamItemBriefRequestV5(
            subject="통합과학",
            topic=topic or scope.breadcrumb[-1],
            task_type=task_type,
            difficulty=difficulty,
            authoring_guidance=guidance,
            authoring_guidance_sha256=sha256_bytes(guidance.encode("utf-8")),
            original_request_sha256=original_sha256,
            curriculum_selected_unit_key=unit_key,
            material_requirement=requirement,
        ),
        educational_retrieval=EducationalRetrievalIntentRequest(
            corpus_key=corpus_key,
            query_kind="ITEM_PREPARATION",
            topic_keys=(),
            required_item_elements=elements,
            source_classes=(
                KnowledgeSourceClass.APPROVED_ITEM,
                KnowledgeSourceClass.PAST_EXAM,
                KnowledgeSourceClass.TEXTBOOK,
            ),
        ),
        expected_resolution=expected,
        production_occurrence=occurrence,
    )
