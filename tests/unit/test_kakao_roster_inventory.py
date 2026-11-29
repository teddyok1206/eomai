"""Synthetic, read-only inventory acceptance; no live provider capability is asserted."""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from eom_catalog_contracts.kakao_room_intake import manual_room_identity_sha256
from eom_catalog_service.kakao_roster_inventory import reconcile_roster_observation
from eom_kakao_archive_contracts.capture import CaptureResult, validate_capture_result
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.room_inventory_observation import RoomInventoryObservation

from tests.unit.test_kakao_capture_contracts import (
    NOW,
    capability,
    change,
    command,
    identity,
    member,
)


def roster_fixture(
    source_binding_id=None,
    *,
    at=NOW,
    step=timedelta(seconds=1),
    channel_key="fixture-channel",
    space_key="fixture-space",
    rooms=("old-room", "new-room"),
    **command_updates,
):
    cap = capability(
        **({"source_binding_id": source_binding_id} if source_binding_id is not None else {}),
        room_identity="stable_source_id",
    )
    cmd = command(cap, issued_at=at, **command_updates)
    fence = ProfileFence(
        schema_version="kakao-profile-fence/1.0",
        profile_id=cmd.profile_id,
        browser_run_id=cmd.browser_run_id,
        fence_epoch=cmd.execution.fence,
        mode="AUTO",
    )

    def page(scope, rooms, *, cursor=None, next_cursor=None):
        return dict(
            filter_id=scope,
            cursor=cursor,
            next_cursor=next_cursor,
            exhausted=next_cursor is None,
            room_keys=rooms,
        )

    value = RoomInventoryObservation.model_validate(
        dict(
            command_sha256=sha256(canonical_bytes(cmd.model_dump(mode="json"))),
            space_key=space_key,
            channel_key=channel_key,
            first=dict(
                snapshot="first",
                started_at=at,
                finished_at=at + step,
                pages=(
                    page("open", rooms[:1], next_cursor="scroll-1"),
                    page("open", rooms, cursor="scroll-1"),
                    page("closed", rooms[:1]),
                ),
            ),
            confirmation=dict(
                snapshot="second",
                started_at=at + 2 * step,
                finished_at=at + 3 * step,
                pages=(
                    page("open", rooms[::-1]),
                    page("closed", rooms[:1]),
                ),
            ),
        )
    )
    return value, dict(
        command=cmd,
        capability=cap,
        fence=fence,
        space_key=space_key,
        channel_key=channel_key,
        now=max(at + 3 * step, NOW) + timedelta(minutes=1),
    )


def test_inventory_joins_exact_room_ids_and_shares_only_one_evidence_member():
    value, pins = roster_fixture()
    raw = value.encoded()
    roster = reconcile_roster_observation(raw, **pins)
    assert [(room.identity_sha256, room.scope_ids) for room in roster.rooms] == [
        (manual_room_identity_sha256(value.channel_key, "old-room"), ("open", "closed")),
        (manual_room_identity_sha256(value.channel_key, "new-room"), ("open",)),
    ]
    ids = {room.identity_sha256: identity("kakaoroom", i) for i, room in enumerate(roster.rooms, 1)}
    doc = roster.inventory(ids)
    assert doc.inventory_complete and doc.reconciliation_pass_at == value.confirmation.finished_at
    assert tuple(room.room_id for room in doc.rooms) == tuple(ids.values())
    result = CaptureResult(
        execution=doc.execution,
        run_id=doc.run_id,
        source_binding_id=doc.source_binding_id,
        command_sha256=value.command_sha256,
        adapter_release_sha256=pins["command"].adapter_release_sha256,
        capability_revision_id=pins["command"].capability_revision_id,
        room_id=None,
        status="COMPLETED",
        report=member("outputs/inventory.json", doc),
        error_code=None,
    )
    assert validate_capture_result(
        pins["command"],
        result,
        doc,
        capability=pins["capability"],
        current_fence=pins["fence"].fence_epoch,
    ) == (result.report, roster.evidence)
    assert roster.evidence.sha256 == sha256(raw)
    assert b"old-room" not in canonical_bytes(doc.model_dump(mode="json"))
    with pytest.raises(ValueError, match="DIRECTORY_INCOMPLETE"):
        roster.inventory({})
    with pytest.raises(ValueError, match="ROOM_DUPLICATED"):
        roster.inventory(dict.fromkeys(ids, identity("kakaoroom")))


@pytest.mark.parametrize(
    ("change_field", "error"),
    [
        ("channel", "COMMAND_MISMATCH"),
        ("space", "COMMAND_MISMATCH"),
        ("digest", "COMMAND_MISMATCH"),
        ("fence", "FENCE_MISMATCH"),
        ("manual", "FENCE_MISMATCH"),
        ("future", "OBSERVATION_INTERVAL_INVALID"),
        ("overlap", "OBSERVATION_INTERVAL_INVALID"),
        ("same-pass", "RECONCILIATION_REUSED"),
        ("not-ended", "COVERAGE_UNCONFIRMED"),
        ("missing-filter", "COVERAGE_UNCONFIRMED"),
        ("same-count-different-room", "RECONCILIATION_CHANGED"),
        ("claims-verified", "OBSERVATION_INVALID"),
        ("non-canonical", "OBSERVATION_INVALID"),
    ],
)
def test_no_inventory_from_mismatched_or_partial_evidence(change_field, error):
    value, pins = roster_fixture()
    obj = value.model_dump(mode="json")
    if change_field == "channel":
        pins["channel_key"] = "another-channel"
    elif change_field == "space":
        pins["space_key"] = "another-space"
    elif change_field == "digest":
        obj["command_sha256"] = sha256(b"another command")
    elif change_field == "fence":
        pins["fence"] = change(pins["fence"], fence_epoch=4)
    elif change_field == "manual":
        pins["fence"] = change(pins["fence"], mode="MANUAL")
    elif change_field == "future":
        pins["now"] = NOW
    elif change_field == "overlap":
        obj["confirmation"]["started_at"] = obj["first"]["started_at"]
    elif change_field == "same-pass":
        obj["confirmation"]["snapshot"] = obj["first"]["snapshot"]
    elif change_field == "not-ended":
        obj["first"]["pages"][-1]["exhausted"] = False
    elif change_field == "missing-filter":
        obj["confirmation"]["pages"].pop()
    elif change_field == "same-count-different-room":
        obj["confirmation"]["pages"][0]["room_keys"][0] = "another-room"
    elif change_field == "claims-verified":
        obj["complete"] = True
    raw = (
        json.dumps(obj, indent=2).encode()
        if change_field == "non-canonical"
        else canonical_bytes(obj)
    )
    with pytest.raises(ValueError, match=error):
        reconcile_roster_observation(raw, **pins)


def test_roster_contract_resource_is_the_reviewed_schema():
    root = Path(__file__).resolve().parents[2]
    path = "room-inventory-observation-v1.schema.json"
    packaged = root / "packages/kakao_archive_contracts/eom_kakao_archive_contracts/schemas"
    assert (packaged / path).read_bytes() == (root / "schemas/kakao-archive" / path).read_bytes()
