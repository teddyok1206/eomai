"""Durable per-batch order; the injected Workflow owner alone submits work."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from eom_catalog_contracts.kakao_report_batch import (
    REPORT_ERROR_PATTERN,
    TERMINAL_REPORT_STATES,
    KakaoReportBatchStatus,
    KakaoReportChildStatus,
    ReportChildState,
)
from eom_catalog_contracts.kakao_report_evidence import REPORT_EVIDENCE_MEMBER, REPORT_EVIDENCE_REF
from eom_catalog_contracts.kakao_report_requests import KakaoReportBatchCreate
from eom_kakao_archive_contracts.report_coupling import KakaoReportPeriod
from eom_kakao_archive_contracts.report_workspace import REPORT_PAGE_SIZE, ReportHistory
from eom_operator_identity import ActorContext
from eom_protocol.artifact_members import ArtifactMemberPointer
from eom_workflow.kakao_report_request import REPORT_RESULT_MEMBER, REPORT_RESULT_REF
from sqlalchemy import and_, literal, select, tuple_
from sqlalchemy.orm import Session

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_archive_commands import (
    kakao_command_sha256,
    lock_kakao_intent,
    validate_kakao_idempotency_key,
)
from .kakao_report_batch_authority import AcceptedKakaoReportRead, stored_report_selection
from .kakao_report_batch_models import KakaoReportBatchRecord as Batch
from .kakao_report_batch_models import KakaoReportChildRecord as Child
from .kakao_report_sources import KakaoReportSources

_STATE_ERROR = "KAKAO_REPORT_STORED_STATE_INVALID"


@dataclass(frozen=True, slots=True)
class ReportWorkflowLink:
    workflow_id: str
    start_command_id: str


@dataclass(frozen=True, slots=True)
class ReportChildPin:
    access: AcceptedKakaoReportRead
    status: KakaoReportChildStatus
    input: ArtifactMemberPointer | None
    workflow: ReportWorkflowLink | None
    result: ArtifactMemberPointer | None


def _child_status(row: Child) -> KakaoReportChildStatus:
    return KakaoReportChildStatus.model_validate(
        dict(
            child_id=row.child_id,
            student_id=row.student_id,
            ordinal=row.ordinal,
            state=row.state,
            error_code=row.error_code,
        )
    )


def _pointer(
    id_: str | None, revision: str | None, digest: str | None, *, name: str, schema: str
) -> ArtifactMemberPointer | None:
    if id_ is None or revision is None or digest is None:
        if {id_, revision, digest} != {None}:
            raise KakaoArchiveError(_STATE_ERROR)
        return None
    return ArtifactMemberPointer(
        artifact_id=id_,
        artifact_revision_id=revision,
        sha256=digest,
        member_path=name,
        schema_ref=schema,
        media_type="application/json",
    )


def _child_pin(batch: Batch, row: Child) -> ReportChildPin:
    link = None
    if row.workflow_id is not None or row.start_command_id is not None:
        if row.workflow_id is None or row.start_command_id is None:
            raise KakaoArchiveError(_STATE_ERROR)
        link = ReportWorkflowLink(row.workflow_id, row.start_command_id)
    return ReportChildPin(
        AcceptedKakaoReportRead(
            batch.batch_id,
            row.child_id,
            batch.owner_operator_id,
            stored_report_selection(batch, row),
        ),
        _child_status(row),
        _pointer(
            row.input_artifact_id,
            row.input_artifact_revision_id,
            row.input_sha256,
            name=REPORT_EVIDENCE_MEMBER,
            schema=REPORT_EVIDENCE_REF,
        ),
        link,
        _pointer(
            row.result_artifact_id,
            row.result_artifact_revision_id,
            row.result_sha256,
            name=REPORT_RESULT_MEMBER,
            schema=REPORT_RESULT_REF,
        ),
    )


class KakaoReportBatchService:
    def __init__(self, scopes: KakaoReportSources) -> None:
        self.scopes = scopes
        self.sessions = scopes.sessions

    def create(
        self, actor: ActorContext, command: KakaoReportBatchCreate, *, idempotency_key: str
    ) -> KakaoReportBatchStatus:
        key = validate_kakao_idempotency_key(idempotency_key)
        command = KakaoReportBatchCreate.model_validate(command.model_dump(mode="json"))
        digest = kakao_command_sha256(command)
        binding = command.source_binding_id
        with self.sessions.begin() as session:
            owner = self.scopes.authorize_request(session, actor, binding)
            lock_kakao_intent(session, owner, "kakao-report:" + binding, key)
            # A waiter may have lost authorization while the advisory lock was taken.
            if owner != self.scopes.authorize_request(session, actor, binding):
                raise KakaoArchiveError("KAKAO_ARCHIVE_PERMISSION_DENIED")
            prior = session.scalar(
                select(Batch)
                .where(
                    Batch.owner_operator_id == owner,
                    Batch.source_binding_id == binding,
                    Batch.idempotency_key == key,
                )
                .with_for_update(read=True)
            )
            if prior is not None:
                if prior.request_sha256 != digest:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
                return self._status(session, prior)
            scopes = self.scopes.select_for_request(actor, command, in_transaction=session)
            now = datetime.now(UTC)
            if actor.session_id is None:
                raise KakaoArchiveError("KAKAO_ARCHIVE_PERMISSION_DENIED")
            batch = Batch(
                batch_id="kakaoreportbatch_" + uuid4().hex,
                owner_operator_id=owner,
                source_binding_id=binding,
                identity_session_id=actor.session_id,
                idempotency_key=key,
                request_sha256=digest,
                created_at=now,
                start_date=command.period.start_date,
                end_date=command.period.end_date_inclusive,
                student_count=len(scopes),
                next_ordinal=1,
                due_at=now,
            )
            session.add(batch)
            session.flush()
            session.add_all(
                Child(
                    child_id="kakaoreportchild_" + uuid4().hex,
                    batch_id=batch.batch_id,
                    student_id=scope.student_id,
                    ordinal=ordinal,
                    source_selection=scope.model_dump(mode="json"),
                    selection_sha256=kakao_command_sha256(scope),
                    state="WAITING",
                )
                for ordinal, scope in enumerate(scopes, 1)
            )
            session.flush()
            return self._status(session, batch)

    @staticmethod
    def _status(session: Session, batch: Batch) -> KakaoReportBatchStatus:
        children = session.scalars(
            select(Child).where(Child.batch_id == batch.batch_id).order_by(Child.ordinal)
        )
        return KakaoReportBatchService._status_rows(batch, tuple(map(_child_status, children)))

    @staticmethod
    def _status_rows(
        batch: Batch, children: tuple[KakaoReportChildStatus, ...]
    ) -> KakaoReportBatchStatus:
        if (
            len(children) != batch.student_count
            or next(
                (c.ordinal for c in children if c.state not in TERMINAL_REPORT_STATES),
                len(children) + 1,
            )
            != batch.next_ordinal
        ):
            raise KakaoArchiveError(_STATE_ERROR)
        return KakaoReportBatchStatus(
            batch_id=batch.batch_id,
            source_binding_id=batch.source_binding_id,
            period=KakaoReportPeriod(
                start_date=batch.start_date, end_date_inclusive=batch.end_date
            ),
            created_at=batch.created_at,
            children=children,
        )

    def _owned(self, session: Session, actor: ActorContext, binding: str, batch_id: str) -> Batch:
        owner = self.scopes.authorize_request(session, actor, binding)
        batch = session.scalar(
            select(Batch)
            .where(
                Batch.batch_id == batch_id,
                Batch.owner_operator_id == owner,
                Batch.source_binding_id == binding,
            )
            .with_for_update(read=True)
        )
        if batch is None:
            raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
        return batch

    def get(self, actor: ActorContext, binding: str, batch_id: str) -> KakaoReportBatchStatus:
        with self.sessions.begin() as session:
            return self._status(session, self._owned(session, actor, binding, batch_id))

    def history(
        self, actor: ActorContext, binding: str, before_batch_id: str | None = None
    ) -> ReportHistory:
        with self.sessions.begin() as session:
            owner = self.scopes.authorize_request(session, actor, binding)
            query = select(Batch).where(
                Batch.owner_operator_id == owner, Batch.source_binding_id == binding
            )
            if before_batch_id is not None:
                before = self._owned(session, actor, binding, before_batch_id)
                query = query.where(
                    tuple_(Batch.created_at, Batch.batch_id)
                    < tuple_(literal(before.created_at), literal(before.batch_id))
                )
            rows = tuple(
                session.scalars(
                    query.order_by(Batch.created_at.desc(), Batch.batch_id.desc())
                    .limit(REPORT_PAGE_SIZE + 1)
                    .with_for_update(read=True)
                )
            )
            selected = rows[:REPORT_PAGE_SIZE]
            by_batch: dict[str, list[KakaoReportChildStatus]] = {
                row.batch_id: [] for row in selected
            }
            if by_batch:
                children = session.scalars(
                    select(Child)
                    .where(Child.batch_id.in_(by_batch))
                    .order_by(Child.batch_id, Child.ordinal)
                )
                for child in children:
                    by_batch[child.batch_id].append(_child_status(child))
            return ReportHistory(
                source_binding_id=binding,
                items=tuple(
                    self._status_rows(row, tuple(by_batch[row.batch_id])) for row in selected
                ),
                next_cursor=selected[-1].batch_id if len(rows) > REPORT_PAGE_SIZE else None,
            )

    def owned_child(
        self, actor: ActorContext, binding: str, batch_id: str, child_id: str
    ) -> ReportChildPin:
        with self.sessions.begin() as session:
            batch = self._owned(session, actor, binding, batch_id)
            row = session.get(Child, child_id)
            if row is None or row.batch_id != batch.batch_id:
                raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
            return _child_pin(batch, row)

    def due(self, now: datetime) -> ReportChildPin | None:
        with self.sessions.begin() as session:
            found = session.execute(
                select(Batch, Child)
                .join(
                    Child,
                    and_(Child.batch_id == Batch.batch_id, Child.ordinal == Batch.next_ordinal),
                )
                .where(Batch.due_at <= now)
                .order_by(Batch.due_at, Batch.batch_id)
                .limit(1)
            ).one_or_none()
            return None if found is None else _child_pin(found[0], found[1])

    @staticmethod
    def _lock_current(
        session: Session, expected: ReportChildPin, state: ReportChildState
    ) -> tuple[Batch, Child] | None:
        batch = session.get(Batch, expected.access.batch_id, with_for_update=True)
        if batch is None or batch.next_ordinal != expected.status.ordinal:
            return None
        child = session.get(Child, expected.access.child_id, with_for_update=True)
        if child is None:
            raise KakaoArchiveError(_STATE_ERROR)
        if expected.status.state != state or _child_pin(batch, child) != expected:
            return None
        return batch, child

    def prepared(
        self, expected: ReportChildPin, pointer: ArtifactMemberPointer, now: datetime
    ) -> bool:
        if (pointer.member_path, pointer.schema_ref, pointer.media_type) != (
            REPORT_EVIDENCE_MEMBER,
            REPORT_EVIDENCE_REF,
            "application/json",
        ):
            raise KakaoArchiveError(_STATE_ERROR)
        with self.sessions.begin() as session:
            current = self._lock_current(session, expected, "WAITING")
            if current is None:
                return False
            batch, child = current
            self.scopes.reauthorize(
                expected.access,
                expected.access.selection,
                artifact_references=(pointer,),
                in_transaction=session,
            )
            child.input_artifact_id = pointer.artifact_id
            child.input_artifact_revision_id = pointer.artifact_revision_id
            child.input_sha256 = pointer.sha256
            child.state = "PREPARED"
            batch.due_at = now
            return True

    def submitted(
        self,
        expected: ReportChildPin,
        *,
        now: datetime,
        submit: Callable[[Session], ReportWorkflowLink],
    ) -> bool:
        """Same DB transaction as the official Workflow command acceptance."""
        with self.sessions.begin() as session:
            current = self._lock_current(session, expected, "PREPARED")
            if current is None:
                return False
            batch, row = current
            assert expected.input is not None
            self.scopes.reauthorize(
                expected.access,
                expected.access.selection,
                artifact_references=(expected.input,),
                in_transaction=session,
            )
            link = submit(session)
            row.workflow_id, row.start_command_id = link.workflow_id, link.start_command_id
            row.state = "SUBMITTED"
            batch.due_at = now
            return True

    @staticmethod
    def _progress(session: Session, batch: Batch, now: datetime) -> None:
        # The child must reach its terminal row before the cursor trigger observes it.
        session.flush()
        batch.next_ordinal += 1
        batch.due_at = now if batch.next_ordinal <= batch.student_count else None

    def finished(
        self, expected: ReportChildPin, pointer: ArtifactMemberPointer, now: datetime
    ) -> bool:
        if (pointer.member_path, pointer.schema_ref, pointer.media_type) != (
            REPORT_RESULT_MEMBER,
            REPORT_RESULT_REF,
            "application/json",
        ):
            raise KakaoArchiveError(_STATE_ERROR)
        with self.sessions.begin() as session:
            current = self._lock_current(session, expected, "SUBMITTED")
            if current is None:
                return False
            batch, row = current
            assert expected.input is not None
            self.scopes.reauthorize(
                expected.access,
                expected.access.selection,
                artifact_references=(expected.input, pointer),
                in_transaction=session,
            )
            row.result_artifact_id = pointer.artifact_id
            row.result_artifact_revision_id = pointer.artifact_revision_id
            row.result_sha256 = pointer.sha256
            row.completed_at, row.state = now, "DRAFT_READY"
            self._progress(session, batch, now)
            return True

    def failed(self, expected: ReportChildPin, code: str, now: datetime) -> bool:
        if (
            expected.status.state in TERMINAL_REPORT_STATES
            or re.fullmatch(REPORT_ERROR_PATTERN, code) is None
        ):
            raise KakaoArchiveError(_STATE_ERROR)
        with self.sessions.begin() as session:
            current = self._lock_current(session, expected, expected.status.state)
            if current is None:
                return False
            batch, row = current
            row.error_code, row.state, row.completed_at = code, "FAILED", now
            self._progress(session, batch, now)
            return True

    def postpone(self, expected: ReportChildPin, until: datetime) -> None:
        with self.sessions.begin() as session:
            current = self._lock_current(session, expected, expected.status.state)
            if current is not None:
                batch, _ = current
                if batch.due_at is None or batch.due_at < until:
                    batch.due_at = until
