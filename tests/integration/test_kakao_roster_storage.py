"""Private roster schema on guarded disposable PostgreSQL, no real student data."""

from datetime import UTC, datetime
from hashlib import sha256
from hmac import digest
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_student_roster import (
    KakaoRosterRegisterStudent,
    KakaoRosterSchoolCreate,
)
from eom_catalog_contracts.kakao_students import KakaoStudentCreate
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_student_models import (
    KakaoRosterSchoolRecord,
    KakaoRosterStaffGrantRecord,
    KakaoStudentDisplayRevisionRecord,
    KakaoStudentRosterProfileRecord,
)
from eom_catalog_service.kakao_student_roster_service import (
    KakaoStudentRosterService,
    SealedKakaoRosterPhone,
)
from eom_catalog_service.kakao_student_service import KakaoStudentService
from eom_identity_service.models import OperatorRoleAssignmentRecord, RoleRecord
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.integration.test_kakao_archive_storage import create, make_actor

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


def create_school(connection, owner: str, *, area: str | None = None) -> str:
    school_id = "kakaoschool_" + uuid4().hex
    connection.execute(
        insert(KakaoRosterSchoolRecord).values(
            school_id=school_id,
            owner_operator_id=owner,
            display_name="합성 고등학교",
            area=area,
            normalized_name="합성 고등학교",
            normalized_area=area or "",
            created_at=datetime.now(UTC),
            created_by=owner,
        )
    )
    return school_id


def test_school_identity_unique_in_owner_and_region_only(creative_engine):
    one, two = make_actor(creative_engine), make_actor(creative_engine)
    with creative_engine.begin() as connection:
        first = create_school(connection, one.operator_id)
        assert create_school(connection, one.operator_id, area="합성시") != first
        assert create_school(connection, two.operator_id) != first
    with (
        creative_engine.begin() as connection,
        pytest.raises(IntegrityError, match="uq_kakao_roster_school_key"),
    ):
        create_school(connection, one.operator_id)


def test_profile_and_staff_cannot_cross_the_channel_or_school_owner(creative_engine):
    owner, other, staff = (make_actor(creative_engine) for _ in range(3))
    bindings = KakaoArchiveService(creative_engine)
    binding = create(bindings, owner).binding.source_binding_id
    wrong_binding = create(bindings, other).binding.source_binding_id
    student = (
        KakaoStudentService(creative_engine)
        .create_student(
            owner,
            KakaoStudentCreate(display_name="합성 학생"),
            idempotency_key="roster-storage-fixture-" + uuid4().hex,
        )
        .student
    )
    with creative_engine.begin() as connection:
        school_id = create_school(connection, owner.operator_id)
        wrong_school = create_school(connection, other.operator_id)

    now = datetime.now(UTC)
    grant = dict(
        source_binding_id=binding,
        staff_operator_id=staff.operator_id,
        owner_operator_id=owner.operator_id,
        resource_version=1,
        granted_at=now,
    )
    profile = dict(
        student_id=student.student_id,
        owner_operator_id=owner.operator_id,
        source_binding_id=binding,
        school_id=school_id,
        sealed_phone=b"synthetic-contact-envelope-placeholder-01",
        seal_key_id="synthetic",
        phone_last4="0000",
        resource_version=1,
        created_at=now,
        updated_at=now,
        created_by=staff.operator_id,
        updated_by=staff.operator_id,
    )
    for override, expected in (
        (dict(school_id=wrong_school), "fk_kakao_roster_profile_school"),
        (dict(source_binding_id=wrong_binding), "fk_kakao_roster_profile_binding"),
        (dict(sealed_phone=b"01000000000"), "ck_kakao_roster_phone_envelope"),
    ):
        with creative_engine.begin() as connection, pytest.raises(IntegrityError, match=expected):
            connection.execute(insert(KakaoStudentRosterProfileRecord).values(profile | override))
    with (
        creative_engine.begin() as connection,
        pytest.raises(IntegrityError, match="fk_kakao_roster_grant_binding"),
    ):
        connection.execute(
            insert(KakaoRosterStaffGrantRecord).values(grant | {"source_binding_id": wrong_binding})
        )
    with creative_engine.begin() as connection:
        connection.execute(insert(KakaoRosterStaffGrantRecord).values(grant))
        connection.execute(insert(KakaoStudentRosterProfileRecord).values(profile))


class SyntheticProtector:
    """Opaque fixture only, not an operational encryption implementation."""

    calls = 0

    def seal(self, phone, *, binding):
        self.calls += 1
        return SealedKakaoRosterPhone("fixture", sha256(binding + phone.encode()).digest())

    def replay_digest(self, request):
        return "sha256:" + digest(b"fixture-key-no-real-student", request, "sha256").hex()


def test_delegated_staff_can_enroll_student_without_receiving_archive_authority(creative_engine):
    admin = make_actor(creative_engine)
    assistant = make_actor(creative_engine, role_key="QNA")
    other = make_actor(creative_engine)
    ordinary = make_actor(creative_engine, role_key="REVIEWER")
    bindings = KakaoArchiveService(creative_engine)
    binding = create(bindings, admin).binding.source_binding_id
    elsewhere = create(bindings, other).binding.source_binding_id
    protector = SyntheticProtector()
    roster = KakaoStudentRosterService(creative_engine, protector)
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        roster.list_schools(assistant, binding)
    assert roster.list_channels(assistant) == ()
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        roster.manage_staff(
            admin, binding, ordinary.operator_id, grant_access=True, expected_resource_version=0
        )
    assert (
        roster.manage_staff(
            admin, binding, assistant.operator_id, grant_access=True, expected_resource_version=0
        )
        == 1
    )
    assert tuple(channel.source_binding_id for channel in roster.list_channels(assistant)) == (
        binding,
    )
    assert not roster.list_channels(assistant)[0].can_manage_staff
    assert roster.list_channels(admin)[0].can_manage_staff
    assert next(
        row for row in roster.list_staff(admin, binding) if row.operator_id == assistant.operator_id
    ).granted
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        roster.list_staff(assistant, binding)
    command = KakaoRosterSchoolCreate(source_binding_id=binding, display_name="합성   고등학교")
    school = roster.create_school(assistant, command)
    normal = KakaoRosterSchoolCreate(source_binding_id=binding, display_name="합성 고등학교")
    assert roster.create_school(admin, normal) == school
    assert roster.list_schools(assistant, binding, search="합성 고등") == (school,)
    register = KakaoRosterRegisterStudent(
        source_binding_id=binding,
        display_name="합성 학생",
        school_id=school.school_id,
        phone="010-0000-0000",
    )
    key = "roster-enroll-test-" + uuid4().hex
    student = roster.register_student(assistant, register, idempotency_key=key)
    assert roster.register_student(assistant, register, idempotency_key=key) == student
    assert roster.list_students(assistant, binding) == ((student,), None)
    assert roster.list_students(admin, binding) == ((student,), None)
    assert roster.list_students(assistant, binding, cursor=student.student_id) == ((), None)
    assert protector.calls == 1 and register.phone not in student.model_dump_json()
    with pytest.raises(KakaoArchiveError, match="IDEMPOTENCY_CONFLICT"):
        roster.register_student(
            assistant, register.model_copy(update={"phone": "+821000000001"}), idempotency_key=key
        )
    with Session(creative_engine) as session:
        row = session.get(KakaoStudentRosterProfileRecord, student.student_id)
        rev = session.get(KakaoStudentDisplayRevisionRecord, student.display_revision_id)
        assert row.owner_operator_id == admin.operator_id
        assert row.created_by == rev.created_by == assistant.operator_id
        assert register.phone.encode() not in row.sealed_phone and row.phone_last4 == "0000"
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        roster.list_students(assistant, elsewhere)
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        bindings.get_binding(assistant, binding)
    # A previously granted channel is not a substitute for a current Q&A role.
    with creative_engine.begin() as connection:
        connection.execute(
            update(OperatorRoleAssignmentRecord)
            .where(
                OperatorRoleAssignmentRecord.operator_id == assistant.operator_id,
                OperatorRoleAssignmentRecord.role_id
                == select(RoleRecord.role_id).where(RoleRecord.role_key == "QNA").scalar_subquery(),
            )
            .values(revoked_at=datetime.now(UTC), revoked_by=admin.operator_id)
        )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        roster.register_student(assistant, register, idempotency_key=key)
    assert (
        roster.manage_staff(
            admin, binding, assistant.operator_id, grant_access=False, expected_resource_version=1
        )
        == 2
    )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        roster.register_student(assistant, register, idempotency_key=key)
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        roster.list_channels(assistant)
    assert roster.list_students(admin, binding) == ((student,), None)
