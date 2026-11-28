"""Resolve reviewed aliases to one already validated report source's exact references."""

from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from typing import Literal

from eom_catalog_contracts.kakao_report_evidence import ReportMessageReference, ReportPhotoReference
from eom_catalog_contracts.kakao_report_requests import KakaoReportSourcePin
from eom_catalog_contracts.kakao_report_review import KakaoReportGroupReview
from eom_kakao_archive_contracts.report_coupling import TimeBasis

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_report_batch_execution import OpenedKakaoReportDraft

_INVALID = "KAKAO_REPORT_REVIEW_SELECTION_INVALID"


@dataclass(frozen=True, slots=True)
class ReviewedReportMessage:
    reference: ReportMessageReference
    role: Literal["student", "staff"]


@dataclass(frozen=True, slots=True)
class ReviewedReportPhoto:
    reference: ReportPhotoReference
    message: ReportMessageReference
    relation: Literal["SOURCE", "MANUAL_CONFIRMED"]


@dataclass(frozen=True, slots=True)
class ReviewedReportGroup:
    source: KakaoReportSourcePin
    local_date: date
    time_basis: TimeBasis
    student: tuple[ReviewedReportMessage, ...]
    reply: tuple[ReviewedReportMessage, ...]
    photos: tuple[ReviewedReportPhoto, ...]


def select_reviewed_report_group(
    command: KakaoReportGroupReview,
    *,
    opened: OpenedKakaoReportDraft,
    batch_id: str,
) -> ReviewedReportGroup:
    """Never infer a photo link or reinterpret another group's aliases or a known role."""
    prepared, draft = opened.prepared, opened.draft
    if (command.source_binding_id, command.batch_id, command.child_id) != (
        prepared.index.selection.source_binding_id,
        batch_id,
        prepared.index.child_id,
    ) or command.expected_result_sha256 != opened.result.sha256:
        raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
    if command.group_ordinal > len(draft.groups):
        raise KakaoArchiveError(_INVALID)

    group = draft.groups[command.group_ordinal - 1]
    allowed = set(group.student_message_keys) | set(group.reply_message_keys)
    rows = {row.key: row for row in prepared.work.messages}
    references = {ref.key: ref for ref in prepared.index.messages}
    anchor = (
        rows[command.student_message_keys[0]]
        if command.student_message_keys[0] in allowed
        else None
    )
    if (
        anchor is None
        or not prepared.work.period.contains(anchor.local_date)
        or (command.reply_message_keys and command.reply_message_keys[0] <= anchor.key)
    ):
        raise KakaoArchiveError(_INVALID)
    revision = references[anchor.key].source_revision_id
    scope = next(
        (pin for pin in prepared.index.selection.sources if pin.source_revision_id == revision),
        None,
    )
    if scope is None:
        raise KakaoArchiveError(_INVALID)

    def selected(
        keys: tuple[str, ...], role: Literal["student", "staff"]
    ) -> tuple[ReviewedReportMessage, ...]:
        if any(left >= right for left, right in pairwise(keys)):
            raise KakaoArchiveError(_INVALID)
        result: list[ReviewedReportMessage] = []
        for key in keys:
            row, ref = rows.get(key), references.get(key)
            if (
                key not in allowed
                or row is None
                or ref is None
                or row.known_role not in (role, "unknown")
                or row.window_key != anchor.window_key
                or ref.source_revision_id != revision
            ):
                raise KakaoArchiveError(_INVALID)
            result.append(ReviewedReportMessage(ref, role))
        return tuple(result)

    student = selected(command.student_message_keys, "student")
    reply = selected(command.reply_message_keys, "staff")
    by_key = {entry.reference.key: entry.reference for entry in (*student, *reply)}
    confirmed = {entry.photo_key: entry.message_key for entry in command.confirmed_photos}
    photos: list[ReviewedReportPhoto] = []
    for photo, ref in zip(prepared.work.photos, prepared.index.photos, strict=True):
        source_key = photo.existing_message_key
        if source_key is not None:
            if photo.key in confirmed:
                raise KakaoArchiveError(_INVALID)
            if source_key in by_key:
                photos.append(ReviewedReportPhoto(ref, by_key[source_key], "SOURCE"))
            continue
        target = confirmed.pop(photo.key, None)
        if target is None:
            continue
        message = by_key.get(target)
        if (
            message is None
            or photo.window_key != anchor.window_key
            or ref.source_revision_id != revision
        ):
            raise KakaoArchiveError(_INVALID)
        photos.append(ReviewedReportPhoto(ref, message, "MANUAL_CONFIRMED"))
    if confirmed:
        raise KakaoArchiveError(_INVALID)
    return ReviewedReportGroup(
        scope, anchor.local_date, anchor.time_basis, student, reply, tuple(photos)
    )
