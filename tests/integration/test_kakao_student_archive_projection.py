"""Accepted local capture → durable source obligation → private derived files, no live NAS."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_students import KakaoStudentRename
from eom_catalog_service import kakao_student_archive_composition
from eom_catalog_service.kakao_collection_attempt_service import KakaoCollectionAttemptService
from eom_catalog_service.kakao_collection_models import KakaoCollectionRunRecord
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_catalog_service.kakao_source_models import KakaoStudentArchiveUpdateRecord
from eom_catalog_service.kakao_source_service import KakaoSourceService
from eom_catalog_service.kakao_student_archive_rows import decode_student_archive_csv
from eom_catalog_service.kakao_student_archive_updates import (
    KakaoStudentArchiveUpdateStore,
    record_student_archive_update,
)
from eom_catalog_service.kakao_student_service import KakaoStudentService
from eom_orchestrator import kakao_student_archive
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.integration.test_kakao_collection_browser_storage import closed
from tests.integration.test_kakao_collection_source_access import attempt as attempt
from tests.integration.test_kakao_collection_source_access import browser as browser
from tests.integration.test_kakao_collection_source_access import cap as cap
from tests.integration.test_kakao_collection_source_access import collection as collection
from tests.integration.test_kakao_collection_source_access import expire_session
from tests.integration.test_kakao_collection_source_access import h as h
from tests.integration.test_kakao_collection_source_access import intake as intake
from tests.integration.test_kakao_room_storage import student_and_map
from tests.integration.test_kakao_source_storage import source_store as source_store
from tests.integration.test_kakao_staged_source_admission import admit
from tests.integration.test_kakao_staged_source_admission import staged as staged

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


def _student_for(engine, actor, binding, room):
    rooms = KakaoRoomService(engine)
    current = rooms.get_room(actor, binding, room)
    student, command = student_and_map(engine, actor, current)
    mapped = rooms.command_room(
        actor, binding, room, command, idempotency_key="archive-map-" + uuid4().hex
    )
    return student, mapped.room


def _enabled_attempt(staged):
    attempt = staged.attempt
    return KakaoCollectionAttemptService(
        attempt.engine,
        artifacts=attempt.artifacts,
        profile_id=attempt.service.profile_id,
        adapter_release_sha256=attempt.service.adapter_sha256,
        record_student_archive=record_student_archive_update,
    )


def _read_archive(root: Path, student):
    def no_photo(*_args):
        pytest.fail("archive read must not copy photos")

    view = kakao_student_archive.KakaoStudentArchivePublisher(root, no_photo).read_current(
        student.student_id, student.display_name, authorize=lambda: None
    )
    assert view is not None
    return view


def test_actual_source_archive_recovers_after_collection_closes_and_session_ends(
    staged, tmp_path, monkeypatch
):
    attempt = staged.attempt
    command = staged.data.command
    service = _enabled_attempt(staged)
    student, mapped = _student_for(
        attempt.engine, attempt.actor, command.source_binding_id, command.room_id
    )
    before_rename = KakaoStudentService(attempt.engine)
    before_rename.command_student(
        attempt.actor,
        student.student_id,
        KakaoStudentRename(
            parent_revision_id=student.display_revision_id,
            expected_resource_version=student.resource_version,
            display_name="합성 바뀐 표시",
        ),
        idempotency_key="archive-initial-folder-test-" + uuid4().hex,
    )
    browser_owner = attempt.browser.service
    attempt.browser.h.now = max(attempt.browser.h.now, datetime.now(UTC))
    browser_owner.request_stop(attempt.active.browser_run_id)
    browser_owner.accept_closed(
        attempt.active.browser_run_id,
        observe_stopped=lambda intent: closed(attempt.browser, intent),
    )
    source = admit(staged, service=service)
    source_id = source.resolution.source_revision_id
    service.finalize_one_room(command.execution.attempt_id)
    expire_session(attempt, "logout")
    for member in staged.files:
        (staged.workspace / member).unlink()

    with Session(attempt.engine) as session:
        obligation = session.get(KakaoStudentArchiveUpdateRecord, source_id)
        assert (obligation.state, obligation.mapping_revision_id, obligation.label_revision_id) == (
            "PENDING",
            mapped.mapping.mapping_revision_id,
            student.display_revision_id,
        )
        assert session.get(KakaoCollectionRunRecord, command.run_id).state in {
            "COMPLETED",
            "PARTIAL",
        }

    root = tmp_path / "student-view"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(kakao_student_archive_composition, "_PRIVATE_ROOT", root)
    opened = 0
    original_open = attempt.artifacts.open_verified_member

    def opening(**kwargs):
        nonlocal opened
        opened += 1
        return original_open(**kwargs)

    monkeypatch.setattr(attempt.artifacts, "open_verified_member", opening)
    coordinator = kakao_student_archive_composition.build_student_archive_projection(
        attempt.engine, service
    )
    original_replace = kakao_student_archive.os.replace

    def interrupt(actual, destination, **kwargs):
        if destination == "manifest.json":
            raise OSError("synthetic loss during folder publication")
        return original_replace(actual, destination, **kwargs)

    now = datetime.now(UTC)
    with monkeypatch.context() as patch:
        patch.setattr(kakao_student_archive.os, "replace", interrupt)
        assert coordinator.advance_once(now=now) == "RETRY"
    assert coordinator.advance_once(now=now + timedelta(seconds=1)) == "IDLE"
    restarted = kakao_student_archive_composition.build_student_archive_projection(
        attempt.engine, service
    )
    assert restarted.advance_once(now=now + timedelta(seconds=6)) == "PUBLISHED"
    assert restarted.advance_once(now=now + timedelta(seconds=25)) == "IDLE"
    result = _read_archive(root, student)
    assert result.manifest.generation == 1
    assert result.manifest.rooms[0].source_resolution == source.manifest
    assert result.manifest.rooms[0].coverage == "UNKNOWN"
    assert result.manifest.csv.row_count == 2 and len(result.manifest.photos) == 1
    assert opened == 1  # Two valid occurrences of one original do not recopy bytes.
    assert list(root.iterdir()) == [
        root
        / kakao_student_archive.student_archive_folder(student.student_id, student.display_name)
    ]
    with Session(attempt.engine) as session:
        obligation = session.get(KakaoStudentArchiveUpdateRecord, source_id)
        assert obligation.state == "PUBLISHED" and obligation.attempt_count == 2


@pytest.mark.parametrize("remapped", [False, True])
def test_unmapped_or_reassigned_room_never_materializes_under_another_student(
    staged, tmp_path, monkeypatch, remapped
):
    attempt = staged.attempt
    command = staged.data.command
    service = _enabled_attempt(staged)
    if remapped:
        _student_for(attempt.engine, attempt.actor, command.source_binding_id, command.room_id)
    source = admit(staged, service=service)
    if remapped:
        _student_for(attempt.engine, attempt.actor, command.source_binding_id, command.room_id)

    root = tmp_path / "isolated-scope"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(kakao_student_archive_composition, "_PRIVATE_ROOT", root)
    coordinator = kakao_student_archive_composition.build_student_archive_projection(
        attempt.engine, service
    )
    assert coordinator.advance_once() == ("WITHHELD" if remapped else "IDLE")
    assert list(root.iterdir()) == []
    with Session(attempt.engine) as session:
        obligation = session.get(
            KakaoStudentArchiveUpdateRecord, source.resolution.source_revision_id
        )
        if remapped:
            assert obligation.state == "WITHHELD"
            assert obligation.last_error == "KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED"
        else:
            assert obligation is None


def test_successive_accepted_csv_snapshots_keep_prior_occurrences_and_latest_view(
    source_store, tmp_path, monkeypatch
):
    engine, actor, binding, reader, artifacts, _allowed, _, prepare = source_store
    first, _ = prepare(texts=("이전 질문", "같은 문장", "같은 문장"))
    student, _ = _student_for(engine, actor, binding.source_binding_id, first.room_id)
    service = KakaoSourceService(
        engine,
        artifacts=artifacts,
        authorize_capture=lambda session, principal, admission: reader.authorization(
            principal
        ).authorize_capture(session, admission),
        record_student_archive=record_student_archive_update,
    )
    root = tmp_path / "successive"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(kakao_student_archive_composition, "_PRIVATE_ROOT", root)
    coordinator = kakao_student_archive_composition.build_student_archive_projection(
        engine,
        SimpleNamespace(
            artifacts=artifacts,
            sources=service,
            accepted_source_access=lambda _attempt: service.authorization(actor),
        ),
    )
    a = service.admit_source(actor, first, idempotency_key="archive-first-" + uuid4().hex)
    b, _ = prepare(previous=a.resolution, texts=("늦게 받은 질문",))
    second = service.admit_source(actor, b, idempotency_key="archive-next-" + uuid4().hex)

    now = datetime.now(UTC)
    store = KakaoStudentArchiveUpdateStore(engine)
    owed = store.next_owed(now)
    assert owed.source_revision_id == a.resolution.source_revision_id
    store.mark_outcome(owed, now, error_code="KAKAO_STUDENT_ARCHIVE_PUBLICATION_UNAVAILABLE")
    assert store.next_owed(now + timedelta(seconds=1)) is None  # no skipping a short window
    assert coordinator.advance_once(now=now + timedelta(seconds=6)) == "PUBLISHED"
    assert coordinator.advance_once(now=now + timedelta(seconds=7)) == "PUBLISHED"
    newest = _read_archive(root, student)
    rows = decode_student_archive_csv(newest.csv, expected=newest.manifest.csv)
    assert [row.message for row in rows] == [
        "이전 질문",
        "같은 문장",
        "같은 문장",
        "늦게 받은 질문",
    ]
    assert newest.manifest.generation == 2
    assert newest.manifest.rooms[0].source_revision_id == second.resolution.source_revision_id
    with Session(engine) as session:
        assert set(
            session.scalars(
                select(KakaoStudentArchiveUpdateRecord.state).where(
                    KakaoStudentArchiveUpdateRecord.student_id == student.student_id
                )
            )
        ) == {"PUBLISHED"}
