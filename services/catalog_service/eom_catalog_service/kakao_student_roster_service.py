"""Register students under a narrowly delegated private Kakao roster scope."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from eom_catalog_contracts.kakao_student_roster import (
    KakaoRosterRegisterStudent,
    KakaoRosterSchool,
    KakaoRosterSchoolCreate,
    KakaoRosterStudent,
    kakao_roster_school_key,
)
from eom_identifiers import canonical_json_bytes
from eom_identity_service.repository import active_role_assignments
from eom_operator_identity.contracts import ActorContext, PermissionKey, RoleKey
from eom_orchestrator.database import build_session_factory
from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_actor,
    authorize_kakao_current_operator,
)
from .kakao_archive_commands import lock_kakao_intent, validate_kakao_idempotency_key
from .kakao_archive_models import KakaoChannelBindingRecord
from .kakao_student_models import (
    KakaoRosterSchoolRecord,
    KakaoRosterStaffGrantRecord,
    KakaoStudentCommandRecord,
    KakaoStudentDisplayRevisionRecord,
    KakaoStudentRecord,
    KakaoStudentRosterProfileRecord,
)
from .kakao_student_service import insert_initial_kakao_student

_DENIED = "KAKAO_ARCHIVE_PERMISSION_DENIED"
_BINDING = re.compile(r"kakaobinding_[0-9a-f]{32}")
_OPERATOR = re.compile(r"operator_[0-9a-f]{32}")
_KEY_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class SealedKakaoRosterPhone:
    key_id: str
    payload: bytes = field(repr=False)


class KakaoRosterPhoneProtector(Protocol):
    """Supplied by the protected Catalog deployment; never a worker capability."""

    def seal(self, phone: str, *, binding: bytes) -> SealedKakaoRosterPhone: ...

    def replay_digest(self, request: bytes) -> str:
        """A stable keyed digest; ordinary SHA would expose the low-entropy input to guessing."""
        ...


@dataclass(frozen=True, slots=True)
class _Scope:
    actor: str
    owner: str
    binding: str


def _school(row: KakaoRosterSchoolRecord) -> KakaoRosterSchool:
    return KakaoRosterSchool(school_id=row.school_id, display_name=row.display_name, area=row.area)


class KakaoStudentRosterService:
    """Only schools and student roster data, not rooms, captures, files, or provider actions."""

    def __init__(self, engine: Engine, protector: KakaoRosterPhoneProtector) -> None:
        self._sessions = build_session_factory(engine)
        self._protector = protector

    @staticmethod
    def _require_qna(session: Session, principal: str) -> None:
        authorize_kakao_current_operator(
            session, operator_id=principal, permission=PermissionKey.KAKAO_ARCHIVE_QA
        )
        if not any(
            role.role_key == RoleKey.QNA for _, role in active_role_assignments(session, principal)
        ):
            raise KakaoArchiveError(_DENIED)

    @staticmethod
    def _scope(
        session: Session, actor: ActorContext, binding_id: str, *, lock: bool, owner_only: bool
    ) -> _Scope:
        if _BINDING.fullmatch(binding_id) is None:
            raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
        principal = authorize_kakao_actor(
            session, actor, PermissionKey.SYSTEM_READ, now=datetime.now(UTC)
        )
        statement = (
            select(KakaoChannelBindingRecord)
            .where(KakaoChannelBindingRecord.source_binding_id == binding_id)
            .execution_options(populate_existing=True)
        )
        binding = session.scalar(statement.with_for_update() if lock else statement)
        if binding is None or binding.state == "RETIRED":
            raise KakaoArchiveError(_DENIED)
        owner = binding.owner_operator_id
        if principal != owner:
            if owner_only:
                raise KakaoArchiveError(_DENIED)
            KakaoStudentRosterService._require_qna(session, principal)
            grant_query = (
                select(KakaoRosterStaffGrantRecord)
                .where(
                    KakaoRosterStaffGrantRecord.source_binding_id == binding_id,
                    KakaoRosterStaffGrantRecord.staff_operator_id == principal,
                    KakaoRosterStaffGrantRecord.owner_operator_id == owner,
                    KakaoRosterStaffGrantRecord.revoked_at.is_(None),
                )
                .execution_options(populate_existing=True)
            )
            if session.scalar(grant_query.with_for_update() if lock else grant_query) is None:
                raise KakaoArchiveError(_DENIED)
        # The actual assistant retains their identity, and even delegated work stops
        # when its binding owner is no longer a valid administrator of this roster.
        authorize_kakao_current_operator(
            session, operator_id=owner, permission=PermissionKey.KAKAO_ARCHIVE_EDIT, admin_only=True
        )
        return _Scope(principal, owner, binding_id)

    def manage_staff(
        self,
        actor: ActorContext,
        binding_id: str,
        staff_operator_id: str,
        *,
        grant_access: bool,
        expected_resource_version: int,
    ) -> int:
        if _OPERATOR.fullmatch(staff_operator_id) is None or expected_resource_version < 0:
            raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
        with self._sessions.begin() as session:
            scope = self._scope(session, actor, binding_id, lock=True, owner_only=True)
            if staff_operator_id == scope.owner:
                raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
            row = session.get(KakaoRosterStaffGrantRecord, (binding_id, staff_operator_id))
            current = 0 if row is None else row.resource_version
            if current != expected_resource_version:
                raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
            now = datetime.now(UTC)
            if grant_access:
                self._require_qna(session, staff_operator_id)
                if row is None:
                    session.add(
                        KakaoRosterStaffGrantRecord(
                            source_binding_id=binding_id,
                            staff_operator_id=staff_operator_id,
                            owner_operator_id=scope.owner,
                            resource_version=1,
                            granted_at=now,
                        )
                    )
                    return 1
                if row.revoked_at is not None:
                    row.revoked_at = None
                    row.granted_at = now
                    row.resource_version += 1
            elif row is not None and row.revoked_at is None:
                row.revoked_at = now
                row.resource_version += 1
            return row.resource_version if row is not None else 0

    def list_schools(
        self, actor: ActorContext, binding_id: str, *, search: str | None = None
    ) -> tuple[KakaoRosterSchool, ...]:
        with self._sessions.begin() as session:
            scope = self._scope(session, actor, binding_id, lock=False, owner_only=False)
            statement = select(KakaoRosterSchoolRecord).where(
                KakaoRosterSchoolRecord.owner_operator_id == scope.owner
            )
            if search is not None and search.strip():
                if len(search) > 128:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
                prefix, _ = kakao_roster_school_key(search, None)
                statement = statement.where(
                    KakaoRosterSchoolRecord.normalized_name.startswith(prefix, autoescape=True)
                )
            rows = session.scalars(
                statement.order_by(
                    KakaoRosterSchoolRecord.normalized_name,
                    KakaoRosterSchoolRecord.normalized_area,
                    KakaoRosterSchoolRecord.school_id,
                ).limit(100)
            )
            result = tuple(map(_school, rows))
            if self._scope(session, actor, binding_id, lock=False, owner_only=False) != scope:
                raise KakaoArchiveError(_DENIED)
            return result

    def create_school(
        self, actor: ActorContext, command: KakaoRosterSchoolCreate
    ) -> KakaoRosterSchool:
        command = KakaoRosterSchoolCreate.model_validate(command.model_dump(mode="json"))
        name, area = kakao_roster_school_key(command.display_name, command.area)
        if len(name) > 256 or len(area) > 256:
            raise KakaoArchiveError("KAKAO_ARCHIVE_REQUEST_INVALID")
        with self._sessions.begin() as session:
            scope = self._scope(
                session, actor, command.source_binding_id, lock=True, owner_only=False
            )
            session.execute(
                insert(KakaoRosterSchoolRecord)
                .values(
                    school_id="kakaoschool_" + uuid4().hex,
                    owner_operator_id=scope.owner,
                    display_name=command.display_name,
                    area=command.area,
                    normalized_name=name,
                    normalized_area=area,
                    created_at=datetime.now(UTC),
                    created_by=scope.actor,
                )
                .on_conflict_do_nothing(constraint="uq_kakao_roster_school_key")
            )
            result = session.execute(
                select(KakaoRosterSchoolRecord).where(
                    KakaoRosterSchoolRecord.owner_operator_id == scope.owner,
                    KakaoRosterSchoolRecord.normalized_name == name,
                    KakaoRosterSchoolRecord.normalized_area == area,
                )
            ).scalar_one()
            return _school(result)

    @staticmethod
    def _entry(
        revision: KakaoStudentDisplayRevisionRecord,
        school: KakaoRosterSchoolRecord,
        phone_last4: str,
    ) -> KakaoRosterStudent:
        return KakaoRosterStudent(
            student_id=revision.student_id,
            display_revision_id=revision.display_revision_id,
            display_name=revision.display_name,
            phone_last4=phone_last4,
            school=_school(school),
        )

    def register_student(
        self, actor: ActorContext, command: KakaoRosterRegisterStudent, *, idempotency_key: str
    ) -> KakaoRosterStudent:
        command = KakaoRosterRegisterStudent.model_validate(command.model_dump(mode="json"))
        key = validate_kakao_idempotency_key(idempotency_key)
        with self._sessions.begin() as session:
            scope = self._scope(
                session, actor, command.source_binding_id, lock=True, owner_only=False
            )
            replay_scope = f"roster:{scope.binding}:{scope.actor}"
            lock_kakao_intent(session, scope.owner, replay_scope, key)
            digest = self._protector.replay_digest(
                canonical_json_bytes(
                    dict(
                        owner=scope.owner,
                        actor=scope.actor,
                        command=command.model_dump(mode="json"),
                    )
                )
            )
            if _DIGEST.fullmatch(digest) is None:
                raise KakaoArchiveError("KAKAO_ROSTER_PHONE_PROTECTION_UNAVAILABLE")
            school = session.scalar(
                select(KakaoRosterSchoolRecord).where(
                    KakaoRosterSchoolRecord.school_id == command.school_id,
                    KakaoRosterSchoolRecord.owner_operator_id == scope.owner,
                )
            )
            if school is None:
                raise KakaoArchiveError("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND")
            prior = session.scalar(
                select(KakaoStudentCommandRecord).where(
                    KakaoStudentCommandRecord.owner_operator_id == scope.owner,
                    KakaoStudentCommandRecord.idempotency_scope == replay_scope,
                    KakaoStudentCommandRecord.idempotency_key == key,
                )
            )
            if prior is not None:
                if prior.request_sha256 != digest:
                    raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
                rev = session.get(
                    KakaoStudentDisplayRevisionRecord, prior.result_display_revision_id
                )
                profile = session.get(KakaoStudentRosterProfileRecord, prior.student_id)
                if (
                    rev is None
                    or profile is None
                    or rev.student_id != profile.student_id
                    or profile.school_id != school.school_id
                    or (profile.owner_operator_id, profile.source_binding_id)
                    != (scope.owner, scope.binding)
                ):
                    raise KakaoArchiveError("KAKAO_ARCHIVE_STORED_STUDENT_INVALID")
                return self._entry(rev, school, profile.phone_last4)

            now = datetime.now(UTC)
            student, rev = insert_initial_kakao_student(
                session,
                owner=scope.owner,
                created_by=scope.actor,
                display_name=command.display_name,
                now=now,
            )
            phone = self._protector.seal(
                command.phone,
                binding=canonical_json_bytes(
                    dict(
                        owner=scope.owner,
                        binding=scope.binding,
                        student=student.student_id,
                    )
                ),
            )
            if _KEY_ID.fullmatch(phone.key_id) is None or not 32 <= len(phone.payload) <= 128:
                raise KakaoArchiveError("KAKAO_ROSTER_PHONE_PROTECTION_UNAVAILABLE")
            profile = KakaoStudentRosterProfileRecord(
                student_id=student.student_id,
                owner_operator_id=scope.owner,
                school_id=school.school_id,
                source_binding_id=scope.binding,
                sealed_phone=phone.payload,
                seal_key_id=phone.key_id,
                phone_last4=command.phone[-4:],
                resource_version=1,
                created_at=now,
                updated_at=now,
                created_by=scope.actor,
                updated_by=scope.actor,
            )
            session.add(profile)
            session.add(
                KakaoStudentCommandRecord(
                    command_id="kakaocommand_" + uuid4().hex,
                    owner_operator_id=scope.owner,
                    student_id=student.student_id,
                    idempotency_scope=replay_scope,
                    idempotency_key=key,
                    request_sha256=digest,
                    request_id=actor.request_id,
                    action="CREATE",
                    result_display_revision_id=rev.display_revision_id,
                    completed_at=now,
                )
            )
            return self._entry(rev, school, profile.phone_last4)

    def list_students(self, actor: ActorContext, binding_id: str) -> tuple[KakaoRosterStudent, ...]:
        with self._sessions.begin() as session:
            scope = self._scope(session, actor, binding_id, lock=False, owner_only=False)
            rows = session.execute(
                select(
                    KakaoStudentDisplayRevisionRecord,
                    KakaoRosterSchoolRecord,
                    KakaoStudentRosterProfileRecord.phone_last4,
                )
                .join_from(
                    KakaoStudentRosterProfileRecord,
                    KakaoStudentRecord,
                    KakaoStudentRecord.student_id == KakaoStudentRosterProfileRecord.student_id,
                )
                .join(
                    KakaoStudentDisplayRevisionRecord,
                    KakaoStudentDisplayRevisionRecord.display_revision_id
                    == KakaoStudentRecord.current_display_revision_id,
                )
                .join(
                    KakaoRosterSchoolRecord,
                    KakaoRosterSchoolRecord.school_id == KakaoStudentRosterProfileRecord.school_id,
                )
                .where(
                    KakaoStudentRosterProfileRecord.owner_operator_id == scope.owner,
                    KakaoStudentRosterProfileRecord.source_binding_id == scope.binding,
                    KakaoStudentRecord.state == "ACTIVE",
                )
                .order_by(KakaoStudentRosterProfileRecord.student_id)
                .limit(100)
            )
            result = tuple(
                self._entry(revision, school, masked) for revision, school, masked in rows
            )
            if self._scope(session, actor, binding_id, lock=False, owner_only=False) != scope:
                raise KakaoArchiveError(_DENIED)
            return result
