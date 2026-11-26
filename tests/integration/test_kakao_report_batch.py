"""Order/replay and real storage; the injected Workflow adapter is synthetic."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_report_requests import KakaoReportBatchCreate
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_report_batch_execution import (
    KakaoReportBatchExecution,
    ReportWorkflowCompleted,
    ReportWorkflowFailed,
    ReportWorkflowPending,
    ReportWorkflowUnavailable,
)
from eom_catalog_service.kakao_report_batch_models import (
    KakaoReportBatchRecord,
    KakaoReportChildRecord,
)
from eom_catalog_service.kakao_report_batch_service import (
    KakaoReportBatchService,
    ReportWorkflowLink,
    _child_pin,
)
from eom_catalog_service.kakao_report_input_store import KakaoReportInputStore
from eom_catalog_service.kakao_report_sources import KakaoReportSources
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_identity_service.models import ApiSessionRecord, OperatorRoleAssignmentRecord
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.report_coupling import (
    KakaoReportCouplingResult,
    KakaoReportPeriod,
    KakaoReportQuestionGroup,
)
from eom_operator_identity import PermissionKey
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_protocol.artifact_members import ArtifactMemberPointer
from eom_workflow.compiler import compile_definition
from eom_workflow.kakao_concept_request import KakaoConceptWorkflowRequest
from eom_workflow.kakao_report_request import REPORT_RESULT_MEMBER, REPORT_RESULT_REF
from eom_workflow_runner.models import WorkflowCommandRecord, WorkflowInstanceRecord
from eom_workflow_runner.repository import (
    CommandType,
    create_workflow_instance,
    enqueue_command,
    import_workflow_definition,
)
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.integration.test_kakao_archive_storage import make_actor
from tests.integration.test_kakao_report_evidence import (
    report_source_writer as report_source_writer,
)
from tests.integration.test_kakao_room_storage import admit, student_and_map
from tests.integration.test_kakao_source_storage import source_store as source_store
from tests.unit.test_kakao_concept_contracts import plan_request
from tests.unit.test_kakao_concept_workflow_contracts import work_value

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


class SyntheticWorkflow:
    """Uses the official real queue transaction, but does not enable or call a worker."""

    def __init__(self, engine):
        self.engine = engine
        self.outcomes = {}
        self.interrupt_next = False
        self.submissions = []
        recipe = Path(__file__).resolve().parents[2] / "config/workflows/kakao-concepts.v1.yaml"
        compiled = compile_definition(recipe, {"support"})
        with Session(engine, expire_on_commit=False) as session, session.begin():
            definition, _ = import_workflow_definition(session, compiled)
            session.expunge(definition)
            self.definition = definition

    @staticmethod
    def key(child_id):
        return "synthetic-kakao-report:" + child_id

    def reauthorize(self, _session, *, operator_id, work):
        assert operator_id.startswith("operator_")
        return work

    def submit(self, session, child, prepared):
        key = self.key(child.access.child_id)
        concept_fixture = plan_request().model_copy(
            update={"task_id": "kakaoconcepttask_" + child.access.child_id.split("_", 1)[1]}
        )
        workflow, _ = create_workflow_instance(
            session,
            definition=self.definition,
            request=KakaoConceptWorkflowRequest(work_input=work_value(concept_fixture)),
            idempotency_key=key,
            actor_type="human",
            actor_id=child.access.owner_operator_id,
            kakao_concept_authorizer=self,
        )
        command, _ = enqueue_command(
            session,
            workflow_id=workflow.workflow_id,
            command_type=CommandType.START_WORKFLOW,
            payload={},
            actor_type="human",
            actor_id=child.access.owner_operator_id,
            source="synthetic_kakao_report",
            idempotency_key=key + ":start",
        )
        if self.interrupt_next:
            self.interrupt_next = False
            raise ReportWorkflowUnavailable("synthetic loss after both Workflow writes")
        self.submissions.append((child.access.child_id, prepared.input_pointer.sha256))
        return ReportWorkflowLink(workflow.workflow_id, command.command_id)

    def observe(self, child):
        with Session(self.engine) as session:
            workflow = session.get(WorkflowInstanceRecord, child.workflow.workflow_id)
            command = session.get(WorkflowCommandRecord, child.workflow.start_command_id)
            assert workflow is not None and command is not None
            assert workflow.idempotency_key == self.key(child.access.child_id)
            assert command.workflow_id == workflow.workflow_id
        return self.outcomes.get(child.access.child_id, ReportWorkflowPending())


@pytest.fixture
def batch_case(source_store, report_source_writer, request):
    engine, actor, binding, _, artifacts, _, _, prepare = source_store
    binding_id, rooms = binding.source_binding_id, KakaoRoomService(engine)
    people = []
    for index, text in enumerate(("개별 질문 하나", "다른 학생 질문")):
        room, _ = admit(engine, (actor, binding, rooms))
        student, mapping = student_and_map(engine, actor, room.room)
        rooms.command_room(
            actor,
            binding_id,
            room.room.room_id,
            mapping,
            idempotency_key="report-batch-mapping-" + uuid4().hex,
        )
        photos = None
        if index == 0 and getattr(request, "param", False):
            from tests.unit.test_kakao_concept_materialization import image_bytes

            photos = {1: (image_bytes(size=(64, 48)), 64, 48)}
        value, _ = prepare(
            room_id=room.room.room_id,
            texts=(text, "합성 답변"),
            roles=("student", "staff"),
            photos=photos,
        )
        report_source_writer.admit_source(
            actor, value, idempotency_key="report-batch-source-" + uuid4().hex
        )
        people.append(student.student_id)
    command = KakaoReportBatchCreate(
        source_binding_id=binding_id,
        student_ids=tuple(people),
        period=KakaoReportPeriod(
            start_date=date(2026, 11, 15), end_date_inclusive=date(2026, 11, 15)
        ),
    )
    scopes = KakaoReportSources(engine)
    batches = KakaoReportBatchService(scopes)
    inputs = KakaoReportInputStore(
        scopes,
        report_source_writer,
        artifacts,
        ControlFileSetPublisher(engine, artifacts.settings),
        source_commit="c" * 40,
    )
    try:
        yield engine, actor, artifacts, command, batches, inputs
    finally:
        # Retire only this fixture's unfinished intent after any failed assertion.
        # The placeholder Workflow runner is never enabled in these tests.
        while True:
            with Session(engine) as session:
                current = session.execute(
                    select(KakaoReportBatchRecord, KakaoReportChildRecord)
                    .join(
                        KakaoReportChildRecord,
                        (KakaoReportChildRecord.batch_id == KakaoReportBatchRecord.batch_id)
                        & (KakaoReportChildRecord.ordinal == KakaoReportBatchRecord.next_ordinal),
                    )
                    .where(
                        KakaoReportBatchRecord.source_binding_id == binding_id,
                        KakaoReportBatchRecord.owner_operator_id == actor.operator_id,
                        KakaoReportBatchRecord.due_at.is_not(None),
                    )
                    .limit(1)
                ).one_or_none()
                if current is None:
                    break
                pin = _child_pin(current[0], current[1])
            assert batches.failed(pin, "KAKAO_REPORT_RETIRED_TEST_FIXTURE", datetime.now(UTC))


def _result_artifact(tmp_path, artifacts, input_sha256):
    result = KakaoReportCouplingResult(
        input_sha256=input_sha256,
        groups=(
            KakaoReportQuestionGroup(
                student_message_keys=("M0001",), reply_message_keys=("M0002",)
            ),
        ),
        photo_candidates=(),
    )
    payload = canonical_bytes(result.model_dump(mode="json"))
    local = tmp_path / REPORT_RESULT_MEMBER
    local.write_bytes(payload)
    publication = artifacts.commit_file_set(
        files={REPORT_RESULT_MEMBER: local},
        primary_file=REPORT_RESULT_MEMBER,
        artifact_type="synthetic-report",
        idempotency_key="test-kakao-draft-" + uuid4().hex,
        request={"synthetic": True},
        result={},
        file_metadata={
            REPORT_RESULT_MEMBER: {
                "schema_ref": REPORT_RESULT_REF,
                "media_type": "application/json",
            }
        },
        expected_file_sha256={REPORT_RESULT_MEMBER: sha256(payload)},
    )
    return ArtifactMemberPointer(
        artifact_id=publication.artifact_id,
        artifact_revision_id=publication.revision_id,
        schema_ref=REPORT_RESULT_REF,
        media_type="application/json",
        member_path=REPORT_RESULT_MEMBER,
        sha256=publication.content_hash,
    )


@pytest.mark.parametrize("last_outcome", ["misbound", "runner_failed"])
def test_concurrent_acceptance_strict_order_then_reopen_same_draft(
    batch_case, tmp_path, last_outcome
):
    engine, actor, artifacts, command, batches, inputs = batch_case
    binding, key = command.source_binding_id, "kakao-batch-replay-" + uuid4().hex
    barrier = Barrier(2)

    def create(_):
        barrier.wait(timeout=10)
        return batches.create(actor, command, idempotency_key=key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        both = tuple(pool.map(create, range(2)))
    assert both[0] == both[1]
    initial = both[0]
    a, b = initial.children
    with pytest.raises(KakaoArchiveError, match="IDEMPOTENCY_CONFLICT"):
        batches.create(
            actor,
            command.model_copy(update={"student_ids": command.student_ids[::-1]}),
            idempotency_key=key,
        )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        batches.get(make_actor(engine, role_key="QNA"), binding, initial.batch_id)
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        batches.get(make_actor(engine), binding, initial.batch_id)
    later = batches.owned_child(actor, binding, initial.batch_id, b.child_id)
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        inputs.publish_one(later.access, b.child_id, later.access.selection)

    # Direct out-of-order writes are rejected by the storage constraints as well.
    with engine.begin() as session, pytest.raises(DBAPIError, match="CHILD_TRANSITION_INVALID"):
        session.execute(
            update(KakaoReportChildRecord)
            .where(KakaoReportChildRecord.child_id == b.child_id)
            .values(
                state="FAILED",
                completed_at=datetime.now(UTC),
                error_code="KAKAO_REPORT_TEST_NOT_ALLOWED",
            )
        )
    runtime = SyntheticWorkflow(engine)
    execution = KakaoReportBatchExecution(batches, inputs, artifacts, runtime)
    now = datetime.now(UTC)
    assert execution.advance_once(now=now) == "PREPARED"
    runtime.interrupt_next = True
    assert execution.advance_once(now=now) == "DEFERRED"
    with Session(engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(WorkflowInstanceRecord)
                .where(WorkflowInstanceRecord.idempotency_key == runtime.key(a.child_id))
            )
            == 0
        )
    now += timedelta(seconds=21)
    barrier = Barrier(2)

    def advance(_):
        barrier.wait(timeout=10)
        return execution.advance_once(now=now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        progress = tuple(pool.map(advance, range(2)))
    assert progress.count("SUBMITTED") == 1
    assert len(runtime.submissions) == 1 and runtime.submissions[0][0] == a.child_id
    assert execution.advance_once(now=now) in {"IDLE", "DEFERRED"}
    assert tuple(c.state for c in batches.get(actor, binding, initial.batch_id).children) == (
        "SUBMITTED",
        "WAITING",
    )
    result = _result_artifact(tmp_path, artifacts, runtime.submissions[0][1])
    runtime.outcomes[a.child_id] = ReportWorkflowCompleted(result)
    now += timedelta(seconds=6)
    assert execution.advance_once(now=now) == "DRAFT_READY"
    draft = execution.reopen_draft(actor, binding, initial.batch_id, a.child_id)
    assert draft.result == result and draft.draft.review_required
    assert draft.draft.groups[0].reply_message_keys == ("M0002",)
    restarted = KakaoReportBatchExecution(batches, inputs, artifacts, runtime)
    assert restarted.reopen_draft(actor, binding, initial.batch_id, a.child_id) == draft
    assert len(runtime.submissions) == 1
    assert restarted.advance_once(now=now) == "PREPARED"
    assert restarted.advance_once(now=now) == "SUBMITTED"
    assert [key for key, _ in runtime.submissions] == [a.child_id, b.child_id]
    # A previous child's valid model output is not valid for this student's bound input.
    runtime.outcomes[b.child_id] = (
        ReportWorkflowCompleted(result)
        if last_outcome == "misbound"
        else ReportWorkflowFailed("FAILED")
    )
    assert restarted.advance_once(now=now) == "FAILED"
    assert restarted.advance_once(now=now) == "IDLE"
    final = batches.create(actor, command, idempotency_key=key)
    assert tuple(c.state for c in final.children) == ("DRAFT_READY", "FAILED")
    assert final.children[1].error_code == (
        "KAKAO_REPORT_RESULT_EVIDENCE_INVALID"
        if last_outcome == "misbound"
        else "KAKAO_REPORT_WORKFLOW_FAILED"
    )
    assert restarted.reopen_draft(actor, binding, initial.batch_id, a.child_id) == draft


def test_accepted_background_scope_works_after_logout_but_not_role_revocation(batch_case):
    engine, actor, artifacts, command, batches, inputs = batch_case
    initial = batches.create(actor, command, idempotency_key="report-role-" + uuid4().hex)
    now = datetime.now(UTC)
    active = batches.due(now)
    assert active is not None and active.status == initial.children[0]
    with Session(engine) as session, pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        active.access.authorize_operator(session, PermissionKey.KAKAO_ARCHIVE_COLLECT)
    with engine.begin() as connection:
        connection.execute(
            update(ApiSessionRecord)
            .where(ApiSessionRecord.api_session_id == actor.session_id)
            .values(revoked_at=now)
        )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        batches.get(actor, command.source_binding_id, initial.batch_id)
    execution = KakaoReportBatchExecution(batches, inputs, artifacts, SyntheticWorkflow(engine))
    assert execution.advance_once(now=now) == "PREPARED"
    with engine.begin() as connection:
        connection.execute(
            update(OperatorRoleAssignmentRecord)
            .where(OperatorRoleAssignmentRecord.operator_id == actor.operator_id)
            .values(revoked_at=now)
        )
    assert execution.advance_once(now=now) == "FAILED"
    assert execution.advance_once(now=now) == "FAILED"
    assert execution.advance_once(now=now) == "IDLE"
    with Session(engine) as session:
        children = tuple(
            session.scalars(
                select(KakaoReportChildRecord)
                .where(KakaoReportChildRecord.batch_id == initial.batch_id)
                .order_by(KakaoReportChildRecord.ordinal)
            )
        )
        assert all(child.error_code == "KAKAO_REPORT_SOURCE_ACCESS_REVOKED" for child in children)
        assert all(child.workflow_id is None for child in children)
