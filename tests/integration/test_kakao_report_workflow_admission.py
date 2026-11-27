"""Report admission uses the real PostgreSQL preset, Workflow and command boundaries."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_report_batch_execution import KakaoReportBatchExecution
from eom_catalog_service.kakao_report_batch_service import KakaoReportBatchService
from eom_catalog_service.kakao_report_input_store import KakaoReportInputStore
from eom_catalog_service.kakao_report_sources import KakaoReportSources
from eom_catalog_service.kakao_report_workflow import KakaoReportWorkflowAdapter
from eom_catalog_service.kakao_source_service import KakaoSourceService
from eom_catalog_service.runtime_privileges import (
    COLUMN_PRIVILEGES,
    TABLE_PRIVILEGES,
    catalog_runtime_privileges_ready,
)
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
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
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
def catalog_report_role(catalog_role, creative_engine):
    """Use exactly the Catalog table/column grants, not the disposable API superset."""
    expected_tables = {
        (table, privilege) for privilege, tables in TABLE_PRIVILEGES for table in tables
    }
    expected_columns = {
        (table, column, privilege)
        for privilege, table, columns in COLUMN_PRIVILEGES
        for column in columns
    }
    with catalog_role.connect() as connection:
        runtime = connection.scalar(text("SELECT current_user"))
    restore = []
    try:
        with creative_engine.begin() as connection:
            quote = connection.dialect.identifier_preparer.quote_identifier
            role = quote(runtime)
            api_table_grants = connection.execute(
                text(
                    "SELECT c.relname, p.privilege_type "
                    "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "CROSS JOIN LATERAL aclexplode(c.relacl) p "
                    "JOIN pg_roles r ON r.oid=p.grantee "
                    "WHERE n.nspname='app' AND c.relkind IN ('r','p') AND r.rolname=:role"
                ),
                {"role": runtime},
            ).all()
            api_column_grants = connection.execute(
                text(
                    "SELECT c.relname, a.attname, p.privilege_type "
                    "FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid "
                    "JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "CROSS JOIN LATERAL aclexplode(a.attacl) p "
                    "JOIN pg_roles r ON r.oid=p.grantee "
                    "WHERE n.nspname='app' AND c.relkind IN ('r','p') AND r.rolname=:role"
                ),
                {"role": runtime},
            ).all()
            extra_targets = [
                (privilege, f"app.{quote(table)}")
                for table, privilege in set(api_table_grants) - expected_tables
            ] + [
                (f"{privilege} ({quote(column)})", f"app.{quote(table)}")
                for table, column, privilege in set(api_column_grants) - expected_columns
            ]
            for privilege, target in extra_targets:
                connection.exec_driver_sql(f"REVOKE {privilege} ON {target} FROM {role}")
                restore.append(f"GRANT {privilege} ON {target} TO {role}")
            # Some required columns were previously covered by a broader API table grant.
            for table, column, privilege in sorted(expected_columns - set(api_column_grants)):
                if (table, privilege) not in expected_tables:
                    grant = f"{privilege} ({quote(column)}) ON app.{quote(table)}"
                    connection.exec_driver_sql(f"GRANT {grant} TO {role}")
                    restore.append(f"REVOKE {grant} FROM {role}")
        with catalog_role.connect() as connection:
            assert catalog_runtime_privileges_ready(connection)
            assert not connection.scalar(
                text("SELECT has_any_column_privilege('app.execution_presets', 'UPDATE')")
            )
        yield catalog_role
    finally:
        if restore:
            with creative_engine.begin() as connection:
                for statement in reversed(restore):
                    connection.exec_driver_sql(statement)


@pytest.fixture
def catalog_report_case(batch_case, report_source_writer, catalog_report_role):
    engine, actor, artifacts, command, _, _ = batch_case
    restricted_artifacts = CatalogArtifactService(catalog_report_role, artifacts.settings)
    sources = KakaoSourceService(
        catalog_report_role,
        artifacts=restricted_artifacts,
        authorize_capture=lambda session, actor, admission: report_source_writer.authorization(
            actor
        ).authorize_capture(session, admission),
    )
    scopes = KakaoReportSources(catalog_report_role)
    inputs = KakaoReportInputStore(
        scopes,
        sources,
        restricted_artifacts,
        ControlFileSetPublisher(catalog_report_role, artifacts.settings),
        source_commit="c" * 40,
    )
    return engine, actor, restricted_artifacts, command, KakaoReportBatchService(scopes), inputs


def test_two_advancers_make_one_existing_queue_command_for_the_first_student(catalog_report_case):
    engine, actor, artifacts, command, batches, inputs = catalog_report_case
    _publish_test_preset(engine)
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
