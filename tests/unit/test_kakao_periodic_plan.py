"""Fixtures describe browsing evidence; no live selectors, authentication or launch."""

import json
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from eom_catalog_contracts.kakao_archive_binding import (
    KakaoCollectionPolicy,
    KakaoCollectionPolicyRevision,
    collection_policy_sha256,
)
from eom_catalog_contracts.kakao_collection import KakaoRoomCollectionCreate
from eom_catalog_contracts.kakao_source import CAPTURE_REF
from eom_catalog_service.kakao_periodic_plan import (
    PeriodicCheckpoint,
    RosterPage,
    RosterRoom,
    RosterTraversal,
    plan_periodic_collection,
    plan_room_inventory,
    reconcile_room_inventory,
)
from eom_kakao_archive_contracts.capture import InventoryRoom
from eom_protocol.artifact_members import ArtifactMemberPointer

from tests.unit.test_kakao_capture_contracts import capability, identity, inventory, member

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
        "kakaoroom_" + index * 32: KakaoRoomCollectionCreate(
            source_binding_id=BINDING,
            room_id="kakaoroom_" + index * 32,
            capability_revision_id="kakaocapabilityrev_" + index * 32,
            expected_binding_version=3,
            expected_policy_revision_id=POLICY,
        )
        for index in "abcd"
    }


def make_inventory(room_keys, started=AT - timedelta(seconds=10)):
    return inventory(
        source_binding_id=BINDING,
        inventory_started_at=started,
        inventory_finished_at=started,
        reconciliation_pass_at=started + timedelta(seconds=1),
        rooms=tuple(
            InventoryRoom(
                room_id="kakaoroom_" + key[-1] * 32,
                scope_ids=("open",),
                identity_level="stable_source_id",
                evidence=member(f"outputs/roster-{index}.json"),
            )
            for index, key in enumerate(room_keys)
        ),
    )


def pin(document):
    return ArtifactMemberPointer(
        artifact_id=identity("artifact"),
        artifact_revision_id=identity("rev"),
        member_path="inventory.json",
        schema_ref=CAPTURE_REF,
        media_type="application/json",
        sha256=member("outputs/inventory.json", document).sha256,
    )


def policy_revision(**fields):
    policy = KakaoCollectionPolicy(interval_minutes=60)
    return KakaoCollectionPolicyRevision.model_validate(
        dict(
            source_binding_id=BINDING,
            policy_revision_id=POLICY,
            previous_revision_id=None,
            revision_number=1,
            sha256=collection_policy_sha256(policy),
            policy=policy,
            created_at=AT - timedelta(days=1),
        )
        | fields
    )


def make_plan(room_keys=None, room_commands=None, now=AT, **overrides):
    document = make_inventory(
        plan_room_inventory("fixture", FILTERS, iter(PAGES)) if room_keys is None else room_keys
    )
    document = overrides.get("inventory", document)
    return plan_periodic_collection(
        **(
            dict(
                inventory=document,
                inventory_pointer=pin(document),
                coverage=capability(source_binding_id=BINDING, room_identity="stable_source_id"),
                policy=policy_revision(),
                now=now,
                room_commands=commands() if room_commands is None else room_commands,
            )
            | overrides
        )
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


def test_idempotent_window_room_keys_and_resume_through_auth():
    plan = make_plan()
    replay = make_plan(now=AT + timedelta(minutes=5))
    assert replay == plan
    assert make_plan(now=AT + timedelta(minutes=61)) == plan  # long inventory doesn't move windows
    following = make_inventory(("room-a",), started=AT + timedelta(minutes=60))
    assert (
        make_plan(now=AT + timedelta(minutes=61), inventory=following).window_key != plan.window_key
    )
    changed = make_plan(room_keys=("room-a", "room-b"))
    assert changed.window_key == plan.window_key and changed.plan_sha256 != plan.plan_sha256
    state = PeriodicCheckpoint(plan.plan_sha256)
    first_key, first = state.next(plan, authorized_session=True)
    assert first == commands()["kakaoroom_" + "a" * 32]
    assert state.observe(plan, ordinal=0, key=first_key, outcome="AUTH_REQUIRED") == state
    state = state.observe(plan, ordinal=0, key=first_key, outcome="COMPLETED")
    # Restart with only the accepted plan and a checkpoint; don't replay a completed room.
    restored = PeriodicCheckpoint(replay.plan_sha256, state.next_ordinal)
    assert restored.next(replay, authorized_session=False) == "AUTH_REQUIRED"
    assert restored.next(replay, authorized_session=True)[1] == commands()["kakaoroom_" + "b" * 32]
    assert restored.observe(replay, ordinal=0, key=first_key, outcome="COMPLETED") == restored
    with pytest.raises(ValueError, match="CHECKPOINT_MISMATCH"):
        restored.next(changed, authorized_session=True)
    with pytest.raises(ValueError, match="CHECKPOINT_MISMATCH"):
        restored.observe(plan, ordinal=3, key=plan.room_key(3), outcome="COMPLETED")
    for i in range(1, 4):
        restored = restored.observe(replay, ordinal=i, key=replay.room_key(i), outcome="COMPLETED")
    assert restored.next(plan, authorized_session=False) == "COMPLETED"


def test_durable_partial_or_failed_room_does_not_hold_the_other_rooms_or_look_complete():
    plan = make_plan(room_keys=("room-a", "room-b", "room-c"))
    state = PeriodicCheckpoint(plan.plan_sha256)
    state = state.observe(plan, ordinal=0, key=plan.room_key(0), outcome="PARTIAL")
    restarted = PeriodicCheckpoint(plan.plan_sha256, state.next_ordinal, state.unresolved_rooms)
    assert restarted.next(plan, authorized_session=True)[0] == plan.room_key(1)
    assert restarted.observe(plan, ordinal=0, key=plan.room_key(0), outcome="PARTIAL") == state
    assert (
        restarted.observe(plan, ordinal=1, key=plan.room_key(1), outcome="AUTH_REQUIRED") == state
    )
    state = restarted.observe(plan, ordinal=1, key=plan.room_key(1), outcome="FAILED")
    state = state.observe(plan, ordinal=2, key=plan.room_key(2), outcome="COMPLETED")
    assert state.unresolved_rooms == 2
    assert state.next(plan, authorized_session=True) == "PARTIAL"


def test_unregistered_rooms_and_room_aliases_cannot_be_silently_dropped():
    known = commands()
    with pytest.raises(ValueError, match="ROOM_NOT_REGISTERED"):
        make_plan(room_keys=("room-c", "room-f"))
    fourth = "kakaoroom_" + "d" * 32
    known[fourth] = known["kakaoroom_" + "a" * 32]
    with pytest.raises(ValueError, match="ALIAS_CONFLICT"):
        make_plan(room_commands=known)
    known[fourth] = commands()[fourth].model_copy(update={"expected_binding_version": 2})
    with pytest.raises(ValueError, match="SCOPE_MISMATCH"):
        make_plan(room_commands=known)


@pytest.mark.parametrize(
    "wrong_pin",
    [
        {"member_path": "other.json"},
        {"schema_ref": "invented"},
        {"media_type": "application/pdf"},
        {"sha256": "sha256:" + "0" * 64},
    ],
)
def test_periodic_plan_requires_exact_inventory_member(wrong_pin):
    document = make_inventory(("room-a",))
    with pytest.raises(ValueError, match="INVENTORY_PIN_INVALID"):
        make_plan(inventory=document, inventory_pointer=pin(document).model_copy(update=wrong_pin))


def test_same_roster_with_a_different_immutable_inventory_pin_cannot_replace_a_checkpoint():
    document = make_inventory(("room-a", "room-b"))
    original = make_plan(inventory=document)
    redone = make_plan(
        inventory=document,
        inventory_pointer=pin(document).model_copy(
            update={"artifact_revision_id": identity("rev", 2)}
        ),
    )
    assert original.window_key == redone.window_key
    assert original.plan_sha256 != redone.plan_sha256
    assert original.room_key(0) == redone.room_key(0)
    with pytest.raises(ValueError, match="CHECKPOINT_MISMATCH"):
        PeriodicCheckpoint(original.plan_sha256).next(redone, authorized_session=True)


def test_periodic_plan_rejects_one_room_capability_and_partial_or_future_inventory():
    selected_only = capability(
        source_binding_id=BINDING, visible_scope_ids=("MANUAL_SELECTED_ROOM",)
    )
    with pytest.raises(ValueError, match="INVENTORY_UNCONFIRMED"):
        make_plan(coverage=selected_only)
    partial = make_inventory(("room-a",)).model_copy(
        update={"inventory_complete": False, "reconciliation_pass_at": None}
    )
    with pytest.raises(ValueError, match="INVENTORY_UNCONFIRMED"):
        make_plan(inventory=partial)
    future = make_inventory(("room-a",), started=AT + timedelta(seconds=1))
    with pytest.raises(ValueError, match="INVENTORY_UNCONFIRMED"):
        make_plan(inventory=future)


def test_verified_empty_inventory_finishes_without_starting_a_browser():
    plan = make_plan(inventory=make_inventory(()), room_commands={})
    assert PeriodicCheckpoint(plan.plan_sha256).next(plan, authorized_session=False) == "COMPLETED"


@pytest.mark.parametrize(
    "fields", [{"source_binding_id": "kakaobinding_" + "f" * 32}, {"created_at": AT}]
)
def test_periodic_policy_must_precede_inventory_and_belong_to_its_binding(fields):
    with pytest.raises(ValueError, match="POLICY_MISMATCH"):
        make_plan(policy=policy_revision(**fields))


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
