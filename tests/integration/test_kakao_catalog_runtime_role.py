"""Exercise the restricted Catalog role, not an owner login, on disposable PostgreSQL."""

import json
from base64 import b64encode
from datetime import UTC, date, datetime
from secrets import token_bytes
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_report_requests import KakaoReportBatchCreate
from eom_catalog_contracts.kakao_student_roster import (
    KakaoRosterRegisterStudent,
    KakaoRosterSchoolCreate,
)
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_report_batch_service import KakaoReportBatchService
from eom_catalog_service.kakao_report_sources import KakaoReportSources
from eom_catalog_service.kakao_roster_composition import build_configured_kakao_roster
from eom_catalog_service.kakao_student_roster_service import KakaoStudentRosterService
from eom_catalog_service.runtime_privileges import catalog_runtime_privileges_ready
from eom_kakao_archive_contracts.report_coupling import KakaoReportPeriod
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from tests.integration.test_content_planning_runtime_role import catalog_role as catalog_role
from tests.integration.test_kakao_archive_storage import create, make_actor
from tests.integration.test_kakao_roster_storage import SyntheticProtector

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


@pytest.mark.parametrize("encrypted", (False, True), ids=("test-adapter", "protected-key-file"))
def test_limited_catalog_can_register_and_replay_without_phone_ciphertext_and_queue_report(
    catalog_role,
    creative_engine,
    tmp_path,
    encrypted,
):
    with catalog_role.connect() as connection:
        assert catalog_runtime_privileges_ready(connection)
    admin = make_actor(creative_engine)
    staff = make_actor(creative_engine, role_key="QNA")
    binding = create(KakaoArchiveService(catalog_role), admin).binding.source_binding_id
    protector = SyntheticProtector()
    if encrypted:
        pytest.importorskip("cryptography")
        vault = tmp_path / "kakao-roster-keys.json"
        vault.write_text(
            json.dumps(
                {
                    "active": "test",
                    "keys": {"test": b64encode(token_bytes(32)).decode("ascii")},
                    "replay": b64encode(token_bytes(32)).decode("ascii"),
                }
            ),
            encoding="ascii",
        )
        vault.chmod(0o400)
        roster = build_configured_kakao_roster(catalog_role, credentials_directory=str(tmp_path))
        assert roster is not None
    else:
        roster = KakaoStudentRosterService(catalog_role, protector)
    assert (
        roster.manage_staff(
            admin, binding, staff.operator_id, grant_access=True, expected_resource_version=0
        )
        == 1
    )
    school = roster.create_school(
        staff,
        KakaoRosterSchoolCreate(
            source_binding_id=binding,
            display_name="합성 권한 고등학교",
        ),
    )
    register = KakaoRosterRegisterStudent(
        source_binding_id=binding,
        school_id=school.school_id,
        display_name="합성 권한 학생",
        phone="010-0000-0000",
    )
    key = "roster-limited-" + uuid4().hex
    student = roster.register_student(staff, register, idempotency_key=key)
    assert roster.register_student(staff, register, idempotency_key=key) == student
    assert roster.list_students(staff, binding) == ((student,), None)
    assert student.phone_last4 == "0000"
    if encrypted:
        with creative_engine.connect() as connection:
            sealed = connection.scalar(
                text(
                    "SELECT sealed_phone FROM app.kakao_student_roster_profiles "
                    "WHERE student_id=:id"
                ),
                {"id": student.student_id},
            )
        assert isinstance(sealed, bytes) and len(sealed) >= 38
        assert b"010-0000-0000" not in sealed and b"+821000000000" not in sealed
    else:
        assert protector.calls == 1
    for SQL in (
        "SELECT sealed_phone FROM app.kakao_student_roster_profiles WHERE false",
        "UPDATE app.kakao_report_children SET source_selection = source_selection WHERE false",
        "UPDATE app.kakao_student_archive_updates SET room_id = room_id WHERE false",
    ):
        with catalog_role.connect() as connection, pytest.raises(ProgrammingError) as denied:
            connection.exec_driver_sql(SQL)
        assert denied.value.orig.sqlstate == "42501"

    batches = KakaoReportBatchService(KakaoReportSources(catalog_role))
    request = KakaoReportBatchCreate(
        source_binding_id=binding,
        student_ids=(student.student_id,),
        period=KakaoReportPeriod(
            start_date=date(2026, 11, 26), end_date_inclusive=date(2026, 11, 26)
        ),
    )
    batch = batches.create(admin, request, idempotency_key="report-limited-" + uuid4().hex)
    child = batches.owned_child(admin, binding, batch.batch_id, batch.children[0].child_id)
    assert batches.failed(child, "KAKAO_REPORT_STUDENT_SOURCE_NOT_READY", datetime.now(UTC))
    assert batches.get(admin, binding, batch.batch_id).children[0].state == "FAILED"
