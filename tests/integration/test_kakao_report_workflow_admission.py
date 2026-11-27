"""Report admission uses the real PostgreSQL preset, Workflow and command boundaries."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_report_batch_execution import KakaoReportBatchExecution
from eom_catalog_service.kakao_report_batch_service import KakaoReportBatchService
from eom_catalog_service.kakao_report_sources import KakaoReportSources
from eom_catalog_service.kakao_report_workflow import KakaoReportWorkflowAdapter
from eom_identifiers import content_sha256
from eom_orchestrator.control_models import (
    ExecutionPresetRecord,
    ExecutionPresetRevisionRecord,
    ResolvedExecutionPlanRecord,
)
from eom_orchestrator.control_service import (
    publish_capacity_policy_revision,
    publish_execution_preset_revision,
    record_capacity_policy_revision,
    record_execution_preset_revision,
)
from eom_orchestrator.repository import ensure_protocol_version
from eom_workflow.compiler import compile_definition
from eom_workflow.control_plane import WorkerRole
from eom_workflow.kakao_report_plan import KakaoReportExecutionPlan
from eom_workflow.kakao_report_request import (
    REPORT_DEFINITION_KEY,
    REPORT_ROLE_PROTOCOL,
    KakaoReportWorkflowRequest,
)
from eom_workflow.schemas import role_schema_bundle_hash
from eom_workflow.shared_worker_capacity import SharedWorkerCapacityPolicy
from eom_workflow_runner.models import WorkflowCommandRecord, WorkflowInstanceRecord
from eom_workflow_runner.repository import import_workflow_definition
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tests.integration.test_content_planning_runtime_role import catalog_role as catalog_role
from tests.integration.test_control_plane_persistence import _complete_control_plane
from tests.integration.test_kakao_archive_storage import make_actor
from tests.integration.test_kakao_report_batch import (
    batch_case as batch_case,
)
from tests.integration.test_kakao_report_batch import (
    report_source_writer as report_source_writer,
)
from tests.integration.test_kakao_report_batch import (
    source_store as source_store,
)
from tests.unit.test_shared_worker_capacity import capacity_value

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


def _publish_test_preset(engine, *, instruction=None):
    identity = uuid4().hex
    compiled = compile_definition(
        ROOT / "config/workflows/kakao-student-report.v1.yaml", {"support"}
    )
    with Session(engine) as session, session.begin():
        original, _, _ = _complete_control_plane(session, roles=tuple(WorkerRole))
        capacity = SharedWorkerCapacityPolicy.model_validate(
            capacity_value()
            | {
                "capacity_policy_id": f"capacity_{identity}",
                "capacity_policy_revision_id": f"capacityrev_{identity}",
            }
        ).model_dump(mode="json", exclude={"content_sha256"})
        row = record_capacity_policy_revision(
            session,
            policy_key="report-test-" + identity,
            document=capacity | {"content_sha256": content_sha256(capacity)},
            created_by="disposable-report-test",
        )
        publish_capacity_policy_revision(
            session,
            capacity_policy_id=row.capacity_policy_id,
            capacity_policy_revision_id=row.capacity_policy_revision_id,
        )
        base_plan = session.get(ResolvedExecutionPlanRecord, original)
        base = session.get(ExecutionPresetRevisionRecord, base_plan.preset_revision_id)
        preset = deepcopy(base.canonical_document)
        previous = session.scalar(
            select(ExecutionPresetRecord).where(
                ExecutionPresetRecord.preset_key == REPORT_DEFINITION_KEY
            )
        )
        last = (
            session.get(ExecutionPresetRevisionRecord, previous.current_revision_id)
            if previous is not None
            else None
        )
        support = next(entry for entry in preset["role_policies"] if entry["role"] == "support")
        support["reference_bundle"] = None
        if instruction is not None:
            support["instruction_bundle"] = instruction.model_dump(mode="json")
        preset.pop("content_sha256")
        preset.update(
            preset_id=previous.preset_id if previous is not None else "execpreset_" + identity,
            preset_revision_id="execpresetrev_" + identity,
            revision_number=last.revision_number + 1 if last else 1,
            role_policies=[support],
            capacity_policy_revision_id=row.capacity_policy_revision_id,
            general_knowledge_policy="DENY",
            compatible_workflow_protocols=[REPORT_ROLE_PROTOCOL],
        )
        ensure_protocol_version(
            session, REPORT_ROLE_PROTOCOL, role_schema_bundle_hash(REPORT_ROLE_PROTOCOL)
        )
        revision = record_execution_preset_revision(
            session,
            preset_key=REPORT_DEFINITION_KEY,
            document=preset | {"content_sha256": content_sha256(preset)},
            created_by="disposable-report-test",
        )
        publish_execution_preset_revision(
            session, preset_id=revision.preset_id, preset_revision_id=revision.preset_revision_id
        )
        definition, _ = import_workflow_definition(session, compiled)
        assert definition.active


@pytest.fixture
def report_admission_role(catalog_role, creative_engine):
    # The disposable API role supplies the Catalog fixture's baseline grants.
    # Remove its preset write grant to match Catalog's production boundary.
    with catalog_role.connect() as connection:
        runtime = connection.scalar(text("SELECT current_user"))
        role = connection.dialect.identifier_preparer.quote_identifier(runtime)
        had_update = connection.scalar(
            text("SELECT has_table_privilege('app.execution_presets', 'UPDATE')")
        )
    if had_update:
        with creative_engine.begin() as connection:
            connection.exec_driver_sql(f"REVOKE UPDATE ON app.execution_presets FROM {role}")
    try:
        with catalog_role.connect() as connection:
            assert not connection.scalar(
                text("SELECT has_any_column_privilege('app.execution_presets', 'UPDATE')")
            )
        yield catalog_role
    finally:
        if had_update:
            with creative_engine.begin() as connection:
                connection.exec_driver_sql(f"GRANT UPDATE ON app.execution_presets TO {role}")


def test_two_advancers_make_one_existing_queue_command_for_the_first_student(
    batch_case, report_admission_role
):
    engine, actor, artifacts, command, _, inputs = batch_case
    _publish_test_preset(engine)
    batches = KakaoReportBatchService(KakaoReportSources(report_admission_role))
    execution = KakaoReportBatchExecution(
        batches, inputs, artifacts, KakaoReportWorkflowAdapter(batches.scopes)
    )
    batch = batches.create(actor, command, idempotency_key="report-runner-test-" + uuid4().hex)
    now = datetime.now(UTC) + timedelta(seconds=10)
    assert execution.advance_once(now=now) == "PREPARED"
    barrier = Barrier(2)

    def start():
        barrier.wait(timeout=15)
        return execution.advance_once(now=now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = tuple(pool.map(lambda _: start(), range(2)))
    assert results.count("SUBMITTED") == 1
    assert set(results) <= {"SUBMITTED", "STALE", "DEFERRED"}
    status = batches.get(actor, command.source_binding_id, batch.batch_id)
    assert [child.state for child in status.children] == ["SUBMITTED", "WAITING"]
    child = batches.due(now + timedelta(seconds=60))
    assert child is not None and child.access.child_id == status.children[0].child_id
    assert child.workflow is not None
    with Session(engine) as session:
        workflow = session.get(WorkflowInstanceRecord, child.workflow.workflow_id)
        commands = tuple(
            session.scalars(
                select(WorkflowCommandRecord).where(
                    WorkflowCommandRecord.workflow_id == workflow.workflow_id
                )
            )
        )
        record = session.scalar(
            select(ResolvedExecutionPlanRecord).where(
                ResolvedExecutionPlanRecord.workflow_id == workflow.workflow_id
            )
        )
        request = KakaoReportWorkflowRequest.model_validate(workflow.initial_request)
        plan = KakaoReportExecutionPlan.model_validate(record.canonical_document)
        assert request.work_input == plan.work_input
        assert plan.steps[0].worker_pool_key == "support"
        assert workflow.created_actor_id == actor.operator_id
        assert workflow.stage == "KNOWLEDGE_ANALYSIS"
        assert len(commands) == 1 and commands[0].command_id == child.workflow.start_command_id
    # A new Control publication must not replace the first child's exact plan on replay.
    _publish_test_preset(engine)
    rebuilt = KakaoReportBatchExecution(
        batches, inputs, artifacts, KakaoReportWorkflowAdapter(batches.scopes)
    )
    assert rebuilt.advance_once(now=now + timedelta(seconds=60)) == "DEFERRED"
    assert batches.get(actor, command.source_binding_id, batch.batch_id) == status
    with Session(engine) as session:
        current = session.get(ExecutionPresetRecord, plan.preset_id)
        assert current.current_revision_id != plan.preset_revision_id
        persisted = session.get(ResolvedExecutionPlanRecord, plan.plan_id)
        assert persisted.preset_revision_id == plan.preset_revision_id
        assert persisted.plan_sha256 == plan.plan_sha256


def test_qna_role_does_not_grant_report_source_access(batch_case):
    engine, _, _, command, batches, _ = batch_case
    assistant = make_actor(engine, role_key="QNA")
    with pytest.raises(KakaoArchiveError, match="KAKAO_ARCHIVE_PERMISSION_DENIED"):
        batches.create(assistant, command, idempotency_key="qna-report-denied-" + uuid4().hex)
