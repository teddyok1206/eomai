"""Public orders reuse the existing single-workflow and HWPX owners."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from eom_api.services.item_variation_documents import ItemVariationDocuments
from eom_api.services.item_variation_generation import ItemVariationGeneration
from eom_api.services.item_variation_runs import VariationClaim, VariationOutputOrder
from eom_api_contracts.item_variation_execution import (
    ItemVariationAdmission,
    ItemVariationRegistration,
    ItemVariationRunControls,
    ItemVariationRunInput,
    variation_admission_key,
)
from eom_api_contracts.item_variation_lists import ItemVariationTarget
from eom_api_contracts.workflows import WorkflowExpectedResolutionV1
from eom_catalog_contracts.registered_item_variation_source import RegisteredVariationSelectionReply
from eom_operator_identity import OperatorStatus, PermissionKey
from eom_workflow.control_plane import registered_variation_preset_key

from tests.unit.test_registered_variation_modes import _variation

_RUN = "variationrun_" + "a" * 32
_OUTPUT_WORKFLOW = "workflow_" + "c" * 32


@pytest.fixture
def setup():
    variation = _variation("DEEP")
    claim = VariationClaim(
        variation.actor_id,
        "a" * 32,
        datetime.now(UTC) + timedelta(minutes=4),
        ItemVariationAdmission(
            run_id=_RUN,
            ordinal=2,
            target=ItemVariationTarget(
                **variation.source.target.model_dump(mode="json"), label="원문 사용자 제목"
            ),
            variation_level=variation.level,
            admission_key=variation_admission_key(_RUN, 2),
        ),
        ItemVariationRunControls(
            expected_resolution=WorkflowExpectedResolutionV1(
                workflow_definition_key="generic-item-development",
                workflow_definition_version="1.16.0",
                workflow_definition_sha256="sha256:" + "1" * 64,
                content_pack_release_id="packrel_" + "2" * 32,
                content_pack_key="generated-knowledge-item",
                content_pack_version="1.20.19",
                content_pack_bundle_sha256="sha256:" + "3" * 64,
                content_pack_source_tree_sha256="sha256:" + "4" * 64,
                execution_preset_id="execpreset_" + "5" * 32,
                execution_preset_revision_id="execpresetrev_" + "6" * 32,
                execution_preset_key=registered_variation_preset_key(variation.level),
                execution_preset_content_sha256="sha256:" + "7" * 64,
            ),
            input=ItemVariationRunInput(list_version=1, curriculum_fallback_key="eom.is.large.1"),
            session_id="apisession_" + "8" * 32,
            request_id="webreq_variation_test",
            authenticated_at=datetime.now(UTC),
        ),
    )
    runs, lists, operators, catalog, commands, queries, documents = (Mock() for _ in range(7))
    coordinator = ItemVariationGeneration(
        runs=runs,
        lists=lists,
        operators=operators,
        catalog=catalog,
        commands=commands,
        queries=queries,
        documents=documents,
        preparation=Mock(),
        enabled=True,
    )
    operators.inspect_operator.return_value = SimpleNamespace(
        status=OperatorStatus.ACTIVE,
        must_change_password=False,
        effective_permissions=(
            PermissionKey.WORKFLOW_START,
            PermissionKey.ITEM_READ,
            PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE,
            PermissionKey.HWPX_BUILD_CREATE,
        ),
    )
    catalog.select_registered_variation_source.return_value = RegisteredVariationSelectionReply(
        source=variation.source,
        curriculum_unit_key="eom.is.middle.1-2",
    )
    commands.observe_accepted_registered_variation.return_value = None
    commands.start_registered_item_variation.return_value = (
        "workflowcmd_" + "f" * 32,
        _OUTPUT_WORKFLOW,
        1,
    )
    return coordinator, claim, variation


def test_dispatch_pins_current_operator_exact_source_and_idempotency_scope(setup):
    coordinator, claim, variation = setup
    coordinator._dispatch(claim)
    ((request, actor), values) = coordinator.commands.start_registered_item_variation.call_args
    assert actor.operator_id == claim.operator_id
    assert actor.authentication_time == claim.controls.authenticated_at
    assert request.expected_resolution == claim.controls.expected_resolution
    assert request.execution_preset_key == "registered-item-variation-deep"
    assert request.item_brief.curriculum_selected_unit_key == "eom.is.middle.1-2"
    assert claim.admission.target.label not in request.model_dump_json()
    assert values == {"idempotency_key": claim.admission.admission_key, "variation": variation}
    coordinator.runs.record_admission.assert_called_once_with(claim, workflow_id=_OUTPUT_WORKFLOW)


def test_lost_reply_recovers_the_existing_occurrence_without_opening_original(setup):
    coordinator, claim, _variation = setup
    coordinator.commands.observe_accepted_registered_variation.return_value = _OUTPUT_WORKFLOW
    coordinator._dispatch(claim)
    coordinator.catalog.select_registered_variation_source.assert_not_called()
    coordinator.commands.start_registered_item_variation.assert_not_called()
    coordinator.runs.record_admission.assert_called_once_with(claim, workflow_id=_OUTPUT_WORKFLOW)


def test_registration_requests_one_existing_native_build_at_list_position(setup):
    coordinator, claim, _variation = setup
    registered = ItemVariationRegistration(
        workflow_id=_OUTPUT_WORKFLOW,
        item_id="item_" + "d" * 32,
        item_revision_id="itemrev_" + "e" * 32,
        item_manifest_sha256="sha256:" + "a" * 64,
    )
    order = VariationOutputOrder(claim.operator_id, _RUN, 2, registered)
    capability, manager = Mock(), Mock()
    capability.inspect.return_value = SimpleNamespace(state="READY")
    manager.request_build.return_value = (
        SimpleNamespace(
            build_id="hwpxbuild_" + "b" * 32,
            item_id=registered.item_id,
            item_revision_id=registered.item_revision_id,
            created_by_operator_id=claim.operator_id,
        ),
        True,
    )
    docs = ItemVariationDocuments(
        coordinator.runs, manager, capability, coordinator.operators, Mock(), Mock()
    )
    coordinator.runs.ready_for_output.return_value = (order,)
    coordinator.runs.ready_for_merge.return_value = ()
    docs.request_available()
    args, kwargs = manager.request_build.call_args
    assert args == (registered.item_revision_id,)
    assert kwargs["renderer"] == "auto" and kwargs["options"]["item_number"] == 2
    assert kwargs["idempotency_key"] == order.key
    coordinator.runs.record_output.assert_called_once_with(order, build_id="hwpxbuild_" + "b" * 32)


def test_merge_submission_retries_same_order_after_manager_disconnect(setup):
    from eom_hwpx_manager.errors import HwpxManagerError, HwpxManagerErrorCode

    coordinator, claim, _variation = setup
    owner = claim.operator_id
    build_ids = tuple("hwpxbuild_" + digit * 32 for digit in "bc")
    item_revisions = tuple("itemrev_" + digit * 32 for digit in "de")
    coordinator.runs.get.return_value = SimpleNamespace(
        children=tuple(
            SimpleNamespace(
                hwpx_build_id=build_id,
                registration=SimpleNamespace(item_revision_id=revision),
            )
            for build_id, revision in zip(build_ids, item_revisions, strict=True)
        )
    )
    hwpx = Mock()
    hwpx.read_owned_builds.return_value = {
        build_id: SimpleNamespace(
            build_id=build_id,
            item_revision_id=revision,
            state="SUCCEEDED",
            validation_state="PASS",
            output_artifact_id="artifact_" + "a" * 32,
            output_artifact_revision_id="rev_" + revision[-32:],
            output_sha256="sha256:" + "b" * 64,
        )
        for build_id, revision in zip(build_ids, item_revisions, strict=True)
    }
    job_id = "job_" + "c" * 32
    request_merge = Mock(
        side_effect=(
            HwpxManagerError(HwpxManagerErrorCode.HWPX_BUILDER_UNAVAILABLE, "disconnected"),
            job_id,
        )
    )
    docs = ItemVariationDocuments(
        coordinator.runs, hwpx, Mock(), coordinator.operators, Mock(), request_merge
    )
    second = hwpx.read_owned_builds.return_value[build_ids[1]]
    second.state = "RUNNING"
    docs._merge(_RUN, owner)
    request_merge.assert_not_called()
    coordinator.runs.record_merge.assert_not_called()

    second.state = "SUCCEEDED"
    docs._merge(_RUN, owner)
    coordinator.runs.record_merge.assert_not_called()
    docs._merge(_RUN, owner)
    coordinator.runs.record_merge.assert_called_once_with(owner, _RUN, job_id=job_id)
    first, second = (call.args[0] for call in request_merge.call_args_list)
    assert first == second
    assert first.operator_id == owner
    assert tuple(item.build_id for item in first.sources) == build_ids
