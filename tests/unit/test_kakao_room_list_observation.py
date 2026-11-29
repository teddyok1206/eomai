"""The real browser adapter reads only a fixture's matching roster window."""

import asyncio
import subprocess
from pathlib import Path

import pytest
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_observation import observe_room_list

ROOT = Path(__file__).resolve().parents[2]
PYTHON = Path("/opt/eom/conda/envs/eom-kakao-browser/bin/python")
BROWSERS = Path("/opt/eom/kakao-browser/playwright-1.65.2")
CHANNEL = "/space/fixture/channel/fixture/chats"
ORIGIN = "https://business.kakao.com"
WINDOW = {
    "schema_version": "kakao-room-list-window/1.0",
    "room_keys": ["synthetic-a", "synthetic-b"],
    "scroll": {"top": 0, "viewport_height": 500, "content_height": 500},
    "loading_marked": False,
}


class FixturePage:
    def __init__(self, url=ORIGIN + CHANNEL, *, result=WINDOW, move_to=None):
        self.url = url
        self.result = result
        self.move_to = move_to
        self.reads = 0

    async def evaluate(self, expression, arg):
        self.reads += 1
        if self.move_to is not None:
            self.url = self.move_to
        return self.result


def observe(page):
    return asyncio.run(observe_room_list(page, channel_path=CHANNEL))


@pytest.mark.parametrize(
    "url",
    [
        "https://accounts.kakao.com/login",
        ORIGIN + CHANNEL + "/room-a",
        ORIGIN.replace(".com", ".invalid") + CHANNEL,
        ORIGIN + CHANNEL.replace("/space/fixture", "/space/other"),
    ],
)
def test_does_not_read_an_account_page_popup_or_other_channel(url):
    page = FixturePage(url)
    with pytest.raises(BrowserRuntimeError, match="KAKAO_ROSTER_WINDOW_CONTEXT"):
        observe(page)
    assert page.reads == 0


def test_rejects_mid_read_query_change_without_logging_either_url():
    page = FixturePage(move_to=ORIGIN + CHANNEL + "?fixture=other")
    with pytest.raises(BrowserRuntimeError, match=r"^KAKAO_ROSTER_WINDOW_CONTEXT$"):
        observe(page)


@pytest.mark.parametrize(
    "result",
    [
        WINDOW | {"room_keys": ["same", "same"]},
        WINDOW | {"room_keys": ["display name"]},
        WINDOW | {"room_keys": [str(i) for i in range(513)]},
        WINDOW | {"unknown": "never-return-this"},
        WINDOW | {"loading_marked": 0},
        "browser supplied arbitrary error text",
    ],
)
def test_refuses_malformed_browser_result(result):
    with pytest.raises(BrowserRuntimeError, match=r"^KAKAO_ROSTER_WINDOW_INVALID$"):
        observe(FixturePage(result=result))


def test_window_is_not_an_assertion_of_terminal_or_complete_scope():
    window = observe(FixturePage())
    assert "synthetic-a" not in repr(window)
    assert window.room_keys == ("synthetic-a", "synthetic-b")
    assert set(window.model_dump()) == set(WINDOW)


def test_collects_visible_virtual_list_keys_in_real_isolated_chromium():
    if not PYTHON.is_file() or not BROWSERS.is_dir():
        pytest.skip("optional isolated Kakao Chromium test environment is unavailable")
    fixture = '''
import asyncio
from playwright.async_api import async_playwright
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_observation import observe_room_list, scroll_room_list
from eom_kakao_archive_collector.room_list_traversal import locate_roster_room

async def run():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, channel='chromium')
        page = await browser.new_page()
        url = 'https://business.kakao.com/space/fixture/channel/fixture/chats'
        async def fixture(route):
            if route.request.url == url:
                await route.fulfill(content_type='text/html', body="""
                  <form><button>send test</button><input value=NEVER_READ></form>
                  <div class=chat_popup hidden>unrelated chat test</div>
                  <div id=viewport style='height:60px;overflow:auto;overflow-anchor:none'>
                    <ul class=list_chat style='height:120px'>
                      <li data-chat-id=alpha>
                        <button type=button data-chat-id=alpha>Same name</button>
                      <li data-chat-id=beta><button type=button data-chat-id=beta>Same name</button>
                      <li data-chat-id=hidden hidden>
                        <button type=button data-chat-id=hidden>Hide</button>
                    </ul>
                  </div>
                  <script>
                    window.actions = 0;
                    document.addEventListener('click', () => window.actions++);
                    document.addEventListener('submit', () => window.actions++);
                    const viewport = document.querySelector('#viewport');
                    const list = viewport.querySelector('.list_chat');
                    viewport.addEventListener('scroll', () => {
                      list.firstElementChild.remove();
                      list.insertAdjacentHTML('beforeend', '<li data-chat-id=gamma>' +
                        '<button type=button data-chat-id=gamma>Same name</button>');
                    }, {once:true});
                  </script>""")
            else:
                await route.abort()
        await page.route('**/*', fixture)
        await page.goto(url, wait_until='domcontentloaded')
        path = '/space/fixture/channel/fixture/chats'
        initial = await observe_room_list(page, channel_path=path)
        assert initial.room_keys == ('alpha', 'beta')
        assert initial.scroll.top == 0 and initial.scroll.viewport_height == 60
        try:
            await scroll_room_list(page, channel_path=path, before=initial, top=60)
        except BrowserRuntimeError as error:
            assert error.code == 'KAKAO_ROSTER_WINDOW_STALE'
        else:
            raise AssertionError('a full viewport jump was accepted')
        assert await locate_roster_room(page, channel_path=path, room_key='gamma')
        second = await observe_room_list(page, channel_path=path)
        assert second.room_keys == ('beta', 'gamma') and second.scroll.top == 30
        try:
            await scroll_room_list(page, channel_path=path, before=initial, top=30)
        except BrowserRuntimeError as error:
            assert error.code == 'KAKAO_ROSTER_WINDOW_STALE'
        else:
            raise AssertionError('a stale viewport was allowed to move the list')
        await page.locator('.list_chat').evaluate('node => node.setAttribute("aria-busy", "true")')
        assert (await observe_room_list(page, channel_path=path)).loading_marked
        await page.locator('li[data-chat-id=gamma] button').evaluate('node => node.disabled = true')
        try:
            await observe_room_list(page, channel_path=path)
        except BrowserRuntimeError as error:
            assert error.code == 'KAKAO_ROSTER_WINDOW_IDENTITY'
        else:
            raise AssertionError('ambiguous roster identity was accepted')
        assert await page.evaluate('window.actions') == 0
        assert page.url == url
        await browser.close()

asyncio.run(run())
'''
    result = subprocess.run(
        [str(PYTHON), "-B", "-c", fixture],
        capture_output=True,
        timeout=25,
        env={
            "PATH": "/usr/bin:/bin",
            "TZ": "UTC",
            "PLAYWRIGHT_BROWSERS_PATH": str(BROWSERS),
            "PYTHONPATH": ":".join(
                str(ROOT / entry)
                for entry in (
                    "packages/kakao_archive_contracts",
                    "services/kakao_archive_collector",
                )
            ),
        },
    )
    assert result.returncode == 0, result.stderr.decode()
