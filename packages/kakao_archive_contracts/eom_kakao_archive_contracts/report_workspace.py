"""Report workspace identity and bounded presentation, without Artifact or actor fields."""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, TypeAdapter, model_validator

from .render import FrozenModel, Sha256
from .report_coupling import (
    MAX_REPORT_MESSAGES,
    MAX_REPORT_PHOTOS,
    KakaoReportPeriod,
    KakaoReportQuestionGroup,
    MessageKey,
    PhotoKey,
    TimeBasis,
)

MAX_REPORT_STUDENTS = 20
REPORT_PAGE_SIZE = 20
TERMINAL_REPORT_STATES = frozenset({"DRAFT_READY", "FAILED"})
REPORT_ERROR_PATTERN = r"^KAKAO_REPORT_[A-Z0-9_]{2,80}$"
type ReportChildState = Literal["WAITING", "PREPARED", "SUBMITTED", "DRAFT_READY", "FAILED"]
type ReportBindingId = Annotated[str, Field(pattern=r"^kakaobinding_[0-9a-f]{32}$")]
type ReportStudentId = Annotated[str, Field(pattern=r"^kakaostudent_[0-9a-f]{32}$")]
type ReportBatchId = Annotated[str, Field(pattern=r"^kakaoreportbatch_[0-9a-f]{32}$")]
type ReportChildId = Annotated[str, Field(pattern=r"^kakaoreportchild_[0-9a-f]{32}$")]
type ReportPhotoAlias = Annotated[str, Field(pattern=r"^[PU][0-9]{4}$")]


class _Private(FrozenModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class ReportCreateInput(_Private):
    schema_version: Literal["kakao-report-batch-create/1.0"] = "kakao-report-batch-create/1.0"
    source_binding_id: ReportBindingId
    student_ids: tuple[ReportStudentId, ...] = Field(min_length=1, max_length=MAX_REPORT_STUDENTS)
    period: KakaoReportPeriod

    @model_validator(mode="after")
    def exact_selection(self) -> Self:
        if len(set(self.student_ids)) != len(self.student_ids):
            raise ValueError("KAKAO_REPORT_STUDENT_DUPLICATED")
        return self


class KakaoReportChildStatus(_Private):
    child_id: ReportChildId
    student_id: ReportStudentId
    ordinal: int = Field(strict=True, ge=1, le=MAX_REPORT_STUDENTS)
    state: ReportChildState
    error_code: str | None = Field(pattern=REPORT_ERROR_PATTERN)

    @model_validator(mode="after")
    def content_free_terminal_error(self) -> Self:
        if (self.state == "FAILED") != (self.error_code is not None):
            raise ValueError("KAKAO_REPORT_STORED_STATE_INVALID")
        return self


class ReportBatchStatus(_Private):
    schema_version: Literal["kakao-report-batch-state/1.0"] = "kakao-report-batch-state/1.0"
    batch_id: ReportBatchId
    source_binding_id: ReportBindingId
    period: KakaoReportPeriod
    created_at: datetime
    children: tuple[KakaoReportChildStatus, ...] = Field(
        min_length=1, max_length=MAX_REPORT_STUDENTS
    )

    @model_validator(mode="after")
    def ordered_children(self) -> Self:
        if (
            self.created_at.utcoffset() != timedelta(0)
            or tuple(child.ordinal for child in self.children)
            != tuple(range(1, len(self.children) + 1))
            or len({child.child_id for child in self.children}) != len(self.children)
            or len({child.student_id for child in self.children}) != len(self.children)
        ):
            raise ValueError("KAKAO_REPORT_STORED_STATE_INVALID")
        found_pending = False
        for child in self.children:
            if found_pending and child.state != "WAITING":
                raise ValueError("KAKAO_REPORT_STORED_STATE_INVALID")
            if child.state not in TERMINAL_REPORT_STATES:
                found_pending = True
        return self


class _Binding(_Private):
    source_binding_id: ReportBindingId


class _Batch(_Binding):
    batch_id: ReportBatchId


class _Child(_Batch):
    child_id: ReportChildId


class ReportListQuery(_Binding):
    action: Literal["LIST"] = "LIST"
    before_batch_id: ReportBatchId | None = None


class ReportBatchQuery(_Batch):
    action: Literal["BATCH"] = "BATCH"


class ReportDraftQuery(_Child):
    action: Literal["DRAFT"] = "DRAFT"


class ReportPhotoQuery(_Child):
    action: Literal["PHOTO"] = "PHOTO"
    photo_key: ReportPhotoAlias


class ReportCreateIntent(_Private):
    action: Literal["CREATE"] = "CREATE"
    command: ReportCreateInput
    idempotency_key: str = Field(pattern=r"^[!-~]{16,128}$", repr=False)


class ReportPhotoSelection(_Private):
    photo_key: PhotoKey
    message_key: MessageKey


class ReportAdoptInput(_Child):
    schema_version: Literal["kakao-report-adoption/1.0"] = "kakao-report-adoption/1.0"
    group_ordinal: int = Field(strict=True, ge=1, le=160)
    student_message_keys: tuple[MessageKey, ...] = Field(
        min_length=1, max_length=MAX_REPORT_MESSAGES
    )
    reply_message_keys: tuple[MessageKey, ...] = Field(max_length=MAX_REPORT_MESSAGES)
    confirmed_photos: tuple[ReportPhotoSelection, ...] = Field(max_length=MAX_REPORT_PHOTOS)


class ReportAdoptIntent(_Private):
    action: Literal["ADOPT"] = "ADOPT"
    command: ReportAdoptInput
    idempotency_key: str = Field(pattern=r"^[!-~]{16,128}$", repr=False)


type ReportQuery = Annotated[
    ReportListQuery | ReportBatchQuery | ReportDraftQuery, Field(discriminator="action")
]
type ReportDocumentIntent = ReportQuery | ReportCreateIntent | ReportAdoptIntent
type ReportIntent = Annotated[
    ReportListQuery
    | ReportBatchQuery
    | ReportDraftQuery
    | ReportPhotoQuery
    | ReportCreateIntent
    | ReportAdoptIntent,
    Field(discriminator="action"),
]


class ReportHistory(_Binding):
    action: Literal["LIST"] = "LIST"
    items: tuple[ReportBatchStatus, ...] = Field(max_length=REPORT_PAGE_SIZE)
    next_cursor: ReportBatchId | None

    @model_validator(mode="after")
    def ordered_page(self) -> Self:
        by_time = tuple((item.created_at, item.batch_id) for item in self.items)
        if (
            any(item.source_binding_id != self.source_binding_id for item in self.items)
            or by_time != tuple(sorted(set(by_time), reverse=True))
            or (
                self.next_cursor is not None
                and (len(by_time) != REPORT_PAGE_SIZE or self.next_cursor != by_time[-1][1])
            )
        ):
            raise ValueError("KAKAO_REPORT_HISTORY_INVALID")
        return self


class ReportBatchOutcome(_Private):
    action: Literal["BATCH"] = "BATCH"
    batch: ReportBatchStatus


class ReportDraftMessage(_Private):
    key: MessageKey
    text: str = Field(max_length=4096, repr=False)
    local_date: date
    time_basis: TimeBasis
    known_role: Literal["student", "staff", "system", "unknown"]
    kind: Literal["TEXT", "PHOTO_MARKER", "OTHER"]


class ReportDraftPhoto(_Private):
    key: ReportPhotoAlias
    relationship: Literal["SOURCE", "SUGGESTED", "UNLINKED"]
    message_key: MessageKey | None
    reason: Literal["MESSAGE_CONTEXT", "VISIBLE_CONTENT"] | None

    @model_validator(mode="after")
    def exact_relationship(self) -> Self:
        if (
            (self.relationship == "UNLINKED") != (self.message_key is None)
            or (self.relationship == "SUGGESTED") != (self.reason is not None)
            or (self.key.startswith("U") and self.relationship != "UNLINKED")
        ):
            raise ValueError("KAKAO_REPORT_PHOTO_RELATIONSHIP_INVALID")
        return self


class ReportDraft(_Child):
    action: Literal["DRAFT"] = "DRAFT"
    student_id: ReportStudentId
    student_name: str = Field(min_length=1, max_length=128, repr=False)
    period: KakaoReportPeriod
    groups: tuple[KakaoReportQuestionGroup, ...] = Field(max_length=160)
    messages: tuple[ReportDraftMessage, ...] = Field(max_length=MAX_REPORT_MESSAGES, repr=False)
    photos: tuple[ReportDraftPhoto, ...] = Field(max_length=104)
    unresolved_message_keys: tuple[MessageKey, ...] = Field(max_length=MAX_REPORT_MESSAGES)
    media_incomplete: bool = Field(strict=True)
    review_required: Literal[True] = True

    @model_validator(mode="after")
    def same_visible_evidence(self) -> Self:
        shown = {row.key: row for row in self.messages}
        groups = tuple(
            key
            for group in self.groups
            for key in (*group.student_message_keys, *group.reply_message_keys)
        )
        referenced = (*groups, *self.unresolved_message_keys)
        grouped = set(groups)
        if (
            set(referenced) != shown.keys()
            or len(set(referenced)) != len(referenced)
            or len(shown) != len(self.messages)
            or len({photo.key for photo in self.photos}) != len(self.photos)
            or any(
                (photo.message_key is not None and photo.message_key not in shown)
                or (photo.relationship == "SUGGESTED" and photo.message_key not in grouped)
                for photo in self.photos
            )
            or any(
                not self.period.contains(shown[group.student_message_keys[0]].local_date)
                for group in self.groups
            )
        ):
            raise ValueError("KAKAO_REPORT_DRAFT_SCOPE_INVALID")
        return self


class ReportPhotoDescriptor(_Child):
    action: Literal["PHOTO"] = "PHOTO"
    photo_key: ReportPhotoAlias
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    content_length: int = Field(strict=True, ge=1, le=32 * 1024 * 1024)
    sha256: Sha256


class ReportAdoptOutcome(_Child):
    action: Literal["ADOPT"] = "ADOPT"
    group_ordinal: int = Field(strict=True, ge=1, le=160)
    room_id: str = Field(pattern=r"^kakaoroom_[0-9a-f]{32}$")
    question_id: str = Field(pattern=r"^kakaoquestion_[0-9a-f]{32}$")
    question_revision_id: str = Field(pattern=r"^kakaoquestionrev_[0-9a-f]{32}$")
    replayed: bool = Field(strict=True)


type ReportQueryOutcome = Annotated[
    ReportHistory | ReportBatchOutcome | ReportDraft, Field(discriminator="action")
]
type ReportDocumentOutcome = ReportQueryOutcome | ReportAdoptOutcome
type ReportOutcome = Annotated[
    ReportHistory | ReportBatchOutcome | ReportDraft | ReportPhotoDescriptor | ReportAdoptOutcome,
    Field(discriminator="action"),
]
_OUTCOME: TypeAdapter[ReportOutcome] = TypeAdapter(ReportOutcome)


def parse_report_outcome(value: object, intent: ReportIntent) -> ReportOutcome:
    outcome = _OUTCOME.validate_python(value)
    match = False
    if isinstance(intent, ReportAdoptIntent) and isinstance(outcome, ReportAdoptOutcome):
        command = intent.command
        match = (
            command.source_binding_id,
            command.batch_id,
            command.child_id,
            command.group_ordinal,
        ) == (outcome.source_binding_id, outcome.batch_id, outcome.child_id, outcome.group_ordinal)
    elif isinstance(intent, ReportCreateIntent) and isinstance(outcome, ReportBatchOutcome):
        batch = outcome.batch
        match = (
            batch.source_binding_id,
            batch.period,
            tuple(c.student_id for c in batch.children),
        ) == (intent.command.source_binding_id, intent.command.period, intent.command.student_ids)
    elif isinstance(intent, ReportListQuery) and isinstance(outcome, ReportHistory):
        match = intent.source_binding_id == outcome.source_binding_id and all(
            item.batch_id != intent.before_batch_id for item in outcome.items
        )
    elif isinstance(intent, ReportBatchQuery) and isinstance(outcome, ReportBatchOutcome):
        match = (intent.source_binding_id, intent.batch_id) == (
            outcome.batch.source_binding_id,
            outcome.batch.batch_id,
        )
    elif (isinstance(intent, ReportDraftQuery) and isinstance(outcome, ReportDraft)) or (
        isinstance(intent, ReportPhotoQuery)
        and isinstance(outcome, ReportPhotoDescriptor)
        and intent.photo_key == outcome.photo_key
    ):
        match = (intent.source_binding_id, intent.batch_id, intent.child_id) == (
            outcome.source_binding_id,
            outcome.batch_id,
            outcome.child_id,
        )
    if not match:
        raise ValueError("KAKAO_REPORT_RESPONSE_SCOPE_INVALID")
    return outcome
