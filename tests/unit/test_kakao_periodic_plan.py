"""Fixtures describe browsing evidence; no live selectors, authentication or launch."""

import json
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from eom_catalog_contracts.kakao_collection import KakaoRoomCollectionCreate
from eom_catalog_service.kakao_periodic_plan import (
    PeriodicCheckpoint,
    RosterPage,
    RosterRoom,
    RosterTraversal,
    plan_periodic_collection,
    plan_room_inventory,
    reconcile_room_inventory,
)

BINDING = "kakaobinding_" + "a" * 32
POLICY = "kakaopolicyrev_" + "b" * 32
AT = datetime(2026, 11, 24, 5, 1, tzinfo=UTC)
PAGES = (
    RosterPage("fixture", "filter-a", None, "scroll-2", False, ("room-a", "room-b")),
    RosterPage("fixture", "filter-a", "scroll-2", None, True, ("room-b", "room-c")),
    RosterPage("fixture", "filter-b", None, "page-2", False, ("room-a",)),
    RosterPage("fixture", "filter-b", "page-2", None, True, ("room-d",)),
)
FILTERS = {"filter-a": 3, "filter-b": 2}


def commands():
    return {
        f"room-{index}": KakaoRoomCollectionCreate(
            source_binding_id=BINDING,
            room_id="kakaoroom_" + index * 32,
            capability_revision_id="kakaocapabilityrev_" + index * 32,
            expected_binding_version=3,
            expected_policy_revision_id=POLICY,
        )
        for index in "abcd"
    }


def make_plan(room_keys=None, room_commands=None, now=AT):
    return plan_periodic_collection(
        binding=BINDING,
        policy_revision=POLICY,
        now=now,
        interval_minutes=15,
        room_keys=plan_room_inventory("fixture", FILTERS, iter(PAGES))
        if room_keys is None
        else room_keys,
        room_commands=commands() if room_commands is None else room_commands,
    )


def test_coverage_overlap_and_verified_empty_filter():
    assert plan_room_inventory("fixture", FILTERS, PAGES) == tuple(f"room-{c}" for c in "abcd")
    assert (
        plan_room_inventory(
            "fixture", {"f": 0}, (RosterPage("fixture", "f", None, None, True, ()),)
        )
        == ()
    )


@pytest.mark.parametrize(
    ("pages", "error"),
    [
        (PAGES[:-1], "COVERAGE_UNCONFIRMED"),
        (PAGES[:2], "COVERAGE_UNCONFIRMED"),
        ((PAGES[0], replace(PAGES[1], exhausted=False)), "COVERAGE_UNCONFIRMED"),
        ((PAGES[0], replace(PAGES[1], snapshot="moved")), "CONTINUATION_MISMATCH"),
        ((PAGES[0], replace(PAGES[1], room_keys=("room-b",))), "COUNT_MISMATCH"),
        (
            (PAGES[0], replace(PAGES[1], next_cursor="scroll-2", exhausted=False), PAGES[1]),
            "CURSOR_REPEATED",
        ),
        ((*PAGES, PAGES[0]), "CONTINUATION_MISMATCH"),
    ],
)
def test_no_false_complete_for_incomplete_or_changing_roster(pages, error):
    with pytest.raises(ValueError, match=error):
        plan_room_inventory("fixture", FILTERS, pages)


def confirm_roster(*pages, filters=FILTERS):
    second = (replace(page, snapshot="reconciliation") for page in pages)
    return reconcile_room_inventory(
        filters, RosterTraversal("fixture", iter(PAGES)), RosterTraversal("reconciliation", second)
    )


def test_reconciliation_uses_same_membership_not_page_and_row_order():
    assert confirm_roster(
        replace(PAGES[0], room_keys=("room-c", "room-b")),
        replace(PAGES[1], room_keys=("room-a", "room-b")),
        PAGES[2],
        PAGES[3],
    ) == (
        RosterRoom("room-a", ("filter-a", "filter-b")),
        RosterRoom("room-b", ("filter-a",)),
        RosterRoom("room-c", ("filter-a",)),
        RosterRoom("room-d", ("filter-b",)),
    )


@pytest.mark.parametrize(
    "second",
    [
        (*PAGES[:3], replace(PAGES[3], room_keys=("room-e",))),
        (*PAGES[:2], replace(PAGES[2], room_keys=("room-c",)), PAGES[3]),
    ],
)
def test_reconciliation_rejects_same_counts_when_rooms_change_or_move_between_scopes(second):
    with pytest.raises(ValueError, match="RECONCILIATION_CHANGED"):
        confirm_roster(*second)


def test_reconciliation_rejects_a_reused_pass_and_any_incomplete_pass():
    first = RosterTraversal("fixture", iter(PAGES))
    with pytest.raises(ValueError, match="RECONCILIATION_REUSED"):
        reconcile_room_inventory(FILTERS, first, first)
    with pytest.raises(ValueError, match="COVERAGE_UNCONFIRMED"):
        confirm_roster(*PAGES[:-1])


def test_reconciliation_preserves_a_verified_empty_roster():
    empty = RosterPage("first", "scope", None, None, True, ())
    assert (
        reconcile_room_inventory(
            {"scope": 0},
            RosterTraversal("first", (empty,)),
            RosterTraversal("second", (replace(empty, snapshot="second"),)),
        )
        == ()
    )


@pytest.mark.parametrize("room", ["", "display name", "channel/path", "a" * 129])
def test_roster_requires_provider_room_keys(room):
    with pytest.raises(ValueError, match="ROOM_KEY_INVALID"):
        plan_room_inventory(
            "fixture", {"scope": 1}, (RosterPage("fixture", "scope", None, None, True, (room,)),)
        )


def test_idempotent_window_room_keys_and_resume_through_auth_and_partial_result():
    plan = make_plan()
    replay = make_plan(now=AT + timedelta(minutes=5))
    assert replay == plan
    assert make_plan(now=AT + timedelta(minutes=15)).window_key != plan.window_key
    changed = make_plan(room_keys=("room-a", "room-b"))
    assert changed.window_key == plan.window_key and changed.plan_sha256 != plan.plan_sha256
    state = PeriodicCheckpoint(plan.plan_sha256)
    first_key, first = state.next(plan, authorized_session=True)
    assert first == commands()["room-a"]
    assert state.observe(plan, ordinal=0, key=first_key, outcome="AUTH_REQUIRED") == state
    assert state.observe(plan, ordinal=0, key=first_key, outcome="PARTIAL") == state
    assert state.observe(plan, ordinal=0, key=first_key, outcome="FAILED") == state
    state = state.observe(plan, ordinal=0, key=first_key, outcome="COMPLETED")
    # Restart with only the accepted plan and a checkpoint; don't replay a completed room.
    restored = PeriodicCheckpoint(replay.plan_sha256, state.next_ordinal)
    assert restored.next(replay, authorized_session=False) == "AUTH_REQUIRED"
    assert restored.next(replay, authorized_session=True)[1] == commands()["room-b"]
    assert restored.observe(replay, ordinal=0, key=first_key, outcome="COMPLETED") == restored
    with pytest.raises(ValueError, match="CHECKPOINT_MISMATCH"):
        restored.next(changed, authorized_session=True)
    with pytest.raises(ValueError, match="CHECKPOINT_MISMATCH"):
        restored.observe(plan, ordinal=3, key=plan.room_key(3), outcome="COMPLETED")
    for i in range(1, 4):
        restored = restored.observe(replay, ordinal=i, key=replay.room_key(i), outcome="COMPLETED")
    assert restored.next(plan, authorized_session=False) == "COMPLETED"


def test_unregistered_rooms_and_room_aliases_cannot_be_silently_dropped():
    known = commands()
    with pytest.raises(ValueError, match="ROOM_NOT_REGISTERED"):
        make_plan(room_keys=("room-c", "not-registered"))
    known["room-d"] = known["room-a"]
    with pytest.raises(ValueError, match="ALIAS_CONFLICT"):
        make_plan(room_commands=known)
    known["room-d"] = commands()["room-d"].model_copy(update={"expected_binding_version": 2})
    with pytest.raises(ValueError, match="SCOPE_MISMATCH"):
        make_plan(room_commands=known)


def test_periodic_roster_from_isolated_chromium_virtual_list_and_pages():
    python = Path("/opt/eom/conda/envs/eom-kakao-browser/bin/python")
    browsers = Path("/opt/eom/kakao-browser/playwright-1.65.2")
    if not python.is_file() or not browsers.is_dir():
        pytest.skip("optional isolated Kakao Chromium test environment is unavailable")
    # This DOM is created in memory; none of these selectors are a live Kakao policy.
    fixture = '''
import json
from playwright.sync_api import sync_playwright
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, channel="chromium")
    page = browser.new_page()
    page.route("**/*", lambda route: route.abort())
    page.set_content("""
      <select id=filter><option>filter-a</option><option>filter-b</option></select>
      <div id=scroll style='overflow:auto;height:36px'>
        <div style='height:80px'><ul id=rows></ul></div>
      </div>
      <button id=next>Next fixture page</button><script>
      const filter=document.querySelector('#filter'), scroll=document.querySelector('#scroll');
      const rows=document.querySelector('#rows'), next=document.querySelector('#next');
      let scrolled=false, pageTwo=false;
      function render(){
        const key=filter.value==='filter-a';
        const visible=key?(scrolled?['room-b','room-c']:['room-a','room-b']):
          (pageTwo?['room-d']:['room-a']);
        rows.replaceChildren(...visible.map(room=>{
          const li=document.createElement('li');li.dataset.room=room;return li;
        }));
        const end=key?scrolled:pageTwo;
        rows.dataset.cursor=end?(key?'scroll-2':'page-2'):'';
        rows.dataset.next=end?'':(key?'scroll-2':'page-2');
        rows.dataset.end=String(end); next.disabled=key||pageTwo;
      }
      scroll.onscroll=()=>{if(filter.value==='filter-a'&&scroll.scrollTop>0){scrolled=true;render();}};
      filter.onchange=render; next.onclick=()=>{pageTwo=true;render();}; render();
      </script>""")
    def observe():
        return page.locator('#rows').evaluate("""node=>({snapshot:'fixture',
          filter_id:document.querySelector('#filter').value, cursor:node.dataset.cursor||null,
          next_cursor:node.dataset.next||null, exhausted:node.dataset.end==='true',
          room_keys:[...node.children].map(li=>li.dataset.room)})""")
    results = [observe()]
    page.locator('#scroll').evaluate('node=>node.scrollTop=node.scrollHeight')
    page.wait_for_function("document.querySelector('#rows').dataset.end === 'true'")
    results.append(observe())
    page.select_option('#filter','filter-b')
    results.append(observe())
    page.click('#next')
    results.append(observe())
    browser.close()
print(json.dumps(results))
'''
    checked = subprocess.run(
        [str(python), "-B", "-c", fixture],
        check=True,
        capture_output=True,
        timeout=25,
        env={"PATH": "/usr/bin:/bin", "TZ": "UTC", "PLAYWRIGHT_BROWSERS_PATH": str(browsers)},
    )
    pages = tuple(
        RosterPage(**(row | {"room_keys": tuple(row["room_keys"])}))
        for row in json.loads(checked.stdout)
    )
    assert pages == PAGES
    assert plan_room_inventory("fixture", FILTERS, pages) == (
        "room-a",
        "room-b",
        "room-c",
        "room-d",
    )
