"""Same protected browser dispatch, isolated pages/adapter; no live provider or credentials."""

import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from eom_kakao_archive_collector import manual_driver as launcher
from eom_kakao_archive_collector.auto_inventory_browser import read_roster_inventory
from eom_kakao_archive_collector.driver_setup import AutoSetup
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_traversal import RosterViewport
from eom_kakao_archive_contracts.auto_inventory_command import AutoInventoryCommand
from eom_kakao_archive_contracts.capture import ROOM_AUTH_REFUSAL_NAME, CaptureResult
from eom_kakao_archive_contracts.render import canonical_bytes
from eom_kakao_archive_contracts.room_inventory_observation import RoomInventoryObservation

from tests.unit.test_kakao_capture_contracts import capability, command
from tests.unit.test_kakao_manual_browser_driver import SHA, fence
from tests.unit.test_kakao_room_list_observation import BROWSERS, PYTHON, ROOT
from tests.unit.test_kakao_room_list_traversal import scoped_wire, window


@pytest.fixture
def accepted_auto():
    pin = fence("AUTO")
    now = datetime.now(UTC)
    wire = AutoInventoryCommand(
        command=command(
            capability(room_identity="stable_source_id"),
            issued_at=now,
            profile_id=pin.profile_id,
            browser_run_id=pin.browser_run_id,
            execution={
                "command_id": "kakaocommand_" + "a" * 32,
                "task_id": "kakaotask_" + "b" * 32,
                "attempt_id": "kakaoattempt_" + "c" * 32,
                "attempt_number": 1,
                "fence": pin.fence_epoch,
            },
        ),
        space_key="fixture-space",
        channel_key="fixture-channel",
        expires_at=now + timedelta(minutes=1),
    )
    return AutoSetup(pin, SHA), wire


class OfflinePage:
    url = "about:blank"

    def __init__(self, path, redirect=None):
        self.path, self.redirect = path, redirect
        self.visits = []

    async def goto(self, url, **_kwargs):
        assert url == "https://business.kakao.com" + self.path
        self.visits.append(url)
        self.url = self.redirect or url


def test_inventory_without_verified_adapter_never_creates_browser_or_staging(
    monkeypatch, accepted_auto
):
    config, wire = accepted_auto
    monkeypatch.setattr(launcher, "wait_for_auto_command", AsyncMock(return_value=wire))
    monkeypatch.setattr(launcher.setup, "require_supervisor", Mock())
    staging = Mock()
    playwright = AsyncMock()
    monkeypatch.setattr(launcher, "stage_auto_workspace", staging)
    monkeypatch.setattr(launcher, "_start_playwright", playwright)
    with pytest.raises(BrowserRuntimeError, match="INVENTORY_ADAPTER_UNVERIFIED"):
        asyncio.run(launcher.run_auto(config, asyncio.Event()))
    staging.assert_not_called()
    playwright.assert_not_awaited()


def test_scoped_room_without_verified_adapter_never_creates_browser_or_staging(
    monkeypatch, accepted_auto
):
    config, _ = accepted_auto
    wire = scoped_wire("closed")
    monkeypatch.setattr(launcher, "wait_for_auto_command", AsyncMock(return_value=wire))
    monkeypatch.setattr(launcher.setup, "require_supervisor", Mock())
    staging, playwright = Mock(), AsyncMock()
    monkeypatch.setattr(launcher, "stage_auto_workspace", staging)
    monkeypatch.setattr(launcher, "_start_playwright", playwright)
    with pytest.raises(BrowserRuntimeError, match="ROSTER_ADAPTER_UNVERIFIED"):
        asyncio.run(launcher.run_auto(config, asyncio.Event()))
    staging.assert_not_called()
    playwright.assert_not_awaited()


def test_supported_inventory_uses_existing_persistent_browser_without_room_actions(
    monkeypatch,
    accepted_auto,
    tmp_path,
):
    config, wire = accepted_auto
    page = OfflinePage(wire.channel_path)
    outputs = tmp_path / "outputs"
    outputs.mkdir()
    context = SimpleNamespace(new_page=AsyncMock(return_value=page), close=AsyncMock())
    chromium = SimpleNamespace(
        executable_path="/private/pinned/chromium",
        launch_persistent_context=AsyncMock(return_value=context),
    )
    playwright = SimpleNamespace(chromium=chromium, stop=AsyncMock())
    starts = []

    class ScopeAdapter:
        channel_path = wire.channel_path
        scope_ids = wire.command.requested_scope_ids
        adapter_release_sha256 = wire.command.adapter_release_sha256
        scope = ""

        async def start_scope(self, selected):
            assert page.url == "https://business.kakao.com" + self.channel_path
            starts.append(selected)
            self.scope = selected

        async def viewport(self):
            keys = ("room-a", "room-b") if self.scope == "open" else ("room-c",)
            return RosterViewport(self.scope, window(keys, 0, height=60), True)

        async def scroll_forward(self, *_):
            pytest.fail("the fixture is fully visible: no scrolling needed")

    def build(bound):
        assert bound is page
        return ScopeAdapter()

    monkeypatch.setattr(launcher, "wait_for_auto_command", AsyncMock(return_value=wire))
    monkeypatch.setattr(launcher.setup, "require_supervisor", Mock())
    monkeypatch.setattr(launcher.setup, "require_chromium", Mock())
    monkeypatch.setattr(launcher, "verified_roster_adapter", Mock(return_value=build))
    monkeypatch.setattr(launcher, "stage_auto_workspace", Mock(return_value=(tmp_path, outputs)))
    monkeypatch.setattr(launcher, "_start_playwright", AsyncMock(return_value=playwright))
    room = AsyncMock()
    monkeypatch.setattr(launcher, "read_registered_room", room)
    asyncio.run(launcher.run_auto(config, asyncio.Event()))
    room.assert_not_awaited()
    args = chromium.launch_persistent_context.call_args.kwargs
    assert args["headless"] and args["chromium_sandbox"] and args["accept_downloads"] is False
    context.close.assert_awaited_once()
    playwright.stop.assert_awaited_once()
    assert starts == ["open", "closed", "open", "closed"] and len(page.visits) == 1
    result = RoomInventoryObservation.decode((outputs / "roster-observation.json").read_bytes())
    assert [entry.room_keys for entry in result.first.pages] == [("room-a", "room-b"), ("room-c",)]


@pytest.mark.parametrize(
    ("redirect", "code"),
    [
        ("https://accounts.kakao.com/login", "INVENTORY_AUTH_REQUIRED"),
        ("https://unverified.invalid/login", "INVENTORY_ROUTE_UNCONFIRMED"),
    ],
)
def test_inventory_foreign_destination_is_never_read(accepted_auto, tmp_path, redirect, code):
    config, wire = accepted_auto
    build = Mock()
    with pytest.raises(BrowserRuntimeError, match=code):
        asyncio.run(
            read_roster_inventory(
                OfflinePage(wire.channel_path, redirect),
                wire,
                fence=config.fence,
                stopping=asyncio.Event(),
                build_adapter=build,
                outputs=tmp_path,
            )
        )
    build.assert_not_called()
    assert not (tmp_path / "roster-observation.json").exists()
    auth = tmp_path / ROOM_AUTH_REFUSAL_NAME
    if code == "INVENTORY_AUTH_REQUIRED":
        result = CaptureResult.model_validate_json(auth.read_bytes())
        assert (result.room_id, result.status, result.error_code) == (
            None,
            "FAILED",
            "AUTH_REQUIRED",
        )
    else:
        assert not auth.exists()


def test_scope_read_is_fenced_again_if_browser_moves_after_the_initial_navigation(
    accepted_auto,
    tmp_path,
):
    config, wire = accepted_auto
    page = OfflinePage(wire.channel_path)
    viewport = AsyncMock()

    class Adapter:
        channel_path = wire.channel_path
        scope_ids = wire.command.requested_scope_ids
        adapter_release_sha256 = wire.command.adapter_release_sha256

        async def start_scope(self, _scope):
            page.url = "https://business.kakao.com/space/different/channel/channel/chats"

        async def viewport(self):
            return await viewport()

    with pytest.raises(BrowserRuntimeError, match="INVENTORY_ROUTE_UNCONFIRMED"):
        asyncio.run(
            read_roster_inventory(
                page,
                wire,
                fence=config.fence,
                stopping=asyncio.Event(),
                build_adapter=lambda _: Adapter(),
                outputs=tmp_path,
            )
        )
    viewport.assert_not_awaited()
    assert not list(tmp_path.iterdir())


def test_inventory_browser_reads_two_full_passes_with_no_click_or_download(accepted_auto, tmp_path):
    if not PYTHON.is_file() or not BROWSERS.is_dir():
        pytest.skip("isolated Chromium is unavailable")
    config, wire = accepted_auto
    fixture = """
import asyncio
import json
import sys
from pathlib import Path

from eom_kakao_archive_collector.auto_inventory_browser import read_roster_inventory
from eom_kakao_archive_collector.room_list_observation import observe_room_list, scroll_room_list
from eom_kakao_archive_collector.room_list_traversal import RosterViewport
from eom_kakao_archive_contracts.auto_inventory_command import AutoInventoryCommand
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from playwright.async_api import async_playwright

inputs = json.load(sys.stdin)
wire = AutoInventoryCommand.model_validate(inputs["wire"])
fence = ProfileFence.model_validate(inputs["fence"])
page_url = "https://business.kakao.com" + wire.channel_path

html = '''
<style>
 #viewport {height:60px;overflow:auto;overflow-anchor:none}
 ul {margin:0;padding:0;list-style:none}
</style>
<div id=viewport><ul class=list_chat></ul></div>
<form><button>Never click</button><input value=DO_NOT_READ></form>
<script>
  const viewport = document.querySelector('#viewport');
  const list = document.querySelector('.list_chat');
  const rows = [
    ['alpha','beta'], ['beta','gamma'], ['gamma','delta']
  ];
  window.sideEffects = 0;
  document.addEventListener('click', () => window.sideEffects++);
  document.addEventListener('submit', () => window.sideEffects++);
  function paint() {
    const closed = document.body.dataset.scope === 'closed';
    list.innerHTML = (closed ? [] : rows[Math.floor(viewport.scrollTop/30)]).map(key =>
      '<li data-chat-id="'+key+'"><button data-chat-id="'+key+'" type=button>' +
      'Hidden title</button></li>'
    ).join('');
    document.body.dataset.terminal = closed || viewport.scrollTop === 60 ? 'yes' : 'no';
  }
  window.testScope = scope => {
    document.body.dataset.scope = scope;
    list.style.height = scope === 'closed' ? '60px' : '120px';
    viewport.scrollTop = 0;
    paint();
  };
  viewport.addEventListener('scroll', paint);
  window.testScope('open');
</script>
'''

async def main():
    async with async_playwright() as sdk:
        browser = await sdk.chromium.launch(headless=True, channel="chromium")
        page = await browser.new_page(accept_downloads=False)

        async def only_fixture(route):
            if route.request.url == page_url:
                await route.fulfill(content_type="text/html", body=html)
            else:
                await route.abort()

        downloads = []

        def downloaded(value):
            downloads.append(value)

        page.on("download", downloaded)
        await page.route("**/*", only_fixture)

        class FixtureAdapter:
            channel_path = wire.channel_path
            scope_ids = wire.command.requested_scope_ids
            adapter_release_sha256 = wire.command.adapter_release_sha256

            async def start_scope(self, scope):
                await page.evaluate("scope => window.testScope(scope)", scope)

            async def viewport(self):
                scope, terminal = await page.evaluate(
                    "() => [document.body.dataset.scope, document.body.dataset.terminal]"
                )
                observed = await observe_room_list(page, channel_path=self.channel_path)
                return RosterViewport(scope, observed, terminal == "yes")

            async def scroll_forward(self, before, top):
                await scroll_room_list(page, channel_path=self.channel_path, before=before, top=top)

        await read_roster_inventory(
            page, wire, fence=fence, stopping=asyncio.Event(),
            build_adapter=lambda _: FixtureAdapter(), outputs=Path(inputs["output"]),
        )
        assert await page.evaluate("window.sideEffects") == 0 and not downloads
        await browser.close()

asyncio.run(main())
"""
    result = subprocess.run(
        [str(PYTHON), "-B", "-c", fixture],
        input=canonical_bytes(
            dict(
                wire=wire.model_dump(mode="json"),
                fence=config.fence.model_dump(mode="json"),
                output=str(tmp_path),
            )
        ),
        capture_output=True,
        timeout=25,
        env={
            "PATH": "/usr/bin:/bin",
            "TZ": "UTC",
            "PLAYWRIGHT_BROWSERS_PATH": str(BROWSERS),
            "PYTHONPATH": ":".join(
                str(ROOT / part)
                for part in (
                    "packages/kakao_archive_contracts",
                    "services/kakao_archive_collector",
                )
            ),
        },
    )
    assert result.returncode == 0, result.stderr.decode()
    observed = RoomInventoryObservation.decode((tmp_path / "roster-observation.json").read_bytes())
    expected = [
        ("open", ("alpha", "beta"), False),
        ("open", ("beta", "gamma"), False),
        ("open", ("gamma", "delta"), True),
        ("closed", (), True),
    ]
    for capture in (observed.first, observed.confirmation):
        assert [(p.filter_id, p.room_keys, p.exhausted) for p in capture.pages] == expected
