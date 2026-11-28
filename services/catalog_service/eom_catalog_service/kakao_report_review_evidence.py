"""Build a reproducible receipt only from an owner-reopened report and its exact selection."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from eom_catalog_contracts.kakao_archive import KakaoNormalizedMessage
from eom_catalog_contracts.kakao_report_evidence import ReportPhotoReference
from eom_catalog_contracts.kakao_report_review import KakaoReportGroupReview
from eom_catalog_contracts.kakao_report_review_receipt import (
    KakaoReportReviewedMessage,
    KakaoReportReviewedPhoto,
    KakaoReportReviewReceipt,
)

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_report_batch_execution import OpenedKakaoReportDraft
from .kakao_report_evidence import (
    report_local_date,
    report_unassigned_photos,
    require_report_material,
)
from .kakao_report_review_selection import select_reviewed_report_group
from .kakao_source_service import AcceptedKakaoArchiveMaterial

_INVALID = "KAKAO_REPORT_REVIEW_SOURCE_MISMATCH"


@dataclass(frozen=True, slots=True)
class KakaoReviewedSourceRow:
    """A per-question role and selected photos, not a rewrite of the source row."""

    source: KakaoNormalizedMessage = field(repr=False)
    occurrence_id: str
    role: Literal["student", "staff"]
    confirmed_photos: tuple[ReportPhotoReference, ...]


def make_review_receipt(
    command: KakaoReportGroupReview,
    *,
    opened: OpenedKakaoReportDraft,
    batch_id: str,
    reviewed_by: str,
    reviewed_at: datetime,
) -> KakaoReportReviewReceipt:
    """The Catalog caller supplies authenticated actor and reserved UTC; never client values."""
    group = select_reviewed_report_group(command, opened=opened, batch_id=batch_id)
    selection = opened.prepared.index.selection
    return KakaoReportReviewReceipt(
        review=command,
        source=group.source,
        student_id=selection.student_id,
        student_display_revision_id=selection.display_revision_id,
        reviewed_by=reviewed_by,
        reviewed_at=reviewed_at,
        first_local_date=group.local_date,
        time_basis=group.time_basis,
        input_index=opened.prepared.index_pointer,
        result=opened.result,
        messages=tuple(
            KakaoReportReviewedMessage(reference=message.reference, role=message.role)
            for message in (*group.student, *group.reply)
        ),
        manual_photos=tuple(
            KakaoReportReviewedPhoto(reference=photo.reference, message_key=photo.message.key)
            for photo in group.photos
            if photo.relation == "MANUAL_CONFIRMED"
        ),
    )


def resolve_review_receipt_rows(
    receipt: KakaoReportReviewReceipt, *, material: AcceptedKakaoArchiveMaterial
) -> tuple[KakaoReviewedSourceRow, ...]:
    """Compare selected evidence against a currently authorized source, in O(selected rows)."""
    require_report_material(receipt.source, material)
    normalized, resolved = material.normalization, material.accepted.resolution
    if normalized.source_binding_id != receipt.review.source_binding_id:
        raise KakaoArchiveError(_INVALID)

    original_candidates = {
        candidate.review_ordinal: candidate
        for candidate in report_unassigned_photos(receipt.source, material)
    }
    by_target: defaultdict[str, list[ReportPhotoReference]] = defaultdict(list)
    used_ordinals: set[int] = set()
    for link in receipt.manual_photos:
        expected = original_candidates.get(link.reference.review_ordinal)
        if (
            expected is None
            or expected.review_ordinal is None
            or expected.review_ordinal in used_ordinals
            or expected != link.reference.model_copy(update={"key": None})
        ):
            raise KakaoArchiveError(_INVALID)
        used_ordinals.add(expected.review_ordinal)
        by_target[link.message_key].append(link.reference)

    rows: list[KakaoReviewedSourceRow] = []
    for approved in receipt.messages:
        pin = approved.reference
        if pin.row_ordinal > len(normalized.messages):
            raise KakaoArchiveError(_INVALID)
        raw = normalized.messages[pin.row_ordinal - 1]
        recorded = resolved.rows[pin.row_ordinal - 1]
        if (raw.row_ordinal, recorded.row_ordinal, recorded.occurrence_id) != (
            pin.row_ordinal,
            pin.row_ordinal,
            pin.occurrence_id,
        ) or raw.role not in (approved.role, "unknown"):
            raise KakaoArchiveError(_INVALID)
        rows.append(
            KakaoReviewedSourceRow(
                raw, recorded.occurrence_id, approved.role, tuple(by_target[pin.key])
            )
        )
    first = rows[0].source
    time_basis = "CSV_LOCAL_UNVERIFIED" if first.sent_at_utc is None else "VERIFIED_KST"
    if (report_local_date(first), time_basis) != (receipt.first_local_date, receipt.time_basis):
        raise KakaoArchiveError(_INVALID)
    return tuple(rows)
