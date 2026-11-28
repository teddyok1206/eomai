"""Prepare work for just one student from the official, reauthorized source reader."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal
from zoneinfo import ZoneInfo

from eom_catalog_contracts.kakao_archive import KakaoNormalizedMessage
from eom_catalog_contracts.kakao_report_evidence import (
    ReportMessageReference,
    ReportPhotoReference,
    report_evidence_sha256,
)
from eom_catalog_contracts.kakao_report_requests import (
    KakaoReportSourcePin,
    KakaoReportStudentSources,
)
from eom_catalog_contracts.kakao_source import KakaoSourceAttachment
from eom_kakao_archive_contracts.report_coupling import (
    MAX_REPORT_MESSAGES,
    MAX_REPORT_PHOTOS,
    MAX_REPORT_TEXT,
    KakaoReportCouplingInput,
    KakaoReportMessage,
    KakaoReportPeriod,
    KakaoReportPhoto,
    KakaoReportWindow,
    TimeBasis,
)

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_report_sources import KakaoReportPrincipal, KakaoReportSources
from .kakao_source_service import (
    AcceptedKakaoArchiveMaterial,
    AcceptedKakaoQuestionSource,
    KakaoSourceService,
)

type KakaoReportSourceMaterial = AcceptedKakaoArchiveMaterial | AcceptedKakaoQuestionSource

_CONTEXT_ROWS = 24
_PHOTO_BYTE_BUDGET = 64 * 1024 * 1024
_SEOUL = ZoneInfo("Asia/Seoul")
_ERR_LIMIT = "KAKAO_REPORT_INPUT_LIMIT"
_ERR_INTEGRITY = "KAKAO_REPORT_SOURCE_EVIDENCE_INVALID"
_CONTACT = re.compile(
    r"(?:https?://|www\.)[^\s<>]+|"
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
    r"(?<!\d)(?:\+82[- .]?)?(?:0?1[016789]|0[2-6]\d?)[- .]?\d{3,4}[- .]?\d{4}(?!\d)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PreparedKakaoReportEvidence:
    """Private correspondence, with no media bytes or source bodies in the index."""

    selection: KakaoReportStudentSources
    worker_input: KakaoReportCouplingInput = field(repr=False)
    messages: tuple[ReportMessageReference, ...]
    photos: tuple[ReportPhotoReference, ...]
    unplaced_photos: tuple[ReportPhotoReference, ...]
    media_incomplete: bool


@dataclass(frozen=True, slots=True)
class _Message:
    source: KakaoNormalizedMessage = field(repr=False)
    occurrence_id: str
    local_date: date
    time_basis: TimeBasis


@dataclass(frozen=True, slots=True)
class _Window:
    pin: KakaoReportSourcePin
    messages: tuple[_Message, ...] = field(repr=False)
    order_evidence: Literal["VERIFIED", "CSV_LOCAL_UNVERIFIED"]
    boundary_limited: bool
    media_incomplete: bool
    attachments: dict[str, KakaoSourceAttachment] = field(repr=False)
    photo_sizes: dict[str, int]
    unassigned: tuple[ReportPhotoReference, ...]


def report_local_date(message: KakaoNormalizedMessage) -> date:
    if message.sent_at_utc is not None:
        return message.sent_at_utc.astimezone(_SEOUL).date()
    # The accepted CSV parser already verified the exact fixed date-time format.
    # Keep this as a local display-date; do not derive a source UTC timestamp.
    try:
        return date.fromisoformat(message.raw_date[:10])
    except ValueError:
        raise KakaoArchiveError(_ERR_INTEGRITY) from None


def require_report_material(pin: KakaoReportSourcePin, material: KakaoReportSourceMaterial) -> None:
    """Check the accepted source and normalization against the same immutable report pin."""
    resolution = material.accepted.resolution
    admission, normalized = resolution.admission, material.normalization
    if (
        resolution.source_revision_id,
        resolution.resource_version,
        material.accepted.manifest,
        normalized.source_binding_id,
        normalized.room_id,
        normalized.snapshot_revision_id,
        normalized.normalization_revision_id,
        normalized.source_sha256,
        normalized.observed_at_utc,
        len(resolution.rows),
    ) != (
        pin.source_revision_id,
        pin.resource_version,
        pin.resolution,
        admission.source_binding_id,
        pin.room_id,
        admission.snapshot_revision_id,
        admission.normalization_revision_id,
        admission.source.sha256,
        resolution.observed_at,
        len(normalized.messages),
    ):
        raise KakaoArchiveError(_ERR_INTEGRITY)


def report_unassigned_photos(
    pin: KakaoReportSourcePin, material: KakaoReportSourceMaterial
) -> tuple[ReportPhotoReference, ...]:
    sidecar = material.photo_review
    if sidecar is None:
        return ()
    return tuple(
        ReportPhotoReference(
            source_revision_id=pin.source_revision_id,
            original=candidate.original,
            media_receipt=candidate.media_receipt,
            byte_count=candidate.byte_count,
            review_evidence=sidecar.pointer,
            review_ordinal=candidate.ordinal,
        )
        for candidate in sidecar.evidence.photos
    )


def _window(
    pin: KakaoReportSourcePin, material: AcceptedKakaoArchiveMaterial, period: KakaoReportPeriod
) -> _Window | None:
    require_report_material(pin, material)
    resolution, normalized = material.accepted.resolution, material.normalization
    source = normalized.messages
    indices: Sequence[int] = range(len(source))
    if normalized.source_order == "descending" or (
        normalized.source_order == "unknown"
        and source
        and source[0].raw_date > source[-1].raw_date
        and all(source[i - 1].raw_date >= source[i].raw_date for i in range(1, len(source)))
    ):
        indices = indices[::-1]
    first = last = None
    for position, index in enumerate(indices):
        if period.contains(report_local_date(source[index])):
            if first is None:
                first = position
            last = position
    if first is None or last is None:
        return None
    left, right = max(0, first - _CONTEXT_ROWS), min(len(indices), last + 1 + _CONTEXT_ROWS)
    if right - left > MAX_REPORT_MESSAGES:
        raise KakaoArchiveError(_ERR_LIMIT)
    selected: list[_Message] = []
    for index in indices[left:right]:
        message, occurrence = source[index], resolution.rows[index]
        if occurrence.row_ordinal != message.row_ordinal:
            raise KakaoArchiveError(_ERR_INTEGRITY)
        if len(message.text) > MAX_REPORT_TEXT:
            raise KakaoArchiveError(_ERR_LIMIT)
        selected.append(
            _Message(
                message,
                occurrence.occurrence_id,
                report_local_date(message),
                "CSV_LOCAL_UNVERIFIED" if message.sent_at_utc is None else "VERIFIED_KST",
            )
        )
    sidecar = material.photo_review
    return _Window(
        pin,
        tuple(selected),
        "CSV_LOCAL_UNVERIFIED" if normalized.source_order == "unknown" else "VERIFIED",
        bool(left or right < len(indices))
        or not (normalized.context_start_verified and normalized.context_end_verified),
        bool(sidecar is not None and sidecar.media_incomplete),
        {photo.attachment_id: photo for photo in resolution.admission.attachments},
        {photo.original.sha256: photo.byte_count for photo in material.photos},
        report_unassigned_photos(pin, material),
    )


def _redactor(display_name: str, windows: list[_Window]) -> re.Pattern[str] | None:
    names = {display_name.strip()}
    for window in windows:
        names.update(message.source.raw_sender.strip() for message in window.messages)
    labels = sorted(
        (re.escape(name) for name in names if name), key=lambda name: (-len(name), name)
    )
    return (
        re.compile(r"(?<!\w)(?:" + "|".join(labels) + r")(?=\W|$|님|학생|선생)") if labels else None
    )


def _photo_marker(message: KakaoNormalizedMessage) -> bool:
    return message.kind == "attachment" or (message.kind == "unknown" and message.text == "사진")


def _assemble(
    selection: KakaoReportStudentSources, windows: list[_Window], *, display_name: str
) -> PreparedKakaoReportEvidence:
    latest = {
        (window.pin.room_id, message.occurrence_id): index
        for index, window in enumerate(windows)
        for message in window.messages
    }
    if len(latest) > MAX_REPORT_MESSAGES:
        raise KakaoArchiveError(_ERR_LIMIT)
    messages: list[KakaoReportMessage] = []
    message_pins: list[ReportMessageReference] = []
    photos: list[KakaoReportPhoto] = []
    photo_pins: list[ReportPhotoReference] = []
    unplaced_photos: list[ReportPhotoReference] = []
    window_rows: list[KakaoReportWindow] = []
    title = _redactor(display_name, windows)
    speaker_count = 0
    media_incomplete = False
    byte_budget: dict[str, int] = {}

    def add_photo(
        window_key: str, message_key: str | None, reference: ReportPhotoReference
    ) -> None:
        photo_key = f"P{len(photos) + 1:04d}"
        photos.append(
            KakaoReportPhoto(key=photo_key, window_key=window_key, existing_message_key=message_key)
        )
        photo_pins.append(reference.model_copy(update={"key": photo_key}))
        byte_budget.setdefault(reference.original.sha256, reference.byte_count)

    for index, window in enumerate(windows):
        kept = tuple(
            message
            for message in window.messages
            if latest[window.pin.room_id, message.occurrence_id] == index
        )
        media_incomplete |= window.media_incomplete
        if not kept:
            unplaced_photos.extend(window.unassigned)
            continue
        window_key = f"W{len(window_rows) + 1:02d}"
        window_rows.append(
            KakaoReportWindow(
                key=window_key,
                order_evidence=window.order_evidence,
                boundary_limited=window.boundary_limited or len(kept) != len(window.messages),
            )
        )
        speakers: dict[str, str] = {}
        for entry in kept:
            msg = entry.source
            speaker = speakers.get(msg.raw_sender) if msg.raw_sender else None
            if speaker is None:
                speaker_count += 1
                speaker = f"S{speaker_count:04d}"
                if msg.raw_sender:
                    speakers[msg.raw_sender] = speaker
            key = f"M{len(messages) + 1:04d}"
            text = _CONTACT.sub("[연락처·링크 가림]", msg.text)
            if title is not None:
                text = title.sub("[이름 가림]", text)
            if len(text) > MAX_REPORT_TEXT:
                raise KakaoArchiveError(_ERR_LIMIT)
            marker = _photo_marker(msg)
            messages.append(
                KakaoReportMessage(
                    key=key,
                    window_key=window_key,
                    speaker_key=speaker,
                    known_role=msg.role,
                    local_date=entry.local_date,
                    time_basis=entry.time_basis,
                    text=text,
                    kind="PHOTO_MARKER"
                    if marker
                    else "TEXT"
                    if msg.kind in {"text", "unknown"}
                    else "OTHER",
                )
            )
            message_pins.append(
                ReportMessageReference(
                    key=key,
                    source_revision_id=window.pin.source_revision_id,
                    row_ordinal=msg.row_ordinal,
                    occurrence_id=entry.occurrence_id,
                )
            )
            media_incomplete |= marker and not msg.attachments
            for use in msg.attachments:
                admitted = window.attachments.get(use.attachment_id)
                if (
                    admitted is None
                    or admitted.attachment_revision_id != use.attachment_revision_id
                ):
                    raise KakaoArchiveError(_ERR_INTEGRITY)
                if admitted.original is None or admitted.media_receipt is None:
                    media_incomplete = True
                    continue
                size = window.photo_sizes.get(admitted.original.sha256)
                if size is None or use.availability != "available":
                    raise KakaoArchiveError(_ERR_INTEGRITY)
                add_photo(
                    window_key,
                    key,
                    ReportPhotoReference(
                        source_revision_id=window.pin.source_revision_id,
                        original=admitted.original,
                        media_receipt=admitted.media_receipt,
                        byte_count=size,
                        attachment_revision_id=admitted.attachment_revision_id,
                    ),
                )
        for photo in window.unassigned:
            add_photo(window_key, None, photo)
    if len(photos) > MAX_REPORT_PHOTOS or sum(byte_budget.values()) > _PHOTO_BYTE_BUDGET:
        raise KakaoArchiveError(_ERR_LIMIT)
    if not any(selection.period.contains(message.local_date) for message in messages):
        raise KakaoArchiveError("KAKAO_REPORT_PERIOD_NO_EVIDENCE")
    message_index = tuple(message_pins)
    photo_index = tuple(photo_pins)
    unplaced_index = tuple(unplaced_photos)
    try:
        work = KakaoReportCouplingInput(
            period=selection.period,
            evidence_sha256=report_evidence_sha256(
                selection, message_index, photo_index, unplaced_index, media_incomplete
            ),
            windows=tuple(window_rows),
            messages=tuple(messages),
            photos=tuple(photos),
        )
    except ValueError:
        raise KakaoArchiveError(_ERR_LIMIT) from None
    return PreparedKakaoReportEvidence(
        selection,
        work,
        message_index,
        photo_index,
        unplaced_index,
        media_incomplete,
    )


class KakaoReportEvidencePreparer:
    def __init__(self, scopes: KakaoReportSources, sources: KakaoSourceService) -> None:
        self._scopes, self._sources = scopes, sources

    def prepare(
        self, actor: KakaoReportPrincipal, selection: KakaoReportStudentSources
    ) -> PreparedKakaoReportEvidence:
        name = self._scopes.reauthorize(actor, selection)
        if selection.limit_exceeded:
            raise KakaoArchiveError(_ERR_LIMIT)
        if not selection.sources:
            raise KakaoArchiveError("KAKAO_REPORT_STUDENT_SOURCE_NOT_READY")
        windows = []
        for pin in selection.sources:
            material = self._sources.resolve_archive_material(
                actor,
                selection.source_binding_id,
                pin.room_id,
                source_revision_id=pin.source_revision_id,
            )
            window = _window(pin, material, selection.period)
            if window is not None:
                windows.append(window)
        prepared = _assemble(selection, windows, display_name=name)
        self._scopes.reauthorize(actor, selection)
        return prepared
