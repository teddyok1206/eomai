"""The opt-in local probe cannot emit actual roster members or read a wrong tab."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from eom_kakao_archive_collector import room_list_probe as probe
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.render import canonical_bytes

from tests.unit.test_kakao_room_list_observation import CHANNEL, ORIGIN, WINDOW, FixturePage


def arm_and_fence(now=None):
    now = now or datetime.now(UTC)
    arm = probe.RoomListProbeArm(
        schema_version="kakao-room-list-probe-arm/1.0",
        probe_id="kakaorosterprobe_" + "a" * 32,
        profile_id="kakaoprofile_" + "b" * 32,
        space_key="fixture",
        channel_key="fixture",
        created_at=now - timedelta(seconds=1),
        expires_at=now + timedelta(seconds=120),
    )
    fence = ProfileFence(
        schema_version="kakao-profile-fence/1.0",
        profile_id=arm.profile_id,
        browser_run_id="kakaobrowserrun_" + "c" * 32,
        fence_epoch=1,
        mode="MANUAL",
    )
    return arm, fence


def test_canonical_arm_requires_exact_profile_mode_and_active_time():
    now = datetime.now(UTC)
    arm, fence = arm_and_fence(now)
    command = canonical_bytes(arm.model_dump(mode="json"))
    assert probe.RoomListProbeArm.decode(command) == arm
    assert arm.allows(fence, now)
    assert not arm.allows(fence.model_copy(update={"mode": "AUTO"}), now)
    assert not arm.allows(fence.model_copy(update={"profile_id": "kakaoprofile_" + "d" * 32}), now)
    assert not arm.allows(fence, arm.expires_at)
    assert not arm.allows(fence, arm.created_at - timedelta(milliseconds=1))
    with pytest.raises(ValueError, match="KAKAO_ROSTER_PROBE_INVALID"):
        probe.RoomListProbeArm.decode(command + b"\n")


@pytest.mark.parametrize("variation", ["disabled", "expired", "different-profile", "stopping"])
def test_probe_wont_inspect_any_page_if_not_armed(tmp_path, monkeypatch, variation):
    arm, fence = arm_and_fence()
    if variation == "expired":
        arm, _ = arm_and_fence(datetime.now(UTC) - timedelta(minutes=3))
    if variation == "different-profile":
        fence = fence.model_copy(update={"profile_id": "kakaoprofile_" + "f" * 32})
    monkeypatch.setattr(probe, "_read_arm", lambda _: None if variation == "disabled" else arm)
    page = FixturePage()
    stopping = asyncio.Event()
    if variation == "stopping":
        stopping.set()
    asyncio.run(
        probe.probe_room_list(fence, SimpleNamespace(pages=[page]), stopping, output=tmp_path)
    )
    assert page.reads == 0 and not tuple(tmp_path.iterdir())


def test_one_matching_tab_only_and_no_data_from_duplicate_or_unrelated_tabs():
    left, right = FixturePage(), FixturePage()
    other = FixturePage(ORIGIN + CHANNEL.replace("/space/fixture", "/space/other"))
    multiple = asyncio.run(probe._observe(SimpleNamespace(pages=[left, right, other]), CHANNEL))
    assert multiple == ("MULTIPLE_TABS", None)
    assert all(p.reads == 0 for p in (left, right, other))
    limit = asyncio.run(probe._observe(SimpleNamespace(pages=[left] * 17), CHANNEL))
    assert limit == ("LIMIT", None) and left.reads == 0


def test_same_counts_changed_membership_appears_only_as_overlap_and_withdrawal_stops(
    tmp_path, monkeypatch
):
    arm, fence = arm_and_fence()
    available = arm
    monkeypatch.setattr(probe, "_read_arm", lambda _: available)
    monkeypatch.setattr(probe, "_SAMPLE_SECONDS", 0.001)
    real_write = probe.write_capture_receipt
    page = FixturePage()

    def write(path, raw):
        nonlocal available
        real_write(path, raw)
        if path.name.endswith("-01.json"):
            page.result = WINDOW | {"room_keys": ["synthetic-b", "synthetic-c"]}
        else:
            available = None

    monkeypatch.setattr(probe, "write_capture_receipt", write)
    asyncio.run(
        probe.probe_room_list(
            fence, SimpleNamespace(pages=[page]), asyncio.Event(), output=tmp_path
        )
    )
    results = [path.read_bytes() for path in sorted(tmp_path.iterdir())]
    assert len(results) == 2
    assert all(b"synthetic" not in raw and b"fixture" not in raw for raw in results)
    assert [json.loads(raw)["view"]["loaded"] for raw in results] == [2, 2]
    assert [json.loads(raw)["view"]["previous_overlap"] for raw in results] == [0, 1]


def test_probe_emits_no_view_on_file_failure_and_does_not_raise(tmp_path, monkeypatch):
    arm, fence = arm_and_fence()
    monkeypatch.setattr(probe, "_read_arm", lambda _: arm)

    def fail(*_):
        raise OSError("diagnostic-only")

    monkeypatch.setattr(probe, "write_capture_receipt", fail)
    asyncio.run(
        probe.probe_room_list(
            fence, SimpleNamespace(pages=[FixturePage()]), asyncio.Event(), output=tmp_path
        )
    )
    assert not tuple(tmp_path.iterdir())
