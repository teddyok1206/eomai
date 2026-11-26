"""Read-only background access to the exact already-adopted supervised archive source."""

from dataclasses import dataclass

from eom_catalog_contracts.kakao_source import (
    SUPERVISED_SOURCE_RESOLUTION_REF,
    KakaoAdmittedSourceInput,
    KakaoSupervisedSourceAdmission,
)
from eom_operator_identity import PermissionKey
from sqlalchemy import select
from sqlalchemy.orm import Session

from .kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_current_operator,
    read_owned_kakao_room_scope,
)
from .kakao_archive_commands import kakao_command_sha256
from .kakao_room_models import KakaoRoomRecord
from .kakao_source_models import KakaoSourceCommandRecord, KakaoSourceRevisionRecord
from .kakao_student_archive_updates import KakaoStudentArchiveUpdate

_DENIED = "KAKAO_ARCHIVE_PERMISSION_DENIED"
_STALE = "KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED"


@dataclass(frozen=True, slots=True)
class AcceptedSupervisedArchiveRead:
    obligation: KakaoStudentArchiveUpdate

    def authorize_operator(self, session: Session, permission: PermissionKey) -> str:
        if permission is not PermissionKey.KAKAO_ARCHIVE_READ:
            raise KakaoArchiveError(_DENIED)
        return authorize_kakao_current_operator(
            session,
            operator_id=self.obligation.owner_operator_id,
            permission=permission,
            admin_only=True,
        )

    def authorize_room(
        self,
        session: Session,
        binding: str,
        room: str,
        permission: PermissionKey,
        *,
        lock: bool,
    ) -> tuple[str, KakaoRoomRecord]:
        update = self.obligation
        if lock or (binding, room) != (update.source_binding_id, update.room_id):
            raise KakaoArchiveError(_DENIED)
        owner = self.authorize_operator(session, permission)
        record = read_owned_kakao_room_scope(session, owner, binding, room, lock=False)
        if record.current_mapping_revision_id != update.mapping_revision_id:
            raise KakaoArchiveError(_STALE)
        return owner, record

    def authorize_capture(self, session: Session, admission: KakaoAdmittedSourceInput) -> None:
        update = self.obligation
        if not isinstance(admission, KakaoSupervisedSourceAdmission) or (
            admission.capture_identity != update.capture_attempt_id
        ):
            raise KakaoArchiveError(_STALE)
        owner, _ = self.authorize_room(
            session,
            admission.source_binding_id,
            admission.room_id,
            PermissionKey.KAKAO_ARCHIVE_READ,
            lock=False,
        )
        source, command = KakaoSourceRevisionRecord, KakaoSourceCommandRecord
        accepted = session.scalar(
            select(command.command_id)
            .join(source, source.command_id == command.command_id)
            .where(
                source.source_revision_id == update.source_revision_id,
                source.owner_operator_id == owner,
                source.source_binding_id == update.source_binding_id,
                source.room_id == update.room_id,
                source.resource_version == update.source_resource_version,
                source.manifest_schema_ref == SUPERVISED_SOURCE_RESOLUTION_REF,
                command.capture_attempt_id == update.capture_attempt_id,
                command.state == "COMPLETED",
                command.request_sha256 == kakao_command_sha256(admission),
            )
        )
        if accepted is None:
            raise KakaoArchiveError(_STALE)
