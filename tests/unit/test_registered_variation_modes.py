"""Exercise independent presets, role-specific prompts, and immutable mode binding."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_contracts.registered_item_variation_source import (
    RegisteredItemVariationSource,
    RegisteredVariationContentPointer,
)
from eom_catalog_service.workflow_catalog import WorkflowCatalogService, _prompt_supplement
from eom_identifiers import content_sha256
from eom_orchestrator.control_models import ExecutionPresetRecord, ResolvedExecutionPlanRecord
from eom_orchestrator.control_service import ControlPlaneError, ResolvedPlanDependencyEvidence
from eom_orchestrator.execution_materializer import materialize_execution_step
from eom_orchestrator.execution_resolver import (
    ExecutionStepRequirement,
    resolve_knowledge_backed_execution_plan,
)
from eom_orchestrator.registered_variation_materials import (
    RegisteredVariationImage,
    RegisteredVariationWorkspaceInputs,
)
from eom_workflow.control_plane import (
    REGISTERED_VARIATION_WORKSPACE_ROOT,
    RegisteredVariationPlanInput,
    ResolvedExecutionPlanV43,
    WorkerRole,
    registered_variation_preset_key,
)
from eom_workflow.models import WorkflowRequest
from eom_workflow.similarity_control import parse_post_registration_grounded_plan

from tests.unit.inference_transfer_embedding_fixtures import seal
from tests.unit.test_execution_materializer import GROUP_ID, _knowledge_fixture, _workspace
from tests.unit.test_knowledge_backed_execution import (
    NOW,
    _evidence,
    _requirement,
    _Session,
    _verification_preset,
)
from tests.unit.test_similarity_reference_pack import TARGET, prompt_case


def _variation(level):
    return RegisteredVariationPlanInput(
        actor_id="operator_" + "2" * 32,
        level=level,
        source=RegisteredItemVariationSource(
            target=OriginItemRevisionPointer(
                item_id="item_" + "3" * 32,
                item_revision_id="itemrev_" + "4" * 32,
                item_manifest_sha256="sha256:" + "5" * 64,
            ),
            content=RegisteredVariationContentPointer(
                artifact_id="artifact_" + "6" * 32,
                artifact_revision_id="rev_" + "7" * 32,
                schema_ref="eom.assessment.item-content/3.0",
                sha256="sha256:" + "8" * 64,
            ),
        ),
    )


@pytest.mark.parametrize(
    ("level", "model", "effort"),
    [
        ("SHALLOW", "gpt-5.6-terra", "medium"),
        ("DEEP", "gpt-6-sol", "high"),
    ],
)
def test_resolver_uses_chosen_presets_model_and_effort(
    monkeypatch: pytest.MonkeyPatch, level, model, effort
) -> None:
    raw = _verification_preset().model_dump(mode="json")
    raw["role_policies"][0]["model_candidates"] = [{"model": model, "reasoning_effort": effort}]
    preset = type(_verification_preset()).model_validate(seal(raw, "content_sha256"))
    evidence = _evidence(manifest_schema_version="5.0")
    variation = _variation(level)
    key = registered_variation_preset_key(level)
    dependencies = ResolvedPlanDependencyEvidence(
        workflow_id="workflow_" + "c" * 32,
        workflow_definition_key="generic-item-development",
        workflow_definition_version="1.16.0",
        workflow_definition_sha256="sha256:" + "d" * 64,
        workflow_role_schema_version="workflow-role/1.24.0",
        content_pack_release_id="packrel_" + "e" * 32,
        content_pack_sha256="sha256:" + "f" * 64,
        graph_snapshot_revision_id=evidence.graph_snapshot.graph_snapshot_revision_id,
        evidence_bundle_revision_id=evidence.evidence_bundle_revision_id,
    )

    class Session(_Session):
        preset_key = key

        def get(self, model_type, identity):
            if model_type is ExecutionPresetRecord:
                assert identity == preset.preset_id
                return SimpleNamespace(preset_key=self.preset_key)
            return super().get(model_type, identity)

    written = []

    def record(_session, *, document, dependencies):
        plan = parse_post_registration_grounded_plan(document)
        assert plan.workflow_id == dependencies.workflow_id
        written.append(plan)
        return SimpleNamespace(canonical_document=document)

    monkeypatch.setattr(
        "eom_orchestrator.execution_resolver.record_knowledge_backed_execution_plan", record
    )
    session = Session(preset)
    kwargs = dict(
        preset_revision_id=preset.preset_revision_id,
        requirement=_requirement(),
        evidence=evidence,
        dependencies=dependencies,
        steps=(
            ExecutionStepRequirement("authoring", WorkerRole.AUTHORING),
            ExecutionStepRequirement("review", WorkerRole.REVIEW),
        ),
        registered_variation=variation,
        resolved_at=NOW,
    )
    plan = resolve_knowledge_backed_execution_plan(session, **kwargs)
    assert isinstance(plan, ResolvedExecutionPlanV43)
    assert (plan.steps[0].model, plan.steps[0].reasoning_effort) == (model, effort)
    assert plan.registered_variation == variation
    assert plan.retrieval_requirement == _requirement()
    assert written == [plan]
    assert "TEXTBOOK" in plan.retrieval_requirement.source_classes
    assert plan.plan_sha256 == content_sha256(plan.model_dump(mode="json", exclude={"plan_sha256"}))

    session.preset_key = registered_variation_preset_key(
        "DEEP" if level == "SHALLOW" else "SHALLOW"
    )
    with pytest.raises(ControlPlaneError) as mismatch:
        resolve_knowledge_backed_execution_plan(session, **kwargs)
    assert mismatch.value.code == "CONTROL_VARIATION_PRESET_MISMATCH"
    assert written == [plan]


@pytest.mark.parametrize(
    ("level", "role", "language"),
    [
        ("SHALLOW", "authoring", "핵심 착상과 풀이 골격은 유지"),
        ("DEEP", "authoring", "문제를 푸는 추론 경로를 새로 설계"),
        ("SHALLOW", "review", "풀이 골격의 연속성"),
        ("DEEP", "review", "새로운 추론 경로가"),
    ],
)
def test_actual_prompt_context_uses_pinned_mode_not_user_supplied_override(
    tmp_path, monkeypatch, level, role, language
):
    _case, record, workflow, step, session = prompt_case(
        tmp_path, monkeypatch, schema="base", role=role, ordinary=True
    )
    variation = _variation(level)
    document = dict(
        record.canonical_document,
        schema_version="resolved-execution-plan/43.0",
        resolver_version="43.0.0",
        registered_variation=variation.model_dump(mode="json"),
    )
    document["retrieval_requirement"] = {
        **document["retrieval_requirement"],
        "source_classes": ["APPROVED_ITEM", "TEXTBOOK"],
    }
    document["retrieval_requirement_sha256"] = content_sha256(document["retrieval_requirement"])
    record.canonical_document = seal(document, "plan_sha256")
    assert isinstance(
        parse_post_registration_grounded_plan(record.canonical_document), ResolvedExecutionPlanV43
    )
    record.plan_sha256 = record.canonical_document["plan_sha256"]
    workflow.created_actor_type = "human"
    workflow.created_actor_id = variation.actor_id
    workflow.runtime_context["execution_plan"]["plan_sha256"] = record.plan_sha256
    workflow.runtime_context["registered_variation"] = {"level": "not authorized"}
    service = object.__new__(WorkflowCatalogService)

    @contextmanager
    def sessions():
        yield session

    service.sessions = sessions
    request = WorkflowRequest.model_validate_json(
        (TARGET / "fixtures/smoke-request.json").read_bytes()
    )
    release_id = workflow.runtime_context["content_pack"]["release_id"]
    context = service._prompt_context(workflow, step, request, (), release_id)
    supplement = _prompt_supplement(context, role)
    assert language in supplement
    assert f"({level})" in supplement
    assert "references/registered-variation/source-item.json" in supplement
    assert "교과서와 Graph 근거는" in supplement
    assert context["similarity"]["reference_mode"] == "NOT_OFFERED"
    assert len(session.calls) == 1

    workflow.created_actor_id = "operator_" + "0" * 32
    with pytest.raises(ValueError, match="SIMILARITY_PROMPT_PLAN_MISMATCH"):
        service._prompt_context(workflow, step, request, (), release_id)


@pytest.mark.parametrize("role", ("authoring", "review", "image"))
def test_workspace_stages_only_the_scoped_original_and_keeps_textbook_evidence(
    tmp_path, monkeypatch, role
):
    fixture = _knowledge_fixture(
        tmp_path, monkeypatch, manifest_schema_version="5.0", workflow_definition_version="1.16.0"
    )
    record = fixture["session"].records[(ResolvedExecutionPlanRecord, fixture["plan_id"])]
    variation = _variation("DEEP")
    document = dict(
        record.canonical_document,
        schema_version="resolved-execution-plan/43.0",
        resolver_version="43.0.0",
        registered_variation=variation.model_dump(mode="json"),
    )
    document["retrieval_requirement"]["source_classes"] = ["APPROVED_ITEM", "TEXTBOOK"]
    document["retrieval_requirement_sha256"] = content_sha256(document["retrieval_requirement"])
    primary = document["steps"][0] | {"escalation_candidate": None}
    document["steps"] = [
        primary,
        primary
        | {
            "step_key": "review",
            "role": "review",
            "escalation_candidate": {
                "model": primary["model"],
                "reasoning_effort": "xhigh",
            },
        },
        primary | {"step_key": "image", "role": "image", "evidence_access": "NONE"},
    ]
    record.canonical_document = seal(document, "plan_sha256")
    record.plan_sha256 = record.canonical_document["plan_sha256"]
    workspace = _workspace(tmp_path, "registered-original")
    calls = []

    def read(session, *, plan, maximum_bytes):
        assert session is fixture["session"]
        assert maximum_bytes > 0
        calls.append(plan.registered_variation)
        return RegisteredVariationWorkspaceInputs(
            b'{"question":"fixture"}', (RegisteredVariationImage(3, "image/png", b"test image"),)
        )

    result = materialize_execution_step(
        fixture["session"],
        plan_id=fixture["plan_id"],
        step_key=role,
        workspace=workspace,
        canonical_artifact_root=fixture["artifact_root"],
        worker_group_id=GROUP_ID,
        authorized_artifact_revision_ids=fixture["authorized"],
        registered_variation_reader=SimpleNamespace(read=read),
    )
    path = workspace / REGISTERED_VARIATION_WORKSPACE_ROOT
    if role == "image":
        assert not calls
        assert not path.exists()
        assert result.source_artifact_revision_id is None
    else:
        assert calls == [variation]
        assert (path / "source-item.json").read_bytes() == b'{"question":"fixture"}'
        assert (path / "stimuli/3.png").read_bytes() == b"test image"
        assert (workspace / "references/evidence/context.md").read_bytes() == fixture[
            "context_payload"
        ]
        assert result.source_artifact_revision_id == variation.source.content.artifact_revision_id
        assert result.source_sha256 == variation.source.content.sha256
