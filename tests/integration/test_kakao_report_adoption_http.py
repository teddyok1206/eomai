"""Actual disposable owners, transports and PDF renderer; no live account or model call."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pymupdf
import pytest
from eom_catalog_service.artifacts import CatalogArtifactService, normalize_catalog_idempotency_key
from eom_catalog_service.kakao_question_models import (
    KakaoQuestionCommandRecord,
    KakaoQuestionRecord,
    KakaoQuestionRevisionRecord,
)
from eom_catalog_service.kakao_question_service import KakaoQuestionService
from eom_catalog_service.kakao_report_batch_execution import (
    KakaoReportBatchExecution,
    ReportWorkflowCompleted,
)
from eom_catalog_service.kakao_report_batch_service import KakaoReportBatchService
from eom_catalog_service.kakao_report_input_store import KakaoReportInputStore
from eom_catalog_service.kakao_report_sources import KakaoReportSources
from eom_catalog_service.kakao_report_workspace import KakaoReportWorkspace
from eom_catalog_service.kakao_source_service import KakaoSourceService
from eom_identity_service.models import ApiSessionRecord
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.models import JobRecord
from sqlalchemy import event, select, text, update
from sqlalchemy.orm import Session

from tests.integration.test_content_planning_runtime_role import catalog_role as catalog_role
from tests.integration.test_kakao_capture_intake import adopt_supervised, png_photo
from tests.integration.test_kakao_capture_intake import capture_intake as capture_intake
from tests.integration.test_kakao_capture_intake import (
    supervised_archive_setup as supervised_archive_setup,
)
from tests.integration.test_kakao_delivery_http import delivery_api
from tests.integration.test_kakao_question_http import studio_api
from tests.integration.test_kakao_report_batch import SyntheticWorkflow, _result_artifact
from tests.integration.test_kakao_room_intake import h as h
from tests.integration.test_kakao_room_intake import intake as intake
from tests.integration.test_kakao_stored_student_pdf import LAYOUTS

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]
BASE = "/studio/api/v1/kakao-archive"


@pytest.mark.parametrize("layout_policy", LAYOUTS)
@pytest.mark.parametrize("restricted", [False, True], ids=["owner", "catalog-role"])
def test_confirmed_photo_from_supervised_report_survives_edit_and_studio_pdf(
    supervised_archive_setup,
    tmp_path,
    layout_policy,
    restricted,
    request,
):
    setup = supervised_archive_setup
    actor, owner_engine = setup.h.actor, setup.h.engine
    source = adopt_supervised(setup)
    state = Path(os.environ["EOM_EXTERNAL_ITEM_TEST_STATE"])
    if restricted and not (state / "runtime.env").is_file():
        pytest.skip("restricted cases need a reconciled guarded disposable runtime role")
    engine = request.getfixturevalue("catalog_role") if restricted else owner_engine
    artifacts = CatalogArtifactService(engine, setup.h.artifacts.settings)
    sources = KakaoSourceService(
        engine,
        artifacts=artifacts,
        authorize_capture=lambda *_: pytest.fail("report adoption must not collect a source"),
    )
    database_errors: list[str] = []

    @event.listens_for(engine, "handle_error")
    def record_sqlstate(context):
        code = getattr(context.original_exception, "sqlstate", None)
        if code:
            database_errors.append(code)

    binding, room = setup.start.source_binding_id, setup.start.room_id
    scopes = KakaoReportSources(engine)
    batches = KakaoReportBatchService(scopes)
    inputs = KakaoReportInputStore(
        scopes,
        sources,
        artifacts,
        ControlFileSetPublisher(engine, artifacts.settings),
        source_commit="b" * 40,
    )
    runtime = SyntheticWorkflow(owner_engine)
    execution = KakaoReportBatchExecution(batches, inputs, artifacts, runtime)
    questions = KakaoQuestionService(engine, artifacts=artifacts, sources=sources)
    store = engine, actor, questions, None, sources, artifacts, None
    scope = {"source_binding_id": binding}
    day = "2026-11-18"
    with (
        delivery_api(
            store,
            tmp_path,
            layout_policy=layout_policy,
            reports=KakaoReportWorkspace(batches, execution, artifacts, questions=questions),
        ) as (api, coordinator, renderer, _exports, _driver, _application),
        studio_api(api, actor.operator_id) as (web, csrf),
    ):

        def post(path, body, key, **extra):
            return web.post(
                BASE + path,
                json=body,
                headers={"X-CSRF-Token": csrf, "Idempotency-Key": key, **extra},
            )

        created = post(
            "/reports",
            {
                **scope,
                "student_ids": [setup.student.student_id],
                "period": {"start_date": day, "end_date_inclusive": day},
            },
            uuid4().hex,
        )
        assert created.status_code == 201, created.text
        batch = created.json()["batch"]
        child = batch["children"][0]["child_id"]
        now = datetime.now(UTC)
        try:
            assert execution.advance_once(now=now) == "PREPARED"
            assert execution.advance_once(now=now) == "SUBMITTED"
            runtime.outcomes[child] = ReportWorkflowCompleted(
                _result_artifact(tmp_path, artifacts, runtime.submissions[-1][1])
            )
            assert execution.advance_once(now=now) == "DRAFT_READY"
        finally:
            if batches.get(actor, binding, batch["batch_id"]).children[0].state not in {
                "DRAFT_READY",
                "FAILED",
            }:
                pending = batches.due(now)
                if pending is not None and pending.status.child_id == child:
                    batches.failed(pending, "KAKAO_REPORT_RETIRED_TEST_FIXTURE", now)

        pin = {**scope, "batch_id": batch["batch_id"], "child_id": child}
        draft = post("/reports/query", {**pin, "action": "DRAFT"}, uuid4().hex)
        assert draft.status_code == 200, draft.text
        assert draft.json()["photos"] == [
            {"key": "P0001", "relationship": "UNLINKED", "message_key": None, "reason": None}
        ]
        assert draft.json()["messages"][0]["known_role"] == "unknown"
        assert (
            web.get(
                BASE + f"/reports/{batch['batch_id']}/children/{child}/photos/P0001", params=scope
            ).content
            == png_photo()
        )
        body = {
            **pin,
            "schema_version": "kakao-report-adoption/1.0",
            "group_ordinal": 1,
            "student_message_keys": ["M0001"],
            "reply_message_keys": ["M0002"],
            "confirmed_photos": [{"photo_key": "P0001", "message_key": "M0001"}],
        }
        key = uuid4().hex
        assert (
            web.post(
                BASE + "/reports/adopt", json=body, headers={"Idempotency-Key": key}
            ).status_code
            == 403
        )
        assert (
            post(
                "/reports/adopt",
                {**body, "expected_result_sha256": source.manifest.sha256},
                uuid4().hex,
            ).status_code
            == 422
        )
        assert (
            post(
                "/reports/adopt", {**body, "student_message_keys": ["M0003"]}, uuid4().hex
            ).status_code
            == 422
        )

        pre_published = None
        if restricted and layout_policy == LAYOUTS[1]:
            # Reproduce the operating incident: the file is committed, while the deferred
            # database trigger rejects adopting the question under the incomplete role.
            with engine.connect() as connection:
                name = connection.scalar(text("SELECT current_user"))
            assert name.startswith("eom_api_test_runtime_")
            role = owner_engine.dialect.identifier_preparer.quote(name)
            with owner_engine.begin() as connection:
                connection.exec_driver_sql(
                    f"REVOKE SELECT ON app.kakao_question_compositions FROM {role}"
                )
            try:
                denied = post("/reports/adopt", body, key)
                assert denied.status_code == 503 and database_errors[-1] == "42501"
                with Session(owner_engine) as session:
                    reserved = session.scalars(
                        select(KakaoQuestionCommandRecord).where(
                            KakaoQuestionCommandRecord.idempotency_scope
                            == "report-candidate/" + room,
                            KakaoQuestionCommandRecord.idempotency_key == key,
                        )
                    ).one()
                    assert reserved.state == "RESERVED"
                    artifact_key = normalize_catalog_idempotency_key(
                        f"kakao:question:{binding}:{reserved.question_revision_id}"
                    )
                    job = session.scalars(
                        select(JobRecord).where(JobRecord.idempotency_key == artifact_key)
                    ).one()
                    assert job.status == "SUCCEEDED"
                    pre_published = reserved.question_revision_id, job.job_id
                    assert session.get(KakaoQuestionRecord, reserved.question_id) is None
            finally:
                with owner_engine.begin() as connection:
                    connection.exec_driver_sql(
                        f"GRANT SELECT ON app.kakao_question_compositions TO {role}"
                    )

        barrier = Barrier(2)

        def adopt():
            barrier.wait(timeout=15)
            result = post("/reports/adopt", body, key)
            assert result.status_code == 201, (result.text, database_errors)
            assert result.headers["cache-control"] == "no-store"
            assert "sha256" not in result.text and "artifact" not in result.text
            return result.json()

        with ThreadPoolExecutor(max_workers=2) as workers:
            first, second = list(workers.map(lambda _: adopt(), range(2)))
        assert {first["replayed"], second["replayed"]} == {True, False}
        assert first["question_revision_id"] == second["question_revision_id"]
        assert first["question_id"] == second["question_id"]
        assert post("/reports/adopt", body, uuid4().hex).status_code == 409
        assert post("/reports/adopt", {**body, "confirmed_photos": []}, key).status_code == 409
        with Session(engine) as session:
            assert (
                len(
                    session.scalars(
                        select(KakaoQuestionRecord).where(KakaoQuestionRecord.room_id == room)
                    ).all()
                )
                == 1
            )

        question_id = first["question_id"]
        original = first["question_revision_id"]
        if pre_published is not None:
            with Session(owner_engine) as session:
                assert pre_published == (
                    original,
                    session.get(KakaoQuestionRevisionRecord, original).publication_job_id,
                )
        base = f"/questions/{question_id}"
        room_scope = {**scope, "room_id": room}

        def open_question(revision):
            view = web.get(BASE + base + "/revisions/" + revision, params=room_scope)
            assert view.status_code == 200, view.text
            return view.json()

        opened = open_question(original)
        assert opened["question"]["student"]["student_id"] == setup.student.student_id
        assert opened["question"]["first_student_at_utc"] is None
        assert [item["kind"] for item in opened["ordered_blocks"]] == ["TEXT", "IMAGE", "TEXT"]
        image = opened["ordered_blocks"][1]["attachment_id"]
        assert (
            web.get(
                BASE + base + f"/revisions/{original}/images/{image}", params=room_scope
            ).content
            == png_photo()
        )
        edit = post(
            base + f"/review?source_binding_id={binding}&room_id={room}",
            {
                "schema_version": "kakao-question-edit/1.0",
                "action": "CONFIRM",
                "parent_revision_id": original,
                "reason": "합성 원문 확인",
                "boundary_confirmed": True,
            },
            uuid4().hex,
            **{"If-Match": '"v1"'},
        )
        assert edit.status_code == 200, edit.text
        revision = edit.json()["question"]["question_revision_id"]
        assert revision != original
        assert open_question(revision)["ordered_blocks"] == opened["ordered_blocks"]
        assert post("/reports/adopt", body, key).json()["question_revision_id"] == original

        packet_body = {
            **scope,
            "schema_version": "kakao-packet-create/1.0",
            "title": "사진 첨부 검증",
            "questions": [{"question_id": question_id, "question_revision_id": revision}],
            "display_start_date": day,
            "display_end_date_inclusive": day,
            "mode": "DRAFT",
            "include_replies": True,
        }
        assert (
            post("/question-packets", {**packet_body, "mode": "FINAL"}, uuid4().hex).status_code
            == 409
        )
        packet_key = uuid4().hex
        packet_response = post("/question-packets", packet_body, packet_key)
        assert packet_response.status_code == 201, packet_response.text
        packet = packet_response.json()["packet"]
        assert post("/question-packets", packet_body, packet_key).json()["packet"] == packet
        export_body = {
            **scope,
            "schema_version": "kakao-export-create/1.0",
            "packet_id": packet["packet_id"],
            "packet_revision_id": packet["packet_revision_id"],
            "student_id": setup.student.student_id,
        }
        export_key = uuid4().hex
        queued = post("/exports", export_body, export_key)
        assert queued.status_code == 202, queued.text
        export_url = BASE + "/exports/" + queued.json()["export"]["export_id"]
        assert coordinator.advance_once() == "COMPLETED"
        completed = web.get(export_url, params=scope).json()
        params = {**scope, "revision_id": completed["export_revision_id"]}
        downloaded = web.get(export_url + "/file", params=params)
        assert downloaded.status_code == 200, downloaded.text
        assert downloaded.content == web.get(export_url + "/file", params=params).content
        with pymupdf.open(stream=downloaded.content, filetype="pdf") as pdf:
            # The study profile places the staff reply after the one-page question.
            assert len(pdf) == completed["page_count"] == (1 if layout_policy == LAYOUTS[0] else 2)
            assert len(pdf[0].get_image_info()) == 1
            assert "질문" in pdf[0].get_text()
            assert "답변" in pdf[-1].get_text()
            if len(pdf) > 1:
                assert not pdf[-1].get_image_info()
        assert post("/exports", export_body, export_key).json()["export"] == completed
        assert coordinator.advance_once() == "IDLE" and renderer.calls == 1
        assert len(runtime.submissions) == 1
        # A successful export and replay never confer ongoing access to original photos.
        with Session(owner_engine) as session, session.begin():
            session.execute(
                update(ApiSessionRecord)
                .where(ApiSessionRecord.api_session_id == actor.session_id)
                .values(revoked_at=datetime.now(UTC))
            )
        assert web.get(export_url + "/file", params=params).status_code == 403
        assert (
            web.get(
                BASE + base + f"/revisions/{revision}/images/{image}", params=room_scope
            ).status_code
            == 403
        )
        assert coordinator.advance_once() == "IDLE" and renderer.calls == 1
