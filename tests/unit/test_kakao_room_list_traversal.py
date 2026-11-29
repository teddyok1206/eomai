"""The traversal produces real C1 evidence only from a verified adapter, never guessed EOF."""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from eom_catalog_service.kakao_roster_inventory import reconcile_roster_observation
from eom_kakao_archive_collector import room_list_traversal as traversal
from eom_kakao_archive_collector.auto_room_browser import read_registered_room
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_observation import RoomListWindow
from eom_kakao_archive_contracts.auto_inventory_command import AutoInventoryCommand
from eom_kakao_archive_contracts.auto_room_command import (
    AutoRoomCommand,
    AutoRosterRoomCommand,
    decode_auto_room_input,
)
from eom_kakao_archive_contracts.capture import (
    ROOM_AUTH_REFUSAL_NAME,
    ROSTER_SELECTED_SCOPE,
    CaptureResult,
)
from eom_kakao_archive_contracts.render import canonical_bytes
from eom_kakao_archive_contracts.room_inventory_observation import RoomInventoryObservation

from tests.unit.test_kakao_capture_contracts import NOW, capability, change, command, inventory
from tests.unit.test_kakao_roster_inventory import roster_fixture


def window(keys, top, *, height=120, viewport=60, busy=False):
    return RoomListWindow.model_validate(
        dict(
            schema_version="kakao-room-list-window/1.0",
            room_keys=keys,
            scroll=dict(top=top, viewport_height=viewport, content_height=height),
            loading_marked=busy,
        )
    )


class SyntheticScopes:
    channel_path = "/space/fixture-space/channel/fixture-channel/chats"
    scope_ids = ("open", "closed")

    def __init__(self, adapter_release_sha256, *, fault=None, stop=None):
        self.adapter_release_sha256 = adapter_release_sha256
        self.fault = fault
        self.stop = stop
        self.started = []
        self.targets = []
        self.scope = ""
        self.position = 0
        self.reads = 0

    async def start_scope(self, scope_id):
        self.scope, self.position = scope_id, 0
        self.started.append(scope_id)
        if self.fault == "stop" and len(self.started) == 3:
            self.stop.set()

    async def viewport(self):
        self.reads += 1
        if self.scope == "closed":
            return traversal.RosterViewport(self.scope, window((), 0, height=60), True)
        top = self.position
        keys = ("a", "b") if top == 0 else ("b", "c") if top == 30 else ("c", "d")
        if self.fault == "gap" and top == 30:
            keys = ("c", "d")
        if self.fault == "terminal-changed" and top == 60 and self.reads % 2:
            keys += ("extra",)
        frame = window(keys, top, busy=self.fault == "busy")
        scope = "wrong-filter" if self.fault == "wrong-filter" else self.scope
        return traversal.RosterViewport(scope, frame, top == 60 and self.fault != "not-ended")

    async def scroll_forward(self, before, top):
        assert before.scroll.top == self.position
        self.targets.append(top)
        if self.fault != "stalled":
            self.position = 60 if self.fault == "jump" else top


@pytest.fixture
def owner_command():
    _, pins = roster_fixture()
    request = AutoInventoryCommand(
        command=pins["command"],
        space_key=pins["space_key"],
        channel_key=pins["channel_key"],
        expires_at=NOW + timedelta(minutes=4),
    )
    return request, pins


def test_only_the_exact_expiring_auto_inventory_command_is_accepted(owner_command):
    request, pins = owner_command
    assert AutoInventoryCommand.decode(request.encoded(), pins["fence"], NOW) == request
    for changed in (
        {"mode": "MANUAL"},
        {"fence_epoch": 99},
        {"profile_id": "kakaoprofile_" + "f" * 32},
    ):
        with pytest.raises(ValueError, match="FENCE_MISMATCH"):
            AutoInventoryCommand.decode(request.encoded(), change(pins["fence"], **changed), NOW)
    with pytest.raises(ValueError, match="EXPIRED"):
        AutoInventoryCommand.decode(request.encoded(), pins["fence"], request.expires_at)
    for data in (
        request.model_dump(mode="json") | {"script": "click"},
        request.model_dump(mode="json") | {"channel_key": "other/path"},
        request.model_dump(mode="json") | {"expires_at": "2026-11-16T13:00:00Z"},
        request.model_dump(mode="json")
        | {
            "command": request.command.model_dump(mode="json")
            | {"requested_scope_ids": ["ROSTER_SELECTED_ROOM"]}
        },
    ):
        with pytest.raises(ValueError, match=r"^KAKAO_AUTO_INVENTORY_COMMAND_INVALID$"):
            AutoInventoryCommand.decode(canonical_bytes(data), pins["fence"], NOW)
    with pytest.raises(ValueError, match="COMMAND_INVALID"):
        AutoInventoryCommand.decode(request.encoded() + b"\n", pins["fence"], NOW)


def run(owner_command, driver, tmp_path, *, stopping=None):
    request, pins = owner_command
    return asyncio.run(
        traversal.collect_roster_observation(
            request,
            fence=pins["fence"],
            driver=driver,
            stopping=stopping or asyncio.Event(),
            outputs=tmp_path,
            require_live_scope=lambda: None,
            clock=lambda: NOW,
        )
    )


def test_two_fresh_traversals_become_one_reconciled_worker_handoff(
    owner_command, tmp_path, monkeypatch
):
    monkeypatch.setattr(traversal, "_POLL_SECONDS", 0.001)
    request, pins = owner_command
    driver = SyntheticScopes(request.command.adapter_release_sha256)
    accepted = run(owner_command, driver, tmp_path)
    raw = (tmp_path / "roster-observation.json").read_bytes()
    assert RoomInventoryObservation.decode(raw) == accepted
    assert accepted.first.snapshot != accepted.confirmation.snapshot
    assert driver.started == ["open", "closed", "open", "closed"]
    assert driver.targets == [30, 60, 30, 60]
    for values in (accepted.first.pages, accepted.confirmation.pages):
        assert [entry.exhausted for entry in values] == [False, False, True, True]
        assert [entry.cursor for entry in values] == [None, "view-1", "view-2", None]
    verified = reconcile_roster_observation(raw, **pins)
    assert [(room.provider_key, room.scope_ids) for room in verified.rooms] == [
        (key, ("open",)) for key in "abcd"
    ]
    with pytest.raises(BrowserRuntimeError, match="ALREADY_OBSERVED"):
        run(owner_command, driver, tmp_path)
    assert driver.started == ["open", "closed", "open", "closed"]


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("gap", "SCROLL_GAP"),
        ("jump", "SCROLL_GAP"),
        ("stalled", "SCROLL_STALLED"),
        ("not-ended", "TERMINAL_UNCONFIRMED"),
        ("terminal-changed", "TERMINAL_CHANGED"),
        ("wrong-filter", "SCOPE_CHANGED"),
        ("busy", "LIST_START_UNCONFIRMED"),
        ("stop", "STOPPED"),
        ("adapter", "DRIVER_UNVERIFIED"),
        ("route", "DRIVER_UNVERIFIED"),
    ],
)
def test_no_success_file_for_incomplete_scope_context_or_cancellation(
    owner_command,
    tmp_path,
    monkeypatch,
    fault,
    error,
):
    monkeypatch.setattr(traversal, "_POLL_SECONDS", 0.001)
    monkeypatch.setattr(traversal, "_MAX_POLLS", 3)
    stopping = asyncio.Event()
    request, _ = owner_command
    adapter = "sha256:" + "b" * 64 if fault == "adapter" else request.command.adapter_release_sha256
    driver = SyntheticScopes(adapter, fault=fault, stop=stopping)
    if fault == "route":
        driver.channel_path = "/space/other/channel/other/chats"
    with pytest.raises(BrowserRuntimeError, match=error):
        run(owner_command, driver, tmp_path, stopping=stopping)
    assert not (tmp_path / "roster-observation.json").exists()
    if fault in {"adapter", "route"}:
        assert not driver.started and not driver.targets


def test_installed_inventory_command_matches_repository_schema():
    root = Path(__file__).resolve().parents[2]
    name = "auto-room-inventory-command-v1.schema.json"
    resource = root / "packages/kakao_archive_contracts/eom_kakao_archive_contracts/schemas" / name
    assert resource.read_bytes() == (root / "schemas/kakao-archive" / name).read_bytes()


def scoped_wire(*scopes, key="closed-room"):
    return AutoRosterRoomCommand(
        command=command(capability(visible_scope_ids=(ROSTER_SELECTED_SCOPE,)), inventory()),
        channel_key="fixture-channel",
        space_key="fixture-space",
        room_key=key,
        scope_ids=scopes,
    )


def test_scoped_room_command_keeps_room_fence_and_disallows_unbounded_scope_inputs():
    wire = scoped_wire("closed", "open")
    _, pins = roster_fixture()
    fence = change(pins["fence"], fence_epoch=wire.command.execution.fence)
    assert decode_auto_room_input(wire.encoded(), fence) == wire
    with pytest.raises(ValueError, match="FENCE_MISMATCH"):
        decode_auto_room_input(wire.encoded(), change(fence, mode="MANUAL"))
    with pytest.raises(ValueError, match="FENCE_MISMATCH"):
        decode_auto_room_input(wire.encoded() + b"\n", fence)
    value = wire.model_dump(mode="json")
    for update in (
        {"scope_ids": []},
        {"scope_ids": ["closed", "closed"]},
        {"scope_ids": ["MANUAL_SELECTED_ROOM"]},
        {"scope_ids": [ROSTER_SELECTED_SCOPE]},
        {"scope_ids": ["#selector"]},
        {"scope_ids": [f"scope-{i}" for i in range(33)]},
        {"url": "https://example.invalid"},
        {"command": value["command"] | {"requested_scope_ids": ["MANUAL_SELECTED_ROOM"]}},
    ):
        with pytest.raises(ValueError, match=r"COMMAND_INVALID|validation error"):
            decode_auto_room_input(canonical_bytes(value | update), fence)


class RoomLookupScopes(SyntheticScopes):
    async def viewport(self):
        if self.scope == "closed":
            return traversal.RosterViewport(
                "open" if self.fault == "wrong-filter" else "closed",
                window(("closed-room",), 0, height=60, busy=self.fault == "busy"),
                self.fault != "not-ended",
            )
        return await super().viewport()


def test_lookup_uses_only_the_room_scopes_and_rechecks_before_opening(monkeypatch):
    monkeypatch.setattr(traversal, "_POLL_SECONDS", 0.001)
    wire = scoped_wire("closed")
    driver = RoomLookupScopes(wire.command.adapter_release_sha256)
    lookup = traversal.ScopedRosterRoomLookup(wire, driver, asyncio.Event(), lambda: None)

    async def run():
        assert await lookup.find() == "closed"
        await lookup.require_present("closed")
        with pytest.raises(BrowserRuntimeError, match="SCOPE_CHANGED"):
            await lookup.require_present("open")
        driver.scope = "open"
        with pytest.raises(BrowserRuntimeError, match="ROOM_NOT_CONFIRMED"):
            await lookup.require_present("closed")

    asyncio.run(run())
    assert driver.started == ["closed"] and not driver.targets


@pytest.mark.parametrize(
    ("scope", "fault", "error", "started"),
    [
        ("closed", "wrong-filter", "SCOPE_CHANGED", ["closed"]),
        ("closed", "busy", "LIST_START_UNCONFIRMED", ["closed"]),
        ("closed", "not-ended", "TERMINAL_UNCONFIRMED", ["closed"]),
        ("closed", None, "ROOM_NOT_FOUND", ["closed"]),
        ("unknown", None, "DRIVER_UNVERIFIED", []),
        ("closed", "adapter", "DRIVER_UNVERIFIED", []),
        ("closed", "stop", "STOPPED", []),
    ],
)
def test_no_lookup_outside_proven_scope_or_unconfirmed_end(
    monkeypatch, scope, fault, error, started
):
    monkeypatch.setattr(traversal, "_MAX_POLLS", 2)
    monkeypatch.setattr(traversal, "_POLL_SECONDS", 0.001)
    wire = scoped_wire(scope, key="no-longer-listed")
    release = "sha256:" + "f" * 64 if fault == "adapter" else wire.command.adapter_release_sha256
    driver = RoomLookupScopes(release, fault=fault)
    stopping = asyncio.Event()
    if fault == "stop":
        stopping.set()
    lookup = traversal.ScopedRosterRoomLookup(wire, driver, stopping, lambda: None)
    with pytest.raises(BrowserRuntimeError, match=error):
        asyncio.run(lookup.find())
    assert driver.started == started


def test_lookup_checks_all_approved_scope_candidates_in_order_without_guessing_absence(
    monkeypatch,
):
    monkeypatch.setattr(traversal, "_POLL_SECONDS", 0.001)
    wire = scoped_wire("open", "closed")
    driver = RoomLookupScopes(wire.command.adapter_release_sha256)
    lookup = traversal.ScopedRosterRoomLookup(wire, driver, asyncio.Event(), lambda: None)
    assert asyncio.run(lookup.find()) == "closed"
    assert driver.started == ["open", "closed"] and driver.targets == [30, 60]


@pytest.mark.parametrize("when", ["initial", "during-filter", "sdk-error", "foreign-during-filter"])
def test_scoped_room_worker_refusal_preserves_exact_room_and_no_capture(tmp_path, when):
    selected = scoped_wire("closed")

    class Redirected:
        url = "about:blank"

        async def goto(self, url, **_):
            assert url == "https://business.kakao.com" + selected.channel_path
            self.url = "https://accounts.kakao.com/login" if when == "initial" else url

        async def evaluate(self, *_):
            pytest.fail("the official account screen must not be evaluated")

    page = Redirected()

    class RedirectingFilter(RoomLookupScopes):
        async def start_scope(self, scope_id):
            await super().start_scope(scope_id)
            origin = "foreign.invalid" if when.startswith("foreign") else "accounts.kakao.com"
            page.url = "https://" + origin + "/login"
            if when == "sdk-error":
                raise RuntimeError("test transport's old page context disappeared")

        async def viewport(self):
            pytest.fail("a scope on a different destination must not be read")

    driver = RedirectingFilter(selected.command.adapter_release_sha256)
    foreign = when.startswith("foreign")
    with pytest.raises(
        BrowserRuntimeError, match="CHANNEL_NOT_CONFIRMED" if foreign else "ROSTER_AUTH_REQUIRED"
    ):
        asyncio.run(
            read_registered_room(
                page,
                selected,
                incoming=tmp_path,
                outputs=tmp_path,
                roster_driver=driver,
                stopping=asyncio.Event(),
            )
        )
    if foreign:
        assert not tuple(tmp_path.iterdir())
    else:
        refusal = CaptureResult.model_validate_json(
            (tmp_path / ROOM_AUTH_REFUSAL_NAME).read_bytes()
        )
        assert (refusal.error_code, refusal.room_id) == ("AUTH_REQUIRED", selected.command.room_id)
        assert len(tuple(tmp_path.iterdir())) == 1
    assert driver.started == ([] if when == "initial" else ["closed"])


@pytest.mark.parametrize(
    ("origin", "scope", "auth_required"),
    [
        ("https://accounts.kakao.com", ROSTER_SELECTED_SCOPE, True),
        ("https://unrecognized.invalid", ROSTER_SELECTED_SCOPE, False),
        ("https://accounts.kakao.com", "MANUAL_SELECTED_ROOM", False),
    ],
)
def test_roster_room_stops_before_clicks_on_verified_authentication_redirect(
    tmp_path,
    origin,
    scope,
    auth_required,
):
    selected = AutoRoomCommand(
        command=command(capability(visible_scope_ids=(scope,)), inventory()),
        channel_key="fixture-channel",
        space_key="fixture-space",
        room_key="fixture-room",
    )
    route = "https://business.kakao.com/space/fixture-space/channel/fixture-channel/chats"

    class Redirected:
        url = "about:blank"

        async def goto(self, url, **_):
            assert url == route
            self.url = origin + "/login"

        async def evaluate(self, *_):
            pytest.fail("unverified destination must not be evaluated")

    with pytest.raises(BrowserRuntimeError, match="CHANNEL_NOT_CONFIRMED"):
        asyncio.run(
            read_registered_room(
                Redirected(),
                selected,
                incoming=tmp_path,
                outputs=tmp_path,
            )
        )
    output = tmp_path / ROOM_AUTH_REFUSAL_NAME
    if auth_required:
        result = CaptureResult.model_validate_json(output.read_bytes())
        assert (result.status, result.error_code, result.room_id) == (
            "FAILED",
            "AUTH_REQUIRED",
            selected.command.room_id,
        )
    else:
        assert not output.exists()
