"""The real browser adapter reads only a fixture's matching roster window."""

import asyncio
import subprocess
from pathlib import Path

import pytest
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_observation import (
    RoomListLayoutIssue,
    observe_room_list,
    observe_room_list_for_probe,
)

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
CLUES = {
    "visible_controls": [],
    "marked_controls": [],
    "list_announcement_marked": False,
    "advertised_rows": None,
}
PROBE_VIEW = {"window": WINDOW, "clues": CLUES, "layout": "FIXED_MARKER"}
STRUCTURE = {
    "reason": "NO_KNOWN_ROWS",
    "visible_tab": True,
    "iframe_present": False,
    "keyed_button_present": False,
    "row_markers": 0,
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


@pytest.mark.parametrize(
    "clues",
    [
        CLUES | {"raw_label": "student name"},
        CLUES | {"visible_controls": ["student name"]},
        CLUES | {"visible_controls": ["COMPLETED", "COMPLETED"]},
        CLUES | {"marked_controls": ["COMPLETED"]},
        CLUES | {"advertised_rows": {"first": 2, "last": 3, "size": 2}},
        CLUES | {"advertised_rows": {"first": 2, "last": 4, "size": 4}},
        CLUES | {"advertised_rows": {"first": 49999, "last": 50000, "size": 50001}},
        CLUES | {"list_announcement_marked": "student data"},
    ],
)
def test_diagnostic_only_accepts_known_controls_and_consistent_numeric_clues(clues):
    page = FixturePage(result=PROBE_VIEW | {"clues": clues})
    with pytest.raises(BrowserRuntimeError, match=r"^KAKAO_ROSTER_WINDOW_INVALID$"):
        asyncio.run(observe_room_list_for_probe(page, channel_path=CHANNEL))


def test_diagnostic_uses_exact_route_and_rejects_navigation_race():
    page = FixturePage(ORIGIN + CHANNEL + "/room-a")
    with pytest.raises(BrowserRuntimeError, match="KAKAO_ROSTER_WINDOW_CONTEXT"):
        asyncio.run(observe_room_list_for_probe(page, channel_path=CHANNEL))
    assert page.reads == 0

    moved = FixturePage(result=PROBE_VIEW, move_to=ORIGIN + CHANNEL + "?x=1")
    with pytest.raises(BrowserRuntimeError, match=r"^KAKAO_ROSTER_WINDOW_CONTEXT$"):
        asyncio.run(observe_room_list_for_probe(moved, channel_path=CHANNEL))
    assert moved.reads == 1


@pytest.mark.parametrize(
    "result",
    [
        STRUCTURE | {"row_markers": 1},
        STRUCTURE | {"reason": "SPLIT_ROW_PARENTS", "row_markers": 0},
        STRUCTURE | {"reason": "BACKGROUND_TAB", "row_markers": 1, "visible_tab": True},
        STRUCTURE | {"reason": "PRIVATE"},
        STRUCTURE | {"raw_dom": "PRIVATE"},
        STRUCTURE | {"keyed_button_present": 0},
        PROBE_VIEW | {"layout": "UNKNOWN"},
        PROBE_VIEW | {"layout": "IDENTITY_LIST_CANDIDATE", "window": WINDOW | {"room_keys": []}},
    ],
)
def test_diagnostic_rejects_unknown_or_inconsistent_candidate_shape(result):
    with pytest.raises(BrowserRuntimeError, match=r"^KAKAO_ROSTER_WINDOW_INVALID$"):
        asyncio.run(observe_room_list_for_probe(FixturePage(result=result), channel_path=CHANNEL))


@pytest.mark.parametrize("issue", tuple(RoomListLayoutIssue))
def test_ordinary_observer_does_not_accept_a_diagnostic_only_result(issue):
    with pytest.raises(BrowserRuntimeError, match=r"^KAKAO_ROSTER_WINDOW_INVALID$"):
        observe(FixturePage(result=issue.value))


def _assert_isolated_chromium(fixture):
    if not PYTHON.is_file() or not BROWSERS.is_dir():
        pytest.skip("optional isolated Kakao Chromium test environment is unavailable")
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


def test_collects_visible_virtual_list_keys_in_real_isolated_chromium():
    fixture = '''
import asyncio
from playwright.async_api import async_playwright
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_observation import (
    observe_room_list, observe_room_list_for_probe, scroll_room_list,
)
from eom_kakao_archive_collector.room_list_traversal import locate_roster_room

async def run():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, channel='chromium')
        page = await browser.new_page()
        url = 'https://business.kakao.com/space/fixture/channel/fixture/chats'
        async def fixture(route):
            if route.request.url == url:
                await route.fulfill(content_type='text/html; charset=utf-8', body="""
                  <form><button>답변한 상담</button><input value=NEVER_READ></form>
                  <div class=chat_popup hidden><button>읽지 않은 상담</button></div>
                  <div role=dialog><button>답변하지 않은 상담</button></div>
                  <button type=button id=in-progress aria-pressed=true>
                    <span>진행 중 상담</span>
                  </button>
                  <div role=option id=completed aria-selected=false>완료된 상담</div>
                  <button type=button aria-label=담당자>PRIVATE_ASSIGNEE</button>
                  <button type=button aria-label='다음 페이지'>next</button>
                  <button type=button>완료된 상담 PRIVATE_STUDENT</button>
                  <div id=viewport style='height:60px;overflow:auto;overflow-anchor:none'>
                    <ul class=list_chat style='height:120px'>
                      <li data-chat-id=alpha aria-posinset=1 aria-setsize=3>
                        <button type=button data-chat-id=alpha>채팅방 라벨</button>
                      <li data-chat-id=beta aria-posinset=2 aria-setsize=3>
                        <button type=button data-chat-id=beta>Same name</button>
                      <li data-chat-id=hidden hidden>
                        <button type=button data-chat-id=hidden>Hide</button>
                      </li>
                      <li id=announcement role=status>PRIVATE_ANNOUNCEMENT</li>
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
                      list.insertAdjacentHTML('beforeend', '<li data-chat-id=gamma ' +
                        'aria-posinset=3 aria-setsize=3>' +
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
        diagnostic = await observe_room_list_for_probe(page, channel_path=path)
        assert diagnostic.window == initial and diagnostic.layout == 'FIXED_MARKER'
        clues = diagnostic.clues.model_dump(mode='json')
        assert clues == {
            'visible_controls': ['ASSIGNEE', 'COMPLETED', 'IN_PROGRESS', 'NEXT_PAGE'],
            'marked_controls': ['IN_PROGRESS'],
            'list_announcement_marked': True,
            'advertised_rows': {'first': 1, 'last': 2, 'size': 3},
        }, clues
        assert 'PRIVATE_' not in diagnostic.model_dump_json()
        assert await page.locator('#viewport').evaluate('node => node.scrollTop') == 0
        await page.locator('#in-progress').evaluate('node => node.removeAttribute("aria-pressed")')
        await page.locator('#completed').evaluate(
            'node => node.setAttribute("aria-selected","true")')
        changed = await observe_room_list_for_probe(page, channel_path=path)
        assert changed.window == initial and changed.clues.marked_controls == ('COMPLETED',)
        assert await page.evaluate('window.actions') == 0
        try:
            await scroll_room_list(page, channel_path=path, before=initial, top=60)
        except BrowserRuntimeError as error:
            assert error.code == 'KAKAO_ROSTER_WINDOW_STALE'
        else:
            raise AssertionError('a full viewport jump was accepted')
        assert await locate_roster_room(page, channel_path=path, room_key='gamma')
        second = await observe_room_list(page, channel_path=path)
        assert second.room_keys == ('beta', 'gamma') and second.scroll.top == 30
        moved = await observe_room_list_for_probe(page, channel_path=path)
        assert moved.clues.advertised_rows.model_dump() == {'first': 2, 'last': 3, 'size': 3}
        await page.locator('li[data-chat-id=gamma]').evaluate(
            'node => node.setAttribute("aria-setsize","4")')
        conflict = await observe_room_list_for_probe(page, channel_path=path)
        assert conflict.clues.advertised_rows is None
        try:
            await scroll_room_list(page, channel_path=path, before=initial, top=30)
        except BrowserRuntimeError as error:
            assert error.code == 'KAKAO_ROSTER_WINDOW_STALE'
        else:
            raise AssertionError('a stale viewport was allowed to move the list')
        await page.locator('.list_chat').evaluate('node => node.setAttribute("aria-busy", "true")')
        assert (await observe_room_list(page, channel_path=path)).loading_marked
        await page.locator('#announcement').evaluate('node => node.hidden = true')
        hidden_announcement = await observe_room_list_for_probe(page, channel_path=path)
        assert not hidden_announcement.clues.list_announcement_marked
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
    _assert_isolated_chromium(fixture)


def test_isolated_chromium_reports_new_shape_without_room_values_or_input():
    _assert_isolated_chromium('''
import asyncio
from playwright.async_api import async_playwright
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_observation import (
    RoomListProbeStructure, observe_room_list, observe_room_list_for_probe,
)

async def run():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, channel='chromium')
        page = await browser.new_page(viewport={'width': 1000, 'height': 600})
        path = '/space/fixture/channel/fixture/chats'
        url = 'https://business.kakao.com' + path
        rows = ''.join(
            f'<div role="option" class="roomItem PRIVATE_STUDENT_{i}" style="height:40px"'
            f' data-room-id="PRIVATE_ROOM_{i}" data-person="PRIVATE_PERSON_{i}">'
            f'<button type="button" aria-label="PRIVATE_BUTTON_{i}">PRIVATE_TEXT_{i}</button></div>'
            for i in range(5)
        )
        body = ('<main><h2><span>채팅 목록</span></h2>'
                '<div role="listbox" class="chatListScroll PRIVATE_CONTAINER"'
                ' style="width:280px;height:100px;overflow:auto">'
                f'<section>{rows}</section></div></main>'
                f'<div role="dialog" style="width:700px"><div role="list">{rows}</div></div>'
                '<iframe hidden srcdoc="PRIVATE_FRAME"></iframe>')
        requests = []

        async def fixture(route):
            requests.append(route.request.url)
            if route.request.url == url:
                await route.fulfill(content_type='text/html; charset=utf-8', body=body)
            else:
                await route.abort()

        await page.route('**/*', fixture)
        await page.goto(url, wait_until='load')
        await page.evaluate("""() => {
          window.effects = 0;
          for (const event of ['click','submit','keydown','scroll','input','pointerdown'])
            document.addEventListener(event, () => window.effects++, true);
          new MutationObserver(() => window.effects++).observe(document.body, {
              attributes:true, childList:true, subtree:true
          });
        }""")
        view = await observe_room_list_for_probe(page, channel_path=path)
        assert isinstance(view, RoomListProbeStructure) and view.reason == 'NO_KNOWN_ROWS', view
        assert view.layout and view.layout.heading_markers == 1
        assert len(view.layout.candidates) == 1, view.layout
        lane = view.layout.candidates[0]
        assert lane.near_heading and lane.overflowed and lane.panel.role == 'LISTBOX'
        assert set(lane.panel.class_terms) == {'CHAT','LIST','SCROLL'}
        assert lane.group.row.role == 'OPTION' and lane.group.repeated == 5, lane.group
        assert lane.group.marker_fields == ('ROOM_ID',)
        assert 'BUTTON' in lane.group.controls
        assert 'PRIVATE' not in view.model_dump_json()
        assert 'https' not in view.model_dump_json()
        try:
            await observe_room_list(page, channel_path=path)
        except BrowserRuntimeError as error:
            assert error.code == 'KAKAO_ROSTER_WINDOW_LAYOUT'
        else:
            raise AssertionError('the diagnostic promoted an unverified list')
        assert await page.evaluate('window.effects') == 0
        assert requests == [url], requests
        assert await page.get_by_role('listbox').evaluate('node => node.scrollTop') == 0
        assert page.url == url
        await browser.close()

asyncio.run(run())
''')


def test_isolated_chromium_distinguishes_layout_refusals_without_input():
    _assert_isolated_chromium('''
import asyncio
from playwright.async_api import async_playwright
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_observation import (
    observe_room_list, observe_room_list_for_probe, scroll_room_list,
)

async def expect_refusal(operation, code):
    try:
        await operation
    except BrowserRuntimeError as error:
        assert error.code == 'KAKAO_ROSTER_WINDOW_' + code, error.code
    else:
        raise AssertionError(f'unsafe layout was accepted: {code}')

async def run():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, channel='chromium')
        page = await browser.new_page()
        path = '/space/fixture/channel/fixture/chats'
        url = 'https://business.kakao.com' + path
        valid = """<section id=viewport style='height:60px;overflow:auto'>
            <ul class=list_chat style='height:120px'><li data-chat-id=alpha>
            <button type=button data-chat-id=alpha>PRIVATE_LABEL</button></li></ul></section>"""

        async def fixture(route):
            if route.request.url == url:
                await route.fulfill(content_type='text/html; charset=utf-8', body=valid)
            else:
                await route.abort()

        await page.route('**/*', fixture)
        await page.goto(url, wait_until='domcontentloaded')
        before = await observe_room_list(page, channel_path=path)
        cases = {
            'POPUP_MARKER_RENDERED': '<div class=chat_popup>PRIVATE_CHAT</div>' + valid,
            'LIST_MARKER_NOT_RENDERED': '<div aria-hidden=true>' + valid + '</div>' +
                valid.replace('list_chat', 'unverified_list').replace('id=viewport', ''),
            'LIST_MARKER_MULTIPLE_RENDERED': valid + valid.replace('id=viewport', ''),
            'SCROLL_VIEWPORT_UNAVAILABLE': valid.replace('height:60px', 'height:0px'),
        }
        for code, html in cases.items():
            await page.set_content(html, wait_until='domcontentloaded')
            await page.evaluate("""() => {
              window.effects = 0;
              for (const event of ['click','submit','keydown','scroll'])
                document.addEventListener(event, () => window.effects++, true);
            }""")
            await expect_refusal(observe_room_list_for_probe(page, channel_path=path), code)
            await expect_refusal(observe_room_list(page, channel_path=path), 'LAYOUT')
            await expect_refusal(
                scroll_room_list(page, channel_path=path, before=before, top=10), 'LAYOUT')
            assert await page.evaluate('window.effects') == 0
            assert await page.locator('#viewport').evaluate('node => node.scrollTop') == 0
            assert page.url == url
        await browser.close()

asyncio.run(run())
''')


def test_isolated_chromium_reads_only_a_structurally_confirmed_unmarked_list():
    _assert_isolated_chromium('''
import asyncio
from playwright.async_api import async_playwright
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.room_list_observation import (
    RoomListProbeStructure, RoomListProbeView, observe_room_list, observe_room_list_for_probe,
    scroll_room_list,
)

async def rejects(operation):
    try:
        await operation
    except BrowserRuntimeError as error:
        assert error.code == 'KAKAO_ROSTER_WINDOW_LAYOUT', error.code
    else:
        raise AssertionError('unverified list became an ordinary collection target')

async def run():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, channel='chromium')
        page = await browser.new_page()
        path = '/space/fixture/channel/fixture/chats'
        url = 'https://business.kakao.com' + path
        def row(key):
            return (f'<li data-chat-id={key}><button type=button data-chat-id={key}>'
                    f'PRIVATE_{key}</button></li>')
        def wrapped(rows):
            return (f'<div id=viewport style="height:60px;overflow:auto">'
                    f'<ul class=unexpected style="height:120px">{rows}</ul></div>')
        valid = wrapped(row('r1') + row('r2'))

        async def fixture(route):
            if route.request.url == url:
                await route.fulfill(content_type='text/html; charset=utf-8', body=valid)
            else:
                await route.abort()

        await page.route('**/*', fixture)
        await page.goto(url, wait_until='domcontentloaded')
        await page.evaluate("""() => {
            window.effects = 0;
            for (const event of ['click','submit','keydown','scroll'])
                document.addEventListener(event, () => window.effects++, true);
        }""")
        positive = await observe_room_list_for_probe(page, channel_path=path)
        assert isinstance(positive, RoomListProbeView), positive
        assert positive.layout == 'IDENTITY_LIST_CANDIDATE'
        assert positive.window.room_keys == ('r1', 'r2')
        assert positive.window.scroll.viewport_height == 60
        assert 'PRIVATE_' not in positive.model_dump_json()
        await rejects(observe_room_list(page, channel_path=path))
        await rejects(scroll_room_list(page, channel_path=path, before=positive.window, top=10))
        assert await page.evaluate('window.effects') == 0
        assert await page.locator('#viewport').evaluate('node => node.scrollTop') == 0

        uncertain = (
            ('NO_KNOWN_ROWS', '<iframe srcdoc=PRIVATE_FRAME></iframe>'
             '<button data-chat-id=PRIVATE_KEY>PRIVATE_BUTTON</button>', 0),
            ('SPLIT_ROW_PARENTS', wrapped(row('r1')) + wrapped(row('r2')), 2),
            ('PARENT_UNCONFIRMED', '<nav>' + valid + '</nav>', 2),
            ('ROW_IDENTITY_UNCONFIRMED', wrapped(row('duplicate') * 2), 2),
            ('SCROLL_UNCONFIRMED', valid.replace('height:60px', 'height:0px'), 2),
        )
        for reason, html, row_count in uncertain:
            await page.set_content(html, wait_until='domcontentloaded')
            shape = await observe_room_list_for_probe(page, channel_path=path)
            assert isinstance(shape, RoomListProbeStructure), shape
            assert (shape.reason, shape.row_markers) == (reason, row_count), shape
            assert 'PRIVATE_' not in shape.model_dump_json()
            if reason == 'NO_KNOWN_ROWS':
                assert shape.iframe_present and shape.keyed_button_present
        await browser.close()

asyncio.run(run())
''')
