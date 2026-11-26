"""Private one-photo experiment contract, scope and evidence independence."""

import asyncio
import json
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from eom_kakao_archive_collector import photo_control_probe as probe
from eom_kakao_archive_collector import supervised_room as owner
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_read_actions import (
    RoomReadAction,
    activate_room_read_action,
)
from eom_kakao_archive_contracts.render import canonical_bytes
from eom_kakao_archive_contracts.supervised_room import SupervisedRoomResult

from tests.unit.test_kakao_supervised_room import ROOM, command

SCHEMA = "photo-control-probe-v1.schema.json"


def arm_body(start):
    return {
        "schema_version": "kakao-photo-control-probe-arm/1.0",
        "browser_run_id": start.fence.browser_run_id,
        "room_id": start.room_id,
    }


def counts():
    return {
        "exact_path": 1,
        "rendered": 1,
        "query": 0,
        "fragment": 0,
        "plain_rendered": 1,
        "qualified": 1,
        "visible": 0,
        "open_menus": 0,
        "thumbnail_hit": True,
    }


def test_fixed_protected_arm_and_canonical_wheel_schema(monkeypatch):
    packaged = files("eom_kakao_archive_collector").joinpath("schemas", SCHEMA)
    canonical = Path(__file__).resolve().parents[2] / "schemas" / "kakao-archive" / SCHEMA
    assert packaged.read_bytes() == canonical.read_bytes()
    body = canonical_bytes(arm_body(command()))
    read = Mock(return_value=body + b"\n")
    monkeypatch.setattr(probe, "read_protected", read)
    spec = probe.read_photo_probe_arm()
    assert spec and spec.room_id == ROOM
    read.assert_called_once_with(
        probe.ARM_PATH, uid=0, limit=1024, allowed_uids=frozenset({0}), required_mode=0o644
    )
    for altered in (b" " + body, body[:-1] + b',"force":true}', b"{}"):  # Not a runtime command.
        read.return_value = altered
        with pytest.raises(BrowserRuntimeError, match="PHOTO_PROBE_ARM_INVALID"):
            probe.read_photo_probe_arm()
    read.side_effect = FileNotFoundError
    assert probe.read_photo_probe_arm() is None


def test_scope_only_arms_the_designated_room_and_first_request_in_the_exact_run():
    start = command()
    spec = probe.PhotoProbeArm.model_validate(arm_body(start))
    assert spec.select(start)
    with pytest.raises(BrowserRuntimeError, match="ROOM_NOT_OPEN"):
        spec.select(command(room_id="kakaoroom_" + "0" * 32))
    with pytest.raises(BrowserRuntimeError, match="CAPTURE_LIMIT"):
        spec.select(command(slot=2))
    fresh_fence = start.fence.model_copy(update={"browser_run_id": "kakaobrowserrun_" + "0" * 32})
    assert not spec.select(command(fence=fresh_fence))


def test_browser_sample_does_not_leak_values_or_overrule_action_outcome():
    def observe(value, sample):
        page = SimpleNamespace(evaluate=AsyncMock(return_value=value))
        return asyncio.run(
            activate_room_read_action(
                page,
                RoomReadAction.PREPARE_IMAGE,
                channel_key="p",
                room_key="r",
                image_path="/api/profiles/p/chats/r/m/f/image",
                photo_observer=sample,
            )
        )

    collector = Mock()
    for bad in (
        counts() | {"url": "private"},
        counts() | {"qualified": 2},
        counts() | {"query": True},
    ):
        activation = observe({"result": "PHOTO_READY", "counts": bad}, collector)
        assert not activation.triggered and activation.photo_hover is None
    collector.assert_not_called()
    activation = observe({"result": ["PHOTO_HOVER", 10, 20], "counts": counts()}, collector)
    assert activation.photo_hover == (10, 20)
    sample = collector.call_args.args[0]
    assert sample.decision == "PHOTO_HOVER" and not {"x", "y", "url"} & sample.model_dump().keys()
    with pytest.raises(BrowserRuntimeError, match="ACTION_UNCERTAIN"):
        observe(None, collector)


def test_optional_sidecar_io_failure_cannot_discard_existing_csv_or_completion(monkeypatch):
    start = command()
    arm = probe.PhotoProbeArm.model_validate(arm_body(start))
    write = Mock()
    monkeypatch.setattr(owner, "write_capture_receipt", Mock())

    async def read(_browser, _downloads, _start, check, receipts, photo_probe, _query_comparison):
        check()
        assert photo_probe is not None
        receipts.csv = "kakaodownload_" + "0" * 32

    def write_result(name, raw):
        if name.endswith(".photo-probe.json"):
            assert json.loads(raw)["csv_received"] is True
            raise OSError("diagnostic file not writable")
        write(name, raw)

    monkeypatch.setattr(owner, "_read", read)
    input_control = SimpleNamespace(
        snapshot=AsyncMock(return_value=("1", "1", "1")), block=AsyncMock(), restore=AsyncMock()
    )
    downloads = SimpleNamespace(run=Path("/no-real-capture"), failure=None, release_page=Mock())
    driver = owner.SupervisedRoomDriver(
        start.fence,
        SimpleNamespace(),
        downloads,
        input_control,
        asyncio.Event(),
        control_uid=1,
        photo_probe_arm=lambda: arm,
    )
    monkeypatch.setattr(driver, "_check", Mock())
    monkeypatch.setattr(driver, "_write", write_result)
    asyncio.run(driver._run(start))
    result = SupervisedRoomResult.decode(write.call_args.args[1]).verify_command(start)
    assert result.state == "FILES_RECEIVED" and result.csv_capture_id and result.control_restored
    input_control.restore.assert_awaited_once()
