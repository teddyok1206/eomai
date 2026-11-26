"""Real Studio → API → existing Catalog socket → isolated PostgreSQL, synthetic contacts."""

from dataclasses import replace
from uuid import uuid4

import pytest
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_student_roster_service import KakaoStudentRosterService
from eom_identity_service.models import OperatorCredentialRecord
from eom_identity_service.service import OperatorService
from eom_operator_identity.contracts import ROLE_PERMISSIONS, PermissionKey, RoleKey
from eom_operator_identity.identifiers import new_credential_id
from sqlalchemy.orm import Session

from tests.integration.test_kakao_archive_storage import create, make_actor
from tests.integration.test_kakao_question_http import question_api, studio_api
from tests.integration.test_kakao_question_storage import question_store as question_store
from tests.integration.test_kakao_roster_storage import SyntheticProtector
from tests.integration.test_kakao_source_storage import source_store as source_store

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]
API = "/api/v1/kakao-archive/roster"
WEB = "/studio" + API


def test_roster_role_and_channel_scope_across_actual_wires(question_store, tmp_path):
    engine, admin, *_ = question_store
    bindings = KakaoArchiveService(engine)
    selected = create(bindings, admin).binding.source_binding_id
    peer = create(bindings, admin).binding.source_binding_id
    assistant = make_actor(engine, role_key="VIEWER")
    reviewer = make_actor(engine, role_key="REVIEWER")
    protector = SyntheticProtector()
    roster = KakaoStudentRosterService(engine, protector)
    accounts = OperatorService(engine)
    # The synthetic Kakao actor fixture has only a live test session. Add the
    # unused disposable credential projected by the normal role management API.
    with Session(engine) as session, session.begin():
        session.add(
            OperatorCredentialRecord(
                operator_credential_id=new_credential_id(),
                operator_id=assistant.operator_id,
                password_hash=accounts.passwords.hash_password(
                    uuid4().hex,
                    username=assistant.operator_id,
                    display_name="Synthetic Kakao owner",
                ),
                password_algorithm="argon2id",
                must_change_password=False,
                password_changed_at=assistant.authentication_time,
            )
        )
    with question_api(question_store, tmp_path, roster=roster) as (api, state, _):
        admin_auth = state.authentication

        def use(actor, role):
            state.authentication = replace(
                admin_auth,
                operator=admin_auth.operator.model_copy(
                    update={"operator_id": actor.operator_id, "roles": (role,)}
                ),
                session_id=actor.session_id,
                authenticated_at=actor.authentication_time,
                permissions=ROLE_PERMISSIONS[role],
            )

        staff_intent = {
            "action": "SET_STAFF",
            "source_binding_id": selected,
            "operator_id": assistant.operator_id,
            "grant": True,
            "expected_resource_version": 0,
        }
        key = {"Idempotency-Key": "roster-staff-test-" + uuid4().hex}
        use(reviewer, RoleKey.REVIEWER)
        assert api.post(API + "/query", json={"action": "CHANNELS"}).status_code == 403
        state.authentication = admin_auth
        assert api.post(API + "/commands", json=staff_intent, headers=key).status_code == 403
        assigned = accounts.assign_role(assistant.operator_id, RoleKey.QNA, admin)
        assert RoleKey.QNA in assigned.roles
        assert PermissionKey.KAKAO_ARCHIVE_QA in assigned.effective_permissions
        assert PermissionKey.KAKAO_ARCHIVE_REMOTE not in assigned.effective_permissions
        use(assistant, RoleKey.QNA)
        assert api.post(API + "/query", json={"action": "CHANNELS"}).json()["data"]["items"] == []
        assert api.post(API + "/commands", json=staff_intent, headers=key).status_code == 403
        state.authentication = admin_auth
        result = api.post(API + "/commands", json=staff_intent, headers=key)
        assert result.status_code == 200, result.text
        assert result.json()["data"]["resource_version"] == 1
        assert (
            api.post(API + "/commands", json=staff_intent, headers=key).json()["data"]
            == result.json()["data"]
        )

        use(assistant, RoleKey.QNA)
        archive = "/api/v1/kakao-archive"
        for path, params in (
            ("/source-bindings", {}),
            ("/manual-sessions/kakaoremotelease_" + "1" * 32, {}),
            ("/manual-captures", {"source_binding_id": selected}),
            (
                "/exports/kakaoexport_" + "1" * 32 + "/file",
                {"source_binding_id": selected, "revision_id": "kakaoexportrev_" + "1" * 32},
            ),
        ):
            assert api.get(archive + path, params=params).status_code == 403, path
        assert (
            api.post(
                archive + "/reports/query", json={"action": "LIST", "source_binding_id": selected}
            ).status_code
            == 403
        )
        assert (
            api.post(
                API + "/query", json={"action": "STAFF", "source_binding_id": selected}
            ).status_code
            == 403
        )
        for round_number in (1, 2):
            with studio_api(api, assistant.operator_id) as (web, csrf):
                headers = {
                    "X-CSRF-Token": csrf,
                    "Idempotency-Key": "roster-student-test-" + str(uuid4()),
                }
                channels = web.post(WEB + "/query", json={"action": "CHANNELS"}, headers=headers)
                assert channels.status_code == 200, channels.text
                assert channels.headers["Cache-Control"] == "no-store"
                assert [row["source_binding_id"] for row in channels.json()["items"]] == [selected]
                assert not channels.json()["items"][0]["can_manage_staff"]
                assert web.post(WEB + "/query", json={"action": "CHANNELS"}).status_code == 403
                denied = web.post(
                    WEB + "/query",
                    json={"action": "STUDENTS", "source_binding_id": peer},
                    headers=headers,
                )
                assert denied.status_code == 403 and "items" not in denied.json()
                if round_number == 1:
                    school_result = web.post(
                        WEB + "/commands",
                        headers=headers,
                        json={
                            "action": "ADD_SCHOOL",
                            "command": {
                                "schema_version": "kakao-school-create/1.0",
                                "source_binding_id": selected,
                                "display_name": "합성고등학교",
                                "area": "합성 지역",
                            },
                        },
                    )
                    assert school_result.status_code == 200, school_result.text
                    school = school_result.json()["school"]
                    payload = {
                        "action": "ENROLL",
                        "command": {
                            "schema_version": "kakao-student-register/1.0",
                            "source_binding_id": selected,
                            "display_name": "합성 학생",
                            "school_id": school["school_id"],
                            "phone": "010-0000-0000",
                        },
                    }
                    failed = web.post(
                        WEB + "/commands", json=payload, headers={"X-CSRF-Token": csrf}
                    )
                    assert failed.status_code == 422
                    assert "010-0000-0000" not in failed.text
                    registered = web.post(WEB + "/commands", json=payload, headers=headers)
                    assert registered.status_code == 200, registered.text
                    assert registered.headers["Cache-Control"] == "no-store"
                    response = registered.json()
                    assert (
                        "010-0000-0000" not in registered.text
                        and "+821000000000" not in registered.text
                    )
                    assert response["student"]["phone_last4"] == "0000"
                    assert (
                        web.post(WEB + "/commands", json=payload, headers=headers).json()
                        == response
                    )
                    replay_key = headers["Idempotency-Key"]
                page = web.post(
                    WEB + "/query",
                    json={"action": "STUDENTS", "source_binding_id": selected},
                    headers=headers,
                )
                assert page.status_code == 200 and page.json()["items"] == [response["student"]]
                assert protector.calls == 1
        # Even a stale permission on the transport must not permit reading or replay.
        revoked = accounts.revoke_role(
            assistant.operator_id,
            RoleKey.QNA,
            admin,
            reason="SYNTHETIC Q&A role withdrawal",
        )
        assert revoked.roles == (RoleKey.VIEWER,)
        assert api.post(API + "/query", json={"action": "CHANNELS"}).status_code == 403
        assert (
            api.post(
                API + "/commands", json=payload, headers={"Idempotency-Key": replay_key}
            ).status_code
            == 403
        )
        assert protector.calls == 1
