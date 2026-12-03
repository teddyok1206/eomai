"""A MANUAL scroll is scoped, durable at-most-once, and cannot admit a roster."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from eom_kakao_archive_collector import room_list_probe as probe
from eom_kakao_archive_collector import room_list_scroll_operator as operator
from eom_kakao_archive_collector.room_list_scroll import (
    RoomListScrollArm,
    RoomListScrollReceipt,
    ScrollViewport,
    scroll_receipt,
)
from eom_kakao_archive_contracts.kakao_remote import ProfileFence, gateway_execution_digest
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from pydantic import ValidationError

from tests.unit.test_kakao_gateway_runtime import grant
from tests.unit.test_kakao_room_list_observation import _assert_isolated_chromium

BEFORE = dict(top=0, viewport_height=160, content_height=800, rendered_rows=6)
AFTER = dict(top=80, viewport_height=160, content_height=800, rendered_rows=22)


def arm_and_fence() -> tuple[RoomListScrollArm, ProfileFence]:
    now = datetime.now(UTC)
    arm = RoomListScrollArm(
        schema_version="kakao-room-list-probe-arm/2.0",
        action="SCROLL_ONCE",
        probe_id="kakaorosterprobe_" + "e" * 32,
        profile_id="kakaoprofile_" + "c" * 32,
        browser_run_id="kakaobrowserrun_" + "b" * 32,
        fence_epoch=4,
        space_key="fixture",
        channel_key="fixture",
        created_at=now - timedelta(seconds=1),
        expires_at=now + timedelta(seconds=20),
    )
    fence = ProfileFence(
        schema_version="kakao-profile-fence/1.0",
        browser_run_id=arm.browser_run_id,
        profile_id=arm.profile_id,
        fence_epoch=arm.fence_epoch,
        mode="MANUAL",
    )
    return arm, fence


def test_arm_is_canonical_immutable_bounded_and_exactly_bound_to_manual_run():
    arm, fence = arm_and_fence()
    assert RoomListScrollArm.decode(arm.encoded()) == arm
    assert arm.allows(fence, datetime.now(UTC))
    for update in (
        {"mode": "AUTO"},
        {"profile_id": "kakaoprofile_" + "d" * 32},
        {"browser_run_id": "kakaobrowserrun_" + "a" * 32},
        {"fence_epoch": 3},
    ):
        assert not arm.allows(fence.model_copy(update=update), datetime.now(UTC))
    assert not arm.allows(fence, arm.expires_at)
    for update in (
        {"url": "https://example.invalid/"},
        {"selector": "button"},
        {"action": "CLICK"},
        {"fence_epoch": True},
        {"expires_at": (arm.created_at + timedelta(seconds=31)).isoformat()},
    ):
        raw = canonical_bytes(arm.model_dump(mode="json") | update)
        with pytest.raises((ValueError, ValidationError)):
            RoomListScrollArm.decode(raw)
    with pytest.raises(ValueError):
        RoomListScrollArm.decode(arm.encoded() + b"\n")


def test_receipt_is_proof_of_bounded_movement_not_end_or_room_identity():
    arm, _ = arm_and_fence()
    before, after = ScrollViewport(**BEFORE), ScrollViewport(**AFTER)
    receipt = scroll_receipt(arm, "SCROLLED", before=before, after=after)
    assert RoomListScrollReceipt.decode(receipt.encoded()) == receipt
    assert not {"scope_complete", "room_keys", "url"} & receipt.model_dump().keys()
    with pytest.raises(ValidationError):
        scroll_receipt(arm, "SCROLLED", before=before, after=after.model_copy(update={"top": 81}))
    with pytest.raises(ValidationError):
        scroll_receipt(arm, "AT_VIEWPORT_BOUNDARY", before=before)
    with pytest.raises(ValidationError):
        scroll_receipt(arm, "SCROLLED", before=before, after=before)


class FakePage:
    def __init__(self, path, replies, on_call=None):
        self.url = "https://business.kakao.com" + path
        self.requests = []
        self.replies = iter(replies)
        self.on_call = on_call

    async def evaluate(self, _script, request):
        self.requests.append(request)
        if self.on_call is not None:
            self.on_call(self, len(self.requests))
        value = next(self.replies)
        if isinstance(value, Exception):
            raise value
        return value


def run_probe(fence, pages, output, *, available=True):
    @asynccontextmanager
    async def guard():
        yield available

    async def run():
        stopping = asyncio.Event()
        task = asyncio.create_task(
            probe.probe_room_list(
                fence, SimpleNamespace(pages=pages), stopping, output=output, scroll_guard=guard
            )
        )
        await asyncio.sleep(0.025)
        stopping.set()
        await asyncio.wait_for(task, timeout=0.5)

    asyncio.run(run())


def read_receipt(output, arm):
    path = output / f"{arm.probe_id}.scroll.json"
    return RoomListScrollReceipt.decode(path.read_bytes())


def test_protected_read_and_restarted_probe_wont_repeat_a_claim(tmp_path, monkeypatch):
    arm, fence = arm_and_fence()
    monkeypatch.setattr(probe, "read_protected", lambda *_a, **_kw: arm.encoded())
    assert probe._read_arm(tmp_path / "unused") == arm
    page = FakePage(arm.path, [BEFORE, AFTER])
    run_probe(fence, [page], tmp_path)
    first = read_receipt(tmp_path, arm)
    assert first.status == "SCROLLED"
    assert page.requests[0]["before"] is None and page.requests[1]["top"] == 80
    claim = tmp_path / f"{arm.probe_id}.scroll.claim.json"
    assert RoomListScrollReceipt.decode(claim.read_bytes()).status == "CLAIMED"
    # Even a fresh process and an updated copy with the same request ID cannot apply it twice.
    revised = arm.model_copy(update={"created_at": datetime.now(UTC)})
    monkeypatch.setattr(probe, "read_protected", lambda *_a, **_kw: revised.encoded())
    run_probe(fence, [page], tmp_path)
    assert len(page.requests) == 2 and read_receipt(tmp_path, arm) == first


@pytest.mark.parametrize(
    ("case", "result", "reason", "calls"),
    [
        ("busy", "REFUSED", "BUSY", 0),
        ("tabs", "REFUSED", "TAB_UNAVAILABLE", 0),
        ("other_tab", "REFUSED", "TAB_UNAVAILABLE", 0),
        ("popup", "REFUSED", "LAYOUT", 1),
        ("other_tab_opened", "REFUSED", "CONTEXT", 1),
        ("other_tab_after_move", "NOT_CONFIRMED", "CONTEXT", 2),
        ("changed_view", "REFUSED", "CONTEXT", 1),
        ("withdrawn", "REFUSED", "WITHDRAWN", 1),
        ("bottom", "AT_VIEWPORT_BOUNDARY", None, 1),
        ("uncertain", "NOT_CONFIRMED", "UNAVAILABLE", 2),
        ("motion_missing", "NOT_CONFIRMED", "NO_MOVEMENT", 2),
    ],
)
def test_refuses_or_records_uncertainty_without_another_scroll(
    case, result, reason, calls, tmp_path, monkeypatch
):
    arm, fence = arm_and_fence()
    current = arm
    monkeypatch.setattr(probe, "_read_arm", lambda _: current)
    other_tab = FakePage(arm.path + "/popup", [])

    def changed(page, ordinal):
        nonlocal current
        if case == "changed_view":
            page.url += "?changed=1"
        if case == "withdrawn":
            current = None
        if (case, ordinal) in {("other_tab_opened", 1), ("other_tab_after_move", 2)}:
            pages.append(other_tab)

    replies = {
        "popup": ["LAYOUT"],
        "bottom": [BEFORE | {"top": 640}],
        "uncertain": [BEFORE, RuntimeError("synthetic lost browser reply")],
        "motion_missing": [BEFORE, BEFORE],
    }.get(case, [BEFORE, AFTER])
    page = FakePage(arm.path, replies, changed)
    pages = [page]
    if case == "tabs":
        pages.append(FakePage(arm.path, []))
    if case == "other_tab":
        pages.append(other_tab)
    run_probe(fence, pages, tmp_path, available=case != "busy")
    receipt = read_receipt(tmp_path, arm)
    assert (receipt.status, receipt.reason, len(page.requests)) == (result, reason, calls)
    assert not other_tab.requests


def test_failed_claim_cannot_move_browser(tmp_path, monkeypatch):
    arm, fence = arm_and_fence()
    monkeypatch.setattr(probe, "_read_arm", lambda _: arm)

    def fail_claim(*_):
        raise OSError("fixture cannot durably admit")

    monkeypatch.setattr(probe, "write_capture_receipt", fail_claim)
    page = FakePage(arm.path, [])
    run_probe(fence, [page], tmp_path)
    assert not page.requests and not tuple(tmp_path.iterdir())


def test_operator_requires_exact_live_window_and_unchanged_viewer(monkeypatch):
    arm, fence = arm_and_fence()
    active_grant = grant(profile_id=fence.profile_id, fence_epoch=fence.fence_epoch)
    origin = operator.ActiveWindow(fence, active_grant, "e" * 32, "f" * 32)
    renewed = replace(origin, grant=active_grant.model_copy(update={"grant_revision": 2}))
    replaced = replace(origin, gateway_invocation="d" * 32)
    assert origin.same_execution(renewed)
    assert not origin.same_execution(replaced)
    assert not origin.same_execution(
        replace(origin, fence=fence.model_copy(update={"fence_epoch": 3}))
    )

    browser = canonical_bytes(fence.model_dump(mode="json"))
    gateway = canonical_bytes(active_grant.model_dump(mode="json"))
    monkeypatch.setattr(operator.pwd, "getpwnam", lambda _name: SimpleNamespace(pw_uid=42))
    monkeypatch.setattr(
        operator,
        "read_protected",
        lambda path, **_kwargs: browser if path == operator.REQUEST else gateway,
    )
    running = dict(ActiveState="active", SubState="running", MainPID="123")
    services = {
        operator._BROWSER: running
        | {
            "InvocationID": "e" * 32,
            "StatusText": "KAKAO_BROWSER_STARTED:" + sha256(browser),
        },
        operator._GATEWAY: running
        | {
            "InvocationID": "f" * 32,
            "StatusText": "KAKAO_GATEWAY_STARTED:" + gateway_execution_digest(active_grant),
        },
    }
    monkeypatch.setattr(operator, "_services", lambda: services)
    assert operator._current() == origin
    services[operator._GATEWAY]["StatusText"] = "other viewer"
    with pytest.raises(operator.OperatorRefusal, match="SESSION_UNAVAILABLE"):
        operator._current()

    states, published, withdrawn = iter([origin, replaced]), [], []
    monkeypatch.setattr(operator, "_current", lambda: next(states))
    monkeypatch.setattr(operator, "_publish", lambda value: published.append(value))
    monkeypatch.setattr(operator, "_withdraw", lambda value: withdrawn.append(value))
    with pytest.raises(operator.OperatorRefusal, match="SESSION_CHANGED"):
        operator._request(active_grant.source_binding_id, arm.space_key, arm.channel_key)
    assert len(published) == 1 and published == withdrawn
    assert published[0].browser_run_id == fence.browser_run_id


def test_isolated_chromium_scrolls_only_observed_shape_and_rejects_context_changes():
    _assert_isolated_chromium('''
import asyncio
from playwright.async_api import async_playwright
from eom_kakao_archive_collector.room_list_scroll import ListScrollRefusal, viewport_step

PATH = '/space/fixture/channel/fixture/chats'
URL = 'https://business.kakao.com' + PATH
ROWS = ''.join(f'<li style="height:52px"><button>PRIVATE_{i}</button></li>' for i in range(18))
BODY = (
  '<aside style="width:150px;height:65px;overflow:auto;float:left">'
  '<p style="height:220px">side</p></aside>'
  '<main style="margin-left:170px"><h2><span>전체 채팅목록</span></h2>'
  '<div class="rosterList" role="grid" style="width:450px;height:160px;overflow:auto">'
  f'<div role="row" class="virtualScroll">{ROWS}</div></div></main>'
)

async def run():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, channel='chromium')
        page = await browser.new_page(viewport={'width': 1000, 'height': 680})
        requests = []
        async def fixture(route):
            requests.append(route.request.url)
            if route.request.url == URL:
                await route.fulfill(content_type='text/html; charset=utf-8', body=BODY)
            else:
                await route.abort()
        await page.route('**/*', fixture)
        await page.goto(URL)
        await page.evaluate("""() => {
          window.inputEffects = 0;
          window.scrolls = 0;
          for (const e of ['click','keydown','submit','input','pointerdown'])
            document.addEventListener(e, () => window.inputEffects++, true);
          document.querySelector('[role=grid]').addEventListener('scroll', () => window.scrolls++);
        }""")
        async def step(before=None):
            return await viewport_step(page, channel_path=PATH, expected_url=URL, before=before)
        async def refused(reason, before=None):
            try:
                await step(before)
            except ListScrollRefusal as error:
                assert error.reason == reason, error
            else:
                raise AssertionError('permitted unsafe scroll')

        before = await step()
        assert before.rendered_rows == 18 and before.top == 0
        after = await step(before)
        assert after.top == 80 and await page.evaluate('window.scrolls') == 1
        assert "PRIVATE" not in after.model_dump_json()
        assert await page.locator('aside').evaluate('el => el.scrollTop') == 0
        assert await page.evaluate('window.scrollY') == 0
        await refused('STALE', before)
        await page.evaluate("""() => {
          const grid = document.querySelector('[role=grid]');
          grid.setAttribute('aria-busy', 'true');
        }""")
        await refused('LOADING', after)
        await page.evaluate("""() => {
          document.querySelector('[role=grid]').removeAttribute('aria-busy');
          const pop = document.createElement('dialog');
          pop.textContent='synthetic modal'; document.body.append(pop); pop.showModal();
        }""")
        await refused('LAYOUT', after)
        await page.evaluate("""() => {
          document.querySelector('dialog').remove();
          const grid = document.querySelector('[role=grid]');
          const clone = grid.cloneNode(true); clone.style.position='absolute';
          clone.style.top=grid.offsetTop + 'px'; grid.after(clone);
        }""")
        await refused('LAYOUT', after)
        assert page.url == URL and requests == [URL]
        assert await page.evaluate('window.inputEffects') == 0
        assert await page.evaluate('window.scrolls') == 1
        await browser.close()

asyncio.run(run())
''')
