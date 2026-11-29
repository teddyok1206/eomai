"""Disposable PostgreSQL and file-set publication; synthetic browser evidence only."""

import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_room_models import KakaoRoomRecord
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_catalog_service.kakao_roster_inventory import reconcile_roster_observation
from eom_catalog_service.kakao_roster_inventory_publication import (
    publish_roster_inventory,
    publish_staged_roster_inventory,
)
from eom_kakao_archive_contracts.auto_inventory_command import AutoInventoryCommand
from eom_kakao_archive_contracts.room_inventory_observation import ROSTER_OBSERVATION_REF
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.kakao_capture_inputs import KakaoCaptureInputError, KakaoCaptureOutputReader
from eom_orchestrator.models import JobRecord
from eom_orchestrator.settings import Settings
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from tests.integration.test_catalog_artifact_created_recovery import _settings
from tests.integration.test_kakao_archive_storage import create, make_actor
from tests.integration.test_kakao_room_storage import admit, observed, student_and_map
from tests.unit.test_kakao_roster_inventory import roster_fixture

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


@pytest.fixture
def inventory_scope(creative_engine, tmp_path):
    actor = make_actor(creative_engine)
    binding = create(KakaoArchiveService(creative_engine), actor).binding
    directory = KakaoRoomService(creative_engine)
    value, pins = roster_fixture(
        binding.source_binding_id, inventory_revision_id="kakaoinventoryrev_" + uuid4().hex
    )
    settings = _settings(tmp_path)
    raw = value.encoded()
    return SimpleNamespace(
        engine=creative_engine,
        actor=actor,
        binding=binding,
        directory=directory,
        publisher=ControlFileSetPublisher(
            creative_engine,
            Settings(
                staging_root=settings.staging_root,
                nas_artifact_root=settings.nas_artifact_root,
            ),
        ),
        artifacts=CatalogArtifactService(creative_engine, settings),
        value=value,
        raw=raw,
        pins=pins,
        roster=reconcile_roster_observation(raw, **pins),
    )


def _allow():
    pass  # Stands in only for the verified-capture owner at this synthetic boundary.


def _publish(fixture, *, authorize=_allow, roster=None, raw=None):
    return publish_roster_inventory(
        fixture.roster if roster is None else roster,
        fixture.raw if raw is None else raw,
        actor=fixture.actor,
        expected_binding_version=fixture.binding.resource_version,
        directory=fixture.directory,
        publisher=fixture.publisher,
        source_commit="a" * 40,
        authorize=authorize,
    )


def _register(fixture, found):
    binding = fixture.binding
    return admit(
        fixture.engine,
        (fixture.actor, binding, fixture.directory),
        values=observed(
            fixture.engine,
            binding.source_binding_id,
            source_identity_sha256=found.identity_sha256,
        ),
    )[0]


def _jobs(fixture):
    with Session(fixture.engine) as session:
        return list(
            session.scalars(
                select(JobRecord).where(
                    JobRecord.idempotency_key
                    == ("kakao:roster-inventory:" + fixture.roster.command.inventory_revision_id)
                )
            )
        )


def test_concurrent_inventory_adopts_new_room_and_preserves_the_known_one(inventory_scope):
    fixture = inventory_scope
    known = _register(fixture, fixture.roster.rooms[0]).room
    _, mapping = student_and_map(fixture.engine, fixture.actor, known)
    known = fixture.directory.command_room(
        fixture.actor,
        fixture.binding.source_binding_id,
        known.room_id,
        mapping,
        idempotency_key="roster-preserve-student-" + uuid4().hex,
    ).room
    assert known.mapping.state == "MAPPED"

    entered = Barrier(2)

    def worker():
        entered.wait(timeout=5)
        return _publish(fixture)

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.submit(worker), pool.submit(worker)
        first, second = left.result(timeout=20), right.result(timeout=20)
    assert first == second == _publish(fixture)
    inventory, pointer = first.inventory, first.pointer
    assert inventory.inventory_complete and len(inventory.rooms) == 2
    assert inventory.rooms[0].room_id == known.room_id
    assert (
        fixture.directory.get_room(fixture.actor, fixture.binding.source_binding_id, known.room_id)
        == known
    )
    novel = fixture.directory.get_room(
        fixture.actor,
        fixture.binding.source_binding_id,
        inventory.rooms[1].room_id,
    )
    assert novel.identity_level == "SOURCE_VERIFIED" and novel.mapping.state == "UNMAPPED"
    assert novel.mapping.student_id is None and novel.display_name.startswith("목록에서 발견한 방")
    with Session(fixture.engine) as session:
        row = session.get(KakaoRoomRecord, novel.room_id)
        assert (
            row.evidence_artifact_id,
            row.evidence_artifact_revision_id,
            row.evidence_sha256,
        ) == (
            pointer.artifact_id,
            pointer.artifact_revision_id,
            fixture.roster.evidence.sha256,
        )
    (job,) = _jobs(fixture)
    assert len(job.request["members"]) == 2 and job.status == "SUCCEEDED"
    evidence = fixture.roster.evidence
    opened = fixture.artifacts.open_verified_member(
        artifact_id=pointer.artifact_id,
        revision_id=pointer.artifact_revision_id,
        member_path=evidence.relative_path,
        sha256=evidence.sha256,
        schema_ref=ROSTER_OBSERVATION_REF,
        media_type="application/json",
        max_bytes=1 << 20,
    )
    with opened.stream as stream:
        assert stream.read() == fixture.raw


def test_loss_after_publish_replays_and_a_different_scan_cannot_replace_it(inventory_scope):
    fixture = inventory_scope
    calls = 0

    def revoke_after_publication():
        nonlocal calls
        calls += 1
        if calls == 3:
            raise PermissionError("synthetic scope revoked after commit")

    with pytest.raises(PermissionError, match="scope revoked"):
        _publish(fixture, authorize=revoke_after_publication)
    (job,) = _jobs(fixture)
    assert not _registered_ids(fixture)
    original = _publish(fixture)
    assert original.pointer.artifact_revision_id == job.revision_id

    value = fixture.value
    new_value = value.model_copy(
        update={"first": value.first.model_copy(update={"snapshot": "other"})}
    )
    raw = new_value.encoded()
    with pytest.raises(KakaoArchiveError, match="OBSERVATION_CHANGED"):
        _publish(fixture, raw=raw)
    with pytest.raises(ControlPlaneError):
        _publish(fixture, raw=raw, roster=reconcile_roster_observation(raw, **fixture.pins))
    assert original == _publish(fixture) and len(_jobs(fixture)) == 1


def test_only_original_protected_attempt_and_in_time_handoff_can_be_published(inventory_scope):
    fixture = inventory_scope
    pins = fixture.pins
    start = pins["command"].issued_at
    request = AutoInventoryCommand(
        command=pins["command"],
        channel_key=pins["channel_key"],
        space_key=pins["space_key"],
        expires_at=start + timedelta(minutes=1),
    )
    with tempfile.TemporaryDirectory(prefix="kakao-roster-stage-", dir=Path.home() / ".cache") as d:
        root = Path(d)
        root.chmod(0o2750)
        reader = KakaoCaptureOutputReader(
            root,
            request.command.execution.attempt_id,
            os.getuid(),
            os.getgid(),
        )
        workspace = root / reader.attempt_id
        outputs = workspace / "outputs"
        for folder in (workspace, outputs):
            folder.mkdir(mode=0o750)
            folder.chmod(0o750)
        original = outputs / "roster-observation.json"
        original.write_bytes(fixture.raw)
        original.chmod(0o640)

        def stage(*, output=reader, command=request, authorize=_allow):
            return publish_staged_roster_inventory(
                command,
                coverage=pins["capability"],
                accepted_fence=pins["fence"],
                actor=fixture.actor,
                expected_binding_version=fixture.binding.resource_version,
                directory=fixture.directory,
                reader=output,
                publisher=fixture.publisher,
                source_commit="a" * 40,
                authorize=authorize,
            )

        with pytest.raises(KakaoArchiveError, match="OBSERVATION_CHANGED"):
            stage(output=replace(reader, attempt_id="kakaoattempt_" + uuid4().hex))
        with pytest.raises(KakaoArchiveError, match="OBSERVATION_INVALID"):
            stage(command=request.model_copy(update={"expires_at": start + timedelta(seconds=2)}))
        original.chmod(0o644)
        with pytest.raises(KakaoCaptureInputError, match="STAGING_UNSAFE"):
            stage()
        original.chmod(0o640)
        assert _jobs(fixture) == []

        # The physical test clock is later than the scan deadline. The original
        # closed attempt still produced its proof inside that authorized interval.
        first = stage()
        assert stage() == first
        (job,) = _jobs(fixture)
        assert job.revision_id == first.pointer.artifact_revision_id
        assert original.read_bytes() == fixture.raw


def _registered_ids(fixture):
    with Session(fixture.engine) as session:
        return tuple(
            session.scalars(
                select(KakaoRoomRecord.room_id).where(
                    KakaoRoomRecord.source_binding_id == fixture.binding.source_binding_id,
                )
            )
        )


def test_existing_manual_admission_can_win_after_plan_without_changing_roster_ids(inventory_scope):
    fixture = inventory_scope
    calls = 0
    accepted = []

    def accept_one_during_publication():
        nonlocal calls
        calls += 1
        if calls == 2:
            assert not _registered_ids(fixture)
            accepted.append(_register(fixture, fixture.roster.rooms[0]).room)

    result = _publish(fixture, authorize=accept_one_during_publication)
    (manual,) = accepted
    assert result.inventory.rooms[0].room_id == manual.room_id
    assert (
        fixture.directory.get_room(fixture.actor, fixture.binding.source_binding_id, manual.room_id)
        == manual
    )
    assert len(_registered_ids(fixture)) == 2 and _publish(fixture) == result


def test_room_adoption_is_batched_for_a_large_roster(inventory_scope):
    fixture = inventory_scope
    keys = tuple(f"fixture-room-{i}" for i in range(300))
    value, pins = roster_fixture(
        fixture.binding.source_binding_id,
        rooms=keys,
        inventory_revision_id="kakaoinventoryrev_" + uuid4().hex,
    )
    raw = value.encoded()
    roster = reconcile_roster_observation(raw, **pins)
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("SELECT kakao_rooms.") or statement.startswith(
            ("INSERT INTO kakao_rooms ", "INSERT INTO kakao_room_mapping_revisions ")
        ):
            statements.append(statement)

    event.listen(fixture.engine, "before_cursor_execute", record)
    try:
        result = _publish(fixture, roster=roster, raw=raw)
    finally:
        event.remove(fixture.engine, "before_cursor_execute", record)
    assert len(result.inventory.rooms) == len(keys) == len(_registered_ids(fixture))
    assert len(set(room.room_id for room in result.inventory.rooms)) == len(keys)
    assert sum(sql.startswith("SELECT kakao_rooms.") for sql in statements) == 2
    assert 2 <= sum(sql.startswith("INSERT") for sql in statements) <= 6
