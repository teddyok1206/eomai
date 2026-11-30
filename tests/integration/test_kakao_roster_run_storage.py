"""Durable roster ownership and exact recovery on guarded disposable PostgreSQL."""

import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from eom_catalog_contracts.kakao_archive_binding import KakaoBindingUpdatePolicy
from eom_catalog_contracts.kakao_manual import KakaoManualEnd
from eom_catalog_contracts.kakao_manual_window import EndManualWindow, ReadManualWindow
from eom_catalog_contracts.kakao_periodic_resume import KakaoRosterScheduleResume
from eom_catalog_contracts.kakao_roster_coverage import (
    ROSTER_COVERAGE_APPROVAL_ARTIFACT,
    ROSTER_COVERAGE_APPROVAL_REF,
    KakaoRosterCoverageApproval,
)
from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_catalog_service import (
    kakao_room_service,
    kakao_roster_inventory_publication,
    kakao_roster_room_capabilities,
    kakao_roster_run_authorization,
)
from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_capability_models import KakaoCapabilityAcceptanceRecord
from eom_catalog_service.kakao_capability_service import KakaoCapabilityService
from eom_catalog_service.kakao_collection_browser_models import KakaoCollectionBrowserRecord
from eom_catalog_service.kakao_collection_browser_service import KakaoCollectionBrowserService
from eom_catalog_service.kakao_collection_continuation import KakaoCollectionContinuation
from eom_catalog_service.kakao_collection_dispatch import dispatch_kakao_collection
from eom_catalog_service.kakao_collection_service import KakaoCollectionService
from eom_catalog_service.kakao_manual_service import KakaoManualService
from eom_catalog_service.kakao_one_roster_collection import KakaoOneRosterCollection
from eom_catalog_service.kakao_periodic_models import (
    KakaoPeriodicRoomRunRecord,
    KakaoPeriodicWindowRecord,
)
from eom_catalog_service.kakao_periodic_plan import periodic_window_key, roster_due_window
from eom_catalog_service.kakao_periodic_window_service import KakaoPeriodicWindowService
from eom_catalog_service.kakao_room_intake import KakaoRoomIntakeService
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_catalog_service.kakao_roster_periodic_promotion import KakaoRosterPeriodicPromotion
from eom_catalog_service.kakao_roster_run_authorization import (
    ScheduledRosterActivation,
    ScheduledRosterExecution,
)
from eom_catalog_service.kakao_roster_run_models import (
    KakaoRosterRunRecord,
    KakaoRosterScheduleResumeRecord,
)
from eom_catalog_service.kakao_roster_run_service import KakaoRosterRunService
from eom_catalog_service.kakao_scheduled_roster import KakaoScheduledRoster
from eom_catalog_service.kakao_scheduled_roster_recovery import KakaoScheduledRosterRecovery
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_identity_service.models import ApiSessionRecord, OperatorRecord
from eom_kakao_archive_collector.auto_room_browser import write_auto_auth_refusal
from eom_kakao_archive_contracts.capture import ROOM_AUTH_REFUSAL_NAME, CaptureResult
from eom_kakao_archive_contracts.room_inventory_observation import ROSTER_OBSERVATION_FILE
from eom_orchestrator.file_set_control_artifacts import (
    ControlFileSetMember,
    ControlFileSetPublisher,
)
from eom_orchestrator.kakao_collection_browser_runtime import KakaoCollectionBrowserRuntimeError
from eom_orchestrator.models import Base, JobRecord
from eom_orchestrator.settings import Settings
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session

from tests.integration.kakao_manual_confirmation_fixture import confirm_fresh_manual_room
from tests.integration.test_catalog_artifact_created_recovery import _settings
from tests.integration.test_content_planning_runtime_role import catalog_role as catalog_role
from tests.integration.test_kakao_archive_storage import make_actor
from tests.integration.test_kakao_collection_browser_storage import browser as browser
from tests.integration.test_kakao_collection_browser_storage import closed, observation, reserve
from tests.integration.test_kakao_collection_storage import cap as cap
from tests.integration.test_kakao_collection_storage import collection as collection
from tests.integration.test_kakao_collection_storage import h as h
from tests.integration.test_kakao_collection_storage import intake as intake
from tests.unit.test_kakao_capture_contracts import capability, change
from tests.unit.test_kakao_roster_inventory import roster_fixture

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


@pytest.fixture
def roster_run(browser, tmp_path, catalog_role):
    h = browser.h
    staging = tmp_path / "roster"
    staging.mkdir()
    settings = _settings(staging)
    artifacts = CatalogArtifactService(catalog_role, settings)
    publisher = ControlFileSetPublisher(
        catalog_role,
        Settings(
            staging_root=settings.staging_root,
            nas_artifact_root=settings.nas_artifact_root,
        ),
    )
    runs = KakaoRosterRunService(
        catalog_role,
        artifacts=artifacts,
        profile_id=h.profile,
        adapter_release_sha256=browser.service.adapter_sha256,
        clock=lambda: h.now,
    )
    browser.service = KakaoCollectionBrowserService(
        catalog_role,
        profile_id=h.profile,
        adapter_release_sha256=browser.service.adapter_sha256,
        clock=lambda: h.now,
    )
    binding = browser.collection.command.source_binding_id
    approved_capability = capability(
        source_binding_id=binding,
        capability_revision_id="kakaocapabilityrev_" + uuid4().hex,
        adapter_release_sha256=browser.service.adapter_sha256,
        room_identity="stable_source_id",
    )

    def publish_approval(*, channel="channel-one"):
        bodies = (
            (
                "approval.json",
                KakaoRosterCoverageApproval(
                    approved_by=h.actor.operator_id,
                    source_binding_id=binding,
                    profile_id=h.profile,
                    space_key="space-one",
                    channel_key=channel,
                    capability_revision_id=approved_capability.capability_revision_id,
                    adapter_release_sha256=approved_capability.adapter_release_sha256,
                    capability_sha256=sha256_bytes(
                        canonical_json_bytes(approved_capability.model_dump(mode="json"))
                    ),
                    approved_at=h.now,
                ),
                ROSTER_COVERAGE_APPROVAL_REF,
            ),
            ("capability.json", approved_capability, CAPTURE_REF),
        )
        stage = tmp_path / uuid4().hex
        stage.mkdir()
        members = []
        for name, value, ref in bodies:
            raw = canonical_json_bytes(value.model_dump(mode="json"))
            path = stage / name
            path.write_bytes(raw)
            members.append(
                ControlFileSetMember(
                    name,
                    path,
                    sha256_bytes(raw),
                    len(raw),
                    ref,
                    "application/json",
                )
            )
        stored = publisher.publish_first_observation(
            members=tuple(members),
            primary_file="approval.json",
            artifact_type=ROSTER_COVERAGE_APPROVAL_ARTIFACT,
            manifest_version="catalog-file-set/1.0",
            idempotency_key="synthetic-roster-approval:" + uuid4().hex,
            source_commit="a" * 40,
        )
        return ArtifactMemberPointer(
            artifact_id=stored.artifact_id,
            artifact_revision_id=stored.artifact_revision_id,
            member_path=stored.primary_file,
            schema_ref=ROSTER_COVERAGE_APPROVAL_REF,
            media_type="application/json",
            sha256=stored.primary_sha256,
        )

    approval = publish_approval()
    key = "synthetic-roster-run:" + uuid4().hex

    def accept(*, idempotency_key=key, evidence=approval):
        return runs.accept(
            h.actor,
            binding_id=binding,
            expected_binding_version=browser.collection.command.expected_binding_version,
            approval=evidence,
            idempotency_key=idempotency_key,
        )

    return SimpleNamespace(
        browser=browser,
        h=h,
        runs=runs,
        accept=accept,
        publisher=publisher,
        artifacts=artifacts,
        catalog_engine=catalog_role,
        publish_approval=publish_approval,
        binding=binding,
        activation=ScheduledRosterActivation(
            binding,
            browser.collection.command.expected_binding_version,
            approval,
        ),
    )


def test_concurrent_admission_replays_and_reservation_excludes_legacy_room(roster_run):
    fixture = roster_run
    browser, h = fixture.browser, fixture.h
    entered = Barrier(2)

    def accept():
        entered.wait(timeout=5)
        return fixture.accept()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(accept), pool.submit(accept)
        status = first.result(timeout=20)
        assert second.result(timeout=20) == status
    assert fixture.accept() == status
    with pytest.raises(KakaoArchiveError, match="ROSTER_ALREADY_PENDING"):
        fixture.accept(idempotency_key="synthetic-another-roster")
    with pytest.raises(KakaoArchiveError, match=r"PERMISSION_DENIED|RESOURCE_NOT_FOUND"):
        fixture.runs.status(make_actor(h.engine), status.run_id)
    first = browser.service.reserve_roster_browser(status.run_id, observe_profile=h.profile_proof)
    assert (
        browser.service.reserve_roster_browser(
            status.run_id,
            observe_profile=lambda: pytest.fail("must not reread profile for replay"),
        )
        == first
    )
    with pytest.raises(KakaoArchiveError, match="PROFILE_BUSY"):
        reserve(browser)
    with (
        Session(h.engine) as session,
        pytest.raises(DBAPIError, match="KAKAO_ROSTER_RUN_IMMUTABLE"),
    ):
        session.execute(
            update(KakaoRosterRunRecord)
            .where(
                KakaoRosterRunRecord.run_id == status.run_id,
            )
            .values(state="FAILED", finished_at=h.now)
        )
    browser.service.request_stop(first.browser_run_id)
    browser.service.accept_closed(
        first.browser_run_id, observe_stopped=lambda i: closed(browser, i)
    )
    accepted = fixture.runs.prepare(status.run_id, first.browser_run_id, phase="CLOSED")
    assert fixture.runs.finish(h.actor, accepted, "FAILED").state == "FAILED"
    assert reserve(browser).run_id == browser.accepted.run_id


def test_unapproved_channel_cannot_create_roster_run(roster_run):
    f = roster_run
    with pytest.raises(KakaoArchiveError, match="ROSTER_PIN_STALE"):
        f.accept(evidence=f.publish_approval(channel="other"))
    with Session(f.h.engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(KakaoRosterRunRecord)
                .where(
                    KakaoRosterRunRecord.source_binding_id == f.binding,
                )
            )
            == 0
        )


def _due_slot(f):
    binding = KakaoArchiveService(f.h.engine).get_binding(f.h.actor, f.binding)
    return roster_due_window(
        f.binding,
        binding.policy_revision.policy_revision_id,
        binding.policy_revision.policy.interval_minutes,
        f.h.now,
    )


def test_due_duplicate_tick_and_expired_unstarted_do_not_launch_or_block_next_slot(roster_run):
    f, h = roster_run, roster_run.h
    slot = _due_slot(f)
    with pytest.raises(KakaoArchiveError, match="REQUEST_INVALID"):
        f.accept(idempotency_key=slot.key)
    with Session(h.engine) as session, session.begin():
        session.execute(
            update(ApiSessionRecord)
            .where(
                ApiSessionRecord.api_session_id == h.actor.session_id,
            )
            .values(idle_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )

    gate = Barrier(2)

    def claim():
        gate.wait(timeout=5)
        return KakaoRosterRunService(
            f.catalog_engine,
            artifacts=f.artifacts,
            profile_id=h.profile,
            adapter_release_sha256=f.browser.service.adapter_sha256,
            clock=lambda: h.now,
        ).accept_due(f.activation)

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.submit(claim), pool.submit(claim)
        original = left.result(timeout=20)
        assert original is not None and right.result(timeout=20) == original
    with Session(h.engine) as session:
        row = session.get(KakaoRosterRunRecord, original.run_id)
        assert (row.due_window_started_at, row.request_key) == (slot.starts_at, slot.key)
    assert f.runs.expire_unstarted_due(f.activation, original.run_id) is None
    h.now = slot.ends_at + timedelta(days=3)
    assert f.runs.accept_due(f.activation) == original
    with pytest.raises(KakaoArchiveError, match="ROSTER_DUE_EXPIRED"):
        f.browser.service.reserve_roster_browser(
            original.run_id,
            observe_profile=lambda: pytest.fail("expired request touched browser"),
        )
    failed = f.runs.expire_unstarted_due(f.activation, original.run_id)
    assert (
        failed.state == "FAILED"
        and f.runs.expire_unstarted_due(f.activation, original.run_id) == failed
    )
    current = f.runs.accept_due(f.activation)
    assert current.run_id != original.run_id
    with Session(h.engine) as session:
        rows = tuple(
            session.scalars(
                select(KakaoRosterRunRecord)
                .where(
                    KakaoRosterRunRecord.source_binding_id == f.binding,
                )
                .order_by(KakaoRosterRunRecord.created_at)
            )
        )
        assert tuple(row.run_id for row in rows) == (original.run_id, current.run_id)
        assert rows[1].due_window_started_at == h.now


def test_due_tick_waits_near_boundary_and_original_command_cannot_cross_it(roster_run):
    f, h = roster_run, roster_run.h
    slot = _due_slot(f)
    h.now = slot.ends_at - timedelta(minutes=4)
    assert f.runs.accept_due(f.activation) is None
    h.now = slot.ends_at
    run = f.runs.accept_due(f.activation)
    following = _due_slot(f)
    h.now = following.ends_at - timedelta(seconds=30)
    prior = f.browser.service.reserve_roster_browser(run.run_id, observe_profile=h.profile_proof)
    f.browser.service.assert_current_start(prior)
    actual = f.browser.service.accept_running(
        prior.browser_run_id,
        observe_runtime=lambda i: observation(f.browser, i),
    )
    request = f.runs.prepare(run.run_id, actual.browser_run_id, phase="RUNNING")
    assert request.request.expires_at == following.ends_at
    h.now = following.ends_at
    assert f.runs.expire_unstarted_due(f.activation, run.run_id) is None
    assert f.runs.prepare(run.run_id, actual.browser_run_id, phase="RUNNING") == request
    with pytest.raises(ValueError, match="AUTO_INVENTORY_EXPIRED"):
        request.request.require_current(request.fence, h.now)


def refuse_current_slot(f, directory):
    directory.mkdir()
    h = f.h
    run = f.runs.accept_due(f.activation)
    browser = f.browser.service.reserve_roster_browser(run.run_id, observe_profile=h.profile_proof)
    owned = f.browser.service
    owned.accept_running(
        browser.browser_run_id, observe_runtime=lambda i: observation(f.browser, i)
    )
    owned.request_stop(browser.browser_run_id)
    owned.accept_closed(browser.browser_run_id, observe_stopped=lambda i: closed(f.browser, i))
    prepared = f.runs.prepare(run.run_id, browser.browser_run_id, phase="CLOSED")
    write_auto_auth_refusal(prepared.request.command, directory)
    refusal = CaptureResult.model_validate_json((directory / ROOM_AUTH_REFUSAL_NAME).read_bytes())
    execution = ScheduledRosterExecution(f.activation, run.run_id, f.runs.adapter_sha256)
    denied = f.runs.finish(execution, prepared, refusal)
    assert denied.state == "AUTH_REQUIRED"
    return denied


def test_provider_auth_refusal_is_not_released_by_another_roster_approval(roster_run, tmp_path):
    f, h = roster_run, roster_run.h
    slot = _due_slot(f)
    denied = refuse_current_slot(f, tmp_path / "refusal")
    h.now = slot.ends_at + timedelta(days=1)
    assert f.runs.accept_due(f.activation) == denied
    replacement = ScheduledRosterActivation(
        f.binding, f.activation.binding_version, f.publish_approval()
    )
    assert f.runs.accept_due(replacement) == denied


@pytest.mark.parametrize("keep_browser_open", [False, True], ids=["bounded", "retained"])
def test_schedule_recovery_uses_new_owned_confirmation_and_never_replays_failed_slot(
    roster_run, tmp_path, monkeypatch, keep_browser_open
):
    f, h = roster_run, roster_run.h
    slot = _due_slot(f)
    denied = refuse_current_slot(f, tmp_path / "initial")
    recovery = KakaoScheduledRosterRecovery(f.catalog_engine, activation=f.activation)
    rule = f.browser.collection.command
    intake = KakaoRoomIntakeService(
        f.catalog_engine,
        artifacts=f.artifacts,
        rooms=KakaoRoomService(f.catalog_engine),
        read_download=lambda *_: pytest.fail(
            "receipt recovery must not read the original download"
        ),
    )
    assert recovery.blocked_run(h.actor, f.binding) == denied.run_id
    wrong_actor = make_actor(h.engine)
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        recovery.blocked_run(wrong_actor, f.binding)
    command = KakaoRosterScheduleResume(
        source_binding_id=f.binding,
        failed_roster_run_id=denied.run_id,
        confirmation_idempotency_key="unknown-confirmation-key",
    )
    with pytest.raises(KakaoArchiveError, match="REAUTH_UNVERIFIED"):
        recovery.resume_after_manual_confirmation(h.actor, command, intake=intake)
    if keep_browser_open:
        h.service = KakaoManualService(
            h.engine, profile_id=h.profile, clock=lambda: h.now, keep_browser_open=True
        )
    proof_key, lease = confirm_fresh_manual_room(
        h,
        artifacts=f.artifacts,
        binding_version=rule.expected_binding_version,
        room_id=rule.room_id,
    )
    command = command.model_copy(update={"confirmation_idempotency_key": proof_key})
    with pytest.raises(KakaoArchiveError, match="REAUTH_UNVERIFIED"):
        recovery.resume_after_manual_confirmation(h.actor, command, intake=intake)
    h.now = max(h.now, datetime.now(UTC))
    if keep_browser_open:
        window = h.service.read_window(h.actor, ReadManualWindow(source_binding_id=f.binding))
        assert window.phase == "OPEN"
        assert window.window_run_id == lease.browser_run_id
        assert window.resource_version is not None
        closing = h.service.end_window(
            h.actor,
            EndManualWindow(
                source_binding_id=f.binding,
                window_run_id=lease.browser_run_id,
                expected_resource_version=window.resource_version,
            ),
        )
        assert closing.phase == "CLOSING"
        with pytest.raises(KakaoArchiveError, match="REAUTH_UNVERIFIED"):
            recovery.resume_after_manual_confirmation(h.actor, command, intake=intake)
    else:
        h.service.end_session(
            h.actor,
            lease.lease_id,
            KakaoManualEnd(expected_resource_version=lease.resource_version),
            idempotency_key="roster-reauth-close-" + uuid4().hex,
        )
    h.service.accept_closed(lease.lease_id, observe_stopped=h.close)

    gate = Barrier(2)

    def resume():
        gate.wait(timeout=5)
        return KakaoScheduledRosterRecovery(
            f.catalog_engine, activation=f.activation
        ).resume_after_manual_confirmation(h.actor, command, intake=intake)

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.submit(resume), pool.submit(resume)
        receipt = left.result(timeout=20)
        assert right.result(timeout=20) == receipt
    assert receipt.failed_roster_run_id == denied.run_id
    assert recovery.blocked_run(h.actor, f.binding) is None
    assert f.runs.accept_due(f.activation) == denied
    with monkeypatch.context() as changed:
        changed.setattr(
            intake, "get_confirmation", lambda *_a, **_kw: pytest.fail("repeat evidence")
        )
        assert recovery.resume_after_manual_confirmation(h.actor, command, intake=intake) == receipt
        wire = dict(
            operation="RESUME_KAKAO_ROSTER_SCHEDULE",
            actor_id=h.actor.operator_id,
            session_id=h.actor.session_id,
            request_id="fixture-roster-recovery",
            authentication_time=h.actor.authentication_time.isoformat(),
            command=command.model_dump(mode="json"),
        )
        reply = json.loads(
            dispatch_kakao_collection(None, wire, roster_recovery=recovery, intake=intake)
        )
        assert reply["error_code"] is None
        assert reply["result"]["failed_roster_run_id"] == denied.run_id
        assert datetime.fromisoformat(reply["result"]["accepted_at"]) == receipt.accepted_at
        with pytest.raises(KakaoArchiveError, match="IDEMPOTENCY_CONFLICT"):
            recovery.resume_after_manual_confirmation(
                h.actor,
                command.model_copy(update={"confirmation_idempotency_key": "different-proof-key"}),
                intake=intake,
            )
    with Session(h.engine) as session:
        stored = session.get(KakaoRosterScheduleResumeRecord, denied.run_id)
        assert stored.manual_lease_id == lease.lease_id
        assert session.get(KakaoRosterRunRecord, denied.run_id).state == "AUTH_REQUIRED"
        assert (
            session.scalar(
                select(func.count())
                .select_from(KakaoRosterScheduleResumeRecord)
                .where(KakaoRosterScheduleResumeRecord.source_binding_id == f.binding)
            )
            == 1
        )
        pins = {column.name: getattr(stored, column.name) for column in stored.__table__.columns}
    with (
        pytest.raises(DBAPIError, match="SCHEDULE_RESUME_INVALID_OR_IMMUTABLE"),
        h.engine.begin() as connection,
    ):
        connection.execute(
            update(KakaoRosterScheduleResumeRecord)
            .where(KakaoRosterScheduleResumeRecord.failed_run_id == denied.run_id)
            .values(accepted_at=receipt.accepted_at)
        )

    # A new policy changes the reservation key, not the already consumed time range.
    bindings = KakaoArchiveService(h.engine)
    binding = bindings.get_binding(h.actor, f.binding)
    policy = binding.policy_revision.policy
    updated = bindings.command_binding(
        h.actor,
        f.binding,
        KakaoBindingUpdatePolicy(
            parent_policy_revision_id=binding.policy_revision.policy_revision_id,
            expected_resource_version=binding.resource_version,
            policy=policy.model_copy(update={"interval_minutes": 2 * policy.interval_minutes}),
        ),
        idempotency_key="roster-interval-change-" + uuid4().hex,
    )
    f.activation = ScheduledRosterActivation(
        f.binding, updated.binding.resource_version, f.activation.approval
    )
    h.now = max(h.now, datetime.now(UTC))
    changed_slot = _due_slot(f)
    assert changed_slot.key != slot.key and changed_slot.starts_at < slot.ends_at
    assert f.runs.accept_due(f.activation) is None
    recovery = KakaoScheduledRosterRecovery(f.catalog_engine, activation=f.activation)
    assert recovery.resume_after_manual_confirmation(h.actor, command, intake=intake) == receipt

    # After several elapsed slots, only the now-current slot is eligible.
    h.now = changed_slot.ends_at + timedelta(days=3)
    assert f.runs.accept_due(f.activation).run_id != denied.run_id
    second = refuse_current_slot(f, tmp_path / "after-resume")
    assert recovery.blocked_run(h.actor, f.binding) == second.run_id
    repeat = command.model_copy(update={"failed_roster_run_id": second.run_id})
    with pytest.raises(KakaoArchiveError, match="REAUTH_UNVERIFIED"):
        recovery.resume_after_manual_confirmation(h.actor, repeat, intake=intake)
    with (
        pytest.raises(DBAPIError, match="SCHEDULE_RESUME_INVALID_OR_IMMUTABLE"),
        h.engine.begin() as connection,
    ):
        connection.execute(
            insert(KakaoRosterScheduleResumeRecord).values(pins | {"failed_run_id": second.run_id})
        )
    h.now = _due_slot(f).ends_at + timedelta(days=3)
    assert f.runs.accept_due(f.activation) == second


def test_replacing_activation_closes_its_old_running_browser_before_releasing_slot(roster_run):
    f, h = roster_run, roster_run.h
    original = f.runs.accept_due(f.activation)
    browser = f.browser.service.reserve_roster_browser(
        original.run_id, observe_profile=h.profile_proof
    )
    service = f.browser.service
    service.accept_running(
        browser.browser_run_id, observe_runtime=lambda i: observation(f.browser, i)
    )
    replacement = ScheduledRosterActivation(
        f.binding, f.activation.binding_version, f.publish_approval()
    )
    assert f.runs.finish_unavailable_due(replacement, original.run_id) is None
    seen = []

    def close_once(browser_id):
        seen.append(browser_id)
        service.request_stop(browser_id)
        service.accept_closed(browser_id, observe_stopped=lambda i: closed(f.browser, i))

    owner = SimpleNamespace(
        runs=f.runs,
        close=close_once,
        advance=lambda *_args: pytest.fail("stale setup collected"),
    )
    scheduled = KakaoScheduledRoster(owner, replacement, clock=lambda: h.now)
    assert scheduled.advance_active(ordinary_room_pending=True) == "FAILED"
    assert seen == [browser.browser_run_id]
    assert service.get_intent(browser.browser_run_id).phase == "CLOSED"
    assert f.runs.status(h.actor, original.run_id).state == "FAILED"
    assert scheduled.reserve_if_due() == "IDLE"


@pytest.mark.parametrize(
    "exit_kind",
    ["inventory", "scheduled-inventory", "missing", "auth", "wrong-auth", "conflict"],
)
def test_exact_fenced_output_survives_recovery_without_new_claim(
    roster_run, exit_kind, monkeypatch
):
    f = roster_run
    h = f.h
    browser = f.browser
    scheduled = exit_kind == "scheduled-inventory"
    complete = exit_kind in {"inventory", "scheduled-inventory"}
    if scheduled:
        with Session(h.engine) as session, session.begin():
            session.execute(
                update(ApiSessionRecord)
                .where(
                    ApiSessionRecord.api_session_id == h.actor.session_id,
                )
                .values(idle_expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        run = f.runs.accept_due(f.activation)
        actor = ScheduledRosterExecution(f.activation, run.run_id, f.runs.adapter_sha256)
    else:
        run, actor = f.accept(), h.actor
    # The existing MANUAL fixture closes at an advanced UTC time. Use that
    # same clock for observations and acceptance, never the wall clock.
    monkeypatch.setattr(
        kakao_roster_inventory_publication, "datetime", SimpleNamespace(now=lambda _: h.now)
    )
    monkeypatch.setattr(kakao_room_service, "datetime", SimpleNamespace(now=lambda _: h.now))
    monkeypatch.setattr(
        kakao_roster_room_capabilities, "datetime", SimpleNamespace(now=lambda _: h.now)
    )
    staged = []
    started = []
    alive = True
    handle = object()

    def start(intent, *, assert_current, resolve_predecessor):
        assert_current(intent)
        started.append(intent)
        return handle

    def current(_):
        if not alive:
            raise KakaoCollectionBrowserRuntimeError("ATTEMPT_CLOSED")
        return handle

    def stage(actual, command, *, assert_current):
        assert actual is handle
        assert_current()
        staged.append(command)

    runtime = SimpleNamespace(
        ensure_started=start,
        running_handle=current,
        observe_running=lambda i: observation(browser, i),
        close=lambda i: closed(browser, i),
        browser=SimpleNamespace(stage_auto_inventory=stage),
    )
    with tempfile.TemporaryDirectory(prefix="kakao-roster-run-", dir=Path.home() / ".cache") as d:
        root = Path(d)
        root.chmod(0o2750)
        workflow = KakaoOneRosterCollection(
            engine=h.engine,
            runs=f.runs,
            browsers=browser.service,
            runtime=runtime,
            observe_profile=h.profile_proof,
            directory=KakaoRoomService(f.catalog_engine),
            publisher=f.publisher,
            source_commit="a" * 40,
            output_root=root,
            worker_uid=os.getuid(),
            control_gid=os.getgid(),
        )
        tick = KakaoScheduledRoster(workflow, f.activation, clock=lambda: h.now)
        if scheduled:
            assert tick.advance_active(ordinary_room_pending=True) == "IDLE"
            assert tick.advance_active(ordinary_room_pending=False) == "WAITING"
            assert tick.advance_active(ordinary_room_pending=True) == "WAITING"
        else:
            assert workflow.advance(actor, run.run_id) == run
            assert workflow.advance(actor, run.run_id) == run
        assert len(started) == 1 and len(staged) == 2 and staged[0] == staged[1]
        command = staged[0].command
        prepared = f.runs.prepare(run.run_id, command.browser_run_id, phase="RUNNING")
        with pytest.raises(KakaoArchiveError, match="FENCE_STALE"):
            f.runs.finish(actor, prepared, "FAILED")
        alive = False
        with Session(h.engine) as session:
            assert (
                session.scalar(
                    select(KakaoCollectionBrowserRecord.phase).where(
                        KakaoCollectionBrowserRecord.roster_run_id == run.run_id,
                    )
                )
                == "RUNNING"
            )
        if exit_kind != "missing":
            directory = root / command.execution.attempt_id
            directory.mkdir(mode=0o750)
            directory.chmod(0o750)
            outputs = directory / "outputs"
            outputs.mkdir(mode=0o750)
            outputs.chmod(0o750)
            if not complete:
                auth_command = (
                    change(command, run_id="kakaorun_" + uuid4().hex)
                    if exit_kind == "wrong-auth"
                    else command
                )
                write_auto_auth_refusal(auth_command, outputs)
                (outputs / ROOM_AUTH_REFUSAL_NAME).chmod(0o640)
            if complete or exit_kind == "conflict":
                fixture, _ = roster_fixture(
                    f.binding,
                    at=command.issued_at,
                    step=timedelta(0),
                    space_key=staged[0].space_key,
                    channel_key=staged[0].channel_key,
                    rooms=("room-one", "new-room"),
                    profile_id=command.profile_id,
                    browser_run_id=command.browser_run_id,
                    run_id=run.run_id,
                    execution=command.execution,
                    capability_revision_id=command.capability_revision_id,
                    capability=command.capability,
                    adapter_release_sha256=command.adapter_release_sha256,
                    inventory_revision_id=command.inventory_revision_id,
                )
                raw = fixture.encoded()
                out = directory / ROSTER_OBSERVATION_FILE
                out.write_bytes(raw)
                out.chmod(0o640)
        if scheduled:
            assert tick.advance_active(ordinary_room_pending=True) == "STORED"
            result = f.runs.status(actor, run.run_id)
            assert tick.advance_active(ordinary_room_pending=True) == "IDLE"
        else:
            result = workflow.advance(actor, run.run_id)
        expected = (
            "COMPLETED" if complete else ("AUTH_REQUIRED" if exit_kind == "auth" else "FAILED")
        )
        assert result.state == expected
        assert (result.inventory is not None) == (expected == "COMPLETED")
        assert workflow.advance(actor, run.run_id) == result
        assert f.runs.status(actor, run.run_id) == result
        assert (f.runs.accept_due(f.activation) if scheduled else f.accept()) == result
        assert len(started) == 1 and len(staged) == 2
        key = "kakao:roster-inventory:" + command.inventory_revision_id
        with Session(h.engine) as session:
            assert session.scalar(
                select(func.count()).select_from(JobRecord).where(JobRecord.idempotency_key == key)
            ) == int(expected == "COMPLETED")
    if complete:
        _check_periodic_promotion_after_restart(f, run.run_id, result.inventory, monkeypatch)
    else:
        with pytest.raises(KakaoArchiveError, match="ROSTER_RESULT_INVALID"):
            f.runs.load_completed(run.run_id)


def _check_periodic_promotion_after_restart(f, run_id, inventory, monkeypatch):
    h, browser = f.h, f.browser
    # Finish the fixture's earlier ordinary room using the same closure owner.
    manual = reserve(browser)
    browser.service.request_stop(manual.browser_run_id)
    browser.service.accept_closed(
        manual.browser_run_id, observe_stopped=lambda i: closed(browser, i)
    )
    browser.service.record_unusable_one_room_output(manual.browser_run_id)
    # No browser workspace survives. Real Studio auth is no longer reusable;
    # the admitted work still belongs to the current operator.
    with Session(h.engine) as session, session.begin():
        session.execute(
            update(ApiSessionRecord)
            .where(
                ApiSessionRecord.api_session_id == h.actor.session_id,
            )
            .values(idle_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        f.runs.status(h.actor, run_id)

    def restart():
        runs = KakaoRosterRunService(
            f.catalog_engine,
            artifacts=f.artifacts,
            profile_id=h.profile,
            adapter_release_sha256=browser.service.adapter_sha256,
            clock=lambda: h.now,
        )
        caps = KakaoCapabilityService(
            f.catalog_engine,
            artifacts=f.artifacts,
            adapter_release_sha256=browser.service.adapter_sha256,
        )
        collections = KakaoCollectionService(f.catalog_engine, capabilities=caps)
        windows = KakaoPeriodicWindowService(f.catalog_engine, collections=collections)
        return (
            runs,
            windows,
            KakaoRosterPeriodicPromotion(
                runs,
                caps.roster,
                windows,
                publisher=f.publisher,
                source_commit="a" * 40,
                clock=lambda: h.now,
                rooms_per_step=1,
            ),
        )

    def counts(key):
        with Session(h.engine) as session:
            caps = session.scalar(
                select(func.count())
                .select_from(KakaoCapabilityAcceptanceRecord)
                .where(
                    KakaoCapabilityAcceptanceRecord.source_binding_id == f.binding,
                    KakaoCapabilityAcceptanceRecord.idempotency_key.startswith("kakao:roster-cap:"),
                )
            )
            plans = session.scalar(
                select(func.count())
                .select_from(JobRecord)
                .where(
                    JobRecord.idempotency_key
                    == "kakao:periodic-plan:" + key.removeprefix("sha256:"),
                )
            )
            links = session.scalar(
                select(func.count())
                .select_from(KakaoPeriodicRoomRunRecord)
                .where(
                    KakaoPeriodicRoomRunRecord.window_key == key,
                )
            )
            return caps, plans, links

    runs, _, first = restart()
    loaded = runs.load_completed(run_id)
    assert loaded.pin.inventory == inventory
    key = periodic_window_key(
        f.binding,
        loaded.pin.policy_revision_id,
        loaded.policy.policy.interval_minutes,
        loaded.published.inventory.inventory_started_at,
    )
    assert runs.next_completed_promotion() == run_id
    assert first.advance_pending() == "WAITING"
    assert counts(key) == (1, 0, 0)
    _, windows, second = restart()

    def interrupt(*_args, **_kwargs):
        raise RuntimeError("synthetic interruption after plan publication")

    monkeypatch.setattr(windows, "accept_completed_roster_plan", interrupt)
    with pytest.raises(RuntimeError, match="after plan publication"):
        second.advance(run_id)
    assert counts(key) == (2, 1, 0)

    runs, windows, third = restart()
    continuation = KakaoCollectionContinuation(
        SimpleNamespace(collections=browser.collection.service, browsers=browser.service),
        periodic=windows,
        roster_promotion=third,
    )
    assert continuation.advance_once() == "RECONCILED"
    accepted = third.advance(run_id)
    assert accepted is not None and (accepted.window_key, accepted.room_count) == (key, 2)
    assert third.advance(run_id) == accepted
    assert runs.next_completed_promotion() is None
    assert counts(key) == (2, 1, 0)
    assert continuation.advance_once() == "QUEUED"
    assert restart()[1].advance(key) == "WAITING"
    assert counts(key) == (2, 1, 1)
    with Session(h.engine) as session:
        window = session.get(KakaoPeriodicWindowRecord, key)
        queued = session.scalar(
            select(KakaoPeriodicRoomRunRecord.run_id).where(
                KakaoPeriodicRoomRunRecord.window_key == key
            )
        )
        roster = session.get(KakaoRosterRunRecord, run_id)
        assert window.roster_run_id == run_id and queued is not None
        approval_id = roster.approval_artifact_id

    def approval_unavailable(_session, pointer):
        assert pointer.artifact_id == approval_id
        raise KakaoArchiveError("KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID")

    # Approved artifacts themselves are immutable. Simulate a failed permission/
    # proof-resolution gate without disabling the storage invariant to do so.
    with monkeypatch.context() as unavailable:
        unavailable.setattr(
            kakao_roster_run_authorization,
            "validate_roster_approval_metadata",
            approval_unavailable,
        )
        with pytest.raises(KakaoArchiveError, match="ADMISSION_EVIDENCE_INVALID"):
            restart()[1].advance(key)
        with pytest.raises(KakaoArchiveError, match="ADMISSION_EVIDENCE_INVALID"):
            browser.service.reserve_browser(
                queued, observe_profile=lambda: pytest.fail("missing approval reached browser")
            )
    assert counts(key) == (2, 1, 1)
    with Session(h.engine) as session, session.begin():
        session.execute(
            update(OperatorRecord)
            .where(
                OperatorRecord.operator_id == h.actor.operator_id,
            )
            .values(must_change_password=True)
        )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        restart()[2].advance(run_id)
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        browser.service.reserve_browser(
            queued, observe_profile=lambda: pytest.fail("revoked operator reached browser")
        )
    assert counts(key) == (2, 1, 1)


def test_roster_migration_matches_its_models_and_owner_role_cannot_rewrite_pins(
    creative_engine,
    catalog_role,
):
    tables = {
        "kakao_roster_runs",
        "kakao_collection_browsers",
        "kakao_periodic_windows",
        "kakao_periodic_resumes",
        "kakao_roster_schedule_resumes",
    }

    def include(obj, name, type_, reflected, compare_to):
        if type_ == "table":
            return name in tables
        parent = getattr(obj, "table", None)
        return parent is None or parent.name in tables

    with creative_engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"include_object": include})
        assert compare_metadata(context, Base.metadata) == []
    for sql in (
        "UPDATE kakao_roster_runs SET channel_sha256 = channel_sha256 WHERE FALSE",
        "UPDATE kakao_collection_browsers SET roster_run_id = roster_run_id WHERE FALSE",
        "UPDATE kakao_periodic_windows SET roster_run_id = roster_run_id WHERE FALSE",
        "DELETE FROM kakao_roster_runs WHERE FALSE",
        "DELETE FROM kakao_roster_schedule_resumes WHERE FALSE",
        "UPDATE kakao_roster_schedule_resumes SET request_sha256 = request_sha256 WHERE FALSE",
    ):
        with catalog_role.connect() as connection, pytest.raises(ProgrammingError) as denied:
            connection.exec_driver_sql(sql)
        assert denied.value.orig.sqlstate == "42501"
