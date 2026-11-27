"""Private command containment and durable replay without a provider or production profile."""

import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from eom_catalog_contracts.kakao_supervised import KakaoSupervisedReply, KakaoSupervisedRequest
from eom_kakao_archive_collector.manual_capture_files import create_capture_directory
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.manual_download import (
    ManualDownloadMember,
    ManualDownloadResult,
    ManualDownloadStart,
)
from eom_kakao_archive_contracts.manual_observation import (
    ManualDownloadTarget,
    ManualPageObservation,
)
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.supervised_room import (
    SupervisedRoomResult,
    SupervisedRoomStart,
    SupervisedRoomStop,
)
from eom_kakao_archive_contracts.supervised_source_evidence import (
    SOURCE_EVIDENCE_SUFFIX,
    SupervisedRetainedDownload,
    SupervisedRetainedPhoto,
    SupervisedSourceEvidence,
)
from eom_kakao_archive_contracts.supervised_view import KakaoSupervisedView, StartSupervisedRoom
from eom_orchestrator import kakao_browser_runtime as browser
from eom_orchestrator import kakao_supervised_control as control
from eom_orchestrator.kakao_download_inputs import (
    list_kakao_download_ids,
    read_kakao_download_metadata,
)
from jsonschema.exceptions import ValidationError as JsonSchemaError

from tests.unit.kakao_manual_fixtures import BINDING, IDENTITY, KEY, LEASE
from tests.unit.test_kakao_open_room_capture import FIRST, document

ROOM = "kakaoroom_" + "7" * 32
OP = "kakaosupervised_" + "8" * 32


@pytest.mark.parametrize(
    "name",
    [
        "supervised-room-v1.schema.json",
        "supervised-room-v2.schema.json",
        "supervised-source-evidence-v1.schema.json",
    ],
)
def test_supervised_worker_schema_in_wheel_matches_canonical_source(name):
    root = Path(__file__).resolve().parents[2]
    packaged = files("eom_kakao_archive_contracts").joinpath("schemas", name)
    assert packaged.read_bytes() == (root / "schemas/kakao-archive" / name).read_bytes()


def command(**changes):
    now = datetime.now(UTC)
    return SupervisedRoomStart.model_validate(
        dict(
            operation_id=OP,
            lease_id=LEASE,
            room_id=ROOM,
            source_binding_id=BINDING,
            binding_version=1,
            slot=1,
            space_key="space",
            channel_key="channel",
            room_key="room",
            fence=ProfileFence(
                schema_version="kakao-profile-fence/1.0",
                profile_id="kakaoprofile_" + "a" * 32,
                browser_run_id="kakaobrowserrun_" + "b" * 32,
                fence_epoch=1,
                mode="MANUAL",
            ),
            created_at=now,
            expires_at=now + timedelta(seconds=25),
        )
        | changes
    )


def terminal(start, *, control_restored=True):
    return SupervisedRoomResult(
        operation_id=start.operation_id,
        command_sha256=start.digest,
        finished_at=datetime.now(UTC),
        state="STOPPED",
        control_restored=control_restored,
        csv_capture_id=None,
        photo_capture_ids=(),
        unresolved_photo_count=0,
        reason="STOP_REQUESTED",
    )


def test_worker_wire_accepts_only_exact_intent_and_no_arbitrary_input():
    start = command()
    assert SupervisedRoomStart.decode(start.encoded()).verify_fence(start.fence, 1) == start
    stop = SupervisedRoomStop(operation_id=OP, command_sha256=start.digest)
    assert SupervisedRoomStop.decode(stop.encoded()).verify_command(start) == stop
    assert terminal(start).verify_command(start).state == "STOPPED"
    with pytest.raises(ValueError, match="FENCE_MISMATCH"):
        start.verify_fence(start.fence.model_copy(update={"fence_epoch": 2}), 1)
    with pytest.raises(ValueError, match="COMMAND_MISMATCH"):
        stop.verify_command(command(operation_id="kakaosupervised_" + "c" * 32))
    with pytest.raises(ValueError):
        SupervisedRoomStart.decode(start.encoded() + b"\n")
    with pytest.raises(ValueError):
        command(url="https://example.invalid/", action="SEND_MESSAGE", selector="button")
    with pytest.raises(ValueError):
        command(expires_at=start.created_at + timedelta(minutes=5))
    with pytest.raises(ValueError):
        command(fence=start.fence.model_copy(update={"mode": "AUTO"}))


def test_catalog_projection_rejects_wrong_scope_and_approval_shortcut():
    incoming = KakaoSupervisedRequest.model_validate(
        IDENTITY
        | dict(
            lease_id=LEASE,
            command=StartSupervisedRoom(room_id=ROOM, expected_binding_version=1),
            idempotency_key=KEY,
        )
    )
    output = KakaoSupervisedReply(
        request_id=incoming.request_id,
        status="OK",
        result=KakaoSupervisedView(lease_id=LEASE, room_id=ROOM, operation_id=OP, state="ACTIVE"),
    )
    assert output.verify_request(incoming) is output
    with pytest.raises(ValueError, match="VIEW_INVALID"):
        output.verify_request(
            incoming.model_copy(update={"lease_id": "kakaoremotelease_" + "c" * 32})
        )
    with pytest.raises((ValueError, JsonSchemaError)):
        KakaoSupervisedRequest.model_validate(
            incoming.model_dump(mode="json") | {"idempotency_key": None}
        )
    with pytest.raises(ValueError, match="VIEW_INVALID"):
        KakaoSupervisedView(lease_id=LEASE, room_id=ROOM, operation_id=OP, state="FILES_RECEIVED")


@pytest.fixture
def transport(monkeypatch):
    uid = os.getuid()
    if uid == 0:
        pytest.skip("browser control lock deliberately rejects a root operator")
    identity = SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=uid))
    with tempfile.TemporaryDirectory(
        prefix="kakao-read-control-", dir=Path.home() / ".cache"
    ) as name:
        root = Path(name)
        (root / "downloads").mkdir(mode=0o750)
        lock = root / "control.lock"
        lock.touch(mode=0o600)
        monkeypatch.setattr(browser, "CONTROL_LOCK", lock)
        monkeypatch.setattr(control, "REQUEST", root / "request.json")
        monkeypatch.setattr(control, "DOWNLOADS", root / "downloads")
        monkeypatch.setattr(browser, "pwd", identity)
        monkeypatch.setattr(control, "pwd", identity)
        monkeypatch.setattr(browser, "_show", lambda: {})
        monkeypatch.setattr(browser.FixedKakaoBrowserRuntime, "_installed", lambda self: None)
        monkeypatch.setattr(browser.FixedKakaoBrowserRuntime, "_request", lambda self, fence: "")
        monkeypatch.setattr(browser.FixedKakaoBrowserRuntime, "_running", lambda *args: None)
        yield control.FixedKakaoSupervisedControl(browser.FixedKakaoBrowserRuntime("", ""))


def test_concurrent_admission_same_key_recovery_and_stop_are_write_once(transport):
    start = command()
    entered, release = Event(), Event()

    def check():
        entered.set()
        assert release.wait(4)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(transport.start, start, assert_current=check)
        assert entered.wait(3)
        try:
            with pytest.raises(browser.KakaoBrowserRuntimeError, match="CONTROL_BUSY"):
                transport.start(start, assert_current=lambda: None)
        finally:
            release.set()
        accepted = first.result(timeout=4)
    check_now = lambda: None  # noqa: E731
    assert transport.start(start, assert_current=check_now) == accepted
    assert transport.observations(start.fence) == (accepted,)
    with pytest.raises(control.SupervisedControlError, match="IDEMPOTENCY_CONFLICT"):
        transport.start(command(binding_version=2), assert_current=check_now)
    alternate = command(operation_id="kakaosupervised_" + "9" * 32)
    with pytest.raises(control.SupervisedControlError, match="SUPERVISED_BUSY"):
        transport.start(alternate, assert_current=check_now)
    stopping = transport.stop(start, assert_current=check_now)
    assert stopping.stopping and stopping.result is None
    assert transport.stop(start, assert_current=check_now) == stopping
    results = transport.downloads / start.fence.browser_run_id
    results.mkdir(parents=True, mode=0o750)
    path = results / (start.file_key + ".result.json")
    path.write_bytes(terminal(start).encoded())
    path.chmod(0o640)
    assert transport.start(start, assert_current=check_now).result == terminal_from_file(path)
    assert transport.start(alternate, assert_current=check_now).start.slot == 2
    assert (
        transport.observations(
            start.fence.model_copy(update={"browser_run_id": "kakaobrowserrun_" + "c" * 32})
        )
        == ()
    )


def terminal_from_file(path):
    return SupervisedRoomResult.decode(path.read_bytes())


def test_new_sequence_keeps_legacy_bytes_and_recovers_an_interrupted_lookup(transport, monkeypatch):
    start = command()
    results = transport.downloads / start.fence.browser_run_id
    results.mkdir(parents=True, mode=0o750)
    intents = []
    published = transport._publish
    check = lambda: None  # noqa: E731

    def finish(row):
        result = terminal(row)
        path = results / (row.file_key + ".result.json")
        path.write_bytes(result.encoded())
        path.chmod(0o640)

    for slot in range(1, 6):
        intent = command(operation_id="kakaosupervised_" + f"{slot:032x}")
        exact = intent.at_slot(slot)
        intents.append(exact)
        if slot == 5:
            with monkeypatch.context() as fault:

                def interrupted_index(name, raw):
                    if name.endswith(".index.json"):
                        raise OSError("interrupted after canonical publish")
                    published(name, raw)

                fault.setattr(transport, "_publish", interrupted_index)
                with pytest.raises(OSError, match="interrupted"):
                    transport.start(intent, assert_current=check)
        else:
            assert transport.start(intent, assert_current=check).start == exact
            assert exact.schema_version == "kakao-supervised-room-start/1.0"
        assert transport.find_operation(intent.fence, intent.operation_id).start == exact
        assert transport.start(intent, assert_current=check).start == exact
        finish(exact)

    fifth = intents[-1]
    assert fifth.schema_version == "kakao-supervised-room-start/2.0"
    with pytest.raises(ValueError):
        SupervisedRoomStart.model_validate(
            fifth.model_dump() | {"schema_version": intents[0].schema_version}
        )
    index = transport._index_path(fifth.fence, fifth.operation_id)
    assert not index.exists()
    sixth = transport.start(
        command(operation_id="kakaosupervised_" + "6" * 32, room_id="kakaoroom_" + "1" * 32),
        assert_current=check,
    )
    assert sixth.start.slot == 6 and index.is_file()
    assert (
        transport.latest_for_room(fifth.fence, lease=LEASE, binding=BINDING, room=ROOM).start
        == fifth
    )
    assert tuple(row.start for row in transport.observations(fifth.fence)) == (
        *intents,
        sixth.start,
    )
    assert transport.find_operation(fifth.fence, fifth.operation_id).result.control_restored
    for intent in intents:
        assert (
            transport.control / (intent.file_key + ".start.json")
        ).read_bytes() == intent.encoded()
    index.write_bytes(index.read_bytes().replace(fifth.digest.encode(), sha256(b"other").encode()))
    with pytest.raises(ValueError, match="COMMAND_MISMATCH"):
        transport.find_operation(fifth.fence, fifth.operation_id)


def test_revocation_during_start_or_unverified_handback_does_not_publish(transport):
    start = command()

    def revoked():
        raise PermissionError("revoked")

    with pytest.raises(PermissionError):
        transport.start(start, assert_current=revoked)
    assert not transport.observations(start.fence)
    transport.start(start, assert_current=lambda: None)
    results = transport.downloads / start.fence.browser_run_id
    results.mkdir(parents=True, mode=0o750)
    path = results / (start.file_key + ".result.json")
    path.write_bytes(terminal(start, control_restored=False).encoded())
    path.chmod(0o640)
    with pytest.raises(control.SupervisedControlError, match="SUPERVISED_BUSY"):
        transport.start(
            command(operation_id="kakaosupervised_" + "0" * 32), assert_current=lambda: None
        )


def test_interrupted_unpublished_command_does_not_become_a_claim(transport):
    start = command()
    final = transport.control / (start.file_key + ".start.json")
    pending = final.with_name(final.name + ".next")
    pending.write_bytes(b"incomplete temporary write")
    pending.chmod(0o640)
    assert transport.observations(start.fence) == ()
    assert transport.start(start, assert_current=lambda: None).start == start
    assert final.read_bytes() == start.encoded()
    assert not pending.exists()


@pytest.mark.parametrize(
    "fault", [None, "OTHER_ROOM", "OTHER_PAGE", "WRONG_RUN", "BAD_HASH", "OUT_OF_ORDER"]
)
def test_retained_group_matches_exact_closed_run_room_and_receipts(transport, fault):
    now = datetime.now(UTC)
    start = command(created_at=now - timedelta(seconds=20), expires_at=now + timedelta(seconds=10))
    observed = transport.start(start, assert_current=lambda: None)
    earlier = start.created_at
    root = transport.downloads
    root.chmod(0o2750)
    run = root / start.fence.browser_run_id
    run.mkdir()
    run.chmod(0o750)

    def put(path, raw):
        path.write_bytes(raw)
        path.chmod(0o640)

    put(run / "run.json", canonical_bytes(start.fence.model_dump(mode="json")))

    def transferred(index, *, csv=False):
        identity = dict(
            capture_id="kakaodownload_" + str(index) * 32,
            page_instance_id="kakaopage_"
            + ("e" if not csv and fault == "OTHER_PAGE" else "f") * 32,
            profile_id=start.fence.profile_id,
            browser_run_id=(
                "kakaobrowserrun_" + "0" * 32
                if not csv and fault == "WRONG_RUN"
                else start.fence.browser_run_id
            ),
            fence_epoch=start.fence.fence_epoch,
        )
        instant = earlier + timedelta(seconds=1 if fault == "OUT_OF_ORDER" else index * 4)
        sent = ManualDownloadStart(**identity, started_at=instant)
        received = ManualDownloadResult.model_validate(
            sent.model_dump(mode="json")
            | {
                "phase": "RECEIVED",
                "completed_at": instant + timedelta(seconds=2),
                "suggested_filename": "same.synthetic",
                "member": ManualDownloadMember(size_bytes=10, sha256=sha256(b"same bytes")),
                "error_code": None,
            }
        )
        photo_path = (
            FIRST.replace("/room/", "/other/") if not csv and fault == "OTHER_ROOM" else FIRST
        )
        seen = ManualPageObservation(
            **identity,
            observed_at=instant + timedelta(seconds=1),
            status="OBSERVED",
            target=ManualDownloadTarget(kind="BLOB" if csv else "UNAVAILABLE", path=None),
            document=document([(photo_path, False)]).model_copy(
                update={"path": start.channel_path}
            ),
            error_code=None,
        )
        folder = run / received.capture_id
        create_capture_directory(folder)
        put(folder / "started.json", canonical_bytes(sent.model_dump(mode="json")))
        result_bytes = canonical_bytes(received.model_dump(mode="json"))
        observation_bytes = canonical_bytes(seen.model_dump(mode="json", by_alias=True))
        put(folder / "result.json", result_bytes)
        put(folder / "page-observation.json", observation_bytes)
        # Metadata admission must never need these payload files yet.
        return SupervisedRetainedDownload(
            capture_id=received.capture_id,
            receipt_sha256=sha256(result_bytes),
            observation_sha256=(
                sha256(b"incorrect")
                if not csv and fault == "BAD_HASH"
                else sha256(observation_bytes)
            ),
        )

    csv, photo = transferred(1, csv=True), transferred(2)
    result = SupervisedRoomResult.model_validate(
        terminal(start).model_dump()
        | {"csv_capture_id": csv.capture_id, "unresolved_photo_count": 1}
    )
    pinned = SupervisedSourceEvidence(
        operation_id=OP,
        command_sha256=start.digest,
        result_sha256=sha256(result.encoded()),
        csv=csv,
        photos=(SupervisedRetainedPhoto(transfer=photo, scope="ROOM_ONLY"),),
    )
    put(run / (start.file_key + SOURCE_EVIDENCE_SUFFIX), pinned.encoded())
    identity_args = {"root": root, "worker_uid": os.getuid(), "control_gid": run.stat().st_gid}

    def metadata(fence, capture):
        return read_kakao_download_metadata(fence=fence, capture_id=capture, **identity_args)

    assert transport.read_retained_evidence(observed, read_metadata=metadata) is None
    put(run / (start.file_key + ".result.json"), result.encoded())
    (observed,) = transport.observations(start.fence)
    assert observed.result == result and result.state == "STOPPED"
    assert list_kakao_download_ids(fence=start.fence, **identity_args) == (
        (csv.capture_id, photo.capture_id),
        False,
    )
    if fault:
        with pytest.raises(ValueError, match=r"SOURCE_EVIDENCE_INVALID|DOWNLOAD_FENCE_STALE"):
            transport.read_retained_evidence(observed, read_metadata=metadata)
    else:
        assert transport.read_retained_evidence(observed, read_metadata=metadata) == pinned
        assert transport.read_retained_evidence(observed, read_metadata=metadata) == pinned
        invalid = pinned.model_copy(update={"result_sha256": sha256(b"other terminal")})
        with pytest.raises(ValueError, match="SOURCE_EVIDENCE_INVALID"):
            invalid.verify_transfer_group(start, result)
