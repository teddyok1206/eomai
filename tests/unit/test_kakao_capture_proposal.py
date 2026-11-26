"""Existing C1 shapes from synthetic bytes, without a browser or permission grant."""

from dataclasses import replace
from datetime import timedelta

import pytest
from eom_catalog_contracts.kakao_archive import KakaoMessageNormalization, KakaoMessageObservation
from eom_catalog_service.kakao_capture_proposal import (
    OpenRoomDownloadEvidence,
    PartialRoomEvidence,
    build_open_room_proposal,
    build_partial_room_capture,
)
from eom_kakao_archive_contracts.capture import CaptureResult, CaptureRoomReport, CsvMember
from eom_kakao_archive_contracts.manual_observation import ManualDocument
from eom_kakao_archive_contracts.open_room_download import (
    InvalidOpenRoomDownloadReceipt,
    OpenRoomDownloadReceipt,
    OpenRoomDownloadReceiptV2,
    RoomPhotoReceipt,
    SameRoomPhotoReceipt,
    decode_open_room_download,
)
from eom_kakao_archive_contracts.render import canonical_bytes, sha256

from tests.unit.test_kakao_capture_contracts import (
    NOW,
    attachment,
    capability,
    change,
    command,
    inventory,
)
from tests.unit.test_kakao_photo_alignment import OTHER_ROOM, TARGET, document

RAW = (
    b"DATE,USER,MESSAGE\r\n"
    b"2026-11-16 12:00:00,anonymous,same\r\n"
    b"2026-11-16 12:00:00,anonymous,same\r\n"
)


@pytest.mark.parametrize("photo_target", [TARGET, OTHER_ROOM])
def test_same_room_photo_stays_out_of_normalized_rows_even_if_text_touches_it(photo_target):
    cap, rooms = capability(), inventory()
    cmd = command(cap, rooms)
    page = ManualDocument.model_validate(
        document([("text", "first"), ("photo", TARGET), ("text", "last")])
    )
    photo_page = ManualDocument.model_validate(document([("photo", photo_target)]))
    image = b"this layer does not read the photo bytes"
    photo = SameRoomPhotoReceipt(
        relative_path="outputs/photo-1.bin",
        sha256=sha256(image),
        size_bytes=len(image),
        document=photo_page,
    )
    data = "DATE,USER,MESSAGE\n2026-11-16 12:00:00,x,first\n"
    raw = (data + "2026-11-16 12:00:00,x,사진\n2026-11-16 12:00:00,x,last\n").encode()
    evidence = OpenRoomDownloadEvidence(
        raw_csv=CsvMember(
            relative_path="outputs/source.csv", sha256=sha256(raw), size_bytes=len(raw)
        ),
        started_at=NOW,
        ended_at=NOW + timedelta(seconds=2),
        expected_room=("channel1", "room1"),
        csv_document=page,
        same_room_photos=(photo,),
        review_handoff_sha256=sha256(b"handoff"),
        unresolved_visible_bubbles=1,
    )
    output = build_open_room_proposal(
        cmd,
        cap,
        rooms,
        source=raw,
        evidence=evidence,
        read_photo=lambda _: pytest.fail("unbound photo cannot become a C1 attachment"),
    )
    assert not output.report.attachments and output.report.unresolved_attachment_bubbles == 1
    parsed = KakaoMessageNormalization.model_validate_json(output.normalization_bytes)
    assert not any(message.attachments for message in parsed.messages)
    if photo_target == TARGET:
        assert output.photo_review is not None
        assert [(d.reason, d.member.sha256) for d in output.photo_review.downloads] == [
            ("DIRECT_SAME_ROOM", photo.sha256),
        ]
    else:
        assert output.photo_review is None


def test_verified_download_without_unique_csv_row_is_only_a_review_candidate():
    cap, rooms = capability(), inventory()
    page = ManualDocument.model_validate(document([("photo", TARGET)]))
    photo = RoomPhotoReceipt(
        relative_path="outputs/photo-1.bin",
        sha256=sha256(b"x"),
        size_bytes=1,
        target=TARGET,
        document=page,
    )
    evidence = OpenRoomDownloadEvidence(
        raw_csv=CsvMember(
            relative_path="outputs/source.csv", sha256=sha256(RAW), size_bytes=len(RAW)
        ),
        started_at=NOW,
        ended_at=NOW + timedelta(seconds=2),
        expected_room=("channel1", "room1"),
        csv_document=page,
        photos=(photo,),
        review_handoff_sha256=sha256(b"handoff"),
    )
    output = build_open_room_proposal(
        command(cap, rooms),
        cap,
        rooms,
        source=RAW,
        evidence=evidence,
        read_photo=lambda _: pytest.fail("the row position is not known"),
    )
    assert not output.report.attachments and output.report.unresolved_attachment_bubbles == 1
    assert output.photo_review is not None
    assert [(download.reason, download.member) for download in output.photo_review.downloads] == [
        ("ROW_NOT_UNIQUE", photo),
    ]


def test_mixed_download_contract_reads_v1_but_v2_rejects_row_metadata_or_duplicate_paths():
    page = ManualDocument.model_validate(document([("photo", TARGET)]))
    photo = SameRoomPhotoReceipt(
        relative_path="outputs/photo-1.bin", sha256=sha256(b"x"), size_bytes=1, document=page
    )
    common = dict(
        command_sha256=sha256(b"cmd"),
        started_at=NOW,
        ended_at=NOW + timedelta(seconds=2),
        raw_csv=CsvMember(
            relative_path="outputs/source.csv", sha256=sha256(RAW), size_bytes=len(RAW)
        ),
        csv_document=page,
        photos=(),
        unresolved_visible_bubbles=1,
    )
    legacy = OpenRoomDownloadReceipt(**common)
    modern = OpenRoomDownloadReceiptV2(**common, same_room_photos=(photo,))
    assert decode_open_room_download(legacy.encoded()) == legacy
    assert decode_open_room_download(modern.encoded()) == modern
    for invalid in (
        dict(
            modern.model_dump(mode="json"),
            same_room_photos=[
                dict(photo.model_dump(mode="json"), row_ordinal=1),
            ],
        ),
        dict(
            modern.model_dump(mode="json"),
            photos=[
                dict(photo.model_dump(mode="json"), target=TARGET),
            ],
        ),
    ):
        with pytest.raises(InvalidOpenRoomDownloadReceipt):
            decode_open_room_download(canonical_bytes(invalid))


def test_partial_report_derives_duplicate_occurrence_evidence_from_one_input():
    cap, rooms = capability(), inventory()
    cmd = command(cap, rooms)
    photos = (
        attachment(2, row_ordinal=2, association="SEQUENCE_INFERRED"),
        attachment(1, association="SEQUENCE_INFERRED"),
    )
    evidence = PartialRoomEvidence(NOW, NOW + timedelta(seconds=2), attachments=photos)
    output = build_partial_room_capture(cmd, cap, rooms, source=RAW, evidence=evidence)
    assert output == build_partial_room_capture(cmd, cap, rooms, source=RAW, evidence=evidence)
    parsed = KakaoMessageNormalization.model_validate_json(output.normalization_bytes)
    report, result = (
        CaptureRoomReport.model_validate_json(output.report_bytes),
        CaptureResult.model_validate_json(output.result_bytes),
    )
    assert result.report is not None and result.report.sha256 == sha256(output.report_bytes)
    assert report.normalization.sha256 == sha256(output.normalization_bytes)
    assert report.raw_csv.sha256 == sha256(RAW)
    assert result.status == "PARTIAL" and not report.room_complete
    assert report.csv_rows == report.unknown_sender_rows == 2 and report.source_order == "unknown"
    assert not report.attachment_inventory_complete
    assert parsed.messages[0].text == parsed.messages[1].text == "same"
    assert [a.attachment_id for a in report.attachments] == [
        message.attachments[0].attachment_id for message in parsed.messages
    ]
    assert all(
        message.role == "unknown" and message.sent_at_utc is None for message in parsed.messages
    )


def test_explicit_known_direction_and_time_need_capability_and_keep_unknown_rows():
    cap, rooms = capability(), inventory()
    row = KakaoMessageObservation(row_ordinal=1, role="student", role_evidence_id="synthetic-dom")
    evidence = PartialRoomEvidence(
        NOW,
        NOW + timedelta(seconds=2),
        order="ascending",
        timezone="Asia/Seoul",
        direction="dom_verified",
        messages=(row,),
        unresolved_attachment_bubbles=1,
    )
    output = build_partial_room_capture(
        command(cap, rooms), cap, rooms, source=RAW, evidence=evidence
    )
    assert output.report.unknown_sender_rows == output.report.unresolved_attachment_bubbles == 1
    assert output.report.first_source_at_utc == output.report.last_source_at_utc
    weaker = change(cap, direction_evidence="unknown")
    with pytest.raises(ValueError, match="CAPABILITY_ESCALATION"):
        build_partial_room_capture(
            command(weaker, rooms), weaker, rooms, source=RAW, evidence=evidence
        )


def test_inconsistent_inventory_or_source_observations_are_rejected():
    cap, rooms = capability(), inventory()
    cmd = command(cap, rooms)
    evidence = PartialRoomEvidence(NOW, NOW + timedelta(seconds=2))
    with pytest.raises(ValueError, match="MANIFEST_HASH_MISMATCH"):
        build_partial_room_capture(
            cmd,
            cap,
            change(rooms, reconciliation_pass_at=NOW + timedelta(minutes=5)),
            source=RAW,
            evidence=evidence,
        )
    with pytest.raises(ValueError, match="ROW_EVIDENCE_OUT_OF_RANGE"):
        build_partial_room_capture(
            cmd,
            cap,
            rooms,
            source=RAW,
            evidence=replace(evidence, attachments=(attachment(row_ordinal=3),)),
        )
    with pytest.raises(ValueError, match="OBSERVATION_UNSUPPORTED"):
        build_partial_room_capture(
            cmd,
            cap,
            rooms,
            source=RAW,
            evidence=replace(
                evidence,
                messages=(KakaoMessageObservation(row_ordinal=1, source_message_id="fake"),),
            ),
        )


def test_aligned_unsupported_media_remains_an_unavailable_occurrence():
    raw = (
        RAW.splitlines()[0]
        + b"\n"
        + """2026-11-16 12:00:00,anonymous,first
2026-11-16 12:00:00,anonymous,사진
2026-11-16 12:00:00,anonymous,last
""".encode()
    )
    page = ManualDocument.model_validate(
        document([("text", "first"), ("photo", TARGET), ("text", "last")])
    )
    invalid_image = b"<!doctype html><title>Not an image</title>"
    photo = RoomPhotoReceipt(
        relative_path="outputs/photo-1.bin",
        sha256=sha256(invalid_image),
        size_bytes=len(invalid_image),
        target=TARGET,
        document=page,
    )
    evidence = OpenRoomDownloadEvidence(
        raw_csv=CsvMember(
            relative_path="outputs/source.csv", sha256=sha256(raw), size_bytes=len(raw)
        ),
        started_at=NOW,
        ended_at=NOW + timedelta(seconds=2),
        expected_room=("channel1", "room1"),
        csv_document=page,
        photos=(photo,),
    )
    cap, rooms = capability(), inventory()
    cmd = command(cap, rooms)

    def assemble(download, read=lambda _: invalid_image):
        return build_open_room_proposal(
            cmd, cap, rooms, source=raw, evidence=download, read_photo=read
        )

    output = assemble(evidence)
    assert output.result.status == "PARTIAL" and output.report.raw_csv == evidence.raw_csv
    assert len(output.report.attachments) == output.report.attachment_bubbles_observed == 1
    assert output.report.unresolved_attachment_bubbles == 0
    unavailable = output.report.attachments[0]
    assert unavailable.row_ordinal == 2 and unavailable.association == "SEQUENCE_INFERRED"
    assert (
        unavailable.availability == "failed" and unavailable.failure_reason == "UNSUPPORTED_MEDIA"
    )
    assert unavailable.member is None and unavailable.width_px is None
    parsed = KakaoMessageNormalization.model_validate_json(output.normalization_bytes)
    assert parsed.messages[1].attachments[0].availability == "failed"
    altered = photo.model_copy(update={"sha256": sha256(b"tampered")})
    with pytest.raises(ValueError, match="CAPTURE_DOWNLOAD_MISMATCH"):
        assemble(replace(evidence, photos=(altered,)))

    def unreadable(_):
        raise OSError("READ_UNAVAILABLE")

    with pytest.raises(OSError, match="READ_UNAVAILABLE"):
        assemble(evidence, read=unreadable)
