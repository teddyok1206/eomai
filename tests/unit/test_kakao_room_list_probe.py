"""The opt-in local probe cannot emit actual roster members or read a wrong tab."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from types import SimpleNamespace

import pytest
from eom_kakao_archive_collector import room_list_probe as probe
from eom_kakao_archive_collector.room_list_observation import RoomListLayoutIssue
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.render import canonical_bytes
from jsonschema import Draft202012Validator

from tests.unit.test_kakao_room_list_observation import CHANNEL, CLUES, ORIGIN, WINDOW, FixturePage


def probe_page():
    return FixturePage(result={"window": WINDOW, "clues": CLUES})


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
    page = probe_page()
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


@pytest.mark.parametrize("issue", tuple(RoomListLayoutIssue))
def test_layout_receipt_has_only_the_fixed_reason_and_no_view(issue):
    arm, _ = arm_and_fence()
    page = FixturePage(result=issue.value)
    status, view = asyncio.run(probe._observe(SimpleNamespace(pages=[page]), CHANNEL))
    assert (status, view) == (issue, None)
    document = json.loads(probe._sample(arm, 1, arm.created_at, status, view, None))
    assert document["status"] == issue.value and document["view"] is None
    assert document["schema_version"] == "kakao-room-list-probe-sample/3.0"
    assert not probe._validator("sample").is_valid(document | {"view": {"raw_dom": "PRIVATE"}})
    assert not probe._validator("sample").is_valid(document | {"status": "PRIVATE"})
    assert "fixture" not in str(document)


def test_historical_layout_receipt_keeps_its_own_schema():
    arm, _ = arm_and_fence()
    document = json.loads(probe._sample(arm, 1, arm.created_at, "NOT_READY", None, None))
    old = document | {"schema_version": "kakao-room-list-probe-sample/2.0", "status": "LAYOUT"}
    path = files(probe.__package__).joinpath("schemas", "room-list-probe-sample-v2.schema.json")
    assert Draft202012Validator(json.loads(path.read_bytes())).is_valid(old)
    current = probe._validator("sample")
    assert not current.is_valid(old)
    assert not current.is_valid(document | {"status": "LAYOUT"})


def test_same_counts_changed_membership_appears_only_as_overlap_and_withdrawal_stops(
    tmp_path, monkeypatch
):
    arm, fence = arm_and_fence()
    available = arm
    monkeypatch.setattr(probe, "_read_arm", lambda _: available)
    monkeypatch.setattr(probe, "_SAMPLE_SECONDS", 0.001)
    real_write = probe.write_capture_receipt
    page = probe_page()

    def write(path, raw):
        nonlocal available
        real_write(path, raw)
        if path.name.endswith("-01.json"):
            page.result = {
                "window": WINDOW | {"room_keys": ["synthetic-b", "synthetic-c"]},
                "clues": CLUES,
            }
        elif path.name.endswith("-02.json"):
            page.result = {
                "window": page.result["window"],
                "clues": CLUES
                | {"visible_controls": ["COMPLETED"], "marked_controls": ["COMPLETED"]},
            }
        else:
            available = None

    monkeypatch.setattr(probe, "write_capture_receipt", write)
    asyncio.run(
        probe.probe_room_list(
            fence, SimpleNamespace(pages=[page]), asyncio.Event(), output=tmp_path
        )
    )
    results = [path.read_bytes() for path in sorted(tmp_path.iterdir())]
    assert len(results) == 3
    assert all(b"synthetic" not in raw and b"fixture" not in raw for raw in results)
    documents = [json.loads(raw) for raw in results]
    assert {doc["schema_version"] for doc in documents} == {"kakao-room-list-probe-sample/3.0"}
    assert [doc["view"]["loaded"] for doc in documents] == [2, 2, 2]
    assert [doc["view"]["previous_overlap"] for doc in documents] == [0, 1, 2]
    assert [doc["view"]["clues"]["marked_controls"] for doc in documents] == [[], [], ["COMPLETED"]]
    assert all("complete" not in doc["view"] for doc in documents)


def test_probe_emits_no_view_on_file_failure_and_does_not_raise(tmp_path, monkeypatch):
    arm, fence = arm_and_fence()
    monkeypatch.setattr(probe, "_read_arm", lambda _: arm)

    def fail(*_):
        raise OSError("diagnostic-only")

    monkeypatch.setattr(probe, "write_capture_receipt", fail)
    asyncio.run(
        probe.probe_room_list(
            fence, SimpleNamespace(pages=[probe_page()]), asyncio.Event(), output=tmp_path
        )
    )
    assert not tuple(tmp_path.iterdir())
