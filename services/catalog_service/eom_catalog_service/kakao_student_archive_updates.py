"""Persistence for source-owned archive publication obligations, never an execution queue."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from eom_catalog_contracts.kakao_students import student_display_sha256
from eom_orchestrator.database import build_session_factory
from sqlalchemy import Engine, select, tuple_
from sqlalchemy.orm import Session, aliased

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_question_service import KakaoQuestionService
from .kakao_room_models import KakaoRoomRecord
from .kakao_source_models import (
    KakaoSourceCommandRecord,
    KakaoSourceRevisionRecord,
    KakaoStudentArchiveUpdateRecord,
)
from .kakao_student_models import KakaoStudentDisplayRevisionRecord

_CHANGED = "KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED"
_Update = KakaoStudentArchiveUpdateRecord


@dataclass(frozen=True, slots=True)
class KakaoStudentArchiveUpdate:
    source_revision_id: str
    source_binding_id: str
    owner_operator_id: str
    room_id: str
    mapping_revision_id: str
    student_id: str
    label_revision_id: str
    capture_attempt_id: str
    source_resource_version: int
    attempt_count: int
    created_at: datetime


def _initial_label(session: Session, student_id: str) -> KakaoStudentDisplayRevisionRecord:
    display = session.scalar(
        select(KakaoStudentDisplayRevisionRecord).where(
            KakaoStudentDisplayRevisionRecord.student_id == student_id,
            KakaoStudentDisplayRevisionRecord.revision_number == 1,
        )
    )
    if (
        display is None
        or display.state != "ACTIVE"
        or display.previous_revision_id is not None
        or display.sha256 != student_display_sha256(display.display_name, "ACTIVE")
    ):
        raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_STUDENT_INVALID")
    return display


def record_student_archive_update(session: Session, source: KakaoSourceRevisionRecord) -> None:
    """Called inside the actual source adoption, under the existing binding and room locks."""
    room = session.get(KakaoRoomRecord, source.room_id)
    if room is None or (room.owner_operator_id, room.source_binding_id, room.state) != (
        source.owner_operator_id,
        source.source_binding_id,
        "ACTIVE",
    ):
        raise KakaoArchiveError(_CHANGED)
    try:
        pin = KakaoQuestionService.current_student_pin(
            session, room, room.current_mapping_revision_id
        )
    except KakaoArchiveError as error:
        if error.code != "KAKAO_ARCHIVE_PRECONDITION_FAILED":
            raise
        # An inactive student is no longer eligible. Canonical source acceptance
        # for the room still succeeds; inactivity is not a person lookup fallback.
        return
    if pin is None:
        return
    now = datetime.now(UTC)
    session.add(
        _Update(
            source_revision_id=source.source_revision_id,
            room_id=source.room_id,
            student_id=pin.student_id,
            mapping_revision_id=pin.room_mapping_revision_id,
            label_revision_id=_initial_label(session, pin.student_id).display_revision_id,
            created_at=now,
            next_attempt_at=now,
            state="PENDING",
            attempt_count=0,
        )
    )


def read_current_archive_label(
    session: Session, room: KakaoRoomRecord, update: KakaoStudentArchiveUpdate
) -> str:
    if (
        room.room_id,
        room.owner_operator_id,
        room.source_binding_id,
        room.current_mapping_revision_id,
    ) != (
        update.room_id,
        update.owner_operator_id,
        update.source_binding_id,
        update.mapping_revision_id,
    ):
        raise KakaoArchiveError(_CHANGED)
    pin = KakaoQuestionService.current_student_pin(session, room, update.mapping_revision_id)
    if pin is None or pin.student_id != update.student_id:
        raise KakaoArchiveError(_CHANGED)
    initial = _initial_label(session, update.student_id)
    if initial.display_revision_id != update.label_revision_id:
        raise KakaoArchiveError(_CHANGED)
    return initial.display_name


class KakaoStudentArchiveUpdateStore:
    def __init__(self, engine: Engine) -> None:
        self.sessions = build_session_factory(engine)

    def next_owed(self, now: datetime) -> KakaoStudentArchiveUpdate | None:
        """One due obligation. A back-off delays only that student's newer projections."""
        earlier = aliased(_Update)
        precedes = (
            select(earlier.source_revision_id)
            .where(
                earlier.student_id == _Update.student_id,
                earlier.state == "PENDING",
                tuple_(earlier.created_at, earlier.source_revision_id)
                < tuple_(_Update.created_at, _Update.source_revision_id),
            )
            .exists()
        )
        with self.sessions.begin() as session:
            found = session.execute(
                select(
                    _Update, KakaoSourceRevisionRecord, KakaoSourceCommandRecord.capture_attempt_id
                )
                .join(
                    KakaoSourceRevisionRecord,
                    KakaoSourceRevisionRecord.source_revision_id == _Update.source_revision_id,
                )
                .join(
                    KakaoSourceCommandRecord,
                    KakaoSourceCommandRecord.command_id == KakaoSourceRevisionRecord.command_id,
                )
                .where(_Update.state == "PENDING", _Update.next_attempt_at <= now, ~precedes)
                .order_by(_Update.next_attempt_at, _Update.source_revision_id)
                .limit(1)
            ).one_or_none()
            if found is None:
                return None
            entry, source, attempt_id = found
            return KakaoStudentArchiveUpdate(
                entry.source_revision_id,
                source.source_binding_id,
                source.owner_operator_id,
                entry.room_id,
                entry.mapping_revision_id,
                entry.student_id,
                entry.label_revision_id,
                attempt_id,
                source.resource_version,
                entry.attempt_count,
                entry.created_at,
            )

    def mark_outcome(
        self,
        update: KakaoStudentArchiveUpdate,
        now: datetime,
        *,
        error_code: str | None = None,
        withheld: bool = False,
    ) -> None:
        with self.sessions.begin() as session:
            row = session.get(_Update, update.source_revision_id, with_for_update=True)
            if row is None:
                raise KakaoArchiveError("KAKAO_STUDENT_ARCHIVE_UPDATE_MISSING")
            if row.state != "PENDING" or (
                error_code is not None and row.attempt_count != update.attempt_count
            ):
                return
            row.last_error = error_code
            row.attempt_count = min(32_767, row.attempt_count + 1)
            if error_code is None or withheld:
                row.state = "WITHHELD" if withheld else "PUBLISHED"
                row.completed_at = now
                row.next_attempt_at = None
            else:
                delay = min(300, 5 * 2 ** min(row.attempt_count - 1, 6))
                row.next_attempt_at = now + timedelta(seconds=delay)
