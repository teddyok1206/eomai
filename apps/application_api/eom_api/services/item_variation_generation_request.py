"""Build one ordinary authoring call from an immutable variation occurrence."""

from eom_api_contracts.item_variation_lists import VariationLevel
from eom_api_contracts.workflows import (
    ContentTeamItemBriefRequestV5,
    EducationalRetrievalIntentRequest,
    WorkflowExpectedResolutionV1,
    WorkflowProductionOccurrenceV1,
    WorkflowStartRequest,
)
from eom_catalog_contracts import (
    ContentTeamMaterialRequirementV2,
    KnowledgeSourceClass,
    resolve_integrated_science_curriculum_scope,
)
from eom_identifiers import content_sha256, sha256_bytes
from eom_workflow.control_plane import registered_variation_preset_key

_GUIDANCE = (
    "고정된 등록 원문과 변형 모드에 맞춰, "
    "같은 교육과정 안에서 독립적으로 풀 수 있는 문항을 설계한다."
)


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
    scope = resolve_integrated_science_curriculum_scope(unit_key)
    requirement = ContentTeamMaterialRequirementV2(
        form="AUTO", panel_count=None, image_supporting_data=None
    )
    return WorkflowStartRequest(
        definition_key="generic-item-development",
        definition_version="1.16.0",
        request_name="GENERATED_KNOWLEDGE_ITEM_REQUEST",
        image_mode=requirement.image_mode,
        pack_key="generated-knowledge-item",
        execution_preset_key=registered_variation_preset_key(level),
        item_brief=ContentTeamItemBriefRequestV5(
            subject="통합과학",
            topic=scope.breadcrumb[-1],
            task_type=requirement.form,
            difficulty="원문과 비슷하게",
            authoring_guidance=_GUIDANCE,
            authoring_guidance_sha256=sha256_bytes(_GUIDANCE.encode("utf-8")),
            original_request_sha256=content_sha256(
                {"unit_key": unit_key, "level": level}
            ).removeprefix("sha256:"),
            curriculum_selected_unit_key=unit_key,
            material_requirement=requirement,
        ),
        educational_retrieval=EducationalRetrievalIntentRequest(
            corpus_key="integrated-science-textbooks",
            query_kind="ITEM_PREPARATION",
            topic_keys=(),
            required_item_elements=("choice", "paragraph"),
            source_classes=(
                KnowledgeSourceClass.APPROVED_ITEM,
                KnowledgeSourceClass.PAST_EXAM,
                KnowledgeSourceClass.TEXTBOOK,
            ),
        ),
        expected_resolution=expected,
        production_occurrence=occurrence,
    )
