"""Shared support contracts distinguish authorized private pins from the role request."""

from copy import deepcopy
from pathlib import Path

import pytest
from eom_identifiers import content_sha256, sha256_bytes
from eom_kakao_archive_contracts.report_coupling import KakaoReportCouplingInput
from eom_protocol.artifact_members import ArtifactMemberPointer
from eom_workflow.compiler import compile_definition
from eom_workflow.control_schemas import validate_control_contract
from eom_workflow.kakao_report_plan import KakaoReportExecutionPlan
from eom_workflow.kakao_report_request import (
    REPORT_ROLE_PROTOCOL,
    REPORT_ROLE_RESULT_SCHEMA,
    KakaoReportWork,
    KakaoReportWorkerRequest,
    KakaoReportWorkflowRequest,
    KakaoReportWorkPhoto,
    validate_report_worker_bytes,
)
from eom_workflow.kakao_report_result import KakaoReportRoleResult
from eom_workflow.schemas import (
    constrained_result_schema,
    load_codex_result_schema,
    result_schema_protocol,
    validate_codex_structured_output_schema,
    validate_role_input,
    validate_role_result_for_request,
)

ROOT = Path(__file__).resolve().parents[2]


def ident(prefix, digit="1"):
    return f"{prefix}_{digit * 32}"


def member(name, ref, *, mime="application/json", digest=None, digit="1"):
    return ArtifactMemberPointer(
        artifact_id=ident("artifact", digit),
        artifact_revision_id=ident("rev", digit),
        member_path=name,
        schema_ref=ref,
        media_type=mime,
        sha256=digest or sha256_bytes(name.encode()),
    )


@pytest.fixture
def prepared():
    source = KakaoReportCouplingInput.model_validate(
        {
            "period": {"start_date": "2026-11-26", "end_date_inclusive": "2026-11-26"},
            "evidence_sha256": sha256_bytes(b"synthetic"),
            "windows": [
                {"key": "W01", "order_evidence": "CSV_LOCAL_UNVERIFIED", "boundary_limited": True}
            ],
            "messages": [
                {
                    "key": "M0001",
                    "window_key": "W01",
                    "speaker_key": "S0001",
                    "known_role": "student",
                    "text": "Synthetic study question",
                    "local_date": "2026-11-26",
                    "time_basis": "CSV_LOCAL_UNVERIFIED",
                    "kind": "TEXT",
                }
            ],
            "photos": [{"key": "P0001", "window_key": "W01", "existing_message_key": None}],
        }
    )
    encoded = source.encoded()
    return source, KakaoReportWork(
        child_id=ident("kakaoreportchild"),
        evidence_member=member(
            "report-index.json", "eom://schemas/kakao-archive/report-evidence-index-v1/1.0"
        ),
        input_member=member(
            "report-input.json",
            "eom://schemas/kakao-archive/report-coupling-input-v1/1.0",
            digest=sha256_bytes(encoded),
        ),
        input_bytes=len(encoded),
        photos=(
            KakaoReportWorkPhoto(
                key="P0001",
                byte_count=42,
                source=member(
                    "private/named-source.png",
                    "eom://formats/kakao-archive/source-image/1.0",
                    mime="image/png",
                    digit="2",
                ),
            ),
        ),
    )


def message(work):
    return {
        "schema_version": "1.0",
        "protocol_version": REPORT_ROLE_PROTOCOL,
        "job_id": ident("job"),
        "workflow_id": ident("workflow"),
        "step_run_id": ident("steprun"),
        "role": "support",
        "attempt": 1,
        "request": work.worker_request().model_dump(mode="json"),
        "upstream_artifacts": [],
        "artifact": {
            "logical_artifact_id": ident("artifact", "3"),
            "revision_id": ident("rev", "3"),
            "file_name": "result.json",
            "media_type": "application/json",
        },
    }


def test_role_keeps_private_pointers_out_and_rejects_cross_protocol(prepared):
    source, work = prepared
    private = KakaoReportWorkflowRequest(work_input=work)
    envelope = message(work)
    parsed = validate_role_input(envelope, "support", REPORT_ROLE_PROTOCOL)
    assert isinstance(parsed.request, KakaoReportWorkerRequest)
    assert envelope["request"] == {
        "request_name": "KAKAO_REPORT_REQUEST",
        "input_sha256": work.input_member.sha256,
        "photo_keys": ["P0001"],
    }
    assert work.photos[0].local_path == "source/report/photos/P0001.png"
    assert validate_report_worker_bytes(parsed.request, source.encoded()) == source
    with pytest.raises(ValueError, match="INPUT_HASH"):
        validate_report_worker_bytes(parsed.request, source.encoded() + b" ")
    with pytest.raises(ValueError):
        validate_role_input(envelope, "support", "workflow-role/1.41.0")
    for change in ({"request": private.model_dump(mode="json")}, {"attempt": 2}):
        with pytest.raises(ValueError):
            validate_role_input(envelope | change, "support", REPORT_ROLE_PROTOCOL)
    changed = work.model_dump(mode="json")
    changed["input_member"]["artifact_revision_id"] = ident("rev", "4")
    with pytest.raises(ValueError, match="POINTER_INVALID"):
        KakaoReportWork.model_validate(changed)


def test_canonical_result_and_strict_codex_projection_share_the_exact_request_hash(prepared):
    _, work = prepared
    frame = message(work)
    worker = validate_role_input(frame, "support", REPORT_ROLE_PROTOCOL)
    response = {
        key: value
        for key, value in frame.items()
        if key not in {"attempt", "request", "upstream_artifacts"}
    }
    response.update(
        status="ok",
        completed_at="2026-11-26T13:00:00Z",
        output={
            "schema_version": "kakao-report-coupling-result/1.0",
            "input_sha256": work.input_member.sha256,
            "groups": [{"student_message_keys": ["M0001"], "reply_message_keys": []}],
            "photo_candidates": [],
        },
    )
    checked = validate_role_result_for_request(
        response, "support", REPORT_ROLE_RESULT_SCHEMA, worker
    )
    assert isinstance(checked, KakaoReportRoleResult)
    projection = load_codex_result_schema(REPORT_ROLE_RESULT_SCHEMA)
    validate_codex_structured_output_schema(projection)
    actual = constrained_result_schema(REPORT_ROLE_RESULT_SCHEMA, worker)
    assert actual["$defs"]["KakaoReportOutput"]["properties"]["input_sha256"]["const"] == (
        work.input_member.sha256
    )
    changed = deepcopy(response)
    changed["output"]["input_sha256"] = sha256_bytes(b"other student")
    with pytest.raises(ValueError):
        validate_role_result_for_request(changed, "support", REPORT_ROLE_RESULT_SCHEMA, worker)


def test_plan_and_definition_do_not_point_at_a_slot_or_another_purpose(prepared):
    _, work = prepared
    definition = compile_definition(
        ROOT / "config/workflows/kakao-student-report.v1.yaml", {"support"}
    )
    assert definition.definition.limits.max_step_attempts == 1
    assert result_schema_protocol(REPORT_ROLE_RESULT_SCHEMA) == REPORT_ROLE_PROTOCOL
    step = {
        "step_key": "report",
        "role": "support",
        "model": "test-model",
        "reasoning_effort": "medium",
        "instruction_bundle": {
            "bundle_id": ident("instrbundle"),
            "bundle_revision_id": ident("instrrev"),
            "manifest_artifact": {
                "artifact_id": ident("artifact"),
                "artifact_revision_id": ident("rev"),
                "logical_name": "manifest.json",
                "schema_ref": "eom://schemas/example/bundle/1.0",
                "media_type": "application/json",
                "sha256": sha256_bytes(b"instructions"),
            },
            "manifest_sha256": sha256_bytes(b"instructions"),
        },
        "reference_bundle": None,
        "worker_pool_key": "support",
        "timeout_seconds": 180,
        "sandbox": "read-only",
        "network": "disabled",
        "general_knowledge_mode": "DENIED",
    }
    body = {
        "schema_version": "resolved-execution-plan/44.0",
        "plan_id": ident("execplan"),
        "workflow_id": ident("workflow"),
        "workload_class": "KNOWLEDGE_ANALYSIS",
        "preset_id": ident("execpreset"),
        "preset_revision_id": ident("execpresetrev"),
        "preset_sha256": sha256_bytes(b"preset"),
        "workflow_definition_key": "kakao-student-report",
        "workflow_definition_version": "1.0.0",
        "workflow_definition_sha256": definition.sha256,
        "work_input": work.model_dump(mode="json"),
        "capacity_policy_revision_id": ident("capacityrev"),
        "steps": [step],
        "resolver_version": "44.0.0",
        "resolved_at": "2026-11-26T13:00:00Z",
    }
    plan = body | {"plan_sha256": content_sha256(body)}
    validate_control_contract("resolved-execution-plan-v44", plan)
    assert KakaoReportExecutionPlan.model_validate(plan).work_input == work
    changed = body | {"steps": [step | {"worker_pool_key": "chat"}]}
    with pytest.raises(ValueError, match="PLAN_PURPOSE_INVALID"):
        KakaoReportExecutionPlan.model_validate(changed | {"plan_sha256": content_sha256(changed)})
