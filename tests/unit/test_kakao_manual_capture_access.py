"""The capture read authority is not a volatile remote-session heartbeat."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_manual_capture_access import OwnedManualCaptureRun
from eom_kakao_archive_contracts.kakao_remote import ProfileFence


@pytest.fixture
def captured_run() -> OwnedManualCaptureRun:
    first = datetime.now(UTC) - timedelta(hours=1)
    return OwnedManualCaptureRun(
        lease_id="kakaoremotelease_" + "1" * 32,
        owner="operator_" + "2" * 32,
        binding_version=1,
        fence=ProfileFence(
            schema_version="kakao-profile-fence/1.0",
            profile_id="kakaoprofile_" + "3" * 32,
            browser_run_id="kakaobrowserrun_" + "4" * 32,
            fence_epoch=1,
            mode="MANUAL",
        ),
        browser_observed_at=first + timedelta(seconds=10),
        browser_first_observed_at=first,
        absolute_expires_at=first + timedelta(minutes=20),
        closed_at=None,
    )


def test_renewal_does_not_move_proven_capture_boundary(captured_run: OwnedManualCaptureRun):
    renewed = replace(
        captured_run, browser_observed_at=captured_run.browser_observed_at + timedelta(seconds=10)
    )
    assert renewed.browser_observed_at != captured_run.browser_observed_at
    assert renewed.capture_not_before == captured_run.browser_first_observed_at
    assert renewed == captured_run and hash(renewed) == hash(captured_run)
    before_renewal = captured_run.capture_not_before + timedelta(seconds=1)
    renewed.validate_transfer_interval(before_renewal, before_renewal)


def test_legacy_observation_and_security_pins_are_still_compared(
    captured_run: OwnedManualCaptureRun,
):
    legacy = replace(captured_run, browser_first_observed_at=None)
    moved = replace(legacy, browser_observed_at=legacy.browser_observed_at + timedelta(seconds=1))
    assert moved != legacy and legacy != captured_run
    with pytest.raises(KakaoArchiveError, match="KAKAO_ARCHIVE_MANUAL_CAPTURE_STALE"):
        moved.validate_transfer_interval(legacy.capture_not_before, legacy.capture_not_before)

    for variant in (
        replace(captured_run, binding_version=2),
        replace(captured_run, owner="operator_" + "5" * 32),
        replace(captured_run, lease_id="kakaoremotelease_" + "6" * 32),
        replace(captured_run, fence=captured_run.fence.model_copy(update={"fence_epoch": 2})),
        replace(
            captured_run,
            absolute_expires_at=captured_run.absolute_expires_at + timedelta(seconds=1),
        ),
        replace(captured_run, closed_at=captured_run.browser_observed_at),
    ):
        assert variant != captured_run
