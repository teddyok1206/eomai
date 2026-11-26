"""The actual Catalog source/Artifact path for two isolated synthetic students."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_report_requests import KakaoReportBatchCreate
from eom_catalog_contracts.kakao_students import KakaoStudentRename
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_report_evidence import KakaoReportEvidencePreparer
from eom_catalog_service.kakao_report_input_store import KakaoReportInputStore
from eom_catalog_service.kakao_report_sources import KakaoReportSources
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_catalog_service.kakao_source_models import KakaoStudentArchiveUpdateRecord
from eom_catalog_service.kakao_source_service import KakaoSourceService
from eom_catalog_service.kakao_student_archive_updates import record_student_archive_update
from eom_catalog_service.kakao_student_service import KakaoStudentService
from eom_kakao_archive_contracts.report_coupling import KakaoReportPeriod
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from sqlalchemy import func, update

from tests.integration.test_kakao_archive_storage import make_actor
from tests.integration.test_kakao_room_storage import admit, student_and_map
from tests.integration.test_kakao_source_storage import source_store as source_store

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


@pytest.fixture
def report_source_writer(source_store):
    engine, _, _, old_sources, artifacts, _, _, _ = source_store
    created = []

    def record(session, source):
        record_student_archive_update(session, source)
        created.append(source.source_revision_id)

    source_writer = KakaoSourceService(
        engine,
        artifacts=artifacts,
        authorize_capture=lambda session, principal, admission: old_sources.authorization(
            principal
        ).authorize_capture(session, admission),
        record_student_archive=record,
    )
    try:
        yield source_writer
    finally:
        # These sources are valid report inputs even before their NAS projection.
        # After the test, do not leave a global due obligation for another case.
        queue = KakaoStudentArchiveUpdateRecord
        with engine.begin() as connection:
            connection.execute(
                update(queue)
                .where(queue.source_revision_id.in_(created), queue.state == "PENDING")
                .values(
                    state="WITHHELD",
                    next_attempt_at=None,
                    completed_at=func.now(),
                    last_error="KAKAO_REPORT_FIXTURE_END",
                )
            )


def test_report_inputs_pin_two_students_separately_and_stop_on_remap(
    source_store, report_source_writer, monkeypatch
):
    engine, actor, binding, _, artifacts, _, _, prepare = source_store
    binding_id = binding.source_binding_id
    source_writer = report_source_writer
    rooms = KakaoRoomService(engine)
    students, values = [], []
    for content in ("물리 질문 1", "지구 질문 2"):
        room, _ = admit(engine, (actor, binding, rooms))
        student, map_command = student_and_map(engine, actor, room.room)
        rooms.command_room(
            actor,
            binding_id,
            room.room.room_id,
            map_command,
            idempotency_key="report-map-" + uuid4().hex,
        )
        value, _ = prepare(
            room_id=room.room.room_id,
            texts=(
                f"{content} private-name 010-0000-0000 https://example.test/secret",
                "같은 문장",
                "같은 문장",
                "합성 답변",
            ),
            roles=("student", "student", "student", "staff"),
        )
        values.append(
            source_writer.admit_source(actor, value, idempotency_key="report-input-" + uuid4().hex)
        )
        students.append(student)
    first, second = students
    scopes = KakaoReportSources(engine)
    request = KakaoReportBatchCreate(
        source_binding_id=binding_id,
        student_ids=(second.student_id, first.student_id),
        period=KakaoReportPeriod(
            start_date=date(2026, 11, 15), end_date_inclusive=date(2026, 11, 15)
        ),
    )
    a, b = scopes.select_for_request(actor, request)
    assert (a.student_id, b.student_id) == request.student_ids
    assert tuple(pin.resolution for pin in a.sources) == (values[1].manifest,)
    assert tuple(pin.resolution for pin in b.sources) == (values[0].manifest,)
    # No privilege is taken from the actor DTO's intentionally stale permission set.
    qna = make_actor(engine, role_key="QNA")
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        scopes.select_for_request(qna, request)
    owner_other = make_actor(engine)
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        scopes.select_for_request(owner_other, request)

    prep = KakaoReportEvidencePreparer(scopes, source_writer)
    first_input, second_input = prep.prepare(actor, b), prep.prepare(actor, a)
    for work, content, forbidden in (
        (first_input, "물리 질문 1", "지구 질문 2"),
        (second_input, "지구 질문 2", "물리 질문 1"),
    ):
        assert content in work.worker_input.messages[0].text
        wire = work.worker_input.encoded().decode()
        for private in (
            forbidden,
            "private-name",
            "010-0000",
            "https:",
            first.student_id,
            second.student_id,
            binding_id,
        ):
            assert private not in wire
        assert [entry.text for entry in work.worker_input.messages[1:3]] == ["같은 문장"] * 2
        assert len({entry.occurrence_id for entry in work.messages}) == 4
        assert len({entry.source_revision_id for entry in work.messages}) == 1

    KakaoStudentService(engine).command_student(
        actor,
        first.student_id,
        KakaoStudentRename(
            parent_revision_id=first.display_revision_id,
            expected_resource_version=first.resource_version,
            display_name="새 표시 이름",
        ),
        idempotency_key="report-rename-" + uuid4().hex,
    )
    assert prep.prepare(actor, b) == first_input  # Exact original preparation after rename.

    publisher = ControlFileSetPublisher(engine, artifacts.settings)
    store = KakaoReportInputStore(
        scopes, source_writer, artifacts, publisher, source_commit="a" * 40
    )
    child = "kakaoreportchild_" + uuid4().hex
    with ThreadPoolExecutor(max_workers=2) as pool:
        pair = tuple(pool.map(lambda _: store.publish_one(actor, child, b), range(2)))
    stored = pair[0]
    assert stored == pair[1] and stored.work == first_input.worker_input
    assert stored.index_pointer.artifact_revision_id == stored.input_pointer.artifact_revision_id
    assert stored.input_pointer.sha256 == stored.index.input_sha256
    assert stored.index.messages == first_input.messages and stored.index.selection == b
    restarted = KakaoReportInputStore(
        scopes, source_writer, artifacts, publisher, source_commit="b" * 40
    )
    monkeypatch.setattr(restarted._prepare, "prepare", lambda *_: pytest.fail("no new input"))
    assert restarted.publish_one(actor, child, b) == stored
    with pytest.raises(KakaoArchiveError, match="INPUT_SCOPE_MISMATCH"):
        restarted.open_exact(actor, child, a, stored.index_pointer)

    first_room_id = b.sources[0].room_id
    current = rooms.get_room(actor, binding_id, first_room_id)
    replaced_student, replacement = student_and_map(engine, actor, current)
    rooms.command_room(
        actor,
        binding_id,
        first_room_id,
        replacement,
        idempotency_key="report-remap-" + uuid4().hex,
    )
    with pytest.raises(KakaoArchiveError, match="SOURCE_SCOPE_CHANGED"):
        prep.prepare(actor, b)
    with pytest.raises(KakaoArchiveError, match="SOURCE_SCOPE_CHANGED"):
        restarted.open_exact(actor, child, b, stored.index_pointer)
    (replacement_scope,) = scopes.select_for_request(
        actor, request.model_copy(update={"student_ids": (replaced_student.student_id,)})
    )
    with pytest.raises(KakaoArchiveError, match="STUDENT_SOURCE_NOT_READY"):
        prep.prepare(actor, replacement_scope)
    assert prep.prepare(actor, a) == second_input
