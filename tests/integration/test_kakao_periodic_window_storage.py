"""Existing room runtime boundary and durable periodic cursors, disposable PostgreSQL only."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Barrier
from time import sleep
from types import SimpleNamespace
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_archive_binding import KakaoBindingUpdatePolicy
from eom_catalog_contracts.kakao_manual import KakaoManualEnd
from eom_catalog_contracts.kakao_periodic_resume import KakaoPeriodicResume
from eom_catalog_contracts.kakao_room_intake import (
    ConfirmKakaoManualRoom,
    manual_room_identity_sha256,
)
from eom_catalog_contracts.kakao_roster_room_capability import (
    KakaoScopedRosterRoomCapabilityVerification,
)
from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_capability_service import KakaoCapabilityService
from eom_catalog_service.kakao_collection_attempt_service import KakaoCollectionAttemptService
from eom_catalog_service.kakao_collection_browser_service import KakaoCollectionBrowserService
from eom_catalog_service.kakao_collection_dispatch import dispatch_kakao_collection
from eom_catalog_service.kakao_collection_input_publication import prepare_kakao_registered_room
from eom_catalog_service.kakao_collection_models import KakaoCollectionRunRecord as Run
from eom_catalog_service.kakao_collection_service import KakaoCollectionService
from eom_catalog_service.kakao_periodic_models import KakaoPeriodicResumeRecord as Resume
from eom_catalog_service.kakao_periodic_models import KakaoPeriodicRoomRunRecord as Link
from eom_catalog_service.kakao_periodic_models import KakaoPeriodicWindowRecord as Window
from eom_catalog_service.kakao_periodic_plan import PeriodicCollectionPlan, plan_periodic_collection
from eom_catalog_service.kakao_periodic_publication import publish_periodic_plan
from eom_catalog_service.kakao_periodic_window_service import KakaoPeriodicWindowService
from eom_catalog_service.kakao_room_intake import KakaoRoomIntakeService
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_catalog_service.kakao_roster_inventory import reconcile_roster_observation
from eom_catalog_service.kakao_roster_inventory_publication import publish_roster_inventory
from eom_catalog_service.kakao_roster_room_capabilities import roster_room_selections
from eom_catalog_service.kakao_source_models import KakaoSourceHeadRecord
from eom_catalog_service.runtime_privileges import catalog_runtime_privileges_ready
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_identity_service.models import ApiSessionRecord, OperatorRecord
from eom_kakao_archive_contracts.auto_room_command import AutoRosterRoomCommand
from eom_kakao_archive_contracts.capture import ROSTER_SELECTED_SCOPE, CsvMember, InventoryRoom
from eom_kakao_archive_contracts.manual_download import ManualDownloadResult
from eom_kakao_archive_contracts.manual_observation import ManualPageObservation
from eom_kakao_archive_contracts.open_room_download import OpenRoomDownloadReceipt
from eom_kakao_archive_contracts.room_inventory_observation import RoomInventoryObservation
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.kakao_download_inputs import ReceivedKakaoDownload
from sqlalchemy import insert, select, update
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session

from tests.integration.test_content_planning_runtime_role import catalog_role as catalog_role
from tests.integration.test_kakao_archive_storage import create as create_binding
from tests.integration.test_kakao_archive_storage import make_actor
from tests.integration.test_kakao_capability_storage import cap as cap
from tests.integration.test_kakao_collection_attempt_storage import (
    publish,
    publish_and_admit,
    result_input,
)
from tests.integration.test_kakao_collection_browser_storage import closed, running
from tests.integration.test_kakao_collection_storage import collection as collection
from tests.integration.test_kakao_room_intake import h as h
from tests.integration.test_kakao_room_intake import intake as intake
from tests.integration.test_kakao_room_storage import admit, observed
from tests.unit.test_kakao_archive_rules import csv_bytes
from tests.unit.test_kakao_capture_contracts import capability, inventory, member
from tests.unit.test_kakao_roster_inventory import roster_fixture

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


@pytest.fixture
def scheduled(collection, tmp_path):
    engine, actor = collection.engine, collection.actor
    artifacts = collection.cap.intake.artifacts
    binding_id = collection.command.source_binding_id
    secondary = collection.cap.intake.service.confirm_room(
        actor,
        collection.cap.intake.prepare(room="periodic-other-room"),
        idempotency_key="periodic-room-admit-" + uuid4().hex,
    ).room
    verification = collection.cap.service.confirm_capability(
        actor,
        collection.cap.command.model_copy(update={"room_id": secondary.room_id}),
        idempotency_key="periodic-room-cap-" + uuid4().hex,
    )
    second = collection.command.model_copy(
        update=dict(
            room_id=secondary.room_id,
            capability_revision_id=verification.capability.capability_revision_id,
        )
    )
    publisher = ControlFileSetPublisher(engine, artifacts.settings)
    authority = KakaoArchiveService(engine)
    commands = (collection.command, second)

    def new_plan(*, participants=commands, offset_buckets=0, target_binding=binding_id):
        policy = authority.get_binding(actor, target_binding).policy_revision
        # An anonymous synthetic complete roster; the room owners and DB cursor are real.
        now = datetime.now(UTC)
        started = now + timedelta(minutes=offset_buckets * policy.policy.interval_minutes)
        document = inventory(
            source_binding_id=target_binding,
            inventory_started_at=started,
            inventory_finished_at=started,
            reconciliation_pass_at=started,
            rooms=tuple(
                InventoryRoom(
                    room_id=command.room_id,
                    scope_ids=("open",),
                    identity_level="stable_source_id",
                    evidence=member(f"outputs/participant-{number}.json"),
                )
                for number, command in enumerate(participants)
            ),
        )
        context = SimpleNamespace(artifacts=artifacts, tmp=tmp_path)
        inventory_pointer = publish(context, {"inventory.json": document}, "inventory.json")
        plan = plan_periodic_collection(
            inventory=document,
            inventory_pointer=inventory_pointer,
            coverage=capability(source_binding_id=target_binding, room_identity="stable_source_id"),
            policy=policy,
            now=started,
            room_commands={command.room_id: command for command in participants},
        )
        pointer = publish_periodic_plan(
            plan,
            publisher=publisher,
            source_commit="b" * 40,
            authorize=lambda: authority.get_binding(actor, target_binding),
        )
        return plan, pointer

    plan, pointer = new_plan()
    return SimpleNamespace(
        engine=engine,
        actor=actor,
        binding_id=binding_id,
        collection=collection,
        commands=commands,
        artifacts=artifacts,
        plan=plan,
        pointer=pointer,
        tmp=tmp_path,
        new_plan=new_plan,
        service=KakaoPeriodicWindowService(engine, collections=collection.service),
    )


def accept(scheduled, *, plan=None, pointer=None):
    return scheduled.service.accept_published_plan(
        scheduled.actor,
        binding_id=scheduled.binding_id,
        window_key=(plan or scheduled.plan).window_key,
        pointer=pointer or scheduled.pointer,
    )


def linked(scheduled):
    with Session(scheduled.engine) as session:
        return list(
            session.execute(
                select(Link.ordinal, Run.run_id, Run.anchor_room_id, Run.state)
                .join(Run, Run.run_id == Link.run_id)
                .where(Link.window_key == scheduled.plan.window_key)
                .order_by(Link.ordinal, Link.recovery_number)
            )
        )


def restart(scheduled):
    return KakaoPeriodicWindowService(scheduled.engine, collections=scheduled.collection.service)


def parallel_pair(callback):
    barrier = Barrier(2)

    def call():
        barrier.wait(timeout=5)
        return callback()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(call), pool.submit(call)
        return first.result(timeout=20), second.result(timeout=20)


def test_periodic_window_concurrent_acceptance_and_dispatch_resume_existing_run(scheduled):
    a, b = parallel_pair(lambda: accept(scheduled))
    assert a == b and a.room_count == 2 and linked(scheduled) == []
    later, pointer = scheduled.new_plan(offset_buckets=1)
    with pytest.raises(KakaoArchiveError, match="PERIODIC_WINDOW_ALREADY_OPEN"):
        accept(scheduled, plan=later, pointer=pointer)
    key = scheduled.plan.window_key
    assert (
        scheduled.service.pending_for_stopped_profile(scheduled.collection.cap.intake.h.profile)
        is None
    )
    assert set(parallel_pair(lambda: scheduled.service.advance(key))) == {"ROOM_QUEUED", "WAITING"}
    (initial,) = linked(scheduled)
    assert (initial.ordinal, initial.anchor_room_id, initial.state) == (
        0,
        scheduled.commands[0].room_id,
        "QUEUED",
    )
    assert restart(scheduled).advance(key) == "WAITING"
    assert linked(scheduled) == [initial]
    assert scheduled.collection.service.next_pending_room().run_id == initial.run_id


def test_periodic_window_queue_and_link_roll_back_together_if_interrupted(scheduled, monkeypatch):
    accept(scheduled)
    key = scheduled.plan.window_key
    enqueue = scheduled.collection.service.enqueue_authorized_room

    def interrupt(*args, **kwargs):
        enqueue(*args, **kwargs)
        raise RuntimeError("synthetic interruption after insert and before link")

    with monkeypatch.context() as changes:
        changes.setattr(scheduled.collection.service, "enqueue_authorized_room", interrupt)
        with pytest.raises(RuntimeError, match="synthetic interruption"):
            scheduled.service.advance(key)
    assert linked(scheduled) == []
    assert scheduled.collection.service.next_pending_room() is None
    assert restart(scheduled).advance(key) == "ROOM_QUEUED"
    assert len(linked(scheduled)) == 1


def test_periodic_window_respects_active_manual_room_and_reserved_key_namespace(scheduled):
    runner = scheduled.collection.service
    with pytest.raises(KakaoArchiveError, match="REQUEST_INVALID"):
        runner.create_room_collection(
            scheduled.actor, scheduled.commands[0], idempotency_key=scheduled.plan.room_key(0)
        )
    active = runner.create_room_collection(
        scheduled.actor, scheduled.commands[0], idempotency_key="manual-room-" + uuid4().hex
    )
    key = accept(scheduled).window_key
    assert scheduled.service.advance(key) == "WAITING"
    assert linked(scheduled) == []
    assert runner.next_pending_room().run_id == active.run_id


def test_periodic_window_uses_stored_owner_not_http_session_and_rechecks_revocation(scheduled):
    key = accept(scheduled).window_key
    with Session(scheduled.engine) as session, session.begin():
        session.execute(
            update(ApiSessionRecord)
            .where(ApiSessionRecord.api_session_id == scheduled.actor.session_id)
            .values(idle_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        scheduled.service.get_status(
            scheduled.actor, binding_id=scheduled.binding_id, window_key=key
        )
    assert scheduled.service.advance(key) == "ROOM_QUEUED"
    with Session(scheduled.engine) as session, session.begin():
        session.execute(
            update(OperatorRecord)
            .where(OperatorRecord.operator_id == scheduled.actor.operator_id)
            .values(must_change_password=True)
        )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        restart(scheduled).advance(key)
    assert len(linked(scheduled)) == 1


def test_periodic_window_rejects_unverified_channel_and_stale_policy_effects(scheduled):
    authority = KakaoArchiveService(scheduled.engine)
    unverified = create_binding(authority, scheduled.actor).binding.source_binding_id
    plan, pointer = scheduled.new_plan(participants=(), target_binding=unverified)
    with pytest.raises(KakaoArchiveError, match="PERIODIC_CHANNEL_UNVERIFIED"):
        scheduled.service.accept_published_plan(
            scheduled.actor, binding_id=unverified, window_key=plan.window_key, pointer=pointer
        )
    accepted = accept(scheduled)
    binding = authority.get_binding(scheduled.actor, scheduled.binding_id)
    authority.command_binding(
        scheduled.actor,
        scheduled.binding_id,
        KakaoBindingUpdatePolicy(
            parent_policy_revision_id=binding.policy_revision.policy_revision_id,
            expected_resource_version=binding.resource_version,
            policy=binding.policy_revision.policy.model_copy(update={"interval_minutes": 120}),
        ),
        idempotency_key="periodic-policy-change-" + uuid4().hex,
    )
    assert accept(scheduled) == accepted  # Read exact old history, never dispatch it.
    with pytest.raises(KakaoArchiveError, match="PERIODIC_PLAN_STALE"):
        restart(scheduled).advance(accepted.window_key)
    assert linked(scheduled) == []


def start_simulated_browser(scheduled, run_id, ordinal):
    """Run the official browser/attempt owners against a synthetic process observation."""
    collection = scheduled.collection
    h = collection.cap.intake.h
    current = h.service.get_current_intent()
    if current is not None:
        h.now = max(h.now + timedelta(seconds=1), datetime.now(UTC))
        h.service.end_session(
            h.actor,
            current.lease_id,
            KakaoManualEnd(expected_resource_version=current.resource_version),
            idempotency_key="manual-periodic-close-" + uuid4().hex,
        )
        h.service.accept_closed(current.lease_id, observe_stopped=h.close)
    collection.command = scheduled.commands[ordinal]
    browser = SimpleNamespace(
        collection=collection,
        h=h,
        accepted=collection.service.read_background_intent(run_id).accepted,
        service=KakaoCollectionBrowserService(
            h.engine,
            profile_id=h.profile,
            adapter_release_sha256=collection.cap.service.adapter_sha256,
            clock=lambda: h.now,
        ),
    )
    h.now = max(h.now, datetime.now(UTC))
    active = running(browser)
    delay = (active.browser_observed_at - datetime.now(UTC)).total_seconds()
    if delay > 0:
        assert delay < 2
        sleep(delay)
    return SimpleNamespace(
        browser=browser,
        active=active,
        engine=h.engine,
        actor=h.actor,
        artifacts=scheduled.artifacts,
        tmp=scheduled.tmp,
        service=KakaoCollectionAttemptService(
            h.engine,
            artifacts=scheduled.artifacts,
            profile_id=h.profile,
            adapter_release_sha256=collection.cap.service.adapter_sha256,
        ),
    )


def test_window_rejects_a_published_plan_that_omits_a_verified_room(scheduled):
    # A fresh test key simulates a wrongly constructed plan rather than a conflicting replay.
    different = PeriodicCollectionPlan(
        scheduled.plan.spec.model_copy(
            update={
                "rooms": scheduled.plan.rooms[:1],
                "window_key": "sha256:" + uuid4().hex + uuid4().hex,
            }
        )
    )
    pointer = publish_periodic_plan(
        different,
        publisher=ControlFileSetPublisher(scheduled.engine, scheduled.artifacts.settings),
        source_commit="b" * 40,
        authorize=lambda: None,
    )
    with pytest.raises(KakaoArchiveError, match="PERIODIC_WINDOW_INVALID"):
        accept(scheduled, plan=different, pointer=pointer)


def test_roster_only_room_can_start_only_through_the_existing_periodic_owner(
    collection, tmp_path, monkeypatch
):
    engine, actor = collection.engine, collection.actor
    artifacts = collection.cap.intake.artifacts
    original = collection.command
    binding_id = original.source_binding_id
    namespace = KakaoArchiveService(engine)
    binding = namespace.get_binding(actor, binding_id)
    policy = binding.policy_revision
    active_binding = binding
    directory = KakaoRoomService(engine)
    new_key = "roster-only-room"
    new = admit(
        engine,
        (actor, active_binding, directory),
        values=observed(
            engine,
            binding_id,
            identity_level="SOURCE_VERIFIED",
            source_identity_sha256=manual_room_identity_sha256("channel-one", new_key),
        ),
    )[0].room
    assert new.mapping.state == "UNMAPPED"
    publisher = ControlFileSetPublisher(engine, artifacts.settings)
    value, pins = roster_fixture(
        binding_id,
        at=policy.created_at,
        step=timedelta(0),
        channel_key="channel-one",
        space_key="space-one",
        rooms=(new_key, "room-one"),
        inventory_revision_id="kakaoinventoryrev_" + uuid4().hex,
    )
    data = value.model_dump(mode="json")
    # Neither room is visible in the initial/default open view.
    for pass_name in ("first", "confirmation"):
        data[pass_name]["pages"] = [
            dict(filter_id=scope, cursor=None, next_cursor=None, exhausted=True, room_keys=keys)
            for scope, keys in (("open", []), ("closed", [new_key, "room-one"]))
        ]
    raw = RoomInventoryObservation.model_validate(data).encoded()
    roster = reconcile_roster_observation(raw, **pins)

    def current():
        return namespace.get_binding(actor, binding_id)

    accepted = publish_roster_inventory(
        roster,
        raw,
        actor=actor,
        expected_binding_version=active_binding.resource_version,
        directory=directory,
        publisher=publisher,
        source_commit="b" * 40,
        authorize=current,
    )
    selections = roster_room_selections(roster, accepted)
    keeper = collection.cap.service.roster

    def issue(room_id):
        return keeper.accept(
            actor,
            selections,
            room_id,
            expected_binding_version=active_binding.resource_version,
            publisher=publisher,
            source_commit="b" * 40,
            authorize_roster=current,
        )

    assert selections.select(new.room_id).room == ("channel-one", new_key)
    with pytest.raises(KakaoArchiveError, match="ROSTER_CAPABILITY_INVALID"):
        issue("kakaoroom_" + uuid4().hex)
    verified = issue(new.room_id)
    assert issue(new.room_id) == verified
    assert isinstance(verified.verification, KakaoScopedRosterRoomCapabilityVerification)
    assert verified.verification.scope_ids == ("closed",)
    assert verified.verification.inventory == accepted.pointer
    assert verified.capability.visible_scope_ids == (ROSTER_SELECTED_SCOPE,)
    assert (
        verified.capability.room_identity,
        verified.capability.csv_scope,
        verified.capability.album_enumeration,
        verified.capability.direction_evidence,
    ) == ("stable_source_id", "unknown", "unknown", "unknown")
    new_command = original.model_copy(
        update=dict(
            room_id=new.room_id,
            capability_revision_id=verified.capability.capability_revision_id,
        )
    )
    with pytest.raises(KakaoArchiveError, match=r"EVIDENCE_INVALID|CAPABILITY_UNVERIFIED"):
        collection.service.create_room_collection(
            actor,
            new_command,
            idempotency_key="manual-attest-bypass-" + uuid4().hex,
        )
    assert collection.service.next_pending_room() is None
    plan = plan_periodic_collection(
        inventory=accepted.inventory,
        inventory_pointer=accepted.pointer,
        coverage=pins["capability"],
        policy=policy,
        now=datetime.now(UTC),
        room_commands={original.room_id: original, new.room_id: new_command},
    )
    pointer = publish_periodic_plan(
        plan,
        publisher=publisher,
        source_commit="b" * 40,
        authorize=current,
    )
    windows = KakaoPeriodicWindowService(engine, collections=collection.service)
    status = windows.accept_published_plan(
        actor,
        binding_id=binding_id,
        window_key=plan.window_key,
        pointer=pointer,
    )
    assert (status.state, status.room_count) == ("OPEN", 2)
    # An accepted proof from a different immutable inventory must not authorize this window.
    stale_inventory = accepted.pointer.model_copy(update={"sha256": "sha256:" + "e" * 64})
    stale_room = replace(
        verified,
        verification=verified.verification.model_copy(update={"inventory": stale_inventory}),
    )
    with monkeypatch.context() as replaced:
        replaced.setattr(keeper, "read", lambda *_a, **_kw: stale_room)
        with pytest.raises(KakaoArchiveError, match="PERIODIC_WINDOW_INVALID"):
            windows.advance(plan.window_key)
    assert collection.service.next_pending_room() is None
    assert windows.advance(plan.window_key) == "ROOM_QUEUED"
    run = collection.service.next_pending_room()
    assert run is not None and windows.advance(plan.window_key) == "WAITING"
    scheduled = SimpleNamespace(
        collection=collection,
        commands=(new_command, original),
        artifacts=artifacts,
        tmp=tmp_path,
    )
    attempt = start_simulated_browser(scheduled, run.run_id, 0)
    reservation = attempt.service.reserve_attempt(
        attempt.browser.accepted.task_id,
        browser_run_id=attempt.active.browser_run_id,
    )
    prepared = prepare_kakao_registered_room(
        collection.service,
        attempt.service,
        reservation,
        publisher=publisher,
        source_commit="b" * 40,
    )
    assert (prepared.room, prepared.space_key, prepared.navigation) == (
        ("channel-one", new_key),
        "space-one",
        "LIST",
    )
    command = attempt.service.prepare_auto_room(
        prepared.attempt.attempt_id,
        space_key=prepared.space_key,
        expected_room=prepared.room,
    )
    assert isinstance(command, AutoRosterRoomCommand)
    assert command.scope_ids == ("closed",)
    assert (
        attempt.service.prepare_auto_room(
            prepared.attempt.attempt_id, space_key=prepared.space_key, expected_room=prepared.room
        ).encoded()
        == command.encoded()
    )
    assert command.command.requested_scope_ids == (ROSTER_SELECTED_SCOPE,)
    assert command.command.room_id == new.room_id and command.command.inventory is not None
    with pytest.raises(KakaoArchiveError, match="CAPTURE_IDENTITY_MISMATCH"):
        attempt.service.prepare_auto_room(
            prepared.attempt.attempt_id,
            space_key=prepared.space_key,
            expected_room=("channel-one", "room-one"),
        )
    with pytest.raises(KakaoArchiveError, match="CAPTURE_IDENTITY_MISMATCH"):
        attempt.service.prepare_auto_room(
            prepared.attempt.attempt_id,
            space_key="wrong-space",
            expected_room=prepared.room,
        )
    with pytest.raises(KakaoArchiveError, match="CAPTURE_IDENTITY_MISMATCH"):
        attempt.service.prepare_auto_room(
            prepared.attempt.attempt_id,
            space_key=prepared.space_key,
            expected_room=prepared.room,
            navigation="VERIFIED_POPUP",
        )
    assert (
        prepare_kakao_registered_room(
            collection.service,
            attempt.service,
            reservation,
            publisher=publisher,
            source_commit="b" * 40,
        )
        == prepared
    )
    assert windows.advance(plan.window_key) == "WAITING"
    content = csv_bytes(
        [
            ["2026-11-16 12:00:00", "synthetic", "질문"],
            ["2026-11-16 12:00:01", "synthetic", "사진"],
        ]
    )
    receipt = OpenRoomDownloadReceipt(
        command_sha256=sha256_bytes(canonical_json_bytes(command.command.model_dump(mode="json"))),
        started_at=command.command.issued_at,
        ended_at=datetime.now(UTC),
        raw_csv=CsvMember(
            relative_path="outputs/source.csv",
            sha256=sha256_bytes(content),
            size_bytes=len(content),
        ),
        csv_document=None,
        photos=(),
        unresolved_visible_bubbles=1,
    )
    proposed = attempt.service.open_room_documents(
        prepared.attempt.attempt_id,
        expected_room=prepared.room,
        read_receipt=lambda: receipt,
        read_csv=lambda _member: content,
        read_photo=lambda _: pytest.fail("unresolved photo cannot be read as an attachment"),
    )
    assert (
        proposed.result.status == "PARTIAL" and proposed.report.unresolved_attachment_bubbles == 1
    )
    result = publish(
        attempt,
        {"result.json": proposed.result, "room-report.json": proposed.report},
        "result.json",
    )
    attempt.service.accept_result(prepared.attempt.attempt_id, result)
    captured = SimpleNamespace(
        reserved=prepared.attempt,
        members={
            "outputs/source.csv": content,
            "outputs/normalization.json": proposed.normalization_bytes,
        },
    )
    source = publish_and_admit(attempt, captured, key="roster-source-" + uuid4().hex)
    assert source.resolution.admission.room_id == new.room_id
    assert not source.resolution.admission.attachments
    assert directory.get_room(actor, binding_id, new.room_id).mapping.state == "UNMAPPED"
    browser = attempt.browser
    browser.h.now = max(browser.h.now, datetime.now(UTC))
    browser.service.request_stop(attempt.active.browser_run_id)
    browser.service.accept_closed(
        attempt.active.browser_run_id, observe_stopped=lambda i: closed(browser, i)
    )
    attempt.service.finalize_one_room(prepared.attempt.attempt_id)
    assert windows.advance(plan.window_key) == "ADVANCED"
    assert windows.advance(plan.window_key) == "ROOM_QUEUED"


@pytest.mark.parametrize("auth_required", [True, False])
def test_periodic_window_observes_closed_child_results_without_rewriting_history(
    scheduled,
    auth_required,
):
    key = accept(scheduled).window_key
    assert scheduled.service.advance(key) == "ROOM_QUEUED"
    (first,) = linked(scheduled)
    attempt = start_simulated_browser(scheduled, first.run_id, 0)
    data = result_input(attempt)
    attempt.service.accept_result(data.reserved.attempt_id, data.pointer)
    publish_and_admit(attempt, data)
    assert restart(scheduled).advance(key) == "WAITING"  # Not until the browser is closed.
    browser = attempt.browser
    browser.h.now = max(browser.h.now, datetime.now(UTC))
    browser.service.request_stop(attempt.active.browser_run_id)
    browser.service.accept_closed(
        attempt.active.browser_run_id, observe_stopped=lambda i: closed(browser, i)
    )
    attempt.service.finalize_one_room(data.reserved.attempt_id)
    restarted = restart(scheduled)
    assert restarted.pending_for_stopped_profile(browser.h.profile) == key
    assert restarted.advance(key) == "ADVANCED"
    assert restarted.advance(key) == "ROOM_QUEUED"
    first, second = linked(scheduled)
    assert (first.state, second.state, second.anchor_room_id) == (
        "PARTIAL",
        "QUEUED",
        scheduled.commands[1].room_id,
    )
    attempt = start_simulated_browser(scheduled, second.run_id, 1)
    browser = attempt.browser
    if auth_required:
        data = result_input(attempt, status="FAILED", error="AUTH_REQUIRED")
        attempt.service.accept_result(data.reserved.attempt_id, data.pointer)
    browser.h.now = max(browser.h.now, datetime.now(UTC))
    browser.service.request_stop(attempt.active.browser_run_id)
    browser.service.accept_closed(
        attempt.active.browser_run_id, observe_stopped=lambda i: closed(browser, i)
    )
    if auth_required:
        assert attempt.service.finalize_one_room_auth_refusal(data.reserved.attempt_id)
    else:
        browser.service.record_unusable_one_room_output(attempt.active.browser_run_id)
    expected = "AUTH_REQUIRED" if auth_required else "PARTIAL"
    assert restarted.advance(key) == restart(scheduled).advance(key) == expected
    assert restarted.pending_for_stopped_profile(browser.h.profile) is None
    status = accept(scheduled)
    assert status.state == expected
    assert status.next_ordinal == status.unresolved_rooms == (1 if auth_required else 2)
    assert [child.state for child in linked(scheduled)] == ["PARTIAL", "FAILED"]


def _close_with_refusal(attempt):
    data = result_input(attempt, status="FAILED", error="AUTH_REQUIRED")
    attempt.service.accept_result(data.reserved.attempt_id, data.pointer)
    browser = attempt.browser
    browser.h.now = max(browser.h.now, datetime.now(UTC))
    browser.service.request_stop(attempt.active.browser_run_id)
    browser.service.accept_closed(
        attempt.active.browser_run_id, observe_stopped=lambda i: closed(browser, i)
    )
    assert attempt.service.finalize_one_room_auth_refusal(data.reserved.attempt_id)


def _accept_fresh_manual_confirmation(scheduled):
    h = scheduled.collection.cap.intake.h
    h.now = max(h.now, datetime.now(UTC))
    fresh = h.ready()
    occurred_at = max(h.now, datetime.now(UTC))
    raw = b"synthetic protected payload; never a live account"
    common = dict(
        capture_id="kakaodownload_" + uuid4().hex,
        profile_id=fresh.profile_id,
        browser_run_id=fresh.browser_run_id,
        fence_epoch=fresh.fence_epoch,
        page_instance_id="kakaopage_" + uuid4().hex,
    )
    receipt = ManualDownloadResult.model_validate(
        dict(
            **common,
            phase="RECEIVED",
            started_at=occurred_at,
            completed_at=occurred_at,
            error_code=None,
            suggested_filename="fixture.bin",
            member=dict(relative_path="payload.bin", size_bytes=len(raw), sha256=sha256_bytes(raw)),
        )
    )
    observation = ManualPageObservation.model_validate(
        dict(
            **common,
            observed_at=occurred_at,
            error_code=None,
            status="OBSERVED",
            target=dict(
                kind="SAME_ORIGIN_PATH", path="/api/profiles/channel-one/chats/room-one/a/b/image"
            ),
            document=dict(
                origin="https://business.kakao.com",
                path="/space/workspace/channel/channel-one/chats",
                truncated=False,
                nodes=[],
            ),
        )
    )
    downloaded = ReceivedKakaoDownload(
        receipt,
        raw,
        observation,
        canonical_json_bytes(receipt.model_dump(mode="json")),
        canonical_json_bytes(observation.model_dump(mode="json", by_alias=True)),
    )

    def read(fence, capture):
        assert (fence.browser_run_id, capture) == (fresh.browser_run_id, receipt.capture_id)
        return downloaded

    intake = KakaoRoomIntakeService(
        scheduled.engine,
        artifacts=scheduled.artifacts,
        rooms=KakaoRoomService(scheduled.engine),
        read_download=read,
    )
    key = "periodic-reauth-proof-" + uuid4().hex
    result = intake.confirm_room(
        h.actor,
        ConfirmKakaoManualRoom(
            source_binding_id=h.binding,
            manual_lease_id=fresh.lease_id,
            capture_id=receipt.capture_id,
            expected_channel_key="channel-one",
            expected_room_key="room-one",
            display_name="합성 관측 방",
            expected_binding_version=scheduled.commands[0].expected_binding_version,
        ),
        idempotency_key=key,
    )
    assert result.room.room_id == scheduled.commands[0].room_id
    return key, fresh


def test_periodic_resume_preserves_previous_room_and_replays_exact_checkpoint(
    scheduled, catalog_role, monkeypatch
):
    h = scheduled.collection.cap.intake.h
    intake_writer = scheduled.collection.cap.intake.service
    old_key = "periodic-old-proof-" + uuid4().hex
    intake_writer.confirm_room(
        h.actor,
        scheduled.collection.cap.original,
        idempotency_key=old_key,
    )
    key = accept(scheduled).window_key
    assert scheduled.service.advance(key) == "ROOM_QUEUED"
    (before,) = linked(scheduled)
    first = start_simulated_browser(scheduled, before.run_id, 0)
    data = result_input(first)
    first.service.accept_result(data.reserved.attempt_id, data.pointer)
    stored = publish_and_admit(first, data)
    browser = first.browser
    browser.h.now = max(browser.h.now, datetime.now(UTC))
    browser.service.request_stop(first.active.browser_run_id)
    browser.service.accept_closed(
        first.active.browser_run_id, observe_stopped=lambda i: closed(browser, i)
    )
    first.service.finalize_one_room(data.reserved.attempt_id)
    assert scheduled.service.advance(key) == "ADVANCED"
    assert scheduled.service.advance(key) == "ROOM_QUEUED"
    _, failing = linked(scheduled)
    _close_with_refusal(start_simulated_browser(scheduled, failing.run_id, 1))
    assert scheduled.service.advance(key) == "AUTH_REQUIRED"
    paused = scheduled.service.get_status(h.actor, binding_id=h.binding, window_key=key)
    assert (paused.next_ordinal, paused.unresolved_rooms) == (1, 1)

    artifacts = CatalogArtifactService(catalog_role, scheduled.artifacts.settings)
    capabilities = KakaoCapabilityService(
        catalog_role,
        artifacts=artifacts,
        adapter_release_sha256=scheduled.collection.cap.service.adapter_sha256,
    )
    collections = KakaoCollectionService(catalog_role, capabilities=capabilities)
    intake = KakaoRoomIntakeService(
        catalog_role,
        artifacts=artifacts,
        rooms=KakaoRoomService(catalog_role),
        read_download=lambda *_: pytest.fail("recovery must not read the original download"),
    )
    windows = KakaoPeriodicWindowService(catalog_role, collections=collections)
    identity = dict(
        actor_id=h.actor.operator_id,
        session_id=h.actor.session_id,
        request_id="periodic-archive-test",
        authentication_time=h.actor.authentication_time.isoformat(),
    )

    def rpc(operation, **payload):
        return json.loads(
            dispatch_kakao_collection(
                collections,
                dict(operation=operation, **identity, **payload),
                periodic=windows,
                intake=intake,
            )
        )

    def active():
        return rpc("GET_KAKAO_PERIODIC_WINDOW", source_binding_id=h.binding)["result"]["window"]

    def remote_resume(body):
        return rpc("RESUME_KAKAO_PERIODIC_WINDOW", command=body.model_dump(mode="json"))

    assert active()["state"] == "AUTH_REQUIRED"
    prior = KakaoPeriodicResume(
        source_binding_id=h.binding,
        window_key=key,
        expected_window_version=paused.resource_version,
        confirmation_idempotency_key=old_key,
    )
    with pytest.raises(KakaoArchiveError, match="REAUTH_UNVERIFIED"):
        windows.resume_after_manual_confirmation(h.actor, prior, intake=intake)
    assert remote_resume(prior)["error_code"] == "KAKAO_ARCHIVE_PERIODIC_REAUTH_UNVERIFIED"
    with (
        pytest.raises(DBAPIError, match="KAKAO_PERIODIC_WINDOW_TRANSITION_INVALID"),
        catalog_role.begin() as connection,
    ):
        connection.execute(
            update(Window)
            .where(Window.window_key == key)
            .values(
                state="OPEN",
                recovery_number=1,
                resource_version=paused.resource_version + 1,
            )
        )
    proof_key, fresh = _accept_fresh_manual_confirmation(scheduled)
    command = prior.model_copy(update={"confirmation_idempotency_key": proof_key})
    with pytest.raises(KakaoArchiveError, match="REAUTH_UNVERIFIED"):
        windows.resume_after_manual_confirmation(h.actor, command, intake=intake)
    other = make_actor(scheduled.engine)
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        windows.resume_after_manual_confirmation(other, command, intake=intake)

    h.now = max(h.now, datetime.now(UTC))
    h.service.end_session(
        h.actor,
        fresh.lease_id,
        KakaoManualEnd(expected_resource_version=fresh.resource_version),
        idempotency_key="periodic-reauth-close-" + uuid4().hex,
    )
    h.service.accept_closed(fresh.lease_id, observe_stopped=h.close)

    # Simulate a process exception after staging its receipt but before changing the cursor.
    original_flush = Session.flush
    staged_values = {}

    def interrupt(session, *args, **kwargs):
        receipt = next((row for row in session.new if isinstance(row, Resume)), None)
        original_flush(session, *args, **kwargs)
        if receipt is not None:
            staged_values.update(
                {column.key: getattr(receipt, column.key) for column in Resume.__table__.columns}
            )
            raise RuntimeError("test interruption after writing recovery receipt")

    with monkeypatch.context() as changed:
        changed.setattr(Session, "flush", interrupt)
        with pytest.raises(RuntimeError, match="interruption after writing"):
            windows.resume_after_manual_confirmation(h.actor, command, intake=intake)
    with Session(scheduled.engine) as session:
        assert session.get(Resume, (key, paused.resource_version)) is None
    assert windows.get_status(h.actor, binding_id=h.binding, window_key=key) == paused
    with (
        pytest.raises(DBAPIError, match="KAKAO_PERIODIC_RESUME_IMMUTABLE_OR_UNCONSUMED"),
        catalog_role.begin() as connection,
    ):
        connection.execute(insert(Resume).values(staged_values))

    reopened = parallel_pair(
        lambda: KakaoPeriodicWindowService(
            catalog_role, collections=collections
        ).resume_after_manual_confirmation(h.actor, command, intake=intake)
    )
    assert reopened[0] == reopened[1]
    assert (reopened[0].state, reopened[0].next_ordinal, reopened[0].unresolved_rooms) == (
        "OPEN",
        1,
        1,
    )
    assert active()["resource_version"] == paused.resource_version + 1
    with pytest.raises(KakaoArchiveError, match="IDEMPOTENCY_CONFLICT"):
        windows.resume_after_manual_confirmation(h.actor, prior, intake=intake)
    with Session(scheduled.engine) as session:
        proof = session.get(Resume, (key, paused.resource_version))
        assert (
            proof.manual_lease_id,
            proof.failed_run_id,
            proof.ordinal,
            proof.recovery_number,
        ) == (
            fresh.lease_id,
            failing.run_id,
            1,
            1,
        )
        assert session.get(Run, before.run_id).state == "PARTIAL"
        assert session.get(Run, failing.run_id).state == "FAILED"
    assert set(parallel_pair(lambda: windows.advance(key))) == {"ROOM_QUEUED", "WAITING"}
    first_again, stopped, new = linked(scheduled)
    assert (first_again.run_id, stopped.run_id) == (before.run_id, failing.run_id)
    assert (new.ordinal, new.anchor_room_id, new.state) == (1, failing.anchor_room_id, "QUEUED")
    assert new.run_id != stopped.run_id
    with Session(scheduled.engine) as session:
        first_source = session.get(KakaoSourceHeadRecord, before.anchor_room_id)
        assert first_source.current_source_revision_id == stored.resolution.source_revision_id
    with monkeypatch.context() as changed:
        changed.setattr(
            intake, "get_confirmation", lambda *_a, **_kw: pytest.fail("replay read proof")
        )
        assert (
            windows.resume_after_manual_confirmation(h.actor, command, intake=intake) == reopened[0]
        )
        replay = remote_resume(command)["result"]["window"]
        assert (replay["state"], replay["resource_version"], replay["next_ordinal"]) == (
            "OPEN",
            paused.resource_version + 1,
            paused.next_ordinal,
        )

    # A fresh AUTO login refusal pauses again; a consumed lease cannot start a third attempt.
    _close_with_refusal(start_simulated_browser(scheduled, new.run_id, 1))
    assert windows.advance(key) == "AUTH_REQUIRED"
    paused_again = windows.get_status(h.actor, binding_id=h.binding, window_key=key)
    with pytest.raises(KakaoArchiveError, match="REAUTH_UNVERIFIED"):
        windows.resume_after_manual_confirmation(
            h.actor,
            command.model_copy(update={"expected_window_version": paused_again.resource_version}),
            intake=intake,
        )
    assert collections.next_pending_room() is None and len(linked(scheduled)) == 3


def test_periodic_window_confirmed_empty_finishes_and_database_rejects_history_changes(scheduled):
    plan, pointer = scheduled.new_plan(participants=(), offset_buckets=1)
    status = accept(scheduled, plan=plan, pointer=pointer)
    assert status.room_count == status.next_ordinal == 0 and status.state == "COMPLETED"
    assert scheduled.service.advance(status.window_key) == "COMPLETED"
    with (
        pytest.raises(DBAPIError, match="KAKAO_PERIODIC_WINDOW_TRANSITION_INVALID"),
        Session(scheduled.engine) as session,
        session.begin(),
    ):
        session.execute(
            update(Window)
            .where(Window.window_key == status.window_key)
            .values(
                resource_version=2,
                policy_sha256="sha256:" + "a" * 64,
            )
        )
    assert scheduled.collection.service.next_pending_room() is None


def test_periodic_window_cannot_advance_without_a_closed_room_and_uses_exact_indexes(scheduled):
    status = accept(scheduled)
    with (
        pytest.raises(DBAPIError, match="KAKAO_PERIODIC_WINDOW_TRANSITION_INVALID"),
        Session(scheduled.engine) as session,
        session.begin(),
    ):
        session.execute(
            update(Window)
            .where(Window.window_key == status.window_key)
            .values(
                next_ordinal=1,
                resource_version=2,
            )
        )
    assert scheduled.service.advance(status.window_key) == "ROOM_QUEUED"
    with scheduled.engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL enable_seqscan = off")
        active = (
            connection.exec_driver_sql(
                "EXPLAIN SELECT window_key FROM kakao_periodic_windows"
                " WHERE source_binding_id=%s AND state = 'OPEN'",
                (scheduled.binding_id,),
            )
            .scalars()
            .all()
        )
        child = (
            connection.exec_driver_sql(
                "EXPLAIN SELECT run_id FROM kakao_periodic_room_runs"
                " WHERE window_key=%s AND ordinal=0 AND recovery_number=0",
                (status.window_key,),
            )
            .scalars()
            .all()
        )
    assert any("uq_kakao_periodic_active_binding" in line for line in active)
    assert any("kakao_periodic_room_runs_pkey" in line for line in child)


def test_periodic_catalog_role_can_only_write_the_window_checkpoint(scheduled, catalog_role):
    adapters = KakaoCapabilityService(
        catalog_role,
        artifacts=CatalogArtifactService(catalog_role, scheduled.artifacts.settings),
        adapter_release_sha256=scheduled.collection.cap.service.adapter_sha256,
    )
    service = KakaoPeriodicWindowService(
        catalog_role, collections=KakaoCollectionService(catalog_role, capabilities=adapters)
    )
    with catalog_role.connect() as connection:
        assert catalog_runtime_privileges_ready(connection)
    key = scheduled.plan.window_key
    service.accept_published_plan(
        scheduled.actor, binding_id=scheduled.binding_id, window_key=key, pointer=scheduled.pointer
    )
    assert service.advance(key) == "ROOM_QUEUED"
    (child,) = linked(scheduled)
    fixture = start_simulated_browser(scheduled, child.run_id, 0)
    browser = fixture.browser
    browser.service.request_stop(fixture.active.browser_run_id)
    browser.service.accept_closed(
        fixture.active.browser_run_id, observe_stopped=lambda i: closed(browser, i)
    )
    browser.service.record_unusable_one_room_output(fixture.active.browser_run_id)
    assert service.advance(key) == "ADVANCED"
    assert (
        service.get_status(
            scheduled.actor, binding_id=scheduled.binding_id, window_key=key
        ).unresolved_rooms
        == 1
    )
    for sql in (
        "UPDATE app.kakao_periodic_windows SET plan_sha256 = plan_sha256 WHERE false",
        "UPDATE app.kakao_periodic_resumes SET request_sha256 = request_sha256 WHERE false",
        "DELETE FROM app.kakao_periodic_resumes WHERE false",
        "UPDATE app.kakao_periodic_room_runs SET ordinal = ordinal WHERE false",
        "DELETE FROM app.kakao_periodic_windows WHERE false",
    ):
        with catalog_role.connect() as connection, pytest.raises(ProgrammingError) as error:
            connection.exec_driver_sql(sql)
        assert error.value.orig.sqlstate == "42501"
