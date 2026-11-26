"""Build a deterministic successor view from a verified source and prior publication."""

from datetime import datetime

from eom_catalog_contracts.kakao_student_archive import (
    KakaoStudentArchiveManifest,
    KakaoStudentArchivePhoto,
    KakaoStudentArchiveRoomPin,
    StudentArchiveView,
)

from .kakao_student_archive_rows import (
    StudentArchiveRow,
    decode_student_archive_csv,
    encode_student_archive_csv,
    merge_student_archive_rows,
)


def plan_student_archive_update(
    previous: StudentArchiveView | None,
    *,
    student_id: str,
    label_revision_id: str,
    room: KakaoStudentArchiveRoomPin,
    rows: tuple[StudentArchiveRow, ...],
    photos: tuple[KakaoStudentArchivePhoto, ...],
    updated_at_utc: datetime,
) -> StudentArchiveView:
    """Operate on a source scope already resolved and authorized by the application owner.

    A content hash de-duplicates physical copies, never message or photo occurrences.
    This view is not a report input or a new authority to open any of its pointers.
    """
    if any(
        row.room_id != room.room_id or row.last_source_revision_id != room.source_revision_id
        for row in rows
    ):
        raise ValueError("KAKAO_STUDENT_ARCHIVE_SOURCE_SCOPE_MISMATCH")

    generation = 1
    room_pins: dict[str, KakaoStudentArchiveRoomPin] = {}
    known_photos: dict[str, KakaoStudentArchivePhoto] = {}
    previous_rows: tuple[StudentArchiveRow, ...] = ()
    if previous is not None:
        manifest = previous.manifest
        if (manifest.student_id, manifest.label_revision_id) != (student_id, label_revision_id):
            raise ValueError("KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED")
        generation = manifest.generation + 1
        room_pins = {entry.room_id: entry for entry in manifest.rooms}
        old = room_pins.get(room.room_id)
        if old is not None:
            if old.source_binding_id != room.source_binding_id:
                raise ValueError("KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED")
            if old.source_resource_version == room.source_resource_version and (
                old.source_revision_id,
                old.source_resolution,
                old.mapping_revision_id,
            ) == (room.source_revision_id, room.source_resolution, room.mapping_revision_id):
                # Its coverage may have been downgraded when the view preserved
                # older rows. Replay never promotes it or appends new raw media.
                return previous
            if (
                room.source_resource_version <= old.source_resource_version
                or room.source_revision_id == old.source_revision_id
            ):
                raise ValueError("KAKAO_STUDENT_ARCHIVE_PRECONDITION_FAILED")
        known_photos = {photo.original.sha256: photo for photo in manifest.photos}
        previous_rows = decode_student_archive_csv(previous.csv, expected=manifest.csv)

    merged, complete = merge_student_archive_rows(
        previous_rows,
        rows,
        room_id=room.room_id,
        complete_source_order=room.coverage == "FULL_ACCESSIBLE_HISTORY",
    )
    if room.coverage == "FULL_ACCESSIBLE_HISTORY" and not complete:
        room = KakaoStudentArchiveRoomPin.model_validate(
            room.model_dump() | {"coverage": "PARTIAL"}
        )
    room_pins[room.room_id] = room
    for item in photos:
        recorded = known_photos.setdefault(item.original.sha256, item)
        if (recorded.byte_count, recorded.original.media_type) != (
            item.byte_count,
            item.original.media_type,
        ):
            raise ValueError("KAKAO_STUDENT_ARCHIVE_PHOTO_POINTER_INVALID")
    csv, reference = encode_student_archive_csv(merged)
    return StudentArchiveView(
        KakaoStudentArchiveManifest(
            student_id=student_id,
            label_revision_id=label_revision_id,
            generation=generation,
            updated_at_utc=updated_at_utc,
            csv=reference,
            rooms=tuple(room_pins[key] for key in sorted(room_pins)),
            photos=tuple(known_photos[key] for key in sorted(known_photos)),
        ),
        csv,
    )
