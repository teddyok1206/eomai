"""Build a reproducible receipt only from an owner-reopened report and its exact selection."""

from datetime import datetime

from eom_catalog_contracts.kakao_report_review import KakaoReportGroupReview
from eom_catalog_contracts.kakao_report_review_receipt import (
    KakaoReportReviewedMessage,
    KakaoReportReviewedPhoto,
    KakaoReportReviewReceipt,
)

from .kakao_report_batch_execution import OpenedKakaoReportDraft
from .kakao_report_review_selection import select_reviewed_report_group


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
