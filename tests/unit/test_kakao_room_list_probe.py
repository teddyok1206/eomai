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

from tests.unit.test_kakao_room_list_observation import (
    CHANNEL,
    CLUES,
    ORIGIN,
    PROBE_VIEW,
    STRUCTURE,
    WINDOW,
    FixturePage,
)


def probe_page():
    return FixturePage(result=PROBE_VIEW)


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

    async def run():
        task = asyncio.create_task(
            probe.probe_room_list(fence, SimpleNamespace(pages=[page]), stopping, output=tmp_path)
        )
        await asyncio.sleep(0)
        stopping.set()
        await task

    asyncio.run(run())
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
    assert document["schema_version"] == "kakao-room-list-probe-sample/5.0"
    assert document["structure"] is None
    assert not probe._validator("sample").is_valid(document | {"view": {"raw_dom": "PRIVATE"}})
    assert not probe._validator("sample").is_valid(document | {"status": "PRIVATE"})
    assert "fixture" not in str(document)


def test_historical_layout_receipt_keeps_its_own_schema():
    arm, _ = arm_and_fence()
    document = json.loads(probe._sample(arm, 1, arm.created_at, "NOT_READY", None, None))
    current = probe._validator("sample")
    for version, reason in ((2, "LAYOUT"), (3, "LIST_MARKER_MISSING"), (4, "NOT_READY")):
        old = {key: val for key, val in document.items() if key != "structure" or version == 4} | {
            "schema_version": f"kakao-room-list-probe-sample/{version}.0",
            "status": reason,
        }
        path = files(probe.__package__).joinpath(
            "schemas", f"room-list-probe-sample-v{version}.schema.json"
        )
        assert Draft202012Validator(json.loads(path.read_bytes())).is_valid(old)
        assert not current.is_valid(old)
    assert not current.is_valid(document | {"status": "LAYOUT"})
    assert not current.is_valid(document | {"status": "LIST_MARKER_MISSING"})


def test_missing_marker_receipt_records_shape_without_accepting_a_list():
    arm, _ = arm_and_fence()
    page = FixturePage(result=STRUCTURE | {"iframe_present": True})
    status, shape = asyncio.run(probe._observe(SimpleNamespace(pages=[page]), CHANNEL))
    document = json.loads(probe._sample(arm, 1, arm.created_at, status, shape, None))
    assert document["status"] == "LIST_MARKER_MISSING" and document["view"] is None
    assert document["structure"] == page.result | {"layout": None}
    current = probe._validator("sample")
    assert not current.is_valid(
        document | {"structure": document["structure"] | {"raw": "PRIVATE"}}
    )
    assert not current.is_valid(document | {"status": "NOT_READY"})


def test_missing_marker_receipt_uses_only_enum_structure():
    arm, _ = arm_and_fence()
    layout = {
        "heading_markers": 1,
        "candidates": [
            {
                "panel": {"tag": "DIV", "role": "LISTBOX", "class_terms": ["ROOM"]},
                "near_heading": True,
                "overflowed": True,
                "group": {
                    "parent": {"tag": "DIV", "role": "NONE", "class_terms": []},
                    "row": {"tag": "DIV", "role": "OPTION", "class_terms": ["ITEM"]},
                    "repeated": 3,
                    "controls": ["BUTTON"],
                    "marker_fields": ["ROOM_ID"],
                },
            }
        ],
    }
    page = FixturePage(result=STRUCTURE | {"layout": layout})
    status, shape = asyncio.run(probe._observe(SimpleNamespace(pages=[page]), CHANNEL))
    document = json.loads(probe._sample(arm, 1, arm.created_at, status, shape, None))
    assert document["structure"]["layout"] == layout and document["view"] is None
    assert not probe._validator("sample").is_valid(
        document
        | {"structure": document["structure"] | {"layout": layout | {"inner_html": "PRIVATE"}}}
    )


def test_structural_candidate_sample_is_labeled_and_contains_no_room_keys():
    arm, _ = arm_and_fence()
    page = FixturePage(result=PROBE_VIEW | {"layout": "IDENTITY_LIST_CANDIDATE"})
    status, view = asyncio.run(probe._observe(SimpleNamespace(pages=[page]), CHANNEL))
    raw = probe._sample(arm, 1, arm.created_at, status, view, None)
    document = json.loads(raw)
    assert document["status"] == "VIEW" and document["structure"] is None
    assert document["view"]["layout"] == "IDENTITY_LIST_CANDIDATE"
    assert document["view"]["loaded"] == len(WINDOW["room_keys"])
    assert b"synthetic" not in raw and b"fixture" not in raw


def test_same_counts_changed_membership_appears_only_as_overlap_and_withdrawal_stops(
    tmp_path, monkeypatch
):
    arm, fence = arm_and_fence()
    available = arm
    monkeypatch.setattr(probe, "_read_arm", lambda _: available)
    monkeypatch.setattr(probe, "_SAMPLE_SECONDS", 0.001)
    real_write = probe.write_capture_receipt
    page = probe_page()
    stopping = asyncio.Event()

    def write(path, raw):
        nonlocal available
        real_write(path, raw)
        if path.name.endswith("-01.json"):
            page.result = PROBE_VIEW | {
                "window": WINDOW | {"room_keys": ["synthetic-b", "synthetic-c"]}
            }
        elif path.name.endswith("-02.json"):
            page.result = page.result | {
                "clues": CLUES
                | {"visible_controls": ["COMPLETED"], "marked_controls": ["COMPLETED"]},
            }
        else:
            available = None
            stopping.set()

    monkeypatch.setattr(probe, "write_capture_receipt", write)
    asyncio.run(
        probe.probe_room_list(fence, SimpleNamespace(pages=[page]), stopping, output=tmp_path)
    )
    results = [path.read_bytes() for path in sorted(tmp_path.iterdir())]
    assert len(results) == 3
    assert all(b"synthetic" not in raw and b"fixture" not in raw for raw in results)
    documents = [json.loads(raw) for raw in results]
    assert {doc["schema_version"] for doc in documents} == {"kakao-room-list-probe-sample/5.0"}
    assert [doc["view"]["loaded"] for doc in documents] == [2, 2, 2]
    assert [doc["view"]["previous_overlap"] for doc in documents] == [0, 1, 2]
    assert [doc["view"]["clues"]["marked_controls"] for doc in documents] == [[], [], ["COMPLETED"]]
    assert all("complete" not in doc["view"] for doc in documents)


def test_probe_emits_no_view_on_file_failure_and_does_not_raise(tmp_path, monkeypatch):
    arm, fence = arm_and_fence()
    monkeypatch.setattr(probe, "_read_arm", lambda _: arm)
    stopping = asyncio.Event()

    def fail(*_):
        stopping.set()
        raise OSError("diagnostic-only")

    monkeypatch.setattr(probe, "write_capture_receipt", fail)
    asyncio.run(
        probe.probe_room_list(
            fence, SimpleNamespace(pages=[probe_page()]), stopping, output=tmp_path
        )
    )
    assert not tuple(tmp_path.iterdir())


def test_already_open_window_accepts_late_arm_and_never_reuses_it(tmp_path, monkeypatch):
    arm, fence = arm_and_fence()
    next_arm = arm.model_copy(
        update={
            "probe_id": "kakaorosterprobe_" + "d" * 32,
            "created_at": arm.created_at + timedelta(milliseconds=1),
        }
    )
    armed = None
    monkeypatch.setattr(probe, "_read_arm", lambda _: armed)
    monkeypatch.setattr(probe, "_ARM_POLL_SECONDS", 0.002)
    monkeypatch.setattr(probe, "_SAMPLE_SECONDS", 0.002)
    monkeypatch.setattr(probe, "MAX_PROBE_SAMPLES", 1)
    page = probe_page()
    real_write = probe.write_capture_receipt

    async def run():
        nonlocal armed
        stopping, received = asyncio.Event(), asyncio.Event()

        def write(path, raw):
            real_write(path, raw)
            received.set()

        monkeypatch.setattr(probe, "write_capture_receipt", write)
        task = asyncio.create_task(
            probe.probe_room_list(fence, SimpleNamespace(pages=[page]), stopping, output=tmp_path)
        )
        try:
            await asyncio.sleep(0.01)
            assert page.reads == 0
            armed = arm
            await asyncio.wait_for(received.wait(), 0.2)
            armed = None
            await asyncio.sleep(0.01)
            received.clear()
            armed = arm
            await asyncio.sleep(0.01)
            assert page.reads == 1 and not received.is_set()
            armed = next_arm
            await asyncio.wait_for(received.wait(), 0.2)
            assert page.reads == 2
        finally:
            stopping.set()
            await task

    asyncio.run(run())
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        f"{arm.probe_id}-01.json",
        f"{next_arm.probe_id}-01.json",
    ]
