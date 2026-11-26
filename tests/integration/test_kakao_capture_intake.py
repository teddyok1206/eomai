"""Real bounded local readers and room owner in guarded disposable PostgreSQL."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from threading import Barrier
from time import sleep
from types import SimpleNamespace
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_capture_intake import ConfirmKakaoManualCapture
from eom_catalog_contracts.kakao_manual import KakaoManualRenew
from eom_catalog_contracts.kakao_manual_runtime_values import manual_profile_fence
from eom_catalog_contracts.kakao_report_requests import KakaoReportBatchCreate
from eom_catalog_contracts.kakao_source import (
    SUPERVISED_SOURCE_RESOLUTION_REF,
    KakaoSupervisedSourceResolution,
)
from eom_catalog_contracts.kakao_supervised_intake import (
    AdoptSupervisedSource,
    SupervisedSourceEvidencePin,
    SupervisedSourceHead,
    SupervisedSourceScope,
)
from eom_catalog_service import kakao_student_archive_composition
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_capability_service import KakaoCapabilityService
from eom_catalog_service.kakao_capture_intake_service import KakaoCaptureIntakeService
from eom_catalog_service.kakao_report_evidence import KakaoReportEvidencePreparer
from eom_catalog_service.kakao_report_sources import KakaoReportSources
from eom_catalog_service.kakao_source_models import (
    KakaoSourceCommandRecord,
    KakaoSourceRevisionRecord,
    KakaoStudentArchiveUpdateRecord,
)
from eom_catalog_service.kakao_source_service import KakaoSourceService
from eom_catalog_service.kakao_student_archive_rows import decode_student_archive_csv
from eom_catalog_service.kakao_student_archive_updates import record_student_archive_update
from eom_catalog_service.kakao_supervised_source_publication import KakaoSupervisedSourcePublication
from eom_catalog_service.kakao_supervised_source_workspace import KakaoSupervisedSourceWorkspace
from eom_identity_service.models import OperatorRecord
from eom_kakao_archive_contracts.render import sha256
from eom_kakao_archive_contracts.report_coupling import KakaoReportPeriod
from eom_kakao_archive_contracts.supervised_room import SupervisedRoomResult, SupervisedRoomStart
from eom_kakao_archive_contracts.supervised_source_evidence import (
    SOURCE_EVIDENCE_SUFFIX,
    SupervisedRetainedDownload,
    SupervisedRetainedPhoto,
    SupervisedSourceEvidence,
)
from eom_orchestrator import kakao_student_archive
from eom_orchestrator.kakao_download_inputs import (
    list_kakao_download_ids,
    read_kakao_download_metadata,
)
from eom_orchestrator.kakao_supervised_control import FixedKakaoSupervisedControl
from eom_orchestrator.models import ArtifactRecord
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tests.integration.test_kakao_archive_storage import make_actor
from tests.integration.test_kakao_collection_attempt_storage import photo as png_photo
from tests.integration.test_kakao_question_http import question_api, studio_api
from tests.integration.test_kakao_room_intake import h as h
from tests.integration.test_kakao_room_intake import intake as intake
from tests.integration.test_kakao_room_storage import student_and_map
from tests.unit.test_kakao_archive_rules import csv_bytes
from tests.unit.test_kakao_photo_alignment import GROUPS, document

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


@pytest.fixture
def capture_intake(intake):
    def metadata(fence, capture):
        return read_kakao_download_metadata(
            root=intake.root,
            fence=fence,
            capture_id=capture,
            worker_uid=os.getuid(),
            control_gid=os.getgid(),
        )

    def ids(fence):
        return list_kakao_download_ids(
            root=intake.root, fence=fence, worker_uid=os.getuid(), control_gid=os.getgid()
        )

    return SimpleNamespace(
        intake=intake,
        service=KakaoCaptureIntakeService(
            intake.engine,
            intake=intake.service,
            read_download=intake.reader,
            read_metadata=metadata,
            list_capture_ids=ids,
        ),
    )


def prepare_photo_pair(store):
    messages = ["앞의 문항", "질문\r\n이어서", "사진", "사진", "답변", "뒤의 문항"]
    page = "kakaopage_" + uuid4().hex
    csv = store.prepare(
        payload=csv_bytes([["2026-11-18 20:01:00", "synthetic", body] for body in messages]),
        page=page,
        document=document(GROUPS),
        target=dict(kind="BLOB", path=None),
    )
    photo = store.prepare(
        channel="channel1",
        room="room1",
        page=page,
        document=document(GROUPS),
        target=dict(kind="SAME_ORIGIN_PATH", path=GROUPS[1][1]),
    )
    return dict(
        source_binding_id=csv.source_binding_id,
        manual_lease_id=csv.manual_lease_id,
        csv_capture_id=csv.capture_id,
        photo_capture_id=photo.capture_id,
    )


def test_exact_photo_pair_reads_verified_payloads_without_publishing(capture_intake):
    h, service = capture_intake.intake, capture_intake.service
    pair = prepare_photo_pair(h)
    with Session(h.engine) as session:
        before = session.scalar(select(func.count()).select_from(ArtifactRecord))
    occurrence = service.inspect_photo_occurrence(h.actor, **pair)
    assert occurrence is not None and occurrence.row_ordinal == 3
    assert occurrence.association == "SEQUENCE_INFERRED"
    assert h.calls == [pair["csv_capture_id"], pair["photo_capture_id"]]
    assert service.inspect_photo_occurrence(h.actor, **pair) == occurrence
    with Session(h.engine) as session:
        assert session.scalar(select(func.count()).select_from(ArtifactRecord)) == before


def test_photo_pair_other_operator_and_tampered_payload_fail(capture_intake):
    h, service = capture_intake.intake, capture_intake.service
    pair = prepare_photo_pair(h)
    other = make_actor(h.engine)
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        service.inspect_photo_occurrence(other, **pair)
    assert not h.calls
    payload = h.run / pair["photo_capture_id"] / "payload.bin"
    original = payload.read_bytes()
    payload.write_bytes(b"!" + original[1:])
    with pytest.raises(KakaoArchiveError, match="MANUAL_CAPTURE_UNAVAILABLE"):
        service.inspect_photo_occurrence(h.actor, **pair)


def test_photo_pair_rechecks_current_actor_after_payload_reads(capture_intake, monkeypatch):
    h, service = capture_intake.intake, capture_intake.service
    pair = prepare_photo_pair(h)

    def revoked(fence, capture):
        result = h.reader(fence, capture)
        if capture == pair["photo_capture_id"]:
            with Session(h.engine) as session, session.begin():
                session.execute(
                    update(OperatorRecord)
                    .where(OperatorRecord.operator_id == h.actor.operator_id)
                    .values(must_change_password=True)
                )
        return result

    monkeypatch.setattr(service, "_read_download", revoked)
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        service.inspect_photo_occurrence(h.actor, **pair)


@pytest.mark.parametrize("operation", ["list", "photo"])
def test_capture_reads_survive_renewal_of_same_browser(capture_intake, monkeypatch, operation):
    h, service = capture_intake.intake, capture_intake.service
    pair = prepare_photo_pair(h)
    renewed = False

    def renew_once():
        nonlocal renewed
        if renewed:
            return
        h.h.now += timedelta(seconds=5)
        result = h.h.service.renew_session(
            h.actor,
            pair["manual_lease_id"],
            KakaoManualRenew(expected_grant_revision=1),
            idempotency_key="capture-read-renew-" + uuid4().hex,
            observe_runtime=lambda before: h.h.observe(before, gateway=True),
        )
        assert result.session.grant_revision == 2 and not result.replayed
        renewed = True

    if operation == "list":
        list_ids = service.list_capture_ids
        before = service.list_captures(h.actor, pair["source_binding_id"])

        def during_listing(fence):
            result = list_ids(fence)
            renew_once()
            return result

        monkeypatch.setattr(service, "list_capture_ids", during_listing)
        page = service.list_captures(h.actor, pair["source_binding_id"])
        assert page == before and len(page.items) == 2 and not h.calls
    else:

        def during_photo_read(fence, capture):
            result = h.reader(fence, capture)
            renew_once()
            return result

        monkeypatch.setattr(service, "_read_download", during_photo_read)
        occurrence = service.inspect_photo_occurrence(h.actor, **pair)
        assert occurrence is not None and occurrence.row_ordinal == 3
        assert h.calls == [pair["csv_capture_id"], pair["photo_capture_id"]]
    assert renewed


def prepare_supervised_group(
    capture_intake,
    *,
    registered=None,
    slot=1,
    payload=None,
    photo_payload=None,
):
    h, service = capture_intake.intake, capture_intake.service
    if registered is None:
        registered = h.service.confirm_room(
            h.actor,
            h.prepare(channel="channel1", room="room1"),
            idempotency_key="register-supervised-room-" + uuid4().hex,
        ).room
    else:
        h.h.now = datetime.now(UTC)
    h.calls.clear()
    binding = service.list_captures(h.actor, registered.source_binding_id)
    fence = manual_profile_fence(h.current)
    started_at = h.h.now
    start = SupervisedRoomStart(
        operation_id="kakaosupervised_" + uuid4().hex,
        lease_id=h.current.lease_id,
        slot=slot,
        fence=fence,
        source_binding_id=registered.source_binding_id,
        room_id=registered.room_id,
        binding_version=binding.binding_resource_version,
        space_key="workspace",
        channel_key="channel1",
        room_key="room1",
        created_at=started_at,
        expires_at=started_at + timedelta(seconds=45),
    )
    page = "kakaopage_" + uuid4().hex
    observed_doc = document(GROUPS, path=start.channel_path)
    csv = h.prepare(
        page=page,
        document=observed_doc,
        target=dict(kind="BLOB", path=None),
        payload=payload or csv_bytes([["2026-11-18 20:01:00", "synthetic", "질문"]]),
    )
    h.h.now += timedelta(milliseconds=10)
    photo = h.prepare(
        page=page,
        document=observed_doc,
        target=dict(kind="UNAVAILABLE", path=None),
        payload=photo_payload,
    )

    def reference(capture):
        data = service.read_metadata(fence, capture.capture_id)
        return SupervisedRetainedDownload(
            capture_id=capture.capture_id,
            receipt_sha256=sha256(data.receipt_bytes),
            observation_sha256=sha256(data.observation_bytes),
        )

    terminal = SupervisedRoomResult(
        operation_id=start.operation_id,
        command_sha256=start.digest,
        state="FAILED",
        finished_at=h.h.now + timedelta(milliseconds=4),
        control_restored=True,
        csv_capture_id=csv.capture_id,
        photo_capture_ids=(),
        unresolved_photo_count=1,
        reason="TRANSFER_FAILED",
    )
    evidence = SupervisedSourceEvidence(
        operation_id=start.operation_id,
        command_sha256=start.digest,
        result_sha256=sha256(terminal.encoded()),
        csv=reference(csv),
        photos=(SupervisedRetainedPhoto(transfer=reference(photo), scope="ROOM_ONLY"),),
    )
    control = object.__new__(FixedKakaoSupervisedControl)
    control.control = h.root / "control"
    control.control.mkdir(mode=0o750, exist_ok=True)
    control.downloads = h.root
    control.owner = control.worker = os.getuid()
    for path, raw in {
        control.control / (start.file_key + ".start.json"): start.encoded(),
        h.run / (start.file_key + SOURCE_EVIDENCE_SUFFIX): evidence.encoded(),
        h.run / (start.file_key + ".result.json"): terminal.encoded(),
    }.items():
        path.write_bytes(raw)
        path.chmod(0o640)
    options = dict(
        binding=start.source_binding_id,
        room=start.room_id,
        lease=start.lease_id,
        operation=start.operation_id,
        control=control,
        capabilities=KakaoCapabilityService(
            h.engine, artifacts=h.artifacts, adapter_release_sha256=sha256(b"synthetic adapter")
        ),
    )
    if payload is not None:
        # Real authority rejects downloads that have not completed at wall-clock time.
        sleep(max(0, (terminal.finished_at - datetime.now(UTC)).total_seconds()))
    return start, evidence, csv, photo, options


@pytest.mark.parametrize("during_read", ["UNCHANGED", "HEARTBEAT", "REVOKED"])
def test_supervised_transfer_group_rechecks_actual_owner_and_room(
    capture_intake, monkeypatch, during_read
):
    h, service = capture_intake.intake, capture_intake.service
    start, evidence, csv, photo, options = prepare_supervised_group(capture_intake)
    calls = []
    read = service.read_metadata

    def observe(expected, capture):
        current = read(expected, capture)
        calls.append(capture)
        if capture == photo.capture_id and during_read == "HEARTBEAT":
            h.h.now += timedelta(seconds=2)
            renewed = h.h.service.renew_session(
                h.actor,
                start.lease_id,
                KakaoManualRenew(expected_grant_revision=1),
                idempotency_key="supervised-admission-renew-" + uuid4().hex,
                observe_runtime=lambda before: h.h.observe(before, gateway=True),
            )
            assert renewed.session.grant_revision == 2
        if capture == photo.capture_id and during_read == "REVOKED":
            with Session(h.engine) as session, session.begin():
                session.execute(
                    update(OperatorRecord)
                    .where(OperatorRecord.operator_id == h.actor.operator_id)
                    .values(must_change_password=True)
                )
        return current

    monkeypatch.setattr(service, "read_metadata", observe)
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        service.resolve_supervised_transfers(make_actor(h.engine), **options)
    assert not calls
    if during_read == "REVOKED":
        with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
            service.resolve_supervised_transfers(h.actor, **options)
    else:
        resolved = service.resolve_supervised_transfers(h.actor, **options)
        assert resolved.evidence == evidence and resolved.result.state == "FAILED"
        assert resolved.start == start and resolved.room_observation.sha256
    assert calls == [csv.capture_id, photo.capture_id] and not h.calls


def supervised_publication_setup(capture_intake, *, record_archive=False):
    h = capture_intake.intake
    original = h.service.confirm_room(
        h.actor,
        h.prepare(channel="channel1", room="room1"),
        idempotency_key="supervised-source-room-" + uuid4().hex,
    ).room
    student, mapping = student_and_map(h.engine, h.actor, original)
    registered = h.rooms.command_room(
        h.actor,
        original.source_binding_id,
        original.room_id,
        mapping,
        idempotency_key="supervised-source-mapping-" + uuid4().hex,
    ).room
    source = csv_bytes(
        [
            ["2026-11-18 20:01:00", "synthetic", "질문"],
            ["2026-11-18 20:01:00", "synthetic", "질문"],
            ["2026-11-18 20:01:02", "synthetic", "사진"],
        ]
    )
    start, evidence, csv, photo, options = prepare_supervised_group(
        capture_intake,
        registered=registered,
        payload=source,
        photo_payload=png_photo(),
    )
    sources = KakaoSourceService(
        h.engine,
        artifacts=h.artifacts,
        authorize_capture=lambda *_: pytest.fail("not an AUTO admission"),
        record_student_archive=record_student_archive_update if record_archive else None,
    )
    publisher = KakaoSupervisedSourcePublication(
        h.engine,
        intake=capture_intake.service,
        sources=sources,
        capabilities=options["capabilities"],
        control=options["control"],
    )
    workspace = KakaoSupervisedSourceWorkspace(
        h.engine,
        intake=capture_intake.service,
        sources=sources,
        capabilities=options["capabilities"],
        control=options["control"],
    )
    return SimpleNamespace(
        h=h,
        registered=registered,
        student=student,
        start=start,
        evidence=evidence,
        csv=csv,
        photo=photo,
        source=source,
        sources=sources,
        publisher=publisher,
        workspace=workspace,
    )


def adopt_supervised(setup, *, start=None, evidence=None, parent=None, actor=None):
    start = setup.start if start is None else start
    evidence = setup.evidence if evidence is None else evidence
    return setup.publisher.adopt(
        actor or setup.h.actor,
        AdoptSupervisedSource(
            scope=SupervisedSourceScope(
                source_binding_id=start.source_binding_id, room_id=start.room_id
            ),
            pin=SupervisedSourceEvidencePin(
                operation_id=start.operation_id,
                manual_lease_id=start.lease_id,
                handoff_sha256=sha256(evidence.encoded()),
            ),
            expected_head=SupervisedSourceHead(
                source_revision_id=parent.resolution.source_revision_id if parent else None,
                resource_version=parent.resolution.resource_version if parent else 0,
            ),
        ),
    )


@pytest.fixture
def supervised_archive_setup(capture_intake):
    setup = supervised_publication_setup(capture_intake, record_archive=True)
    try:
        yield setup
    finally:
        # A failed assertion must not leave this disposable room's archive obligation
        # pending for a different test's private root.
        queue = KakaoStudentArchiveUpdateRecord
        with setup.h.engine.begin() as connection:
            connection.execute(
                update(queue)
                .where(
                    queue.room_id == setup.registered.room_id,
                    queue.state == "PENDING",
                )
                .values(
                    state="WITHHELD",
                    completed_at=func.now(),
                    next_attempt_at=None,
                    last_error="KAKAO_SUPERVISED_FIXTURE_END",
                )
            )


def test_supervised_accepted_source_reopens_and_feeds_student_archive_and_report(
    capture_intake,
    supervised_archive_setup,
    tmp_path,
    monkeypatch,
):
    setup = supervised_archive_setup
    h, start = setup.h, setup.start
    qa = make_actor(h.engine, role_key="QNA")
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        adopt_supervised(setup, actor=qa)
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        adopt_supervised(setup, actor=make_actor(h.engine))
    assert not h.calls

    accepted = adopt_supervised(setup)
    assert isinstance(accepted.resolution, KakaoSupervisedSourceResolution)
    assert accepted.manifest.schema_ref == SUPERVISED_SOURCE_RESOLUTION_REF
    assert accepted.resolution.admission.source.sha256 == sha256(setup.source)
    assert accepted.resolution.admission.capture_identity == start.operation_id
    assert h.calls == [setup.csv.capture_id, setup.photo.capture_id]
    for capture in (setup.csv, setup.photo):
        (h.run / capture.capture_id / "payload.bin").unlink()
    assert adopt_supervised(setup).replayed
    assert h.calls == [setup.csv.capture_id, setup.photo.capture_id]
    with pytest.raises(KakaoArchiveError, match="IDEMPOTENCY_CONFLICT"):
        adopt_supervised(
            setup, start=start.model_copy(update={"lease_id": "kakaoremotelease_" + uuid4().hex})
        )

    def read_archived(accepted_source):
        return setup.sources.resolve_archive_material(
            h.actor,
            start.source_binding_id,
            start.room_id,
            source_revision_id=accepted_source.resolution.source_revision_id,
        )

    material = read_archived(accepted)
    evidence = material.photo_review.evidence
    assert evidence.terminal_state == "FAILED" and evidence.handoff_sha256 == sha256(
        setup.evidence.encoded()
    )
    assert material.snapshot.csv_scope == material.normalization.source_order == "unknown"
    assert not any(row.attachments for row in material.normalization.messages)
    assert evidence.photos[0].disposition == "UNASSIGNED"
    assert evidence.photos[0].original.sha256 == sha256(png_photo())
    assert len({row.occurrence_id for row in accepted.resolution.rows}) == 3

    scopes = KakaoReportSources(h.engine)
    (selected,) = scopes.select_for_request(
        h.actor,
        KakaoReportBatchCreate(
            source_binding_id=start.source_binding_id,
            student_ids=(setup.student.student_id,),
            period=KakaoReportPeriod(
                start_date=date(2026, 11, 18), end_date_inclusive=date(2026, 11, 18)
            ),
        ),
    )
    assert selected.sources[0].resolution == accepted.manifest
    prepared = KakaoReportEvidencePreparer(scopes, setup.sources).prepare(h.actor, selected)
    assert len(prepared.worker_input.messages) == 3 and prepared.media_incomplete
    assert prepared.worker_input.photos[0].existing_message_key is None
    assert prepared.photos[0].review_evidence == material.photo_review.pointer

    next_start, next_evidence, *_ = prepare_supervised_group(
        capture_intake,
        registered=setup.registered,
        slot=2,
        payload=csv_bytes([["2026-11-19 09:00:00", "synthetic", "추가 질문"]]),
        photo_payload=b"not a supported static image",
    )
    newer = adopt_supervised(setup, start=next_start, evidence=next_evidence, parent=accepted)
    assert (
        newer.resolution.admission.expected_source_revision_id
        == accepted.resolution.source_revision_id
    )
    next_material = read_archived(newer)
    assert next_material.photo_review.evidence.rejected_count == 1
    assert not next_material.photos and next_material.photo_review.media_incomplete
    assert adopt_supervised(setup).manifest == accepted.manifest

    root = tmp_path / "private-archive"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(kakao_student_archive_composition, "_PRIVATE_ROOT", root)
    attempts = SimpleNamespace(
        artifacts=h.artifacts,
        sources=setup.sources,
        accepted_source_access=lambda *_: pytest.fail("not an AUTO archive source"),
    )
    projection = kakao_student_archive_composition.build_student_archive_projection(
        h.engine, attempts
    )
    assert [projection.advance_once() for _ in range(3)] == ["PUBLISHED", "PUBLISHED", "IDLE"]
    (folder,) = root.iterdir()
    (stored,) = (folder / "사진").iterdir()
    assert stored.read_bytes() == png_photo()
    view = kakao_student_archive.KakaoStudentArchivePublisher(
        root, lambda *_: pytest.fail("archive read must not materialize photos")
    ).read_current(
        setup.student.student_id,
        setup.student.display_name,
        authorize=lambda: None,
    )
    assert view is not None
    assert view.manifest.rooms[0].source_resolution == newer.manifest
    assert len(decode_student_archive_csv(view.csv, expected=view.manifest.csv)) == 4


def test_supervised_source_rejects_reassignment_after_capture(capture_intake):
    setup = supervised_publication_setup(capture_intake)
    h, registered = setup.h, setup.registered
    _, changed = student_and_map(h.engine, h.actor, registered)
    h.rooms.command_room(
        h.actor,
        registered.source_binding_id,
        registered.room_id,
        changed,
        idempotency_key="supervised-source-reassignment-" + uuid4().hex,
    )
    with pytest.raises(KakaoArchiveError, match="PRECONDITION_FAILED"):
        adopt_supervised(setup)
    assert not h.calls
    with Session(h.engine) as session:
        assert (
            session.scalar(
                select(KakaoSourceRevisionRecord).where(
                    KakaoSourceRevisionRecord.room_id == registered.room_id
                )
            )
            is None
        )


def test_supervised_source_same_operation_adopts_once_concurrently(capture_intake):
    setup = supervised_publication_setup(capture_intake)
    ready = Barrier(2, timeout=20)

    def submit():
        ready.wait()
        return adopt_supervised(setup)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(submit) for _ in range(2)]
        first, second = (future.result(timeout=30) for future in pending)
    assert first.manifest == second.manifest
    assert sorted((first.replayed, second.replayed)) == [False, True]
    with Session(setup.h.engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(KakaoSourceCommandRecord)
                .where(KakaoSourceCommandRecord.capture_attempt_id == setup.start.operation_id)
            )
            == 1
        )


def test_supervised_source_rejects_tampered_transfer_before_adoption(capture_intake):
    setup = supervised_publication_setup(capture_intake)
    staged = setup.h.run / setup.csv.capture_id / "payload.bin"
    staged.write_bytes(b"!" + setup.source[1:])
    with pytest.raises(KakaoArchiveError, match="MANUAL_CAPTURE_UNAVAILABLE"):
        adopt_supervised(setup)
    assert (
        setup.sources.current_source_revision(
            setup.h.actor, setup.start.source_binding_id, setup.start.room_id
        )
        is None
    )


def test_studio_lists_and_registers_exact_supervised_operation(
    capture_intake, tmp_path, monkeypatch
):
    setup = supervised_publication_setup(capture_intake)
    h, start = setup.h, setup.start
    scope = {"source_binding_id": start.source_binding_id, "room_id": start.room_id}
    path = "/api/v1/kakao-archive/manual-captures/supervised-sources"
    store = h.engine, h.actor, None, None, setup.sources, h.artifacts, h.h.binding
    read_metadata = capture_intake.service.read_metadata
    renewed = False

    def during_metadata(fence, capture_id):
        nonlocal renewed
        result = read_metadata(fence, capture_id)
        if capture_id == setup.photo.capture_id and not renewed:
            renewed = True
            h.h.now += timedelta(seconds=1)
            outcome = h.h.service.renew_session(
                h.actor,
                start.lease_id,
                KakaoManualRenew(expected_grant_revision=1),
                idempotency_key="supervised-list-heartbeat-" + uuid4().hex,
                observe_runtime=lambda before: h.h.observe(before, gateway=True),
            )
            assert outcome.session.grant_revision == 2
        return result

    def connect(*, enabled=True, actor=None):
        return question_api(
            store,
            tmp_path,
            actor=actor,
            captures=capture_intake.service,
            supervised_sources=setup.workspace if enabled else None,
        )

    with connect(enabled=False) as (api, _, _):
        assert api.get(path, params=scope).status_code == 503
        assert (
            api.get(
                path.rsplit("/", 1)[0], params={"source_binding_id": start.source_binding_id}
            ).status_code
            == 200
        )
        assert not h.calls  # Legacy list is still metadata-only and available.

    # The test API gives ADMIN transport claims, but Catalog uses actual stored identity.
    for actor, denied_status in (
        (make_actor(h.engine, role_key="QNA"), 403),
        (make_actor(h.engine), 404),
    ):
        with connect(actor=actor) as (api, _, _):
            assert api.get(path, params=scope).status_code == denied_status
    assert not renewed and not h.calls

    monkeypatch.setattr(capture_intake.service, "read_metadata", during_metadata)
    with connect() as (api, _, _), studio_api(api, h.actor.operator_id) as (web, csrf):
        listed = web.get("/studio" + path, params=scope)
        assert listed.status_code == 200, listed.text
        assert listed.headers["ETag"] == '"v0"' and listed.headers["Cache-Control"] == "no-store"
        page = listed.json()
        (row,) = page["ready"]
        assert renewed and not h.calls and page["registered"] == []
        assert row["received_photos"] == 1 and row["terminal_state"] == "FAILED"
        assert row["pin"]["handoff_sha256"] == sha256(setup.evidence.encoded())
        assert "synthetic" not in listed.text and "channel1" not in listed.text
        assert setup.sources.current_source_revision(h.actor, **scope) is None
        command = {"scope": scope, "pin": row["pin"], "expected_head": page["head"]}
        headers = {
            "If-Match": '"v0"',
            "X-CSRF-Token": csrf,
            "Idempotency-Key": f"kakao:supervised-source:{start.operation_id}",
        }
        assert (
            web.post(
                "/studio" + path,
                headers={k: v for k, v in headers.items() if k != "X-CSRF-Token"},
                json=command,
            ).status_code
            == 403
        )
        assert (
            web.post(
                "/studio" + path,
                headers=headers | {"Idempotency-Key": "different-key-0000"},
                json=command,
            ).status_code
            == 422
        )
        assert (
            web.post(
                "/studio" + path, headers=headers | {"If-Match": '"v1"'}, json=command
            ).status_code
            == 412
        )
        altered = command | {"pin": row["pin"] | {"handoff_sha256": sha256(b"different evidence")}}
        assert web.post("/studio" + path, headers=headers, json=altered).status_code == 412
        assert not h.calls
        adopted = web.post("/studio" + path, headers=headers, json=command)
        assert adopted.status_code == 200, adopted.text
        assert adopted.headers["ETag"] == '"v1"' and adopted.headers["Cache-Control"] == "no-store"
        stored = adopted.json()
        assert stored["receipt"]["operation_id"] == start.operation_id
        assert stored["receipt"]["row_count"] == 3 and stored["replayed"] is False
    for capture in (setup.csv, setup.photo):
        (h.run / capture.capture_id / "payload.bin").unlink()
    calls_before = tuple(h.calls)
    with connect() as (api, _, _), studio_api(api, h.actor.operator_id) as (web, csrf):
        page = web.get("/studio" + path, params=scope)
        assert page.status_code == 200, page.text
        assert page.json()["registered"] == [stored["receipt"]] and page.json()["ready"] == []
        headers["X-CSRF-Token"] = csrf
        assert web.post("/studio" + path, headers=headers, json=altered).status_code == 409
        replayed = web.post("/studio" + path, headers=headers, json=command)
        assert replayed.status_code == 200, replayed.text
        assert replayed.json() == stored | {"replayed": True}
    assert tuple(h.calls) == calls_before


def prepare_public(capture_intake):
    h = capture_intake.intake
    original = h.prepare()
    page = capture_intake.service.list_captures(h.actor, h.h.binding)
    item = next(i for i in page.items if i.capture_id == original.capture_id)
    return (
        ConfirmKakaoManualCapture(
            source_binding_id=h.h.binding,
            manual_lease_id=item.manual_lease_id,
            capture_id=item.capture_id,
            expected_preview_sha256=item.preview_sha256,
            expected_binding_version=page.binding_resource_version,
            display_name="익명 대화방",
            channel_and_room_confirmed=True,
        ),
        original,
        page,
    )


def test_metadata_listing_never_reads_payload_or_returns_provider_data(capture_intake, monkeypatch):
    import eom_orchestrator.kakao_download_inputs as inputs

    h = capture_intake.intake
    h.prepare()
    original = inputs.read_protected
    calls = []

    def bounded(path, **kwargs):
        calls.append(path.name)
        assert path.name != "payload.bin"
        return original(path, **kwargs)

    monkeypatch.setattr(inputs, "read_protected", bounded)
    page = capture_intake.service.list_captures(h.actor, h.h.binding)
    assert len(page.items) == 1 and page.items[0].state == "ROOM_IDENTITY_OBSERVED"
    assert not h.calls and "payload.bin" not in calls
    assert all(
        value not in page.model_dump_json()
        for value in ("channel-one", "room-one", "same-name", str(h.root), "document")
    )


def test_public_confirmation_replays_canonical_proof_after_local_files_removed(capture_intake):
    service, h = capture_intake.service, capture_intake.intake
    command, original, _ = prepare_public(capture_intake)
    key = "public-room-confirm-" + uuid4().hex
    first = service.confirm_capture(h.actor, command, idempotency_key=key)
    assert first.room.identity_level == "MANUAL_CONFIRMED" and not first.replayed
    assert h.calls == [original.capture_id]  # Payload materialized only by actual intake.
    folder = h.run / original.capture_id
    for path in folder.iterdir():
        path.unlink()
    folder.rmdir()
    replay = service.confirm_capture(h.actor, command, idempotency_key=key)
    assert replay.replayed and replay.room == first.room and h.calls == [original.capture_id]
    with pytest.raises(KakaoArchiveError, match="IDEMPOTENCY_CONFLICT"):
        service.confirm_capture(
            h.actor,
            command.model_copy(update=dict(expected_preview_sha256="sha256:" + "f" * 64)),
            idempotency_key=key,
        )


def test_old_capture_without_dom_cannot_be_silently_confirmed(capture_intake):
    h = capture_intake.intake
    original = h.prepare()
    (h.run / original.capture_id / "page-observation.json").unlink()
    page = capture_intake.service.list_captures(h.actor, h.h.binding)
    assert page.items[0].state == "NO_OBSERVATION" and page.items[0].preview_sha256 is None
    assert not h.calls


def test_other_owner_is_rejected_before_local_discovery(capture_intake, monkeypatch):
    h = capture_intake.intake
    other = make_actor(h.engine)
    monkeypatch.setattr(
        capture_intake.service, "list_capture_ids", lambda *_: pytest.fail("no cross-owner I/O")
    )
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        capture_intake.service.list_captures(other, h.h.binding)


def test_late_role_change_during_listing_does_not_return_private_metadata(
    capture_intake, monkeypatch
):
    h, service = capture_intake.intake, capture_intake.service
    h.prepare()
    original = service.read_metadata

    def revoked(*args):
        value = original(*args)
        with Session(h.engine) as session, session.begin():
            session.execute(
                update(OperatorRecord)
                .where(OperatorRecord.operator_id == h.actor.operator_id)
                .values(must_change_password=True)
            )
        return value

    monkeypatch.setattr(service, "read_metadata", revoked)
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        service.list_captures(h.actor, h.h.binding)


def test_changed_preview_rejected_before_artifact_or_room_admission(capture_intake):
    command, _, _ = prepare_public(capture_intake)
    with pytest.raises(KakaoArchiveError, match="PRECONDITION_FAILED"):
        capture_intake.service.confirm_capture(
            capture_intake.intake.actor,
            command.model_copy(update=dict(expected_preview_sha256="sha256:" + "0" * 64)),
            idempotency_key="changed-preview-" + uuid4().hex,
        )
    assert not capture_intake.intake.calls


def test_studio_api_socket_and_storage_confirm_same_room_with_csrf_and_replay(
    capture_intake, tmp_path
):
    h = capture_intake.intake
    h.prepare()

    # Reuse the real HTTP/socket/auth harness, without creating a second storage
    # fixture or running question/source business operations in this room test.
    def no_source_admission(*_args):
        raise PermissionError("source admission is not under test")

    sources = KakaoSourceService(
        h.engine, artifacts=h.artifacts, authorize_capture=no_source_admission
    )
    store = (h.engine, h.actor, None, None, sources, h.artifacts, None)
    with (
        question_api(store, tmp_path, actor=h.actor, captures=capture_intake.service) as (
            api,
            _state,
            _,
        ),
        studio_api(api, h.actor.operator_id) as (web, csrf),
    ):
        base = "/studio/api/v1/kakao-archive/manual-captures"
        read = web.get(base, params={"source_binding_id": h.h.binding})
        assert read.status_code == 200, read.text
        page = read.json()
        item = page["items"][0]
        assert item["state"] == "ROOM_IDENTITY_OBSERVED"
        command = dict(
            schema_version="kakao-manual-capture-confirm/1.0",
            source_binding_id=h.h.binding,
            manual_lease_id=item["manual_lease_id"],
            capture_id=item["capture_id"],
            expected_preview_sha256=item["preview_sha256"],
            expected_binding_version=page["binding_resource_version"],
            display_name="브라우저 확인 방",
            channel_and_room_confirmed=True,
        )
        headers = {
            "Idempotency-Key": "studio-capture-" + uuid4().hex,
            "If-Match": f'"v{page["binding_resource_version"]}"',
        }
        assert web.post(base + "/confirm-room", json=command, headers=headers).status_code == 403
        headers["X-CSRF-Token"] = csrf
        refused = web.post(
            base + "/confirm-room",
            json={**command, "channel_and_room_confirmed": False},
            headers=headers,
        )
        assert refused.status_code == 422
        saved = web.post(base + "/confirm-room", json=command, headers=headers)
        assert saved.status_code == 200, saved.text
        assert saved.headers["cache-control"] == "no-store"
        again = web.post(base + "/confirm-room", json=command, headers=headers)
        assert again.status_code == 200 and again.json()["replayed"]
        assert again.json()["room"] == saved.json()["room"]
        bad = web.post(
            base + "/confirm-room", json=command, headers={**headers, "If-Match": '"v999"'}
        )
        assert bad.status_code == 412


def test_studio_checks_exact_photo_pair_via_api_socket(capture_intake, tmp_path):
    h = capture_intake.intake
    pair = prepare_photo_pair(h)
    sources = KakaoSourceService(
        h.engine,
        artifacts=h.artifacts,
        authorize_capture=lambda *_: pytest.fail("unexpected write"),
    )
    store = (h.engine, h.actor, None, None, sources, h.artifacts, None)
    with (
        question_api(store, tmp_path, actor=h.actor, captures=capture_intake.service) as (
            api,
            _,
            _,
        ),
        studio_api(api, h.actor.operator_id) as (web, _),
    ):
        url = "/studio/api/v1/kakao-archive/manual-captures/photo-occurrence"
        verified = web.get(url, params=pair)
        assert verified.status_code == 200, verified.text
        assert verified.headers["cache-control"] == "no-store"
        assert verified.json() == {"selection": pair, "row_ordinal": 3}
        assert web.get(url, params=pair).json() == verified.json()
        assert web.get(url, params=pair | {"path": "/other"}).status_code == 422
        assert (
            web.get(url, params=pair | {"photo_capture_id": pair["csv_capture_id"]}).status_code
            == 412
        )
        assert (
            web.get(
                url, params=pair | {"source_binding_id": "kakaobinding_" + "f" * 32}
            ).status_code
            == 404
        )
