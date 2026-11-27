"""New batch preparation has a settings-only protocol and no launch authority."""

from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import eom_workflow_runner.engine as runner_engine
import pytest
from eom_api.errors import ApiError
from eom_api.services.item_variation_generation import ItemVariationGeneration
from eom_api.services.item_variation_generation_request import configured_item_production_request
from eom_api_contracts.item_variation_execution import (
    DirectItemProductionRunInput,
    ItemProductionPreparationRef,
    ItemProductionPreparationView,
    ItemProductionRunInput,
)
from eom_api_contracts.item_variation_lists import ItemProductionListInput, ItemVariationListView
from eom_catalog_contracts import ContentTeamMaterialRequirementV2
from eom_catalog_contracts.registered_item_variation_source import RegisteredItemVariationSource
from eom_identifiers import content_sha256
from eom_operator_identity import ActorType
from eom_workflow.compiler import compile_definition
from eom_workflow.item_production_settings import (
    SETTINGS_RESULT_SCHEMA,
    SETTINGS_ROLE_PROTOCOL,
    ItemAuthoringSettings,
    ItemProductionSettingsOutput,
    ItemProductionSettingsSource,
    ItemProductionSettingsWork,
    ItemProductionSettingsWorkerRequest,
)
from eom_workflow.models import (
    ArtifactPointer,
    ArtifactSpec,
    ItemProductionSettingsRoleResult,
    RoleWorkerInput,
    WorkflowRequest,
)
from eom_workflow.schemas import (
    WorkflowSchemaError,
    constrained_result_schema,
    role_schema_bundle_hash,
    validate_role_input,
    validate_role_result_for_request,
    validate_schema_message,
)
from eom_workflow_runner import state_machine
from eom_workflow_runner.repository import (
    load_persisted_workflow_request,
    workflow_request_storage_document,
)

_OWNER = "operator_" + "1" * 32
_LIST = "variationlist_" + "2" * 32
_CORPUS = "integrated-science-textbooks"


def _settings() -> ItemAuthoringSettings:
    return ItemAuthoringSettings(
        curriculum_unit_key="eom.is.large.1",
        topic="측정과 단위",
        task_type="conceptual",
        difficulty="medium",
        material_requirement=ContentTeamMaterialRequirementV2(
            form="TABLE", panel_count=1, image_supporting_data=None
        ),
        authoring_guidance="측정 표에 있는 값들의 단위와 의미를 비교하도록 출제한다.",
    )


def _saved() -> ItemVariationListView:
    return ItemVariationListView(
        list_id=_LIST,
        version=2,
        updated_at=datetime.now(UTC),
        input=ItemProductionListInput.model_validate(
            {
                "schema_version": "item-production-list-input/2.0",
                "title": "단위 신규 제작",
                "mode": "NEW",
                "guidance": "측정과 단위에 관하여 개념형 문항 둘을 만들고 싶어요.",
                "entries": [{"source": None, "settings": None}] * 2,
            }
        ),
    )


def _work() -> ItemProductionSettingsWork:
    return ItemProductionSettingsWork(
        operator_id=_OWNER,
        list_id=_LIST,
        list_version=2,
        input_sha256=content_sha256(_saved().input),
        mode="NEW",
        guidance="측정과 단위에 관하여 개념형 문항 둘을 만들고 싶어요.",
        sources=(None, None),
    )


def _role_input(work: ItemProductionSettingsWork) -> RoleWorkerInput:
    return RoleWorkerInput(
        protocol_version=SETTINGS_ROLE_PROTOCOL,
        job_id="job_" + "3" * 32,
        workflow_id="workflow_" + "4" * 32,
        step_run_id="steprun_" + "5" * 32,
        attempt=1,
        role="authoring",
        request=ItemProductionSettingsWorkerRequest(work=work),
        upstream_artifacts=(),
        artifact=ArtifactSpec(
            logical_artifact_id="artifact_" + "6" * 32, revision_id="rev_" + "7" * 32
        ),
    )


def test_settings_definition_uses_only_existing_authoring_role():
    path = Path(__file__).resolve().parents[2] / "config/workflows/item-production-settings.v1.yaml"
    definition = compile_definition(path, {"authoring"}).definition
    assert definition.start_step == "prepare"
    assert [step.key for step in definition.steps] == ["prepare", "complete"]
    assert role_schema_bundle_hash(SETTINGS_ROLE_PROTOCOL).startswith("sha256:")


def test_historical_workflow_wire_does_not_gain_a_settings_null():
    old = WorkflowRequest(request_name="PLACEHOLDER_REQUEST", image_mode="skip")
    assert "item_production_settings" not in old.model_dump(mode="json")
    assert old.model_dump(mode="json")["content_pack"] is None


def test_reconcile_finishes_the_committed_settings_without_registering_an_item(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "config/workflows/item-production-settings.v1.yaml"
    compiled = compile_definition(path, {"authoring"})
    worker = _role_input(_work())
    workflow = SimpleNamespace(
        workflow_id=worker.workflow_id,
        definition_key=compiled.definition.definition_key,
        definition_version=compiled.definition.definition_version,
        definition_hash=compiled.sha256,
        stage="AUTHORING",
        state="RUNNING",
        role_schema_version=SETTINGS_ROLE_PROTOCOL,
        current_step_key="complete",
        runtime_context={},
        lock_version=3,
    )
    pointer = ArtifactPointer(
        step_key="prepare",
        attempt=1,
        job_id=worker.job_id,
        logical_artifact_id=worker.artifact.logical_artifact_id,
        revision_id=worker.artifact.revision_id,
        content_hash="sha256:" + "e" * 64,
        result_schema=SETTINGS_RESULT_SCHEMA,
    )
    terminal = SimpleNamespace(state="READY", finished_at=None)
    session = Mock()
    session.get.return_value = workflow
    runner = object.__new__(runner_engine.WorkflowRunner)
    monkeypatch.setattr(runner, "_fenced_transaction", lambda: nullcontext(session))
    monkeypatch.setattr(runner, "_latest_active_step", lambda *_: None)
    for returned in ((), (pointer,)):
        monkeypatch.setattr(runner, "_upstream_pointers", lambda *_, value=returned: value)
        monkeypatch.setattr(runner_engine, "create_step_run", lambda *_, **__: terminal)
        monkeypatch.setattr(runner_engine, "link_superseded_attempts", lambda *_: None)
        monkeypatch.setattr(state_machine, "_lock_workflow", lambda *_: workflow)
        monkeypatch.setattr(state_machine, "_append_event", lambda *_: None)
        terminal.state = "READY"
        if not returned:
            with pytest.raises(runner_engine.WorkflowError, match="committed result pointer"):
                runner._complete_terminal(
                    workflow,
                    compiled,
                    compiled.steps_by_key["complete"],
                    None,
                    "system",
                    "reconcile",
                )
            assert workflow.state == "RUNNING"
        else:
            runner._complete_terminal(
                workflow, compiled, compiled.steps_by_key["complete"], None, "system", "reconcile"
            )
    assert workflow.state == workflow.stage == "COMPLETED"
    manifest = workflow.runtime_context["final_pointer_manifest"]
    assert manifest["settings_result"] == pointer.model_dump(mode="json")
    assert manifest["registration"] is None and manifest["item_registration"] is None


def test_settings_worker_validates_exact_order_count_input_and_material_conditions():
    work = _work()
    worker_input = _role_input(work)
    validate_role_input(worker_input.model_dump(mode="json"), "authoring", SETTINGS_ROLE_PROTOCOL)
    request = WorkflowRequest(
        request_name="ITEM_PRODUCTION_SETTINGS_REQUEST",
        image_mode="skip",
        item_production_settings=work,
    )
    assert load_persisted_workflow_request(workflow_request_storage_document(request)) == request
    result = ItemProductionSettingsRoleResult(
        job_id=worker_input.job_id,
        workflow_id=worker_input.workflow_id,
        step_run_id=worker_input.step_run_id,
        artifact=worker_input.artifact,
        completed_at=datetime.now(UTC),
        output=ItemProductionSettingsOutput(
            input_sha256=work.input_sha256, settings=(_settings(),) * 2
        ),
    )
    wire = result.model_dump(mode="json")
    schema = constrained_result_schema(SETTINGS_RESULT_SCHEMA, worker_input)
    validate_schema_message(schema, wire, SETTINGS_RESULT_SCHEMA)
    assert (
        validate_role_result_for_request(wire, "authoring", SETTINGS_RESULT_SCHEMA, worker_input)
        == result
    )
    wire["output"]["settings"] = wire["output"]["settings"][:1]
    with pytest.raises(WorkflowSchemaError):
        validate_role_result_for_request(wire, "authoring", SETTINGS_RESULT_SCHEMA, worker_input)
    wire = result.model_dump(mode="json")
    wire["output"]["settings"][0]["material_requirement"]["image_supporting_data"] = "NONE"
    with pytest.raises(WorkflowSchemaError):
        validate_schema_message(schema, wire, SETTINGS_RESULT_SCHEMA)


def test_variation_preserves_pinned_source_curriculum_and_never_relabels_it():
    original = RegisteredItemVariationSource.model_validate(
        {
            "target": {
                "item_id": "item_" + "a" * 32,
                "item_revision_id": "itemrev_" + "a" * 32,
                "item_manifest_sha256": "sha256:" + "a" * 64,
            },
            "content": {
                "artifact_id": "artifact_" + "b" * 32,
                "artifact_revision_id": "rev_" + "b" * 32,
                "sha256": "sha256:" + "b" * 64,
                "schema_ref": "eom.test/item/1.0",
            },
        }
    )
    work = ItemProductionSettingsWork(
        operator_id=_OWNER,
        list_id=_LIST,
        list_version=2,
        input_sha256="sha256:" + "a" * 64,
        mode="SHALLOW",
        guidance=None,
        sources=(
            ItemProductionSettingsSource(original=original, curriculum_unit_key="eom.is.large.2"),
        ),
    )
    validate_role_input(
        _role_input(work).model_dump(mode="json"), "authoring", SETTINGS_ROLE_PROTOCOL
    )
    output = ItemProductionSettingsOutput(input_sha256=work.input_sha256, settings=(_settings(),))
    with pytest.raises(ValueError, match="verified original curriculum"):
        output.require_work(work)


@pytest.mark.parametrize("direct", [False, True])
def test_validated_batch_inputs_use_the_same_form_as_single_authoring(direct):
    runs, lists, queries, commands, prep = (Mock() for _ in range(5))
    generation = ItemVariationGeneration(
        runs=runs,
        lists=lists,
        queries=queries,
        commands=commands,
        preparation=prep,
        operators=Mock(),
        catalog=Mock(),
        documents=Mock(),
        enabled=True,
    )
    runs.replay.return_value = None
    saved = _saved()
    lists.get.return_value = saved
    actor = SimpleNamespace(
        actor_type=ActorType.OPERATOR,
        actor_id=_OWNER,
        session_id="apisession_" + "8" * 32,
        request_id="settings-test",
        authentication_time=datetime.now(UTC),
    )
    request = (
        DirectItemProductionRunInput(schema_version="item-production-run-input/3.0", list_version=2)
        if direct
        else ItemProductionRunInput(schema_version="item-production-run-input/2.0", list_version=2)
    )
    prep.observe.return_value = SimpleNamespace(reference=None)
    with pytest.raises(ApiError, match="Settings required"):
        generation.start(actor, list_id=_LIST, key="run", value=request)
    runs.enqueue.assert_not_called()
    rows = (_settings(), _settings().model_copy(update={"topic": "비교량", "difficulty": "hard"}))
    receipt = ItemProductionPreparationRef(
        workflow_id="workflow_" + "9" * 32,
        artifact_revision_id="rev_" + "a" * 32,
        artifact_sha256="sha256:" + "b" * 64,
    )
    prep.observe.return_value = SimpleNamespace(
        reference=receipt,
        view=ItemProductionPreparationView(
            list_id=_LIST,
            list_version=2,
            state="READY",
            settings=rows,
        ),
    )
    if direct:
        assert isinstance(saved.input, ItemProductionListInput)
        lists.get.return_value = saved.model_copy(
            update={
                "input": ItemProductionListInput.model_validate(
                    {
                        **saved.input.model_dump(mode="json"),
                        "guidance": None,
                        "entries": [{"source": None, "settings": row} for row in rows],
                    }
                )
            }
        )
    commands.pin_item_production_release.return_value = {
        "workflow_definition_key": "generic-item-development",
        "workflow_definition_version": "1.16.0",
        "workflow_definition_sha256": "sha256:" + "1" * 64,
        "content_pack_release_id": "packrel_" + "2" * 32,
        "content_pack_key": "generated-knowledge-item",
        "content_pack_version": "1.20.19",
        "content_pack_bundle_sha256": "sha256:" + "3" * 64,
        "content_pack_source_tree_sha256": "sha256:" + "4" * 64,
        "execution_preset_id": "execpreset_" + "5" * 32,
        "execution_preset_revision_id": "execpresetrev_" + "6" * 32,
        "execution_preset_key": "knowledge-grounded-item",
        "execution_preset_content_sha256": "sha256:" + "7" * 64,
    }
    queries.integrated_science_graph_capability.return_value = SimpleNamespace(
        graph_grounding_available=True,
        corpus_key=_CORPUS,
    )
    generation.start(actor, list_id=_LIST, key="run", value=request)
    commands.pin_item_production_release.assert_called_once_with(
        configured_item_production_request(mode="NEW", settings=rows[0], corpus_key=_CORPUS)
    )
    assert runs.enqueue.call_args.kwargs["prepared_settings"] == (() if direct else rows)
    assert runs.enqueue.call_args.kwargs["controls"].preparation == (None if direct else receipt)
    if direct:
        prep.observe.assert_not_called()
