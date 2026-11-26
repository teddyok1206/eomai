"""Bounded local evidence for one student's provisional report, not stored source authority."""

import json
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from importlib.resources import files
from itertools import pairwise
from typing import Annotated, Literal, Self

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import Field, StrictBool, model_validator

from .render import FrozenModel, Sha256, canonical_bytes, sha256

MAX_REPORT_PERIOD_DAYS = 92
MAX_REPORT_WINDOWS = 12
MAX_REPORT_MESSAGES = 320
MAX_REPORT_PHOTOS = 32
MAX_REPORT_TEXT = 4096
MAX_REPORT_INPUT_BYTES = 512 * 1024
MAX_REPORT_RESULT_BYTES = 64 * 1024
type ReportSchema = Literal["input", "result"]
type MessageKey = Annotated[str, Field(pattern=r"^M[0-9]{4}$")]
type PhotoKey = Annotated[str, Field(pattern=r"^P[0-9]{4}$")]
type WindowKey = Annotated[str, Field(pattern=r"^W[0-9]{2}$")]
type SpeakerKey = Annotated[str, Field(pattern=r"^S[0-9]{4}$")]
type TimeBasis = Literal["VERIFIED_KST", "CSV_LOCAL_UNVERIFIED"]

_SCHEMA_SHA = {
    "input": "1eb07a5aea0ccbac3f610b95fd95f7d1571696f0c43f5f360694837a4b88de9b",
    "result": "6de27f043c13a88bdf2302d8da42e68723b1d259d8f4a7f1f03efe3e4a45e32e",
}


@lru_cache(maxsize=2)
def coupling_schema(kind: ReportSchema) -> Draft202012Validator:
    raw = (
        files("eom_kakao_archive_contracts")
        .joinpath(f"schemas/report-coupling-{kind}-v1.schema.json")
        .read_bytes()
    )
    if sha256(raw) != f"sha256:{_SCHEMA_SHA[kind]}":
        raise ValueError("KAKAO_REPORT_SCHEMA_MISMATCH")
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _validate_payload(kind: ReportSchema, model: FrozenModel, limit: int) -> None:
    data = model.model_dump(mode="json")
    try:
        coupling_schema(kind).validate(data)
    except ValidationError:
        raise ValueError("KAKAO_REPORT_CONTRACT_INVALID") from None
    if len(canonical_bytes(data)) > limit:
        raise ValueError("KAKAO_REPORT_PAYLOAD_LIMIT")


class KakaoReportPeriod(FrozenModel):
    start_date: date
    end_date_inclusive: date

    @model_validator(mode="after")
    def bounded_calendar_period(self) -> Self:
        days = (self.end_date_inclusive - self.start_date).days + 1
        if not 1 <= days <= MAX_REPORT_PERIOD_DAYS or self.end_date_inclusive == date.max:
            raise ValueError("KAKAO_REPORT_PERIOD_INVALID")
        return self

    def contains(self, value: date) -> bool:
        return self.start_date <= value <= self.end_date_inclusive


class KakaoReportWindow(FrozenModel):
    key: WindowKey
    order_evidence: Literal["VERIFIED", "CSV_LOCAL_UNVERIFIED"]
    boundary_limited: StrictBool


class KakaoReportMessage(FrozenModel):
    key: MessageKey
    window_key: WindowKey
    speaker_key: SpeakerKey
    known_role: Literal["student", "staff", "system", "unknown"]
    text: str = Field(max_length=MAX_REPORT_TEXT, repr=False)
    local_date: date
    time_basis: TimeBasis
    kind: Literal["TEXT", "PHOTO_MARKER", "OTHER"]


class KakaoReportPhoto(FrozenModel):
    key: PhotoKey
    window_key: WindowKey
    existing_message_key: MessageKey | None


class KakaoReportCouplingInput(FrozenModel):
    schema_version: Literal["kakao-report-coupling-input/1.0"] = "kakao-report-coupling-input/1.0"
    period: KakaoReportPeriod
    evidence_sha256: Sha256
    windows: tuple[KakaoReportWindow, ...] = Field(min_length=1, max_length=MAX_REPORT_WINDOWS)
    messages: tuple[KakaoReportMessage, ...] = Field(
        min_length=1, max_length=MAX_REPORT_MESSAGES, repr=False
    )
    photos: tuple[KakaoReportPhoto, ...] = Field(max_length=MAX_REPORT_PHOTOS)

    @model_validator(mode="after")
    def exact_keys(self) -> Self:
        windows = tuple(window.key for window in self.windows)
        message_windows = tuple(dict.fromkeys(message.window_key for message in self.messages))
        messages = {message.key: message for message in self.messages}
        if (
            windows != tuple(f"W{i:02d}" for i in range(1, 1 + len(windows)))
            or windows != message_windows
            or any(left.window_key > right.window_key for left, right in pairwise(self.messages))
            or tuple(messages) != tuple(f"M{i:04d}" for i in range(1, 1 + len(self.messages)))
            or tuple(photo.key for photo in self.photos)
            != tuple(f"P{i:04d}" for i in range(1, 1 + len(self.photos)))
            or not any(self.period.contains(message.local_date) for message in self.messages)
        ):
            raise ValueError("KAKAO_REPORT_INPUT_EVIDENCE_INVALID")
        window_keys = set(windows)
        speakers: dict[str, str] = {}
        for message in self.messages:
            if speakers.setdefault(message.speaker_key, message.window_key) != message.window_key:
                raise ValueError("KAKAO_REPORT_INPUT_EVIDENCE_INVALID")
        for photo in self.photos:
            linked = (
                None
                if photo.existing_message_key is None
                else messages.get(photo.existing_message_key)
            )
            if photo.window_key not in window_keys or (
                photo.existing_message_key is not None
                and (linked is None or linked.window_key != photo.window_key)
            ):
                raise ValueError("KAKAO_REPORT_INPUT_EVIDENCE_INVALID")
        _validate_payload("input", self, MAX_REPORT_INPUT_BYTES)
        return self

    def encoded(self) -> bytes:
        return canonical_bytes(self.model_dump(mode="json"))


class KakaoReportQuestionGroup(FrozenModel):
    student_message_keys: tuple[MessageKey, ...] = Field(
        min_length=1, max_length=MAX_REPORT_MESSAGES
    )
    reply_message_keys: tuple[MessageKey, ...] = Field(max_length=MAX_REPORT_MESSAGES)


class KakaoReportPhotoCandidate(FrozenModel):
    photo_key: PhotoKey
    message_key: MessageKey
    reason: Literal["MESSAGE_CONTEXT", "VISIBLE_CONTENT", "UNCERTAIN"]


class KakaoReportCouplingResult(FrozenModel):
    schema_version: Literal["kakao-report-coupling-result/1.0"] = "kakao-report-coupling-result/1.0"
    input_sha256: Sha256
    groups: tuple[KakaoReportQuestionGroup, ...] = Field(max_length=160)
    photo_candidates: tuple[KakaoReportPhotoCandidate, ...] = Field(max_length=MAX_REPORT_PHOTOS)

    @model_validator(mode="after")
    def closed_result(self) -> Self:
        _validate_payload("result", self, MAX_REPORT_RESULT_BYTES)
        return self


@dataclass(frozen=True, slots=True)
class KakaoReportDraftEvidence:
    """Candidate keys only. Nothing here can approve or rewrite a source attachment."""

    groups: tuple[KakaoReportQuestionGroup, ...]
    photo_candidates: tuple[KakaoReportPhotoCandidate, ...]
    unresolved_message_keys: tuple[str, ...]
    unresolved_photo_keys: tuple[str, ...]
    review_required: Literal[True] = True


def validate_coupling_result(
    request: KakaoReportCouplingInput, result: KakaoReportCouplingResult
) -> KakaoReportDraftEvidence:
    """Resolve membership once, preserve omissions, and filter by the first question date."""
    if result.input_sha256 != sha256(request.encoded()):
        raise ValueError("KAKAO_REPORT_RESULT_INPUT_MISMATCH")
    messages = {message.key: message for message in request.messages}
    photos = {photo.key: photo for photo in request.photos}
    used: set[str] = set()
    retained: set[str] = set()
    groups: list[KakaoReportQuestionGroup] = []
    previous_anchor = ""
    for group in result.groups:
        question, reply = group.student_message_keys, group.reply_message_keys
        anchor = messages.get(question[0])
        if (
            anchor is None
            or anchor.key <= previous_anchor
            or any(a >= b for a, b in pairwise(question))
            or any(a >= b for a, b in pairwise(reply))
            or (reply and reply[0] <= anchor.key)
        ):
            raise ValueError("KAKAO_REPORT_RESULT_EVIDENCE_INVALID")
        for keys, known in ((question, "student"), (reply, "staff")):
            for key in keys:
                message = messages.get(key)
                if (
                    message is None
                    or key in used
                    or message.window_key != anchor.window_key
                    or message.known_role not in {known, "unknown"}
                ):
                    raise ValueError("KAKAO_REPORT_RESULT_EVIDENCE_INVALID")
                used.add(key)
        if request.period.contains(anchor.local_date):
            groups.append(group)
            retained.update((*question, *reply))
        previous_anchor = anchor.key

    checked: set[str] = set()
    candidates: list[KakaoReportPhotoCandidate] = []
    for candidate in result.photo_candidates:
        photo, message = photos.get(candidate.photo_key), messages.get(candidate.message_key)
        if (
            photo is None
            or photo.existing_message_key is not None
            or photo.key in checked
            or message is None
            or message.key not in used
            or message.window_key != photo.window_key
        ):
            raise ValueError("KAKAO_REPORT_RESULT_EVIDENCE_INVALID")
        checked.add(photo.key)
        if candidate.reason != "UNCERTAIN" and message.key in retained:
            candidates.append(candidate)
    proposed = {candidate.photo_key for candidate in candidates}
    return KakaoReportDraftEvidence(
        groups=tuple(groups),
        photo_candidates=tuple(candidates),
        unresolved_message_keys=tuple(
            message.key
            for message in request.messages
            if message.key not in used
            and message.known_role != "system"
            and request.period.contains(message.local_date)
        ),
        unresolved_photo_keys=tuple(
            photo.key
            for photo in request.photos
            if photo.existing_message_key is None and photo.key not in proposed
        ),
    )
