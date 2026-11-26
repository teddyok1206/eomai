"""Select and reauthorize one learner's exact, currently mapped source revisions."""

from contextlib import nullcontext
from typing import Protocol, cast

from eom_catalog_contracts.kakao_report_requests import (
    KakaoReportBatchCreate,
    KakaoReportSourcePin,
    KakaoReportStudentSources,
)
from eom_catalog_contracts.kakao_source import SOURCE_RESOLUTION_REF
from eom_catalog_contracts.kakao_students import student_display_sha256
from eom_kakao_archive_contracts.report_coupling import MAX_REPORT_WINDOWS
from eom_operator_identity import ActorContext, PermissionKey
from eom_orchestrator.database import build_session_factory
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import Engine, Select, and_, func, select
from sqlalchemy.orm import Session

from .kakao_archive_authorization import KakaoArchiveError, authorize_kakao_binding_scope
from .kakao_room_models import KakaoRoomMappingRevisionRecord as Mapping
from .kakao_room_models import KakaoRoomRecord as Room
from .kakao_source_access import KakaoSourceAuthorization
from .kakao_source_models import KakaoSourceRevisionRecord as Source
from .kakao_source_models import KakaoStudentArchiveUpdateRecord as ArchiveScope
from .kakao_source_pointers import validate_source_pointer_metadata_batch
from .kakao_student_models import KakaoStudentDisplayRevisionRecord as Display
from .kakao_student_models import KakaoStudentRecord as Student

_STALE = "KAKAO_REPORT_SOURCE_SCOPE_CHANGED"
type SourceColumns = tuple[str, str, str, str, int, str, str, str]


class AcceptedReportSourceReader(KakaoSourceAuthorization, Protocol):
    """A read port from a persisted child; never a browser/worker actor."""

    def authorize_selection(
        self, session: Session, selection: KakaoReportStudentSources
    ) -> str: ...


type KakaoReportPrincipal = ActorContext | AcceptedReportSourceReader


def _eligible(owner: str, binding: str, students: tuple[str, ...]) -> Select[SourceColumns]:
    return (
        select(
            ArchiveScope.student_id,
            Source.room_id,
            ArchiveScope.mapping_revision_id,
            Source.source_revision_id,
            Source.resource_version,
            Source.manifest_artifact_id,
            Source.manifest_artifact_revision_id,
            Source.manifest_sha256,
        )
        .select_from(Room)
        .join(
            Mapping,
            and_(
                Mapping.mapping_revision_id == Room.current_mapping_revision_id,
                Mapping.room_id == Room.room_id,
            ),
        )
        .join(
            Source,
            and_(Source.room_id == Room.room_id, Source.source_binding_id == binding),
        )
        .join(
            ArchiveScope,
            and_(
                ArchiveScope.source_revision_id == Source.source_revision_id,
                ArchiveScope.room_id == Room.room_id,
                ArchiveScope.mapping_revision_id == Mapping.mapping_revision_id,
                ArchiveScope.student_id == Mapping.student_id,
            ),
        )
        .join(Student, Student.student_id == ArchiveScope.student_id)
        .where(
            Room.source_binding_id == binding,
            Room.owner_operator_id == owner,
            Room.state == "ACTIVE",
            Source.owner_operator_id == owner,
            Mapping.state == "MAPPED",
            Mapping.student_id.in_(students),
            Student.owner_operator_id == owner,
            Student.state == "ACTIVE",
            ArchiveScope.state != "WITHHELD",
        )
    )


def _pin(values: SourceColumns) -> KakaoReportSourcePin:
    _, room, mapping, revision, version, artifact, artifact_revision, digest = values
    return KakaoReportSourcePin(
        room_id=room,
        mapping_revision_id=mapping,
        source_revision_id=revision,
        resource_version=version,
        resolution=ArtifactMemberPointer(
            artifact_id=artifact,
            artifact_revision_id=artifact_revision,
            member_path="resolution.json",
            schema_ref=SOURCE_RESOLUTION_REF,
            media_type="application/json",
            sha256=digest,
        ),
    )


class KakaoReportSources:
    """Exact accepted-source scope, not a reader of the NAS presentation copy."""

    def __init__(self, engine: Engine) -> None:
        self.sessions = build_session_factory(engine)

    @staticmethod
    def authorize_request(session: Session, actor: ActorContext, binding: str) -> str:
        owner, _ = authorize_kakao_binding_scope(
            session, actor, binding, PermissionKey.KAKAO_ARCHIVE_EDIT, lock=False
        )
        authorize_kakao_binding_scope(
            session, actor, binding, PermissionKey.KAKAO_ARCHIVE_READ, lock=False
        )
        return owner

    def select_for_request(
        self,
        actor: ActorContext,
        command: KakaoReportBatchCreate,
        *,
        in_transaction: Session | None = None,
    ) -> tuple[KakaoReportStudentSources, ...]:
        """Preserve requested order, including no-data and over-budget students."""
        if in_transaction is not None and not in_transaction.in_transaction():
            raise ValueError("KAKAO_REPORT_REQUEST_TRANSACTION_REQUIRED")
        with (
            self.sessions.begin() if in_transaction is None else nullcontext(in_transaction)
        ) as session:
            owner = self.authorize_request(session, actor, command.source_binding_id)
            found = {
                student_id: revision
                for student_id, revision in session.execute(
                    select(Student.student_id, Student.current_display_revision_id).where(
                        Student.owner_operator_id == owner,
                        Student.state == "ACTIVE",
                        Student.student_id.in_(command.student_ids),
                    )
                )
            }
            if found.keys() != set(command.student_ids):
                raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
            ranked = (
                _eligible(owner, command.source_binding_id, command.student_ids)
                .add_columns(
                    func.row_number()
                    .over(
                        partition_by=ArchiveScope.student_id,
                        order_by=(Source.room_id, Source.resource_version),
                    )
                    .label("rank")
                )
                .subquery()
            )
            query = (
                select(*tuple(ranked.c)[:-1])
                .where(ranked.c.rank <= MAX_REPORT_WINDOWS + 1)
                .order_by(ranked.c.student_id, ranked.c.room_id, ranked.c.resource_version)
            )
            pins: dict[str, list[KakaoReportSourcePin]] = {
                student_id: [] for student_id in command.student_ids
            }
            for row in session.execute(query):
                value = cast(SourceColumns, row._tuple())
                pin = _pin(value)
                pins[row[0]].append(pin)
            result = []
            for student_id in command.student_ids:
                scope = pins[student_id]
                exceeded = len(scope) > MAX_REPORT_WINDOWS
                result.append(
                    KakaoReportStudentSources(
                        source_binding_id=command.source_binding_id,
                        student_id=student_id,
                        display_revision_id=found[student_id],
                        period=command.period,
                        sources=() if exceeded else tuple(scope),
                        limit_exceeded=exceeded,
                    )
                )
            return tuple(result)

    def reauthorize(
        self,
        actor: KakaoReportPrincipal,
        selection: KakaoReportStudentSources,
        *,
        artifact_references: tuple[ArtifactMemberPointer, ...] = (),
        in_transaction: Session | None = None,
    ) -> str:
        """Check the same links before/after I/O; later captures never replace a pin."""
        if in_transaction is not None and not in_transaction.in_transaction():
            raise ValueError("KAKAO_REPORT_REQUEST_TRANSACTION_REQUIRED")
        with (
            self.sessions.begin() if in_transaction is None else nullcontext(in_transaction)
        ) as session:
            owner = (
                self.authorize_request(session, actor, selection.source_binding_id)
                if isinstance(actor, ActorContext)
                else actor.authorize_selection(session, selection)
            )
            display = (
                session.execute(
                    select(Display.display_name, Display.sha256)
                    .join(Student, Student.student_id == Display.student_id)
                    .where(
                        Student.student_id == selection.student_id,
                        Student.owner_operator_id == owner,
                        Student.state == "ACTIVE",
                        Display.display_revision_id == selection.display_revision_id,
                        Display.state == "ACTIVE",
                    )
                )
                .tuples()
                .one_or_none()
            )
            if display is None or student_display_sha256(display[0], "ACTIVE") != display[1]:
                raise KakaoArchiveError(_STALE)
            if not selection.sources:
                return display[0]
            expected = {pin.source_revision_id: pin for pin in selection.sources}
            current = _eligible(owner, selection.source_binding_id, (selection.student_id,)).where(
                Source.source_revision_id.in_(expected)
            )
            seen = tuple(_pin(row) for row in session.execute(current).tuples())
            if {pin.source_revision_id: pin for pin in seen} != expected:
                raise KakaoArchiveError(_STALE)
            validate_source_pointer_metadata_batch(
                session,
                (
                    *(pin.resolution for pin in selection.sources),
                    *artifact_references,
                ),
            )
            return display[0]
