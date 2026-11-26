"""One private, recoverable NAS view; fixtures never open the mounted NAS."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from io import BytesIO
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock

import pytest
from eom_catalog_contracts.kakao_media import MEDIA_FORMAT_REF
from eom_catalog_contracts.kakao_source import SOURCE_RESOLUTION_REF
from eom_catalog_contracts.kakao_student_archive import (
    KakaoStudentArchiveManifest,
    KakaoStudentArchivePhoto,
    KakaoStudentArchiveRoomPin,
    StudentArchiveView,
)
from eom_catalog_service.kakao_student_archive_plan import plan_student_archive_update
from eom_catalog_service.kakao_student_archive_rows import (
    StudentArchiveRow,
    decode_student_archive_csv,
    encode_student_archive_csv,
    merge_student_archive_rows,
)
from eom_identifiers import sha256_bytes
from eom_orchestrator import kakao_student_archive as archive
from eom_protocol.artifact_members import ArtifactMemberPointer

NAME = "합성 학생 / 확인"
ROOM = "kakaoroom_" + "a" * 32
STUDENT_ID = "kakaostudent_" + "b" * 32
LABEL_ID = "kakaostudentrev_" + "c" * 32
FIRST = b"\x89PNG\r\n\x1a\nfixture-one"
SECOND = b"\x89PNG\r\n\x1a\nfixture-two"


def marker(prefix: str, n: int) -> str:
    return f"{prefix}_{n:032x}"


def row(n: int, body: str = "같은 시간 같은 문장", *, room: str = ROOM) -> StudentArchiveRow:
    return StudentArchiveRow(
        room,
        marker("kakaomessage", n),
        marker("kakaosourcerev", 1),
        n,
        "2026-11-26 07:10:00",
        "합성 발신자",
        "unknown",
        body,
    )


def view(generation: int, *pictures: bytes) -> StudentArchiveView:
    payload, csv_ref = encode_student_archive_csv(tuple(row(i) for i in range(1, generation + 1)))
    photos = []
    for i, data in enumerate(pictures, 10):
        photos.append(
            KakaoStudentArchivePhoto(
                original=ArtifactMemberPointer(
                    artifact_id=marker("artifact", i),
                    artifact_revision_id=marker("rev", i),
                    member_path="original.bin",
                    schema_ref=MEDIA_FORMAT_REF,
                    media_type="image/png",
                    sha256=sha256_bytes(data),
                ),
                byte_count=len(data),
            )
        )
    pin = KakaoStudentArchiveRoomPin(
        source_binding_id=marker("kakaobinding", 1),
        room_id=ROOM,
        source_revision_id=marker("kakaosourcerev", generation),
        source_resource_version=generation,
        source_resolution=ArtifactMemberPointer(
            artifact_id=marker("artifact", generation),
            artifact_revision_id=marker("rev", generation),
            member_path="resolution.json",
            schema_ref=SOURCE_RESOLUTION_REF,
            media_type="application/json",
            sha256=sha256_bytes(f"resolution-{generation}".encode()),
        ),
        mapping_revision_id=marker("kakaomappingrev", 1),
        coverage="PARTIAL",
    )
    return StudentArchiveView(
        KakaoStudentArchiveManifest(
            student_id=STUDENT_ID,
            label_revision_id=LABEL_ID,
            generation=generation,
            updated_at_utc=datetime(2026, 11, 26, tzinfo=UTC) + timedelta(seconds=generation),
            csv=csv_ref,
            rooms=(pin,),
            photos=tuple(sorted(photos, key=lambda item: item.original.sha256)),
        ),
        payload,
    )


@pytest.fixture
def storage(tmp_path):
    contents = {sha256_bytes(data): data for data in (FIRST, SECOND)}
    reads = []

    @contextmanager
    def open_photo(pointer, size):
        reads.append(pointer.sha256)
        data = contents[pointer.sha256]
        assert len(data) == size
        with BytesIO(data) as stream:
            yield stream

    return (
        archive.KakaoStudentArchivePublisher(tmp_path, open_photo),
        reads,
        tmp_path / archive.student_archive_folder(STUDENT_ID, NAME),
    )


def test_manifest_canonical_resource_and_unique_member_contract():
    name = "student-archive-manifest-v1.schema.json"
    packaged = files("eom_catalog_contracts").joinpath("resources", "kakao-archive", name)
    canonical = Path(__file__).resolve().parents[2] / "schemas" / "kakao-archive" / name
    assert packaged.read_bytes() == canonical.read_bytes()
    manifest = view(1, FIRST).manifest
    with pytest.raises(ValueError, match="MEMBERSHIP_INVALID"):
        KakaoStudentArchiveManifest.model_validate(
            manifest.model_dump() | {"photos": manifest.photos * 2}
        )


def test_partial_collection_keeps_prior_rows_and_true_duplicate_messages():
    previous = row(1), row(2)
    next_rows = row(2), row(3)
    merged, complete = merge_student_archive_rows(
        previous, next_rows, room_id=ROOM, complete_source_order=True
    )
    assert not complete and merged == tuple(row(n) for n in (1, 2, 3))
    raw, reference = encode_student_archive_csv(merged)
    assert decode_student_archive_csv(raw, expected=reference) == merged
    assert len({item.message for item in merged}) == 1 and len(merged) == 3
    other_room = marker("kakaoroom", 42)
    with pytest.raises(ValueError, match="SOURCE_SCOPE_MISMATCH"):
        merge_student_archive_rows(
            previous, (row(1, room=other_room),), room_id=ROOM, complete_source_order=False
        )


def test_safe_csv_formula_and_manifest_hash_boundary():
    source = row(1, " =WEBSERVICE(A1)")
    raw, reference = encode_student_archive_csv((source,))
    assert source.message == " =WEBSERVICE(A1)"
    restored = decode_student_archive_csv(raw, expected=reference)
    assert restored[0].message == "' =WEBSERVICE(A1)"
    assert encode_student_archive_csv(restored) == (raw, reference)
    with pytest.raises(ValueError, match="CSV_HASH_MISMATCH"):
        decode_student_archive_csv(raw[:-1], expected=reference)


def test_planner_keeps_photo_provenance_and_refuses_stale_or_cross_student_updates():
    previous, desired = view(1, FIRST), view(2, FIRST, SECOND)
    pin = desired.manifest.rooms[0].model_copy(update={"coverage": "FULL_ACCESSIBLE_HISTORY"})
    update = dict(
        student_id=STUDENT_ID,
        label_revision_id=LABEL_ID,
        room=pin,
        rows=(replace(row(2), last_source_revision_id=pin.source_revision_id),),
        photos=desired.manifest.photos,
        updated_at_utc=desired.manifest.updated_at_utc,
    )
    result = plan_student_archive_update(previous, **update)
    assert result.manifest.generation == 2
    assert result.manifest.rooms[0].coverage == "PARTIAL"
    assert result.manifest.photos == desired.manifest.photos
    assert result.manifest.csv.row_count == 2
    assert plan_student_archive_update(result, **update) is result
    with pytest.raises(ValueError, match="SCOPE_CHANGED"):
        plan_student_archive_update(result, **(update | {"student_id": marker("kakaostudent", 2)}))
    with pytest.raises(ValueError, match="PRECONDITION_FAILED"):
        plan_student_archive_update(
            result, **(update | {"room": previous.manifest.rooms[0], "rows": (row(1),)})
        )


def test_stable_private_folder_and_atomic_photo_append(storage):
    writer, reads, folder = storage
    allowed = Mock()
    assert writer.read_current(STUDENT_ID, NAME, authorize=allowed) is None
    a, b = view(1, FIRST), view(2, FIRST, SECOND)
    writer.publish(a, NAME, authorize=allowed)
    writer.publish(b, NAME, authorize=allowed)
    writer.publish(b, NAME, authorize=allowed)
    assert writer.read_current(STUDENT_ID, NAME, authorize=allowed) == b
    assert (folder / "대화.csv").read_bytes() == b.csv
    assert {item.read_bytes() for item in (folder / "사진").iterdir()} == {FIRST, SECOND}
    assert reads == [sha256_bytes(FIRST), sha256_bytes(SECOND)]
    with pytest.raises(ValueError, match="PRECONDITION_FAILED"):
        writer.publish(a, NAME, authorize=allowed)
    assert writer.read_current(STUDENT_ID, NAME, authorize=allowed) == b
    assert "/" not in folder.name and "\\" not in folder.name
    assert archive.student_archive_folder(marker("kakaostudent", 55), NAME) != folder.name


def test_duplicate_publication_from_two_callers_commits_only_one_photo(storage):
    writer, reads, folder = storage
    desired = view(1, FIRST)
    start = Barrier(2)

    def run():
        start.wait(timeout=5)
        writer.publish(desired, NAME, authorize=lambda: None)

    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = tuple(executor.submit(run) for _ in range(2))
        for completed in pending:
            completed.result(timeout=10)
    assert writer.read_current(STUDENT_ID, NAME, authorize=lambda: None) == desired
    assert reads == [sha256_bytes(FIRST)] and len(list((folder / "사진").iterdir())) == 1


def test_crash_after_csv_swap_replays_exact_generation_without_recopies(storage, monkeypatch):
    writer, reads, folder = storage
    allowed = Mock()
    a, b, c = view(1, FIRST), view(2, FIRST, SECOND), view(3, FIRST, SECOND)
    writer.publish(a, NAME, authorize=allowed)
    original = archive.os.replace

    def interrupt(actual, destination, **kwargs):
        if destination == "manifest.json":
            raise OSError("synthetic interruption before final manifest rename")
        return original(actual, destination, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(archive.os, "replace", interrupt)
        with pytest.raises(OSError, match="synthetic interruption"):
            writer.publish(b, NAME, authorize=allowed)
    assert (folder / "대화.csv").read_bytes() == b.csv
    with pytest.raises(ValueError, match="RECOVERY_REQUIRED"):
        writer.read_current(STUDENT_ID, NAME, authorize=allowed)
    with pytest.raises(ValueError, match="RECOVERY_REQUIRED"):
        writer.publish(c, NAME, authorize=allowed)
    writer.publish(b, NAME, authorize=allowed)
    assert writer.read_current(STUDENT_ID, NAME, authorize=allowed) == b
    assert reads == [sha256_bytes(FIRST), sha256_bytes(SECOND)]


def test_recover_prepared_exact_update_and_preserve_csv_before_swap(storage, monkeypatch):
    writer, reads, folder = storage
    allowed = Mock()
    existing, desired, unrelated = view(1, FIRST), view(2, FIRST, SECOND), view(3, FIRST, SECOND)
    writer.publish(existing, NAME, authorize=allowed)
    original = archive.os.replace

    def interrupt(actual, destination, **kwargs):
        if destination == "대화.csv":
            raise OSError("synthetic interruption before CSV rename")
        return original(actual, destination, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(archive.os, "replace", interrupt)
        with pytest.raises(OSError, match="synthetic interruption"):
            writer.publish(desired, NAME, authorize=allowed)
    assert (folder / "대화.csv").read_bytes() == existing.csv
    keyword = {"label_revision_id": LABEL_ID, "authorize": allowed}
    with pytest.raises(ValueError, match="RECOVERY_SCOPE_MISMATCH"):
        writer.recover_pending(STUDENT_ID, NAME, room=unrelated.manifest.rooms[0], **keyword)
    assert (folder / "대화.csv").read_bytes() == existing.csv
    assert writer.recover_pending(STUDENT_ID, NAME, room=desired.manifest.rooms[0], **keyword)
    assert not writer.recover_pending(STUDENT_ID, NAME, room=desired.manifest.rooms[0], **keyword)
    assert writer.read_current(STUDENT_ID, NAME, authorize=allowed) == desired
    assert reads == [sha256_bytes(FIRST), sha256_bytes(SECOND)]


def test_permission_refusal_and_link_escape_never_touch_outside_student(storage, tmp_path):
    writer, reads, folder = storage
    denied = Mock(side_effect=PermissionError("synthetic access denied"))
    with pytest.raises(PermissionError):
        writer.publish(view(1, FIRST), NAME, authorize=denied)
    assert not folder.exists() and reads == []
    different = tmp_path / "different"
    different.mkdir()
    folder.symlink_to(different, target_is_directory=True)
    with pytest.raises(OSError):
        writer.publish(view(1, FIRST), NAME, authorize=Mock())
    assert list(different.iterdir()) == [] and reads == []


def test_late_revocation_during_photo_copy_leaves_earlier_publication_unchanged(storage):
    writer, reads, folder = storage
    original, desired = view(1, FIRST), view(2, FIRST, SECOND)
    writer.publish(original, NAME, authorize=lambda: None)

    def checked_now():
        if len(reads) == 2:
            raise PermissionError("synthetic late revocation")

    with pytest.raises(PermissionError, match="late revocation"):
        writer.publish(desired, NAME, authorize=checked_now)
    assert writer.read_current(STUDENT_ID, NAME, authorize=lambda: None) == original
    assert {item.read_bytes() for item in (folder / "사진").iterdir()} == {FIRST}
