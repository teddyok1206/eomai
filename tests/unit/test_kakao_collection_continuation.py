"""Catalog continuation never uses client re-reads or OS timeouts as work claims."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from eom_catalog_service import kakao_collection_continuation as module
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_collection_attempt_service import UnusableKakaoOpenRoomOutput
from eom_catalog_service.kakao_collection_service import PendingKakaoRoomRun
from eom_catalog_service.kakao_scheduled_roster import configured_roster_schedule


def test_existing_owner_only_enqueues_from_periodic_when_the_room_queue_is_idle():
    owner = Mock()
    owner.browsers.profile_id = "installed-profile"
    owner.collections.next_pending_room.side_effect = [
        None,
        PendingKakaoRoomRun("child", None, None),
    ]
    owner.start_registered_room.return_value = SimpleNamespace(
        space_key="space",
        room=("channel", "room"),
        navigation="LIST",
        attempt=SimpleNamespace(attempt_id="attempt"),
    )
    periodic = Mock()
    periodic.pending_for_stopped_profile.return_value = "window"
    periodic.advance.return_value = "ROOM_QUEUED"
    continuation = module.KakaoCollectionContinuation(owner, periodic=periodic)
    assert continuation.advance_once() == "QUEUED"
    owner.start_registered_room.assert_not_called()
    assert continuation.advance_once() == "DISPATCHED"
    periodic.pending_for_stopped_profile.assert_called_once_with("installed-profile")
    periodic.advance.assert_called_once_with("window")
    owner.start_registered_room.assert_called_once_with("child")


def test_roster_recovery_runs_only_in_periodic_idle_path():
    owner, periodic, promotion = Mock(), Mock(), Mock()
    owner.browsers.profile_id = "installed-profile"
    owner.collections.next_pending_room.return_value = None
    periodic.pending_for_stopped_profile.side_effect = [None, "open-window"]
    periodic.advance.return_value = "WAITING"
    promotion.advance_pending.return_value = "RECONCILED"
    one_room = module.KakaoCollectionContinuation(owner)
    assert one_room.advance_once() == "IDLE"
    continued = module.KakaoCollectionContinuation(
        owner,
        periodic=periodic,
        roster_promotion=promotion,
    )
    assert continued.advance_once() == "RECONCILED"
    assert continued.advance_once() == "WAITING"
    promotion.advance_pending.assert_called_once_with()
    periodic.advance.assert_called_once_with("open-window")
    owner.start_registered_room.assert_not_called()


def test_scheduled_tick_resumes_an_assigned_roster_then_obeys_normal_queue_order():
    owner, periodic, promotion, scheduled = Mock(), Mock(), Mock(), Mock()
    owner.collections.next_pending_room.side_effect = [
        PendingKakaoRoomRun("ordinary", None, None),
        None,
        None,
        None,
    ]
    scheduled.advance_active.side_effect = ["WAITING", "IDLE", "IDLE", "IDLE"]
    periodic.pending_for_stopped_profile.side_effect = ["open-window", None, None]
    periodic.advance.return_value = "WAITING"
    promotion.advance_pending.side_effect = ["RECONCILED", "IDLE"]
    scheduled.reserve_if_due.return_value = "QUEUED"
    continuation = module.KakaoCollectionContinuation(
        owner,
        periodic=periodic,
        roster_promotion=promotion,
        scheduled_roster=scheduled,
    )
    assert [continuation.advance_once() for _ in range(4)] == [
        "WAITING",
        "WAITING",
        "RECONCILED",
        "QUEUED",
    ]
    assert scheduled.advance_active.call_args_list[0].kwargs == {"ordinary_room_pending": True}
    scheduled.reserve_if_due.assert_called_once_with()
    owner.start_registered_room.assert_not_called()


def test_installed_schedule_is_off_by_default_and_requires_all_pins():
    def config(**values):
        return {"EOM_KAKAO_PERIODIC_" + key: value for key, value in values.items()}

    assert configured_roster_schedule({}) is None
    complete = config(
        BINDING_ID="kakaobinding_" + "1" * 32,
        BINDING_VERSION="3",
        APPROVAL_ARTIFACT_ID="artifact_" + "2" * 32,
        APPROVAL_ARTIFACT_REVISION_ID="rev_" + "3" * 32,
        APPROVAL_SHA256="sha256:" + "4" * 64,
    )
    for field in complete:
        missing = {key: value for key, value in complete.items() if key != field}
        with pytest.raises(ValueError, match="SCHEDULE_CONFIGURATION_INVALID"):
            configured_roster_schedule(missing)
    with pytest.raises(ValueError, match="SCHEDULE_CONFIGURATION_INVALID"):
        configured_roster_schedule(complete | config(BINDING_VERSION="01"))
    activation = configured_roster_schedule(complete)
    assert activation is not None and activation.binding_version == 3
    assert activation.approval.member_path == "approval.json"


def test_restart_restores_same_pending_attempt_and_does_not_relaunch(monkeypatch):
    owner = Mock()
    owner.collections.next_pending_room.return_value = PendingKakaoRoomRun(
        "run", "attempt", "browser"
    )
    owner.attempts.get_attempt.return_value = SimpleNamespace(state="COMMAND_READY")
    owner.attempts.source_adoption_pin.return_value = ("original-predecessor", 3)
    owner.finish.side_effect = [None, None, object()]
    proof = SimpleNamespace(
        space_key="space",
        navigation="VERIFIED_POPUP",
        room=("channel", "room"),
    )
    read = Mock(return_value=(None, proof))
    monkeypatch.setattr(module, "read_registered_collection_room", read)
    continuation = module.KakaoCollectionContinuation(owner)
    assert [continuation.advance_once() for _ in range(3)] == ["DISPATCHED", "WAITING", "STORED"]
    owner.start_registered_room.assert_not_called()
    owner.dispatch.assert_called_once_with(
        "attempt", space_key="space", room=("channel", "room"), navigation="VERIFIED_POPUP"
    )
    read.assert_called_once_with(owner.collections, "run")
    for call in owner.finish.call_args_list:
        assert call.args == ("attempt",)
        assert call.kwargs["idempotency_key"] == "kakao:room-adoption:attempt"
        assert call.kwargs["expected_source_revision_id"] == "original-predecessor"


@pytest.mark.parametrize(
    ("error", "progress"),
    [
        (KakaoArchiveError("KAKAO_ARCHIVE_CAPTURE_OUTPUT_MISSING"), "FAILED"),
        (KakaoArchiveError("KAKAO_ARCHIVE_CAPTURE_RECEIPT_INVALID"), "FAILED"),
        (UnusableKakaoOpenRoomOutput("KAKAO_ARCHIVE_CAPTURE_EVIDENCE_INVALID"), "FAILED"),
        (KakaoArchiveError("KAKAO_ARCHIVE_CAPTURE_EVIDENCE_INVALID"), "ERROR"),
    ],
)
def test_only_definite_unusable_output_finishes_as_failure(error, progress):
    owner = Mock()
    owner.collections.next_pending_room.return_value = PendingKakaoRoomRun(
        "run", "attempt", "browser"
    )
    owner.attempts.get_attempt.return_value = SimpleNamespace(state="COMMAND_READY")
    owner.attempts.source_adoption_pin.return_value = (None, 0)
    owner.finish.side_effect = error
    continuation = module.KakaoCollectionContinuation(owner)
    continuation._scope = ("run", "space", ("channel", "room"), "LIST")
    assert continuation.advance_once() == progress
    if progress == "FAILED":
        owner.browsers.record_unusable_one_room_output.assert_called_once_with("browser")
    else:
        owner.browsers.record_unusable_one_room_output.assert_not_called()
    owner.start_registered_room.assert_not_called()
    owner.dispatch.assert_not_called()
