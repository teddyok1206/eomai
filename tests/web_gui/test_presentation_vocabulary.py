from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast, get_args

from eom_api_contracts import HwpxBuildState, HwpxCapabilityState
from eom_item_registry import ItemRevisionState
from eom_kakao_archive_contracts.capture import CollectionState
from eom_web_gui.contracts import (
    AssessmentLearningBatchStatus,
    AssessmentLearningCorpusStatusV2,
    CodexAuthEnrollmentStatusView,
    KnowledgeAnalysisBatchStatus,
    KnowledgeAnalysisQualityReport,
)
from eom_web_gui.material_learning_contracts import RunState, TaskState
from eom_workflow_runner.state_machine import WorkflowState
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
VOCABULARY_PATH = ROOT / "apps/web_gui/eom_web_gui/static/presentation-vocabulary.ko-KR.json"
SCHEMA_PATH = ROOT / "schemas/web-gui/presentation-vocabulary-v1.schema.json"
APP_PATH = ROOT / "apps/web_gui/eom_web_gui/static/app.js"


def _vocabulary() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(VOCABULARY_PATH.read_text(encoding="utf-8")))


def test_presentation_vocabulary_matches_its_draft_2020_12_contract() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    vocabulary = _vocabulary()
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(vocabulary)


def test_material_learning_uses_one_vocabulary_and_covers_typed_states() -> None:
    states = _vocabulary()["domains"]["material_learning"]["states"]
    assert set(states) == set(get_args(RunState)) | set(get_args(TaskState))
    module = (VOCABULARY_PATH.parent / "material-learning.js").read_text()
    assert "const STATES" not in module
    assert 'setStateStatus(badge, "material_learning", value)' in module
    assert states["COMPLETED_WITH_EXCEPTIONS"]["tone"] == "warning"
    assert states["WAITING_FOR_CAPACITY"]["tone"] != "danger"


def test_kakao_bootstrap_states_do_not_claim_collection_is_ready() -> None:
    states = _vocabulary()["domains"]["kakao_archive"]["states"]
    assert set(states) == {
        "DRAFT",
        "ACTIVE",
        "RETIRED",
        "NOT_VERIFIED",
        "UNREVIEWED",
        "CONFIRMED",
        "EXCLUDED",
        "PENDING",
        "RUNNING",
        "COMPLETED",
        "FAILED",
        "NEEDS_LAYOUT_REVIEW",
    }
    assert states["DRAFT"]["tone"] == "neutral"
    assert states["NOT_VERIFIED"]["tone"] == "warning"
    assert "준비" in states["DRAFT"]["label"]
    assert "완료" not in states["DRAFT"]["label"]
    assert states["CONFIRMED"]["label"] == "질문 확인 완료"
    assert states["EXCLUDED"]["tone"] == "neutral"
    assert _vocabulary()["errors"]["KAKAO_ARCHIVE_PRECONDITION_FAILED"]["action"]


def test_kakao_collection_displays_collection_status_not_pdf_status() -> None:
    domains = _vocabulary()["domains"]
    states = domains["kakao_collection"]["states"]
    assert set(states) == set(get_args(CollectionState))
    assert states["COMPLETED"]["label"] == "수집 완료"
    assert states["PARTIAL"]["tone"] == "warning"
    assert states["AUTH_REQUIRED"]["label"] == "카카오 로그인 필요"
    assert domains["kakao_archive"]["states"]["COMPLETED"]["label"] == "PDF 준비 완료"


def test_domain_specific_states_are_human_readable() -> None:
    domains = _vocabulary()["domains"]
    expected = {
        ("workflow", "RUNNING"): "문항 제작 중",
        ("workflow", "COMPLETED"): "문항 등록 완료",
        ("knowledge_analysis", "RUNNING"): "자료 분석 중",
        ("knowledge_analysis", "ACCEPTED"): "분석 완료",
        ("hwpx_build", "VALIDATING"): "HWPX 검증 중",
        ("hwpx_build", "SUCCEEDED"): "다운로드 준비 완료",
        ("hwpx_capability", "READY"): "HWPX 제작 가능",
        ("item_revision", "APPROVED"): "사용 가능",
        ("codex_account", "DRAINING"): "새 작업 중지 중",
        ("codex_account", "USAGE_EXHAUSTED"): "사용량 소진",
    }
    for (domain, raw_state), label in expected.items():
        presentation = domains[domain]["states"][raw_state]
        assert presentation["label"] == label
        assert presentation["label"] != raw_state


def test_backend_state_machines_are_fully_covered_by_presentation_domains() -> None:
    domains = _vocabulary()["domains"]
    expected = {
        "workflow": {value.value for value in WorkflowState},
        "hwpx_build": {value.value for value in HwpxBuildState},
        "hwpx_capability": {value.value for value in HwpxCapabilityState},
        "item_revision": {value.value for value in ItemRevisionState},
        "knowledge_analysis": set(
            get_args(KnowledgeAnalysisBatchStatus.model_fields["state"].annotation)
        ),
    }
    for domain, states in expected.items():
        assert states <= set(domains[domain]["states"]), domain


def test_generic_presentation_covers_typed_cross_surface_states() -> None:
    generic_states = set(_vocabulary()["domains"]["generic"]["states"])
    typed_fields = (
        AssessmentLearningBatchStatus.model_fields["state"],
        AssessmentLearningCorpusStatusV2.model_fields["solution_report_status"],
        CodexAuthEnrollmentStatusView.model_fields["state"],
        KnowledgeAnalysisQualityReport.model_fields["quality_state"],
    )
    expected = {
        state
        for field in typed_fields
        for state in get_args(field.annotation)
        if isinstance(state, str)
    }
    # Codex control commands use this shared presentation boundary while the API model
    # remains open for forward-compatible command implementations.
    expected.add("PROCESSING")
    assert expected <= generic_states


def test_vocabulary_preserves_distinct_pointer_identities() -> None:
    terms = _vocabulary()["terms"]
    assert terms["item_id"]["label"] == "문항 ID"
    assert terms["item_revision_id"]["label"] == "문항 버전 ID"
    assert terms["artifact_revision_id"]["label"] == "결과 파일 버전 ID"
    assert terms["sha256"]["label"] == "내용 검증값"
    assert (
        len(
            {terms[key]["label"] for key in ("item_id", "item_revision_id", "artifact_revision_id")}
        )
        == 3
    )


def test_vocabulary_names_product_surfaces_without_backend_jargon() -> None:
    terms = _vocabulary()["terms"]
    assert terms["execution_preset"]["label"] == "실행 설정"
    assert terms["analysis_batch"]["label"] == "분석 작업"
    assert terms["content_pack_release"]["label"] == "제작 기준 버전"
    assert terms["etag"]["label"] == "동시 편집 확인값"
    assert terms["application_api"]["label"] == "핵심 서비스"
    assert terms["observability"]["label"] == "운영 상태"
    assert terms["database_explorer"]["label"] == "운영 기록"


def test_known_user_errors_have_explanation_and_next_action() -> None:
    errors = _vocabulary()["errors"]
    for code in (
        "HWPX_APPLICATION_REVISION_INELIGIBLE",
        "HWPX_RENDERER_NOT_READY",
        "AUTH_REAUTHENTICATION_REQUIRED",
        "WEB_REQUEST_INVALID",
        "CUSTOMER_SUPPORT_NOT_READY",
        "CUSTOMER_SUPPORT_CONTRACT_INVALID",
        "CONTROL_PRESET_NOT_PUBLISHED",
        "OFFICE_DOCUMENT_CONVERSION_FAILED",
        "OFFICE_DOCUMENT_CONVERSION_OUTPUT_MISSING",
        "OFFICE_DOCUMENT_CONVERTER_UNAVAILABLE",
        "HTTP_500",
    ):
        assert errors[code]["label"]
        assert errors[code]["action"]
        assert code not in errors[code]["label"]


def test_fresh_authentication_requirement_is_not_reported_as_session_expiry() -> None:
    presentation = _vocabulary()["errors"]["AUTH_REAUTHENTICATION_REQUIRED"]
    assert "만료" not in presentation["label"]
    assert "보안 확인" in presentation["label"]
    assert "로그아웃 후 다시 로그인" in presentation["action"]


def test_gui_uses_vocabulary_only_at_the_presentation_boundary() -> None:
    javascript = APP_PATH.read_text(encoding="utf-8")
    assert "await loadPresentationVocabulary();" in javascript
    assert javascript.index("await loadPresentationVocabulary();") < javascript.index(
        "await initializeSession();"
    )
    assert "domains?.[domain]?.states?.[raw] || domains?.generic?.states?.[raw]" in javascript
    assert "element.dataset.rawState = presentation.raw;" in javascript
    assert 'label: "알 수 없는 상태"' in javascript
    assert "throw new StudioApiError(code, requestId);" in javascript
    assert "(기술 코드: ${code})" in javascript

    # Raw protocol values still drive transitions and polling. The vocabulary never changes them.
    assert '["REQUESTED", "RUNNING", "VALIDATING"].includes(value.state)' in javascript
    assert '["QUEUED", "RUNNING"].includes(value.state)' in javascript
    assert 'step.state === "SUCCEEDED"' in javascript
    assert "item_revision_id: revision" in javascript
    assert "require_native_equations: false" in javascript
    assert "require_native_tables: false" in javascript
    assert 'value.renderer_key === "item-revision-auto"' in javascript


def test_vocabulary_asset_contains_no_runtime_endpoint_or_secret_storage() -> None:
    text = VOCABULARY_PATH.read_text(encoding="utf-8")
    assert "http://" not in text
    assert "https://" not in text
    assert "Bearer " not in text
    assert "localStorage" not in text
    assert "sessionStorage" not in text
