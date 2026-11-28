"""One exact report result and image manifest, with no authority for other peers."""

import json
import os
import socket
from unittest.mock import Mock

import pytest
from eom_catalog_contracts.kakao_report_authorization import (
    REPORT_AUTHORIZATION_OPERATION,
    KakaoReportAuthorizationReply,
    KakaoReportAuthorizationRequest,
)
from eom_catalog_service.application_server import CatalogApplicationServer
from eom_identifiers import canonical_json_bytes, content_sha256, sha256_bytes
from eom_orchestrator.artifacts import commit_file_set_artifact
from eom_orchestrator.kakao_report_execution import (
    KakaoReportExecutionContext,
    stage_kakao_report_result,
)
from eom_orchestrator.worker_exec import _load_image_inputs
from eom_workflow.kakao_report_images import report_photo_image, report_photo_manifest
from eom_workflow.kakao_report_request import REPORT_RESULT_MEMBER
from eom_workflow.kakao_report_result import KakaoReportRoleResult

from tests.unit.test_kakao_concept_materialization import image_bytes
from tests.unit.test_kakao_report_workflow_contracts import ident, message
from tests.unit.test_kakao_report_workflow_contracts import prepared as prepared


@pytest.mark.parametrize("peer", ["runner", "api", "chat", "unknown"])
def test_authorization_operation_can_only_be_called_by_runner_peer(peer):
    server = object.__new__(CatalogApplicationServer)
    server.kakao_report_authorizations = Mock()
    server.allowed_uid = os.getuid() + 1001
    server.chat_owner_uid = os.getuid() + 1002
    server.workflow_runner_uid = os.getuid() + 1003
    if peer != "unknown":
        field = {"runner": "workflow_runner_uid", "api": "allowed_uid", "chat": "chat_owner_uid"}[
            peer
        ]
        setattr(server, field, os.getuid())
    a, b = socket.socketpair()
    with a, b:
        assert server.peer_can_operate(a, REPORT_AUTHORIZATION_OPERATION) == (peer == "runner")


def test_report_authorization_reply_must_bind_the_same_request_and_work(prepared):
    _, work = prepared
    request = KakaoReportAuthorizationRequest(
        workflow_id=ident("workflow"),
        step_run_id=ident("steprun"),
        plan_id=ident("execplan"),
        plan_sha256=sha256_bytes(b"synthetic plan"),
        work_sha256=content_sha256(work),
    )
    reply = KakaoReportAuthorizationReply(
        status="SUCCESS",
        request_sha256=content_sha256(request),
        work_sha256=content_sha256(work),
        error_code=None,
    )
    reply.validate_for(request)
    other = request.model_copy(update={"step_run_id": ident("steprun", "f")})
    with pytest.raises(ValueError, match="REPLY_MISMATCH"):
        reply.validate_for(other)
    with pytest.raises(ValueError):
        KakaoReportAuthorizationRequest.model_validate(
            request.model_dump(mode="json") | {"photo_path": "untrusted.png"}
        )


def test_result_file_is_deterministic_and_does_not_contain_worker_envelope(prepared, tmp_path):
    source, work = prepared
    access = Mock()
    context = KakaoReportExecutionContext(work, access, source.encoded())
    context.reauthorize(work.worker_request())
    access.assert_called_once_with(work)
    frame = message(work)
    result = {
        k: v for k, v in frame.items() if k not in {"request", "attempt", "upstream_artifacts"}
    } | {
        "status": "ok",
        "completed_at": "2026-11-26T11:00:00Z",
        "output": {
            "schema_version": "kakao-report-coupling-result/1.0",
            "input_sha256": work.input_member.sha256,
            "groups": [{"student_message_keys": ["M0001"], "reply_message_keys": []}],
            "photo_candidates": [],
        },
    }
    proposed = KakaoReportRoleResult.model_validate(result)
    prepared_result = context.prepare_result(work.worker_request(), proposed)
    expected_body = result["output"]
    assert prepared_result.result == proposed
    assert prepared_result.event_data() == {
        "kakao_report_candidate_sha256": content_sha256(expected_body),
        "kakao_report_withheld_messages": 0,
        "kakao_report_withheld_groups": 0,
        "kakao_report_withheld_photos": 0,
    }
    root, staging = tmp_path / "nas", tmp_path / "staging"
    root.mkdir()
    staging.mkdir()
    first = stage_kakao_report_result(result=prepared_result.result, staging=staging)
    path = commit_file_set_artifact(first, root)
    second = stage_kakao_report_result(result=proposed, staging=staging)
    assert second.manifest_hash == first.manifest_hash
    assert commit_file_set_artifact(second, root) == path
    body = json.loads((path / REPORT_RESULT_MEMBER).read_bytes())
    assert body == expected_body
    invalid = result["output"] | {
        "groups": [{"student_message_keys": ["M9999"], "reply_message_keys": []}]
    }
    with pytest.raises(ValueError):
        context.prepare_result(
            work.worker_request(),
            KakaoReportRoleResult.model_validate(result | {"output": invalid}),
        )


@pytest.mark.parametrize(
    "replacement", [None, "source/concepts/files/P0001.png", "source/report/photos/P0002.png"]
)
def test_root_checks_exact_report_photo_alias_not_just_document_hash(
    prepared, tmp_path, replacement
):
    _, work = prepared
    original = image_bytes(size=(64, 48))
    photo = work.photos[0]
    photo = photo.model_copy(
        update={
            "source": photo.source.model_copy(update={"sha256": sha256_bytes(original)}),
            "byte_count": len(original),
        }
    )
    file = tmp_path / photo.local_path
    file.parent.mkdir(parents=True)
    file.write_bytes(original)
    file.chmod(0o640)
    plan_id = ident("execplan")
    manifest = report_photo_manifest(
        plan_id, (report_photo_image(photo, index=1, width=64, height=48),)
    )
    body = manifest.model_dump(mode="json", exclude={"manifest_sha256"})
    if replacement is not None:
        body["images"][0]["relative_path"] = replacement
    manifest_path = tmp_path / "codex-image-inputs.json"
    manifest_path.write_bytes(
        canonical_json_bytes(body | {"manifest_sha256": content_sha256(body)})
    )
    manifest_path.chmod(0o640)
    if replacement is None:
        assert _load_image_inputs(
            manifest_path, workspace=tmp_path, group_id=os.getgid(), expected_plan_id=plan_id
        ) == (file,)
    else:
        with pytest.raises(ValueError, match="image values are invalid"):
            _load_image_inputs(
                manifest_path, workspace=tmp_path, group_id=os.getgid(), expected_plan_id=plan_id
            )
