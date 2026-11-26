"""Closed worker contract; results cannot promote source evidence or mutate attachments."""

from datetime import date
from pathlib import Path

import pytest
from eom_catalog_contracts.kakao_report_requests import KakaoReportBatchCreate
from eom_kakao_archive_contracts.render import sha256
from eom_kakao_archive_contracts.report_coupling import (
    KakaoReportCouplingInput,
    KakaoReportCouplingResult,
    KakaoReportMessage,
    KakaoReportPeriod,
    KakaoReportPhoto,
    KakaoReportPhotoCandidate,
    KakaoReportQuestionGroup,
    KakaoReportWindow,
    validate_coupling_result,
)

DAY = date(2026, 11, 26)
PERIOD = KakaoReportPeriod(start_date=DAY, end_date_inclusive=DAY)


def message(key, window, role, day):
    return KakaoReportMessage(
        key=key,
        window_key=window,
        speaker_key="S" + key[1:],
        known_role=role,
        text="synthetic message",
        local_date=date(2026, 11, day),
        time_basis="CSV_LOCAL_UNVERIFIED",
        kind="TEXT",
    )


@pytest.fixture
def request_evidence():
    return KakaoReportCouplingInput(
        period=PERIOD,
        evidence_sha256=sha256(b"synthetic exact student scope"),
        windows=tuple(
            KakaoReportWindow(
                key=window, order_evidence="CSV_LOCAL_UNVERIFIED", boundary_limited=True
            )
            for window in ("W01", "W02")
        ),
        messages=(
            message("M0001", "W01", "student", 25),
            message("M0002", "W01", "staff", 26),
            message("M0003", "W01", "student", 26),
            message("M0004", "W01", "staff", 27),
            message("M0005", "W01", "unknown", 26),
            message("M0006", "W02", "staff", 26),
        ),
        photos=(
            KakaoReportPhoto(key="P0001", window_key="W01", existing_message_key="M0003"),
            KakaoReportPhoto(key="P0002", window_key="W01", existing_message_key=None),
            KakaoReportPhoto(key="P0003", window_key="W01", existing_message_key=None),
            KakaoReportPhoto(key="P0004", window_key="W02", existing_message_key=None),
        ),
    )


def group(question="M0003", reply="M0004"):
    return KakaoReportQuestionGroup(student_message_keys=(question,), reply_message_keys=(reply,))


def match(photo, message_key="M0003", reason="VISIBLE_CONTENT"):
    return KakaoReportPhotoCandidate(photo_key=photo, message_key=message_key, reason=reason)


def coupling(request_evidence, groups=(), photos=(), *, digest=None):
    return KakaoReportCouplingResult(
        input_sha256=digest or sha256(request_evidence.encoded()),
        groups=groups,
        photo_candidates=photos,
    )


def test_prefilter_context_can_be_grouped_before_the_period_is_applied(request_evidence):
    result = coupling(
        request_evidence,
        groups=(group("M0001", "M0002"), group()),
        photos=(match("P0002"), match("P0003", reason="UNCERTAIN")),
    )
    draft = validate_coupling_result(request_evidence, result)
    assert draft.groups == (group(),)
    # The reply day can be outside the period; the question day controls selection.
    assert draft.groups[0].reply_message_keys == ("M0004",)
    assert draft.photo_candidates == (match("P0002"),)
    assert draft.unresolved_message_keys == ("M0005", "M0006")
    assert draft.unresolved_photo_keys == ("P0003", "P0004")
    assert draft.review_required


@pytest.mark.parametrize(
    "invalid",
    [
        "foreign_hash",
        "cross_window",
        "unknown_key",
        "swap_roles",
        "repeat_row",
        "fixed_photo",
        "foreign_photo",
        "duplicate_photo",
    ],
)
def test_output_cannot_escape_its_input_or_move_fixed_attachments(request_evidence, invalid):
    groups, photos, digest = (group(),), (), None
    if invalid == "foreign_hash":
        digest = sha256(b"another student")
    elif invalid == "cross_window":
        groups = (group(reply="M0006"),)
    elif invalid == "unknown_key":
        groups = (group(reply="M9900"),)
    elif invalid == "swap_roles":
        groups = (group("M0002", "M0003"),)
    elif invalid == "repeat_row":
        groups = (group("M0001", "M0004"), group())
    elif invalid == "fixed_photo":
        photos = (match("P0001"),)
    elif invalid == "foreign_photo":
        photos = (match("P0004"),)
    else:
        photos = (match("P0002"), match("P0002"))
    with pytest.raises(ValueError, match="KAKAO_REPORT_RESULT_"):
        validate_coupling_result(
            request_evidence, coupling(request_evidence, groups, photos, digest=digest)
        )


def test_worker_cannot_output_text_or_approval(request_evidence):
    raw = coupling(request_evidence, groups=(group(),)).model_dump(mode="json")
    with pytest.raises(ValueError, match="extra_forbidden"):
        KakaoReportCouplingResult.model_validate(raw | {"approved": True, "answer": "invented"})


def test_identical_text_with_different_source_evidence_has_a_different_result_binding(
    request_evidence,
):
    fresh = request_evidence.model_copy(update={"evidence_sha256": sha256(b"other original image")})
    assert fresh.messages == request_evidence.messages and fresh.photos == request_evidence.photos
    with pytest.raises(ValueError, match="RESULT_INPUT_MISMATCH"):
        validate_coupling_result(fresh, coupling(request_evidence, groups=(group(),)))


def test_batch_order_is_explicit_and_duplicate_students_are_not_two_jobs():
    student = "kakaostudent_" + "1" * 32
    another = "kakaostudent_" + "2" * 32
    fields = dict(source_binding_id="kakaobinding_" + "3" * 32, period=PERIOD)
    batch = KakaoReportBatchCreate(**fields, student_ids=(another, student))
    assert batch.student_ids == (another, student)
    with pytest.raises(ValueError, match="STUDENT_DUPLICATED"):
        KakaoReportBatchCreate(**fields, student_ids=(another, another))


@pytest.mark.parametrize(
    "which", ["coupling-input", "coupling-result", "batch-create", "evidence-index"]
)
def test_pinned_schema_mirrors(which):
    root = Path(__file__).resolve().parents[2]
    name = "report-" + which + "-v1.schema.json"
    location = (
        "catalog_contracts/eom_catalog_contracts/resources/kakao-archive"
        if which in {"batch-create", "evidence-index"}
        else "kakao_archive_contracts/eom_kakao_archive_contracts/schemas"
    )
    assert (root / "schemas/kakao-archive" / name).read_bytes() == (
        root / "packages" / location / name
    ).read_bytes()
