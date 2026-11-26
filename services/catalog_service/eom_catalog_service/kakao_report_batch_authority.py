"""Read only the exact scope of a previously accepted report child."""

from dataclasses import dataclass

from eom_catalog_contracts.kakao_report_requests import KakaoReportStudentSources
from eom_catalog_contracts.kakao_source import KakaoAdmittedSourceInput
from eom_operator_identity import PermissionKey
from sqlalchemy import select
from sqlalchemy.orm import Session

from .kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_current_operator,
    read_owned_kakao_room_scope,
)
from .kakao_archive_commands import kakao_command_sha256
from .kakao_archive_models import KakaoChannelBindingRecord
from .kakao_report_batch_models import KakaoReportBatchRecord, KakaoReportChildRecord
from .kakao_room_models import KakaoRoomMappingRevisionRecord, KakaoRoomRecord
from .kakao_source_models import KakaoSourceCommandRecord, KakaoSourceRevisionRecord
from .kakao_student_models import KakaoStudentRecord

_DENIED = "KAKAO_ARCHIVE_PERMISSION_DENIED"
_STALE = "KAKAO_REPORT_SOURCE_SCOPE_CHANGED"


def stored_report_selection(
    batch: KakaoReportBatchRecord, child: KakaoReportChildRecord
) -> KakaoReportStudentSources:
    try:
        scope = KakaoReportStudentSources.model_validate(child.source_selection)
    except ValueError:
        raise KakaoArchiveError("KAKAO_REPORT_STORED_STATE_INVALID") from None
    if (
        child.batch_id != batch.batch_id
        or scope.student_id != child.student_id
        or scope.source_binding_id != batch.source_binding_id
        or (scope.period.start_date, scope.period.end_date_inclusive)
        != (batch.start_date, batch.end_date)
        or kakao_command_sha256(scope) != child.selection_sha256
    ):
        raise KakaoArchiveError("KAKAO_REPORT_STORED_STATE_INVALID")
    return scope


@dataclass(frozen=True, slots=True)
class AcceptedKakaoReportRead:
    """This port cannot create a capture, write a question, or mint a user session."""

    batch_id: str
    child_id: str
    owner_operator_id: str
    selection: KakaoReportStudentSources

    def authorize_selection(self, session: Session, selection: KakaoReportStudentSources) -> str:
        if selection != self.selection:
            raise KakaoArchiveError(_STALE)
        batch = session.get(KakaoReportBatchRecord, self.batch_id, populate_existing=True)
        child = session.get(KakaoReportChildRecord, self.child_id, populate_existing=True)
        if (
            batch is None
            or child is None
            or batch.owner_operator_id != self.owner_operator_id
            or batch.next_ordinal != child.ordinal
            or child.state == "FAILED"
            or stored_report_selection(batch, child) != selection
        ):
            raise KakaoArchiveError(_DENIED)
        for permission in (PermissionKey.KAKAO_ARCHIVE_READ, PermissionKey.KAKAO_ARCHIVE_EDIT):
            authorize_kakao_current_operator(
                session, operator_id=self.owner_operator_id, permission=permission
            )
        binding = session.get(
            KakaoChannelBindingRecord, selection.source_binding_id, populate_existing=True
        )
        student = session.get(KakaoStudentRecord, selection.student_id, populate_existing=True)
        if (
            binding is None
            or binding.owner_operator_id != self.owner_operator_id
            or binding.state == "RETIRED"
            or student is None
            or student.owner_operator_id != self.owner_operator_id
            or student.state != "ACTIVE"
        ):
            raise KakaoArchiveError(_DENIED)
        return self.owner_operator_id

    def authorize_operator(self, session: Session, permission: PermissionKey) -> str:
        if permission is not PermissionKey.KAKAO_ARCHIVE_READ:
            raise KakaoArchiveError(_DENIED)
        return self.authorize_selection(session, self.selection)

    def authorize_room(
        self,
        session: Session,
        binding: str,
        room: str,
        permission: PermissionKey,
        *,
        lock: bool,
    ) -> tuple[str, KakaoRoomRecord]:
        if lock or binding != self.selection.source_binding_id:
            raise KakaoArchiveError(_DENIED)
        owner = self.authorize_operator(session, permission)
        row = read_owned_kakao_room_scope(session, owner, binding, room, lock=False)
        if not any(
            (pin.room_id, pin.mapping_revision_id) == (room, row.current_mapping_revision_id)
            for pin in self.selection.sources
        ):
            raise KakaoArchiveError(_STALE)
        mapping = session.get(
            KakaoRoomMappingRevisionRecord, row.current_mapping_revision_id, populate_existing=True
        )
        if mapping is None or mapping.student_id != self.selection.student_id:
            raise KakaoArchiveError(_STALE)
        return owner, row

    def authorize_capture(self, session: Session, admission: KakaoAdmittedSourceInput) -> None:
        """Read authority only for a capture whose accepted source already belongs to this child."""
        owner, room = self.authorize_room(
            session,
            admission.source_binding_id,
            admission.room_id,
            PermissionKey.KAKAO_ARCHIVE_READ,
            lock=False,
        )
        source = KakaoSourceRevisionRecord
        command = KakaoSourceCommandRecord
        pins = {
            pin.source_revision_id: pin
            for pin in self.selection.sources
            if pin.room_id == room.room_id
        }
        observed = session.scalar(
            select(source)
            .join(command, source.command_id == command.command_id)
            .where(
                source.source_revision_id.in_(pins),
                source.room_id == room.room_id,
                source.owner_operator_id == owner,
                source.source_binding_id == admission.source_binding_id,
                source.snapshot_revision_id == admission.snapshot_revision_id,
                source.normalization_revision_id == admission.normalization_revision_id,
                command.capture_attempt_id == admission.capture_identity,
                command.request_sha256 == kakao_command_sha256(admission),
                command.state == "COMPLETED",
            )
        )
        if observed is None:
            raise KakaoArchiveError(_STALE)
        pin = pins[observed.source_revision_id]
        if (
            observed.manifest_artifact_id,
            observed.manifest_artifact_revision_id,
            observed.manifest_sha256,
            observed.manifest_schema_ref,
        ) != (
            pin.resolution.artifact_id,
            pin.resolution.artifact_revision_id,
            pin.resolution.sha256,
            pin.resolution.schema_ref,
        ):
            raise KakaoArchiveError(_STALE)
