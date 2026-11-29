"""Isolated Chromium reopens a closed-only fixture room and takes the fixed CSV path."""

import subprocess

import pytest
from eom_kakao_archive_contracts.render import canonical_bytes

from tests.unit.test_kakao_download_origins_browser import TEXT_ONLY
from tests.unit.test_kakao_room_list_observation import BROWSERS, PYTHON, ROOT
from tests.unit.test_kakao_room_list_traversal import scoped_wire

_SCOPES = b"""
<button type=button id=choose-closed>Fixture: completed</button>
<script>
  const list = document.querySelector('.list_chat');
  const target = list.querySelector('li[data-chat-id=r]');
  target.remove();
  document.body.dataset.active = 'open';
  window.scopeClicks = 0;
  document.querySelector('#choose-closed').onclick = () => {
    window.scopeClicks++;
    list.append(target);
    document.body.dataset.active = 'closed';
  };
</script>
"""


def test_closed_only_room_reopens_once_and_uses_existing_csv_download():
    if not PYTHON.is_file() or not BROWSERS.is_dir():
        pytest.skip("isolated Chromium is unavailable")
    wire = scoped_wire("closed", key="r")
    program = """
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright
from eom_kakao_archive_collector.auto_room_browser import read_registered_room
from eom_kakao_archive_collector.room_list_observation import observe_room_list, scroll_room_list
from eom_kakao_archive_collector.room_list_traversal import RosterViewport
from eom_kakao_archive_contracts.auto_room_command import AutoRosterRoomCommand
from eom_kakao_archive_contracts.open_room_download import decode_open_room_download
from eom_kakao_archive_contracts.render import sha256

inputs = json.load(sys.stdin)
wire = AutoRosterRoomCommand.model_validate(inputs["wire"])
url = "https://business.kakao.com" + wire.channel_path

async def run(incoming, outputs):
    async with async_playwright() as sdk:
        browser = await sdk.chromium.launch(
            headless=True, channel="chromium", downloads_path=str(incoming)
        )
        page = await browser.new_page(accept_downloads=True)

        async def route_fixture(route):
            if route.request.url == url:
                await route.fulfill(content_type="text/html; charset=utf-8", body=inputs["html"])
            else:
                await route.abort()

        await page.route("**/*", route_fixture)

        class FixtureScopes:
            channel_path = wire.channel_path
            scope_ids = ("open", "closed")
            adapter_release_sha256 = wire.command.adapter_release_sha256

            async def start_scope(self, scope):
                assert scope == "closed"
                assert not await page.locator(".list_chat li[data-chat-id=r]").count()
                await page.locator("#choose-closed").click()

            async def viewport(self):
                current = await page.evaluate("document.body.dataset.active")
                return RosterViewport(current, await observe_room_list(
                    page, channel_path=self.channel_path
                ), True)

            async def scroll_forward(self, before, top):
                await scroll_room_list(page, channel_path=self.channel_path, before=before, top=top)

        await read_registered_room(
            page, wire, incoming=incoming, outputs=outputs,
            roster_driver=FixtureScopes(), stopping=asyncio.Event(),
        )
        assert await page.evaluate("[window.scopeClicks, window.roomClicks, window.danger]") == [
            1, 1, 0
        ]
        assert page.url == url
        raw = (outputs / "source.csv").read_bytes()
        assert raw == b"DATE,USER,MESSAGE" + bytes([10])
        proof = decode_open_room_download((outputs / "open-room.json").read_bytes())
        assert proof.raw_csv.sha256 == sha256(raw) and not proof.photos
        assert not (outputs / "roster-observation.json").exists()
        await browser.close()

with tempfile.TemporaryDirectory(prefix="eom-roster-room-", dir=Path.home()/".cache") as folder:
    root = Path(folder) / wire.command.execution.attempt_id
    root.mkdir(mode=0o750)
    incoming, outputs = root / "incoming", root / "outputs"
    incoming.mkdir(mode=0o700)
    outputs.mkdir(mode=0o750)
    outputs.chmod(0o750)
    asyncio.run(run(incoming, outputs))
"""
    result = subprocess.run(
        [str(PYTHON), "-B", "-c", program],
        capture_output=True,
        timeout=25,
        umask=0o077,
        input=canonical_bytes(
            {
                "wire": wire.model_dump(mode="json"),
                "html": TEXT_ONLY.replace(b"</body>", _SCOPES + b"</body>").decode(),
            }
        ),
        env={
            "PATH": "/usr/bin:/bin",
            "TZ": "UTC",
            "PLAYWRIGHT_BROWSERS_PATH": str(BROWSERS),
            "PYTHONPATH": ":".join(
                str(ROOT / part)
                for part in ("packages/kakao_archive_contracts", "services/kakao_archive_collector")
            ),
        },
    )
    assert result.returncode == 0, result.stderr.decode()
