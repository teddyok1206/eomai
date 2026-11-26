"""Accepted local capture → durable source obligation → private derived files, no live NAS."""

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_report_requests import KakaoReportBatchCreate
from eom_catalog_contracts.kakao_students import KakaoStudentRename
from eom_catalog_service import kakao_student_archive_composition
from eom_catalog_service.kakao_collection_attempt_service import KakaoCollectionAttemptService
from eom_catalog_service.kakao_collection_models import KakaoCollectionRunRecord
from eom_catalog_service.kakao_collection_source_composition import admit_staged_kakao_open_room
from eom_catalog_service.kakao_report_input_store import KakaoReportInputStore
from eom_catalog_service.kakao_report_sources import KakaoReportSources
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_catalog_service.kakao_source_models import KakaoStudentArchiveUpdateRecord
from eom_catalog_service.kakao_source_service import KakaoSourceService
from eom_catalog_service.kakao_student_archive_rows import decode_student_archive_csv
from eom_catalog_service.kakao_student_archive_updates import (
    KakaoStudentArchiveUpdateStore,
    record_student_archive_update,
)
from eom_catalog_service.kakao_student_service import KakaoStudentService
from eom_kakao_archive_contracts.capture import CsvMember
from eom_kakao_archive_contracts.manual_observation import ManualDocument
from eom_kakao_archive_contracts.open_room_download import (
    OpenRoomDownloadReceiptV2,
    SameRoomPhotoReceipt,
)
from eom_kakao_archive_contracts.render import sha256
from eom_kakao_archive_contracts.report_coupling import KakaoReportPeriod
from eom_orchestrator import kakao_student_archive
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.integration.test_kakao_collection_browser_storage import closed
from tests.integration.test_kakao_collection_source_access import attempt as attempt
from tests.integration.test_kakao_collection_source_access import browser as browser
from tests.integration.test_kakao_collection_source_access import cap as cap
from tests.integration.test_kakao_collection_source_access import collection as collection
from tests.integration.test_kakao_collection_source_access import expire_session, photo
from tests.integration.test_kakao_collection_source_access import h as h
from tests.integration.test_kakao_collection_source_access import intake as intake
from tests.integration.test_kakao_room_storage import student_and_map
from tests.integration.test_kakao_source_storage import source_store as source_store
from tests.integration.test_kakao_staged_source_admission import admit
from tests.integration.test_kakao_staged_source_admission import staged as staged
from tests.unit.test_kakao_archive_rules import csv_bytes
from tests.unit.test_kakao_photo_alignment import document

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


@pytest.mark.parametrize("capture", ["same_room", "other_room", "not_an_image"])
def test_room_only_photo_survives_replay_and_stays_out_of_questions(
    staged, tmp_path, monkeypatch, capture
):
    attempt, data = staged.attempt, staged.data
    command = data.command
    service = _enabled_attempt(staged)
    student, _ = _student_for(
        attempt.engine, attempt.actor, command.source_binding_id, command.room_id
    )
    room = ("channel-one", "room-one")
    service.prepare_auto_room(data.reserved.attempt_id, space_key="scope", expected_room=room)

    def observation(room_key):
        return ManualDocument.model_validate(
            document(
                [
                    ("text", "고유 질문"),
                    ("photo", f"/api/profiles/{room[0]}/chats/{room_key}/a/b/image"),
                ],
                path=f"/space/scope/channel/{room[0]}/chats",
            )
        )

    source_raw = csv_bytes(
        [
            ["2026-11-16 12:00:00", "anonymous", "고유 질문"],
            ["2026-11-16 12:00:01", "anonymous", "사진"],
        ]
    )
    image = b"not an image" if capture == "not_an_image" else photo()
    receipt = OpenRoomDownloadReceiptV2(
        command_sha256=data.command_pointer.sha256,
        started_at=data.report.observed_start_at,
        ended_at=data.report.observed_end_at,
        raw_csv=CsvMember(
            relative_path="outputs/source.csv",
            sha256=sha256(source_raw),
            size_bytes=len(source_raw),
        ),
        csv_document=observation(room[1]),
        photos=(),
        same_room_photos=(
            SameRoomPhotoReceipt(
                relative_path="outputs/photo-1.bin",
                document=observation("other-room" if capture == "other_room" else room[1]),
                sha256=sha256(image),
                size_bytes=len(image),
            ),
        ),
        unresolved_visible_bubbles=1,
    )
    staged_files = {
        "outputs/source.csv": source_raw,
        "outputs/photo-1.bin": image,
        "outputs/open-room.json": receipt.encoded(),
    }
    for name, raw in staged_files.items():
        path = staged.workspace / name
        path.write_bytes(raw)
        path.chmod(0o640)
    browser = attempt.browser
    browser.h.now = max(browser.h.now, datetime.now(UTC))
    browser.service.request_stop(attempt.active.browser_run_id)
    browser.service.accept_closed(
        attempt.active.browser_run_id, observe_stopped=lambda intent: closed(browser, intent)
    )

    def adopt():
        return admit_staged_kakao_open_room(
            service,
            data.reserved.attempt_id,
            output_root=staged.root,
            worker_uid=os.getuid(),
            control_gid=os.getgid(),
            expected_room=room,
            result_publisher=staged.publisher,
            source_commit="b" * 40,
            idempotency_key=staged.key,
            expected_source_revision_id=None,
            expected_resource_version=0,
        )

    accepted = adopt()
    for name in staged_files:
        (staged.workspace / name).unlink()
    assert not accepted.resolution.admission.attachments
    assert adopt().replayed
    access = service.accepted_source_access(data.reserved.attempt_id)
    material = service.sources.resolve_archive_material(
        access,
        command.source_binding_id,
        command.room_id,
        source_revision_id=accepted.resolution.source_revision_id,
    )
    assert not any(row.attachments for row in material.normalization.messages)
    if capture == "other_room":
        assert material.photo_review is None
    else:
        review = material.photo_review
        assert review is not None
        assert review.pointer.artifact_revision_id == (
            accepted.resolution.admission.authority.capture_result.artifact_revision_id
        )
        assert review.evidence.handoff_sha256 == sha256(receipt.encoded())
        assert review.evidence.rejected_count == int(capture == "not_an_image")
        if capture == "same_room":
            assert len(review.evidence.photos) == 1
            candidate = review.evidence.photos[0]
            assert candidate.disposition == "UNASSIGNED" and candidate.reason == "DIRECT_SAME_ROOM"
            assert candidate.original.sha256 == sha256(image)
            assert "row_ordinal" not in candidate.model_dump()
            scopes = KakaoReportSources(attempt.engine)
            (selected,) = scopes.select_for_request(
                attempt.actor,
                KakaoReportBatchCreate(
                    source_binding_id=command.source_binding_id,
                    student_ids=(student.student_id,),
                    period=KakaoReportPeriod(
                        start_date=date(2026, 11, 16), end_date_inclusive=date(2026, 11, 16)
                    ),
                ),
            )
            store = KakaoReportInputStore(
                scopes, service.sources, attempt.artifacts, staged.publisher, source_commit="b" * 40
            )
            report = store.publish_one(attempt.actor, "kakaoreportchild_" + uuid4().hex, selected)
            assert report.work.photos[0].existing_message_key is None
            assert report.index.photos[0].review_evidence == review.pointer
            assert report.index.photos[0].original == candidate.original
            assert report.index.media_incomplete
            assert {m.time_basis for m in report.work.messages} == {"CSV_LOCAL_UNVERIFIED"}
    root = tmp_path / "unassigned"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(kakao_student_archive_composition, "_PRIVATE_ROOT", root)
    coordinator = kakao_student_archive_composition.build_student_archive_projection(
        attempt.engine, service
    )
    assert coordinator.advance_once() == "PUBLISHED"
    view = _read_archive(root, student)
    assert view.manifest.csv.row_count == 2
    assert len(view.manifest.photos) == int(capture == "same_room")
    if capture == "same_room":
        (folder,) = root.iterdir()
        (stored,) = (folder / "사진").iterdir()
        assert stored.read_bytes() == image
    assert coordinator.advance_once() == "IDLE"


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
