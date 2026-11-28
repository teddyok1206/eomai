"""A proposed alias cannot become an approved link or impersonate another source."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from eom_catalog_contracts.kakao_archive import KakaoMessageNormalization, KakaoNormalizedMessage
from eom_catalog_contracts.kakao_capture_review_photos import KakaoCaptureReviewPhoto
from eom_catalog_contracts.kakao_media import MEDIA_BLOB_REF, MEDIA_FORMAT_REF
from eom_catalog_contracts.kakao_report_evidence import (
    REPORT_EVIDENCE_REF,
    REPORT_INPUT_REF,
    KakaoReportEvidenceIndex,
    ReportMessageReference,
    ReportPhotoReference,
    report_evidence_sha256,
)
from eom_catalog_contracts.kakao_report_requests import (
    KakaoReportSourcePin,
    KakaoReportStudentSources,
)
from eom_catalog_contracts.kakao_report_review import KakaoReportGroupReview
from eom_catalog_contracts.kakao_report_review_receipt import KakaoReportReviewReceipt
from eom_catalog_contracts.kakao_snapshot import KakaoRoomSnapshot
from eom_catalog_contracts.kakao_source import (
    SUPERVISED_SOURCE_RESOLUTION_REF,
    KakaoSourceRow,
    KakaoSupervisedSourceAdmission,
    KakaoSupervisedSourceResolution,
)
from eom_catalog_contracts.kakao_supervised_source import (
    SUPERVISED_PROOF_MEMBER,
    SUPERVISED_PROOF_REF,
    KakaoSupervisedSourceProof,
)
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_report_batch_execution import OpenedKakaoReportDraft
from eom_catalog_service.kakao_report_input_store import StoredKakaoReportInput
from eom_catalog_service.kakao_report_review_evidence import (
    make_review_receipt,
    resolve_review_receipt_rows,
)
from eom_catalog_service.kakao_report_review_selection import select_reviewed_report_group
from eom_catalog_service.kakao_source_service import (
    AcceptedKakaoArchiveMaterial,
    AcceptedKakaoCapturePhotoReview,
    AcceptedKakaoSource,
)
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.report_coupling import (
    KakaoReportCouplingInput,
    KakaoReportCouplingResult,
    KakaoReportPeriod,
    validate_coupling_result,
)
from eom_workflow.kakao_report_request import REPORT_RESULT_MEMBER, REPORT_RESULT_REF

from tests.unit.test_kakao_report_workflow_contracts import ident, member


@pytest.fixture
def selection_case():
    period = KakaoReportPeriod(start_date=date(2026, 11, 24), end_date_inclusive=date(2026, 11, 27))
    sources = tuple(
        KakaoReportSourcePin(
            room_id=ident("kakaoroom", digit),
            mapping_revision_id=ident("kakaomappingrev", digit),
            source_revision_id=ident("kakaosourcerev", digit),
            resource_version=1,
            resolution=member("resolution.json", SUPERVISED_SOURCE_RESOLUTION_REF, digit=digit),
        )
        for digit in "12"
    )
    selection = KakaoReportStudentSources(
        source_binding_id=ident("kakaobinding"),
        student_id=ident("kakaostudent"),
        display_revision_id=ident("kakaostudentrev"),
        period=period,
        sources=sources,
        limit_exceeded=False,
    )
    messages = tuple(
        ReportMessageReference(
            key=f"M{number:04d}",
            source_revision_id=sources[number >= 4].source_revision_id,
            row_ordinal=number,
            occurrence_id=ident("kakaomessage", str(number)),
        )
        for number in range(1, 5)
    )
    photos = tuple(
        ReportPhotoReference(
            key=key,
            source_revision_id=sources[other].source_revision_id,
            original=member("original.png", MEDIA_FORMAT_REF, mime="image/png", digit=digit),
            media_receipt=member("media.json", MEDIA_BLOB_REF, digit=digit),
            byte_count=95,
            attachment_revision_id=ident("kakaoattachmentrev", digit) if direct else None,
            review_evidence=None
            if direct
            else member(SUPERVISED_PROOF_MEMBER, SUPERVISED_PROOF_REF),
            review_ordinal=None if direct else int(digit) - 3,
        )
        for key, digit, direct, other in (
            ("P0001", "3", True, False),
            ("P0002", "4", False, False),
            ("P0003", "5", False, True),
            (None, "6", False, False),
        )
    )
    work = KakaoReportCouplingInput.model_validate(
        {
            "period": period.model_dump(mode="json"),
            "evidence_sha256": report_evidence_sha256(
                selection, messages, photos[:3], photos[3:], True
            ),
            "windows": [
                {"key": key, "order_evidence": "CSV_LOCAL_UNVERIFIED", "boundary_limited": True}
                for key in ("W01", "W02")
            ],
            "messages": [
                {
                    "key": ref.key,
                    "window_key": "W01" if i < 3 else "W02",
                    "speaker_key": f"S{i + 1:04d}",
                    "known_role": role,
                    "text": "fixture message",
                    "local_date": day,
                    "time_basis": "CSV_LOCAL_UNVERIFIED",
                    "kind": "TEXT",
                }
                for i, (ref, role, day) in enumerate(
                    zip(
                        messages,
                        ("unknown", "staff", "unknown", "student"),
                        ("2026-11-24", "2026-11-25", "2026-11-28", "2026-11-26"),
                        strict=True,
                    )
                )
            ],
            "photos": [
                {"key": "P0001", "window_key": "W01", "existing_message_key": "M0002"},
                {"key": "P0002", "window_key": "W01", "existing_message_key": None},
                {"key": "P0003", "window_key": "W02", "existing_message_key": None},
            ],
        }
    )
    digest = sha256_bytes(work.encoded())
    index = KakaoReportEvidenceIndex(
        child_id=ident("kakaoreportchild"),
        selection=selection,
        input_sha256=digest,
        messages=messages,
        photos=photos[:3],
        unplaced_photos=photos[3:],
        media_incomplete=True,
    )
    result = KakaoReportCouplingResult.model_validate(
        {
            "input_sha256": digest,
            "groups": [
                {"student_message_keys": ["M0001"], "reply_message_keys": ["M0002", "M0003"]},
                {"student_message_keys": ["M0004"], "reply_message_keys": []},
            ],
            "photo_candidates": [
                {"photo_key": "P0002", "message_key": "M0002", "reason": "VISIBLE_CONTENT"}
            ],
        }
    )
    opened = OpenedKakaoReportDraft(
        StoredKakaoReportInput(
            member("report-index.json", REPORT_EVIDENCE_REF),
            member("report-input.json", REPORT_INPUT_REF, digest=digest),
            index,
            index.verify_input(work.encoded()),
            len(work.encoded()),
            (),
        ),
        member(REPORT_RESULT_MEMBER, REPORT_RESULT_REF, digit="7"),
        validate_coupling_result(work, result),
        "Synthetic learner",
    )
    review = {
        "source_binding_id": selection.source_binding_id,
        "batch_id": ident("kakaoreportbatch"),
        "child_id": index.child_id,
        "expected_result_sha256": opened.result.sha256,
        "group_ordinal": 1,
        "student_message_keys": ["M0001"],
        "reply_message_keys": ["M0002"],
        "confirmed_photos": [],
    }
    return opened, review


def test_only_explicit_confirmation_attaches_unlinked_photo(selection_case):
    opened, review = selection_case
    automatic = select_reviewed_report_group(
        KakaoReportGroupReview.model_validate(review), opened=opened, batch_id=review["batch_id"]
    )
    assert [(photo.reference.key, photo.relation) for photo in automatic.photos] == [
        ("P0001", "SOURCE")
    ]
    revised = KakaoReportGroupReview.model_validate(
        review | {"confirmed_photos": [{"photo_key": "P0002", "message_key": "M0001"}]}
    )
    approved = select_reviewed_report_group(revised, opened=opened, batch_id=review["batch_id"])
    assert approved.source == opened.prepared.index.selection.sources[0]
    assert approved.student[0].reference == opened.prepared.index.messages[0]
    assert approved.local_date == date(2026, 11, 24)
    assert approved.time_basis == "CSV_LOCAL_UNVERIFIED"
    assert approved.photos[1].reference == opened.prepared.index.photos[1]
    assert approved.photos[1].message == approved.student[0].reference
    assert approved.photos[1].relation == "MANUAL_CONFIRMED"


@pytest.mark.parametrize(
    "updates",
    [
        {"group_ordinal": 3},
        {"student_message_keys": ["M0004"], "reply_message_keys": []},
        {"student_message_keys": ["M0002"], "reply_message_keys": []},
        {"student_message_keys": ["M0003"], "reply_message_keys": []},
        {"reply_message_keys": ["M0003", "M0002"]},
        {"confirmed_photos": [{"photo_key": "P0001", "message_key": "M0001"}]},
        {"confirmed_photos": [{"photo_key": "P0003", "message_key": "M0001"}]},
        {"confirmed_photos": [{"photo_key": "P0009", "message_key": "M0002"}]},
    ],
)
def test_refuses_unsupported_selection(selection_case, updates):
    opened, review = selection_case
    command = KakaoReportGroupReview.model_validate(review | updates)
    with pytest.raises(KakaoArchiveError, match="REVIEW_SELECTION_INVALID"):
        select_reviewed_report_group(command, opened=opened, batch_id=review["batch_id"])


def test_result_and_batch_pins_required_even_if_aliases_look_identical(selection_case):
    opened, review = selection_case
    command = KakaoReportGroupReview.model_validate(review)
    changed = replace(
        opened, result=opened.result.model_copy(update={"sha256": sha256_bytes(b"different")})
    )
    with pytest.raises(KakaoArchiveError, match="PRECONDITION_FAILED"):
        select_reviewed_report_group(command, opened=changed, batch_id=review["batch_id"])
    with pytest.raises(KakaoArchiveError, match="PRECONDITION_FAILED"):
        select_reviewed_report_group(
            command, opened=opened, batch_id=ident("kakaoreportbatch", "9")
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"room_id": ident("kakaoroom")},
        {"group_ordinal": True},
        {"student_message_keys": []},
        {"reply_message_keys": ["M0001"]},
        {"reply_message_keys": ["M0002", "M0002"]},
        {"confirmed_photos": [{"photo_key": "U0001", "message_key": "M0001"}]},
        {"confirmed_photos": [{"photo_key": "P0002", "message_key": "M0003"}]},
        {
            "confirmed_photos": [
                {"photo_key": "P0002", "message_key": "M0001"},
                {"photo_key": "P0002", "message_key": "M0002"},
            ]
        },
    ],
)
def test_closed_command_and_distinct_review_keys(selection_case, updates):
    _opened, review = selection_case
    with pytest.raises(ValueError):
        KakaoReportGroupReview.model_validate(review | updates)


@pytest.fixture
def receipt_case(selection_case):
    opened, review = selection_case
    command = KakaoReportGroupReview.model_validate(
        review | {"confirmed_photos": [{"photo_key": "P0002", "message_key": "M0001"}]}
    )
    context = dict(
        opened=opened,
        batch_id=review["batch_id"],
        reviewed_by=ident("operator"),
        reviewed_at=datetime(2026, 11, 28, 18, 22, tzinfo=UTC),
    )
    return context, command, make_review_receipt(command, **context)


def test_review_receipt_pins_reusable_pointers_without_copying_content(receipt_case):
    context, command, proof = receipt_case
    raw = canonical_json_bytes(proof.model_dump(mode="json"))
    assert b"fixture message" not in raw and b"Synthetic learner" not in raw
    assert KakaoReportReviewReceipt.model_validate_json(raw) == proof
    assert make_review_receipt(command, **context) == proof
    assert tuple(message.role for message in proof.messages) == ("student", "staff")
    assert [photo.reference.key for photo in proof.manual_photos] == ["P0002"]
    manual = proof.manual_photos[0].reference
    assert set(proof.references()) == {
        proof.source.resolution,
        proof.input_index,
        proof.result,
        manual.original,
        manual.review_evidence,
        manual.media_receipt,
    }
    assert proof.time_basis == "CSV_LOCAL_UNVERIFIED"


@pytest.mark.parametrize(
    "defect",
    (
        "result_hash",
        "index_type",
        "unrelated_occurrence",
        "wrong_role",
        "wrong_photo_link",
        "inline_content",
    ),
)
def test_review_receipt_refuses_broken_pins_and_added_content(receipt_case, defect):
    _context, _command, proof = receipt_case
    data = proof.model_dump(mode="json")
    if defect == "result_hash":
        data["result"]["sha256"] = sha256_bytes(b"different output")
    elif defect == "index_type":
        data["input_index"]["schema_ref"] = data["result"]["schema_ref"]
    elif defect == "unrelated_occurrence":
        data["messages"][1]["reference"]["source_revision_id"] = ident("kakaosourcerev", "9")
    elif defect == "wrong_role":
        data["messages"][1]["role"] = "student"
    elif defect == "wrong_photo_link":
        data["manual_photos"][0]["message_key"] = "M0002"
    else:
        data["messages"][0]["text"] = "not part of the receipt"
    with pytest.raises(ValueError):
        KakaoReportReviewReceipt.model_validate(data)


@pytest.fixture
def material_case(receipt_case):
    _context, _command, proof = receipt_case
    binding, room = proof.review.source_binding_id, proof.source.room_id
    normalized = KakaoMessageNormalization(
        source_binding_id=binding,
        room_id=room,
        snapshot_revision_id=ident("kakaosnapshotrev"),
        normalization_revision_id=ident("kakaonormalizationrev"),
        source_sha256=sha256_bytes(b"synthetic CSV"),
        source_bytes=25,
        observed_at_utc=proof.reviewed_at,
        source_timezone="unknown",
        source_order="unknown",
        context_start_verified=False,
        context_end_verified=False,
        columns=("DATE", "USER", "MESSAGE"),
        messages=(
            KakaoNormalizedMessage(
                row_ordinal=1,
                raw_date="2026-11-24 09:00:00",
                raw_sender="anon",
                text="original question",
                extra_values=(),
                sent_at_utc=None,
            ),
            KakaoNormalizedMessage(
                row_ordinal=2,
                role="staff",
                role_evidence_id="explicit staff",
                raw_date="2026-11-25 09:00:00",
                raw_sender="anon staff",
                text="original reply",
                extra_values=(),
                sent_at_utc=None,
            ),
        ),
    )
    # Supply the relevant fields of already resolved source evidence.
    admission = KakaoSupervisedSourceAdmission.model_construct(
        source_binding_id=binding,
        room_id=room,
        snapshot_revision_id=normalized.snapshot_revision_id,
        normalization_revision_id=normalized.normalization_revision_id,
        source=member(
            "source.csv",
            "eom://formats/kakao-archive/csv/1.0",
            mime="text/csv",
            digest=normalized.source_sha256,
        ),
    )
    resolution = KakaoSupervisedSourceResolution.model_construct(
        source_revision_id=proof.source.source_revision_id,
        resource_version=proof.source.resource_version,
        admission=admission,
        observed_at=normalized.observed_at_utc,
        rows=tuple(
            KakaoSourceRow(
                row_ordinal=item.reference.row_ordinal,
                occurrence_id=item.reference.occurrence_id,
                previous_row_ordinal=None,
                association="SNAPSHOT_ONLY",
                source_content_changed=False,
                evidence_changed=False,
            )
            for item in proof.messages
        ),
    )
    photo = proof.manual_photos[0].reference
    accepted_photo = KakaoCaptureReviewPhoto(
        ordinal=photo.review_ordinal,
        original=photo.original,
        media_receipt=photo.media_receipt,
        byte_count=photo.byte_count,
        reason="DIRECT_SAME_ROOM",
    )
    photo_review = AcceptedKakaoCapturePhotoReview(
        photo.review_evidence, KakaoSupervisedSourceProof.model_construct(photos=(accepted_photo,))
    )
    return proof, AcceptedKakaoArchiveMaterial(
        AcceptedKakaoSource(resolution, proof.source.resolution, ident("job")),
        normalized,
        KakaoRoomSnapshot.model_construct(),
        (),
        photo_review,
    )


def test_reviewed_rows_are_per_question_and_do_not_promote_original_time_or_role(material_case):
    proof, material = material_case
    selected, answer = resolve_review_receipt_rows(proof, material=material)
    assert selected.source is material.normalization.messages[0]
    assert selected.source.role == "unknown" and selected.role == "student"
    assert selected.source.sent_at_utc is None and selected.source.attachments == ()
    assert selected.confirmed_photos == (proof.manual_photos[0].reference,)
    assert answer.role == "staff" and not answer.confirmed_photos


@pytest.mark.parametrize("mismatch", ("source", "row", "role", "picture", "time_basis"))
def test_reviewed_rows_require_exact_current_accepted_material(material_case, mismatch):
    proof, material = material_case
    if mismatch == "source":
        material = replace(
            material,
            accepted=replace(
                material.accepted,
                manifest=material.accepted.manifest.model_copy(
                    update={"sha256": sha256_bytes(b"different revision")}
                ),
            ),
        )
    elif mismatch == "row":
        first, last = material.accepted.resolution.rows
        altered = first.model_copy(update={"occurrence_id": ident("kakaomessage", "f")})
        resolution = material.accepted.resolution.model_copy(update={"rows": (altered, last)})
        material = replace(material, accepted=replace(material.accepted, resolution=resolution))
    elif mismatch == "role":
        first, last = material.normalization.messages
        contradicted = first.model_copy(
            update={"role": "staff", "role_evidence_id": "other evidence"}
        )
        material = replace(
            material,
            normalization=material.normalization.model_copy(
                update={"messages": (contradicted, last)}
            ),
        )
    elif mismatch == "picture":
        material = replace(material, photo_review=None)
    else:
        proof = proof.model_copy(update={"time_basis": "VERIFIED_KST"})
    with pytest.raises(
        KakaoArchiveError, match=r"KAKAO_REPORT_(REVIEW_SOURCE_MISMATCH|SOURCE_EVIDENCE_INVALID)"
    ):
        resolve_review_receipt_rows(proof, material=material)
