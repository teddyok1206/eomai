from __future__ import annotations

from itertools import pairwise
from types import SimpleNamespace

import pytest
from eom_workflow.item_production_settings import SETTINGS_DEFINITION_KEY, SETTINGS_ROLE_PROTOCOL
from eom_workflow_runner import state_machine
from eom_workflow_runner.errors import WorkflowError
from eom_workflow_runner.models import WorkflowCommandRecord, WorkflowStepRunRecord
from eom_workflow_runner.state_machine import (
    COMMAND_TRANSITIONS,
    STAGE_TRANSITIONS,
    STEP_TRANSITIONS,
    WORKFLOW_TRANSITIONS,
    CommandState,
    StepState,
    WorkflowStage,
    WorkflowState,
    WorkflowStateCategory,
    classify_workflow_state,
    direct_agent_entry_stage,
    require_transition,
    transition_command,
    transition_stage,
    transition_step,
)


@pytest.mark.parametrize(
    ("overrides", "allowed"),
    (
        ({}, True),
        ({"definition_key": "generic-item-development"}, False),
        ({"definition_version": "2.0.0"}, False),
        ({"role_schema_version": "workflow-role/1.24.0"}, False),
        ({"current_step_key": "prepare"}, False),
        ({"state": "FAILED"}, False),
    ),
)
def test_only_exact_settings_workflow_can_finish_from_authoring(
    monkeypatch: pytest.MonkeyPatch, overrides: dict[str, str], allowed: bool
) -> None:
    workflow = SimpleNamespace(
        **(
            {
                "definition_key": SETTINGS_DEFINITION_KEY,
                "definition_version": "1.0.0",
                "role_schema_version": SETTINGS_ROLE_PROTOCOL,
                "state": "RUNNING",
                "stage": "AUTHORING",
                "current_step_key": "complete",
                "lock_version": 3,
            }
            | overrides
        )
    )
    monkeypatch.setattr(state_machine, "_lock_workflow", lambda *_: workflow)
    monkeypatch.setattr(state_machine, "_append_event", lambda *_: None)

    def finish() -> None:
        transition_stage(
            None,
            "workflow_fixture",
            WorkflowStage.COMPLETED,
            "complete",
            "TERMINAL_STAGE_ENTERED",
            actor_type="system",
            actor_id="test",
            command_id=None,
        )  # type: ignore[arg-type]

    if allowed:
        finish()
        assert workflow.stage == "COMPLETED"
    else:
        with pytest.raises(WorkflowError, match="invalid transition"):
            finish()
        assert workflow.stage == "AUTHORING"


def test_direct_image_agent_enters_required_image_stage() -> None:
    target = direct_agent_entry_stage(WorkflowStage.AUTHORING, "image")

    assert target is WorkflowStage.IMAGE_REQUIRED
    assert target in STAGE_TRANSITIONS[WorkflowStage.AUTHORING]


def test_customer_support_stage_has_only_terminal_success_or_failure_targets() -> None:
    assert STAGE_TRANSITIONS[WorkflowStage.CUSTOMER_SUPPORT] == frozenset(
        {WorkflowStage.COMPLETED, WorkflowStage.FAILED, WorkflowStage.CANCELLED}
    )
    assert STAGE_TRANSITIONS[WorkflowStage.DOCUMENT_REVIEW] == frozenset(
        {WorkflowStage.COMPLETED, WorkflowStage.FAILED, WorkflowStage.CANCELLED}
    )


@pytest.mark.parametrize(
    ("stage", "worker_role"),
    (
        (WorkflowStage.IMAGE_REQUIRED, "image"),
        (WorkflowStage.AUTHORING, "authoring"),
        (WorkflowStage.REVIEWING, "review"),
    ),
)
def test_existing_agent_stage_paths_are_not_reentered(
    stage: WorkflowStage,
    worker_role: str,
) -> None:
    assert direct_agent_entry_stage(stage, worker_role) is None


def test_workflow_happy_path_transitions_are_explicit() -> None:
    path = (
        WorkflowState.REQUESTED,
        WorkflowState.RUNNING,
        WorkflowState.AWAITING_HUMAN_APPROVAL,
        WorkflowState.APPROVED,
        WorkflowState.REGISTERING,
        WorkflowState.COMPLETED,
    )
    for current, target in pairwise(path):
        require_transition(current, target, WORKFLOW_TRANSITIONS)


def test_workflow_rework_path_is_explicit() -> None:
    path = (
        WorkflowState.AWAITING_HUMAN_APPROVAL,
        WorkflowState.REWORK_REQUESTED,
        WorkflowState.RUNNING,
    )
    for current, target in pairwise(path):
        require_transition(current, target, WORKFLOW_TRANSITIONS)


def test_invalid_workflow_transition_is_rejected() -> None:
    with pytest.raises(WorkflowError, match="invalid transition"):
        require_transition(WorkflowState.COMPLETED, WorkflowState.RUNNING, WORKFLOW_TRANSITIONS)


def test_terminal_workflow_states_have_no_outgoing_transition() -> None:
    for state in (WorkflowState.COMPLETED, WorkflowState.FAILED, WorkflowState.CANCELLED):
        assert WORKFLOW_TRANSITIONS[state] == frozenset()


@pytest.mark.parametrize(
    "state",
    (
        WorkflowState.REQUESTED,
        WorkflowState.RUNNING,
        WorkflowState.AWAITING_HUMAN_APPROVAL,
        WorkflowState.REWORK_REQUESTED,
        WorkflowState.APPROVED,
        WorkflowState.REGISTERING,
    ),
)
def test_nonterminal_workflow_states_are_active(state: WorkflowState) -> None:
    assert classify_workflow_state(state) is WorkflowStateCategory.ACTIVE


def test_terminal_workflow_submission_categories_are_explicit() -> None:
    assert (
        classify_workflow_state(WorkflowState.COMPLETED)
        is WorkflowStateCategory.SUCCESSFUL_TERMINAL
    )
    for state in (WorkflowState.FAILED, WorkflowState.CANCELLED):
        assert classify_workflow_state(state) is WorkflowStateCategory.UNSUCCESSFUL_TERMINAL
    assert {classify_workflow_state(state) for state in WorkflowState} == set(WorkflowStateCategory)


def test_step_attempt_state_can_be_superseded_but_not_restarted() -> None:
    step = WorkflowStepRunRecord(
        step_run_id="steprun_0123456789abcdef0123456789abcdef",
        workflow_id="workflow_0123456789abcdef0123456789abcdef",
        step_key="authoring",
        attempt=1,
        step_type="agent",
        worker_role="authoring",
        result_schema="authoring-result@1.0",
        state=StepState.PENDING.value,
        input_pointer_manifest={},
    )
    for state in (StepState.READY, StepState.RUNNING, StepState.SUCCEEDED):
        transition_step(step, state)
    original_finished_at = step.finished_at
    transition_step(step, StepState.SUPERSEDED)
    assert step.finished_at == original_finished_at
    with pytest.raises(WorkflowError):
        transition_step(step, StepState.RUNNING)


def test_command_lease_processing_path_is_explicit() -> None:
    command = WorkflowCommandRecord(
        command_id="wfcmd_0123456789abcdef0123456789abcdef",
        workflow_id="workflow_0123456789abcdef0123456789abcdef",
        command_type="START_WORKFLOW",
        payload={},
        actor_type="human",
        actor_id="requester_01",
        source="eomctl",
        idempotency_key="command-1",
        request_hash="sha256:" + "a" * 64,
        state=CommandState.PENDING.value,
        attempts=0,
    )
    for state in (CommandState.LEASED, CommandState.PROCESSING, CommandState.SUCCEEDED):
        transition_command(command, state)
    assert command.state == CommandState.SUCCEEDED.value
    assert COMMAND_TRANSITIONS[CommandState.SUCCEEDED] == frozenset()
    assert STEP_TRANSITIONS[StepState.SUPERSEDED] == frozenset()
