from __future__ import annotations

from collections.abc import MutableMapping
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest
import yaml
from eom_catalog_contracts import (
    CATALOG_APPLICATION_SCHEMA_ROUTES,
    catalog_application_schema_route,
)
from eom_workflow import (
    WORKFLOW_ADMISSION_BY_IDENTITY,
    AgentStep,
    compile_definition,
    compile_definition_data,
    workflow_definition_is_admitted,
)
from eom_workflow.definition_execution_protocol import definition_execution_protocol
from eom_workflow.schemas import result_schema_protocol
from eom_workflow_runner.errors import WorkflowError
from eom_workflow_runner.models import WorkflowDefinitionRecord
from eom_workflow_runner.repository import (
    admitted_workflow_definition,
    import_workflow_definition,
    workflow_definition_admission_statuses,
)

ROOT = Path(__file__).resolve().parents[2]
ROLES = {"authoring", "image", "review", "item_management", "support"}

ADMITTED_DEFINITIONS = {
    ("customer-support", "1.0.0"): "customer-support.v1.yaml",
    ("pdf-document-review", "1.0.0"): "pdf-document-review.v1.yaml",
    ("pdf-document-review", "1.1.0"): "pdf-document-review.v1.1.yaml",
    ("pdf-document-review", "1.2.0"): "pdf-document-review.v1.2.yaml",
    ("pdf-document-review", "1.3.0"): "pdf-document-review.v1.3.yaml",
    ("pdf-document-review", "1.4.0"): "pdf-document-review.v1.4.yaml",
    ("item-inference-transfer-comparison", "1.0.0"): ("item-inference-transfer-comparison.v1.yaml"),
    ("generic-item-development", "1.8.0"): "generic-item-development.v1.8.yaml",
    ("generic-item-development", "1.9.0"): "generic-item-development.v1.9.yaml",
    ("generic-item-development", "1.10.0"): "generic-item-development.v1.10.yaml",
    ("generic-item-development", "1.11.0"): "generic-item-development.v1.11.yaml",
    ("generic-item-development", "1.12.0"): "generic-item-development.v1.12.yaml",
    ("generic-item-development", "1.13.0"): "generic-item-development.v1.13.yaml",
    ("generic-item-development", "1.14.0"): "generic-item-development.v1.14.yaml",
    ("generic-item-development", "1.15.0"): "generic-item-development.v1.15.yaml",
    ("generic-item-development", "1.16.0"): "generic-item-development.v1.16.yaml",
    ("knowledge-analysis", "1.0.0"): "knowledge-analysis.v1.yaml",
    ("knowledge-analysis", "4.0.0"): "knowledge-analysis.v4.yaml",
    ("knowledge-analysis", "8.0.0"): "knowledge-analysis.v8.yaml",
    ("knowledge-analysis", "9.0.0"): "knowledge-analysis.v9.yaml",
    ("knowledge-analysis", "10.0.0"): "knowledge-analysis.v10.yaml",
    ("legacy-item-extraction", "1.0.0"): "legacy-item-extraction.v1.yaml",
    (
        "legacy-item-editorial-compatibility",
        "1.0.0",
    ): "legacy-item-editorial-compatibility.v1.yaml",
}


def test_admission_matrix_matches_exact_checked_in_definition_protocols() -> None:
    # Preserve the legacy matrix; explicit source successors do not rewrite its entries.
    successors = {
        ("external-item-learning", "1.0.0"): "external-item-learning.v1.yaml",
        ("external-item-learning", "2.0.0"): "external-item-learning.v2.yaml",
        ("external-item-learning", "3.0.0"): "external-item-learning.v3.yaml",
        ("knowledge-analysis", "11.0.0"): "knowledge-analysis.v11.yaml",
        ("knowledge-analysis", "12.0.0"): "knowledge-analysis.v12.yaml",
        ("material-learning", "1.0.0"): "material-learning.v1.yaml",
        ("material-learning", "2.0.0"): "material-learning.v2.yaml",
        ("material-learning", "3.0.0"): "material-learning.v3.yaml",
        ("item-inference-transfer-comparison", "1.1.0"): (
            "item-inference-transfer-comparison.v1_1.yaml"
        ),
        ("pdf-document-review", "1.5.0"): "pdf-document-review.v1.5.yaml",
        ("kakao-student-report", "1.0.0"): "kakao-student-report.v1.yaml",
    }
    native_identity = ("local-embedding-index", "1.0.0")
    other_native_identities = {
        ("local-embedding-index", "2.0.0"),
        ("local-embedding-reference-query", "1.0.0"),
        ("local-embedding-reference-query", "2.0.0"),
        ("local-embedding-private-chat-query", "1.0.0"),
    }
    assert set(WORKFLOW_ADMISSION_BY_IDENTITY) == (
        set(ADMITTED_DEFINITIONS) | set(successors) | {native_identity} | other_native_identities
    )
    for identity, file_name in (ADMITTED_DEFINITIONS | successors).items():
        compiled = compile_definition(ROOT / "config" / "workflows" / file_name, ROLES)
        protocols = {
            result_schema_protocol(step.result_schema)
            for step in compiled.definition.steps
            if isinstance(step, AgentStep)
        }
        admission = WORKFLOW_ADMISSION_BY_IDENTITY[identity]
        assert identity == (
            compiled.definition.definition_key,
            compiled.definition.definition_version,
        )
        assert protocols == {admission.role_protocol_version}
    assert WORKFLOW_ADMISSION_BY_IDENTITY[native_identity].role_protocol_version == (
        "local-embedding/1.0"
    )
    native = compile_definition_data(
        {
            "schema_version": "1.1",
            "definition_key": native_identity[0],
            "definition_version": native_identity[1],
            "start_step": "encode_batch",
            "limits": {"max_rework_cycles": 0, "max_step_attempts": 1},
            "steps": [
                {
                    "key": "encode_batch",
                    "type": "application",
                    "operation": "BUILD_LOCAL_EMBEDDINGS",
                    "result_schema": "incremental-embedding-result@1.0",
                    "on_success": "complete",
                },
                {"key": "complete", "type": "terminal", "terminal_status": "COMPLETED"},
            ],
        },
        "synthetic-native-admission-only",
        set(),
    )
    assert definition_execution_protocol(native.definition) == (
        WORKFLOW_ADMISSION_BY_IDENTITY[native_identity].role_protocol_version
    )


@pytest.mark.parametrize(
    ("definition_key", "definition_version"),
    [
        ("generic-item-development", "1.6.0"),
        ("generic-item-development", "1.7.0"),
        ("knowledge-analysis", "2.0.0"),
        ("knowledge-analysis", "7.0.0"),
        ("unknown-workflow", "1.0.0"),
    ],
)
def test_historical_or_unknown_definition_is_not_admitted(
    definition_key: str,
    definition_version: str,
) -> None:
    assert not workflow_definition_is_admitted(definition_key, definition_version)


def test_definition_import_sets_active_from_admission_policy() -> None:
    admitted = compile_definition(
        ROOT / "config/workflows/generic-item-development.v1.8.yaml",
        ROLES,
    )
    historical = compile_definition(
        ROOT / "config/workflows/generic-item-development.v1.6.yaml",
        ROLES,
    )
    session = Mock()
    session.scalar.return_value = None

    admitted_record, admitted_created = import_workflow_definition(session, admitted)
    historical_record, historical_created = import_workflow_definition(session, historical)

    assert admitted_created and admitted_record.active is True
    assert historical_created and historical_record.active is False


def test_admitted_definition_rejects_a_different_role_protocol() -> None:
    raw = yaml.safe_load(
        (ROOT / "config/workflows/generic-item-development.v1.8.yaml").read_text(encoding="utf-8")
    )
    assert isinstance(raw, dict)
    for step in raw["steps"]:
        if step.get("type") == "agent":
            role = step["worker_role"]
            result_role = "registration" if role == "item_management" else role
            step["result_schema"] = f"{result_role}-result@6.0"
    compiled = compile_definition_data(raw, "mismatched-admission.yaml", ROLES)
    session = Mock()

    with pytest.raises(WorkflowError, match="unexpected role protocol"):
        import_workflow_definition(session, compiled)


def test_admission_lookup_rejects_historical_before_querying_storage() -> None:
    session = Mock()

    assert (
        admitted_workflow_definition(
            session,
            definition_key="generic-item-development",
            definition_version="1.6.0",
        )
        is None
    )
    session.scalar.assert_not_called()


def test_admission_lookup_requires_the_stored_snapshot_to_be_active() -> None:
    compiled = compile_definition(
        ROOT / "config/workflows/generic-item-development.v1.8.yaml",
        ROLES,
    )
    record = WorkflowDefinitionRecord(
        definition_id="wfdef_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        definition_key=compiled.definition.definition_key,
        definition_version=compiled.definition.definition_version,
        schema_version=compiled.definition.schema_version,
        canonical_definition=compiled.as_dict(),
        definition_hash=compiled.sha256,
        active=True,
        source_path=compiled.source_path,
    )
    session = Mock()
    session.scalar.return_value = record

    assert (
        admitted_workflow_definition(
            session,
            definition_key=record.definition_key,
            definition_version=record.definition_version,
        )
        is record
    )
    session.scalar.assert_called_once()


def test_admission_lookup_rejects_a_stored_role_protocol_mismatch() -> None:
    compiled = compile_definition(
        ROOT / "config/workflows/generic-item-development.v1.8.yaml",
        ROLES,
    )
    canonical = compiled.as_dict()
    for step in canonical["steps"]:
        if step.get("type") == "agent":
            step["result_schema"] = "authoring-result@6.0"
    record = WorkflowDefinitionRecord(
        definition_id="wfdef_dddddddddddddddddddddddddddddddd",
        definition_key=compiled.definition.definition_key,
        definition_version=compiled.definition.definition_version,
        schema_version=compiled.definition.schema_version,
        canonical_definition=canonical,
        definition_hash=compiled.sha256,
        active=True,
        source_path=compiled.source_path,
    )
    session = Mock()
    session.scalar.return_value = record

    with pytest.raises(WorkflowError, match="unexpected role protocol"):
        admitted_workflow_definition(
            session,
            definition_key=record.definition_key,
            definition_version=record.definition_version,
        )


@pytest.mark.parametrize(
    ("historical_steps", "expected_error"),
    [
        ([], "stored definition has no role protocol version"),
        (
            [
                {"type": "agent", "result_schema": "authoring-result@8.0"},
                {"type": "agent", "result_schema": "authoring-result@9.0"},
            ],
            "stored definition has inconsistent role protocol versions",
        ),
    ],
    ids=["missing", "inconsistent"],
)
def test_admission_audit_reports_invalid_inactive_unadmitted_history(
    historical_steps: list[dict[str, str]],
    expected_error: str,
) -> None:
    current = compile_definition(
        ROOT / "config/workflows/generic-item-development.v1.9.yaml",
        ROLES,
    )
    historical_record = WorkflowDefinitionRecord(
        definition_id="wfdef_d9970000000000000000000000000000",
        definition_key="test-residue",
        definition_version="0.0.0",
        schema_version="1.0",
        canonical_definition={"steps": historical_steps},
        definition_hash="sha256:" + "0" * 64,
        active=False,
        source_path="test-residue.yaml",
    )
    current_record = WorkflowDefinitionRecord(
        definition_id="wfdef_19000000000000000000000000000000",
        definition_key=current.definition.definition_key,
        definition_version=current.definition.definition_version,
        schema_version=current.definition.schema_version,
        canonical_definition=current.as_dict(),
        definition_hash=current.sha256,
        active=True,
        source_path=current.source_path,
    )
    session = Mock()
    session.scalars.return_value = (historical_record, current_record)

    historical, admitted = workflow_definition_admission_statuses(session)

    assert historical.definition_id == historical_record.definition_id
    assert historical.role_protocol_version is None
    assert historical.role_protocol_error == expected_error
    assert not historical.admitted
    assert not historical.accepts_new_work
    assert admitted.role_protocol_version == "workflow-role/1.19.0"
    assert admitted.role_protocol_error is None
    assert admitted.admitted
    assert admitted.accepts_new_work


def test_admission_audit_fails_closed_for_invalid_active_admitted_definition() -> None:
    record = WorkflowDefinitionRecord(
        definition_id="wfdef_19000000000000000000000000000000",
        definition_key="generic-item-development",
        definition_version="1.9.0",
        schema_version="1.0",
        canonical_definition={"steps": []},
        definition_hash="sha256:" + "0" * 64,
        active=True,
        source_path="invalid-current.yaml",
    )
    session = Mock()
    session.scalars.return_value = (record,)

    with pytest.raises(WorkflowError, match="no role protocol"):
        workflow_definition_admission_statuses(session)


def test_reimport_does_not_mutate_an_immutable_historical_snapshot() -> None:
    compiled = compile_definition(
        ROOT / "config/workflows/generic-item-development.v1.6.yaml",
        ROLES,
    )
    record = WorkflowDefinitionRecord(
        definition_id="wfdef_ffffffffffffffffffffffffffffffff",
        definition_key=compiled.definition.definition_key,
        definition_version=compiled.definition.definition_version,
        schema_version=compiled.definition.schema_version,
        canonical_definition=compiled.as_dict(),
        definition_hash=compiled.sha256,
        active=True,
        source_path=compiled.source_path,
    )
    session = Mock()
    session.scalar.return_value = record

    existing, created = import_workflow_definition(session, compiled)

    assert not created and existing is record
    assert record.active is True
    session.flush.assert_not_called()


def test_catalog_socket_operation_schema_routes_are_total_and_immutable() -> None:
    expected = {
        "IMPORT_REVIEWED_ITEM_CONTENT": (10, 10),
        "GET_ITEM_CONTENT": (10, 10),
        "CREATE_KNOWLEDGE_ANALYSIS": (5, 3),
        "CREATE_KNOWLEDGE_SOLUTION_ANALYSIS": (14, 14),
        "RECONCILE_KNOWLEDGE_ANALYSIS": (3, 3),
        "REVIEW_KNOWLEDGE_ANALYSIS": (3, 3),
        "CREATE_KNOWLEDGE_ANALYSIS_BATCH": (9, 7),
        "CREATE_EVIDENCE_BUNDLE": (3, 15),
        "CREATE_ITEM_PRODUCTION_EVIDENCE": (17, 15),
        "PUBLISH_APPROVED_ITEM_ANALYSES": (11, 11),
        "PUBLISH_MOCK_EXAM_ITEM_REVIEW": (11, 11),
        "INSPECT_MOCK_EXAM_REVIEW_ELIGIBILITY": (11, 11),
        "PREVIEW_MOCK_EXAM_ASSEMBLY_PLAN": (15, 16),
        "CREATE_MOCK_EXAM_ASSEMBLY": (15, 16),
        "CREATE_PLANNED_MOCK_EXAM_ASSEMBLY": (15, 16),
        "INSPECT_MOCK_EXAM_ASSEMBLY": (15, 16),
        "APPROVE_ITEM_REVISION": (18, 17),
        "INSPECT_ITEM_REVISION_HWPX_ELIGIBILITY": (19, 18),
    }
    assert set(CATALOG_APPLICATION_SCHEMA_ROUTES) == set(expected)
    for operation, (request_version, response_version) in expected.items():
        route = catalog_application_schema_route(operation)
        assert route.request_schema == f"catalog-application-request-v{request_version}"
        assert route.response_schema == f"catalog-application-response-v{response_version}"
    for operation, context in (
        ("IMPORT_REVIEWED_ITEM_CONTENT", {"content_schema_version": "3.0"}),
        ("GET_ITEM_CONTENT", {"content_schema_version": "3.0"}),
        (
            "PUBLISH_MOCK_EXAM_ITEM_REVIEW",
            {"review_result_schema": "review-result@9.0"},
        ),
        (
            "INSPECT_MOCK_EXAM_REVIEW_ELIGIBILITY",
            {"review_result_schema": "review-result@9.0"},
        ),
    ):
        route = catalog_application_schema_route(operation, **context)
        assert route.request_schema == "catalog-application-request-v12"
        assert route.response_schema == "catalog-application-response-v12"
    for operation in (
        "PUBLISH_MOCK_EXAM_ITEM_REVIEW",
        "INSPECT_MOCK_EXAM_REVIEW_ELIGIBILITY",
    ):
        route = catalog_application_schema_route(
            operation,
            review_result_schema="review-result@10.0",
        )
        assert route.request_schema == "catalog-application-request-v13"
        assert route.response_schema == "catalog-application-response-v13"
    with pytest.raises(ValueError, match="unsupported"):
        catalog_application_schema_route("UNKNOWN")
    with pytest.raises(TypeError):
        cast(MutableMapping[str, object], CATALOG_APPLICATION_SCHEMA_ROUTES)["UNKNOWN"] = (
            catalog_application_schema_route("GET_ITEM_CONTENT")
        )
