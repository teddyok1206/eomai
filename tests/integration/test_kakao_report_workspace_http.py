"""Real isolated DB and Studio/API/Catalog transports; only slot inference is a fixture."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_archive_service import KakaoArchiveService
from eom_catalog_service.kakao_report_batch_execution import (
    KakaoReportBatchExecution,
    ReportWorkflowCompleted,
)
from eom_catalog_service.kakao_report_workspace import KakaoReportWorkspace
from eom_identifiers import sha256_bytes
from eom_identity_service.models import ApiSessionRecord
from eom_kakao_archive_contracts.report_workspace import REPORT_PAGE_SIZE
from eom_operator_identity.contracts import ROLE_PERMISSIONS, RoleKey
from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.integration.test_content_planning_runtime_role import catalog_role as catalog_role
from tests.integration.test_kakao_archive_storage import create, make_actor
from tests.integration.test_kakao_question_http import question_api, studio_api
from tests.integration.test_kakao_question_storage import question_store as question_store
from tests.integration.test_kakao_report_batch import SyntheticWorkflow, _result_artifact
from tests.integration.test_kakao_report_batch import batch_case as batch_case
from tests.integration.test_kakao_report_evidence import (
    report_source_writer as report_source_writer,
)
from tests.integration.test_kakao_report_workflow_admission import (
    catalog_report_case as catalog_report_case,
)
from tests.integration.test_kakao_report_workflow_admission import (
    catalog_report_role as catalog_report_role,
)
from tests.integration.test_kakao_source_storage import source_store as source_store
from tests.unit.test_kakao_concept_materialization import image_bytes

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]
API = "/api/v1/kakao-archive/reports"
WEB = "/studio" + API


def test_disabled_report_returns_unavailable_without_creating_work(question_store, tmp_path):
    with question_api(question_store, tmp_path) as (api, _state, _reads):
        response = api.post(
            API + "/query",
            json={"action": "LIST", "source_binding_id": question_store[-1].source_binding_id},
        )
    assert response.status_code == 503, response.text
    assert response.json()["error_code"] == "CATALOG_APPLICATION_UNAVAILABLE"


@pytest.mark.parametrize("batch_case", [True], indirect=True)
def test_report_studio_retry_restart_and_student_photo_scope(
    catalog_report_case, question_store, tmp_path, monkeypatch
):
    engine, operator, artifacts, command, batches, inputs = catalog_report_case
    runtime = SyntheticWorkflow(engine)
    execution = KakaoReportBatchExecution(batches, inputs, artifacts, runtime)
    workspace = KakaoReportWorkspace(batches, execution, artifacts)
    payload = command.model_dump(mode="json")
    binding = {"source_binding_id": command.source_binding_id}
    key = {"Idempotency-Key": "kakao-report-workspace-" + uuid4().hex}

    with (
        question_api(question_store, tmp_path, reports=workspace) as (api, _state, _reads),
        studio_api(api, operator.operator_id) as (web, csrf),
    ):
        assert web.post(WEB, json=payload, headers=key).status_code == 403
        headers = {**key, "X-CSRF-Token": csrf}
        accepted = web.post(WEB, json=payload, headers=headers)
        assert accepted.status_code == 201, accepted.text
        assert accepted.headers["cache-control"] == "no-store"
        pending = accepted.json()["batch"]
        assert [child["student_id"] for child in pending["children"]] == list(command.student_ids)
        assert web.post(WEB, json=payload, headers=headers).json() == accepted.json()
        assert (
            web.post(
                WEB,
                json={**payload, "student_ids": list(reversed(command.student_ids))},
                headers=headers,
            ).status_code
            == 409
        )
        assert web.post(WEB + "/query", json={**binding, "action": "LIST"}).status_code == 403
        started = web.post(WEB + "/query", json={**binding, "action": "LIST"}, headers=headers)
        assert started.status_code == 200, started.text
        assert started.json()["items"] == [pending]

    batch_id = pending["batch_id"]
    a, b = pending["children"]
    now = datetime.now(UTC)
    for child in (a, b):
        assert execution.advance_once(now=now) == "PREPARED"
        assert execution.advance_once(now=now) == "SUBMITTED"
        submitted, input_sha = runtime.submissions[-1]
        assert submitted == child["child_id"]
        runtime.outcomes[submitted] = ReportWorkflowCompleted(
            _result_artifact(tmp_path, artifacts, input_sha)
        )
        now += timedelta(seconds=6)
        assert execution.advance_once(now=now) == "DRAFT_READY"
    assert execution.advance_once(now=now) == "IDLE"

    restarted = KakaoReportWorkspace(
        batches, KakaoReportBatchExecution(batches, inputs, artifacts, runtime), artifacts
    )
    with (
        question_api(question_store, tmp_path, reports=restarted) as (api, state, _reads),
        studio_api(api, operator.operator_id) as (web, csrf),
    ):
        headers = {**key, "X-CSRF-Token": csrf}
        selected = {**binding, "batch_id": batch_id}
        history = web.post(WEB + "/query", json={**binding, "action": "LIST"}, headers=headers)
        assert history.status_code == 200, history.text
        ready = history.json()["items"][0]
        assert [child["state"] for child in ready["children"]] == ["DRAFT_READY", "DRAFT_READY"]
        assert web.post(WEB, json=payload, headers=headers).json()["batch"] == ready

        def draft(child):
            return web.post(
                WEB + "/query",
                headers=headers,
                json={**selected, "action": "DRAFT", "child_id": child["child_id"]},
            )

        first, second = draft(a), draft(b)
        assert first.status_code == second.status_code == 200, (first.text, second.text)
        assert first.headers["cache-control"] == "no-store"
        assert first.json()["student_id"] == a["student_id"] and first.json()["review_required"]
        assert second.json()["student_id"] == b["student_id"] and second.json()["review_required"]
        assert "개별 질문 하나" in first.text and "다른 학생 질문" not in first.text
        assert "다른 학생 질문" in second.text and "개별 질문 하나" not in second.text
        assert first.json()["photos"] == [
            {"key": "P0001", "relationship": "SOURCE", "message_key": "M0001", "reason": None}
        ]
        assert second.json()["photos"] == []
        assert all(value not in first.text for value in ("artifact_id", "sha256:", "member_path"))
        assert draft(a).json() == first.json()

        def photo_path(child):
            return f"/{batch_id}/children/{child['child_id']}/photos/P0001"

        actual = web.get(WEB + photo_path(a), params=binding)
        expected = image_bytes(size=(64, 48))
        assert actual.status_code == 200 and actual.content == expected
        assert actual.headers["content-type"] == "image/png"
        assert "no-store" in actual.headers["cache-control"]
        assert actual.headers["etag"] == f'"{sha256_bytes(expected)}"'
        assert web.get(WEB + photo_path(b), params=binding).status_code == 404

        admin_auth = state.authentication
        other_admin = make_actor(engine)
        state.authentication = replace(
            admin_auth,
            operator=admin_auth.operator.model_copy(
                update={"operator_id": other_admin.operator_id}
            ),
            session_id=other_admin.session_id,
            authenticated_at=other_admin.authentication_time,
        )
        deny = api.get(API + photo_path(a), params=binding)
        assert deny.status_code in (403, 404) and deny.headers["content-type"] != "image/png"
        qna = make_actor(engine, role_key="QNA")
        state.authentication = replace(
            admin_auth,
            operator=admin_auth.operator.model_copy(
                update={"operator_id": qna.operator_id, "roles": (RoleKey.QNA,)}
            ),
            session_id=qna.session_id,
            authenticated_at=qna.authentication_time,
            permissions=ROLE_PERMISSIONS[RoleKey.QNA],
        )
        assert api.post(API + "/query", json={**binding, "action": "LIST"}).status_code == 403
        assert api.get(API + photo_path(a), params=binding).status_code == 403
        assert len(runtime.submissions) == 2

        state.authentication = admin_auth
        opened_photo_streams = []
        open_member = artifacts.open_verified_member

        def revoke_during_photo_open(**kwargs):
            member = open_member(**kwargs)
            if kwargs["media_type"] == "image/png":
                opened_photo_streams.append(member.stream)
                with Session(engine) as session, session.begin():
                    session.execute(
                        update(ApiSessionRecord)
                        .where(ApiSessionRecord.api_session_id == operator.session_id)
                        .values(revoked_at=datetime.now(UTC))
                    )
            return member

        monkeypatch.setattr(artifacts, "open_verified_member", revoke_during_photo_open)
        revoked = web.get(WEB + photo_path(a), params=binding)
        assert revoked.status_code == 403 and revoked.content != expected
        assert len(opened_photo_streams) == 1 and opened_photo_streams[0].closed


def test_history_cursor_is_keyset_and_cannot_cross_channel(batch_case):
    engine, actor, _artifacts, command, batches, _inputs = batch_case
    records = tuple(
        batches.create(actor, command, idempotency_key="report-history-test-" + uuid4().hex)
        for _ in range(REPORT_PAGE_SIZE + 1)
    )
    ordered = sorted(records, key=lambda value: (value.created_at, value.batch_id), reverse=True)
    channel = command.source_binding_id
    first = batches.history(actor, channel)
    assert first.items == tuple(ordered[:-1]) and first.next_cursor == ordered[-2].batch_id
    assert batches.history(actor, channel, first.next_cursor).items == (ordered[-1],)
    newer = batches.create(actor, command, idempotency_key="report-history-test-" + uuid4().hex)
    assert batches.history(actor, channel).items[0] == newer
    next_page = batches.history(actor, channel, first.next_cursor)
    assert next_page.items == (ordered[-1],) and next_page.next_cursor is None
    other = create(KakaoArchiveService(engine), actor).binding.source_binding_id
    assert not batches.history(actor, other).items
    with pytest.raises(KakaoArchiveError, match="RESOURCE_NOT_FOUND"):
        batches.history(actor, other, first.next_cursor)
