"""The new single-review transport preserves every pinned page above 32."""

import json
from copy import deepcopy
from os import getgid
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from eom_api.services.query_adapter import QueryAdapter
from eom_catalog_contracts import PdfReviewDocumentPointer, ReviewTextbookEvidence
from eom_identifiers import content_sha256, sha256_bytes
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.execution_materializer import _materialize_pdf_review_document
from eom_orchestrator.execution_resolver import resolve_pdf_document_review_plan
from eom_orchestrator.models import ArtifactRecord, ArtifactRevisionRecord
from eom_web_gui.contracts import PdfDocumentReviewView
from eom_workflow import (
    PdfDocumentReviewRequest,
    PdfDocumentReviewRequestV2,
    PdfDocumentReviewRoleResultV7,
    PdfDocumentReviewWorkerRequestV7,
    WorkflowRequest,
    build_pdf_document_review_request,
    compile_definition,
    validate_pdf_document_review_output_against_request,
)
from eom_workflow.control_schemas import validate_control_contract
from eom_workflow.models import RoleWorkerInput
from eom_workflow.schemas import (
    constrained_result_schema,
    load_role_input_schema,
    load_role_result_schema,
    validate_role_input,
    validate_role_result,
)
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError
from pydantic import ValidationError
from referencing import Registry, Resource
from sqlalchemy.orm import Session

from tests.unit.test_pdf_document_review_execution import NOW, FakeSession, _v2_preset_document
from tests.unit.test_pdf_document_review_projection import _workflow
from tests.unit.test_pdf_document_review_protocol import _request
from tests.unit.test_single_document_review_textbook_v5 import _input_v5, _result_v5

PROTOCOL = "workflow-role/1.44.0"
RESULT = "pdf-document-review-result@7.0"


def document_with_pages(page_count: int) -> PdfReviewDocumentPointer:
    raw = _request().document.model_dump(mode="json")
    first = raw["pages"][0]
    pages = []
    for number in range(1, page_count + 1):
        page = deepcopy(first)
        page["page_number"] = number
        page["page_image"]["member_path"] = f"pages/page-{number:04d}.png"
        pages.append(page)
    return PdfReviewDocumentPointer.model_validate(dict(raw, page_count=page_count, pages=pages))


def _extended_input(page_count: int) -> tuple[dict[str, Any], PdfDocumentReviewRequest]:
    request = build_pdf_document_review_request(
        document=document_with_pages(page_count),
        preset_key="MOCK_EXAM",
        additional_guidance=_request().additional_guidance,
    )
    envelope = _input_v5()
    envelope["protocol_version"] = PROTOCOL
    envelope["request"]["review_request"] = request.model_dump(mode="json")
    binding = envelope["request"]["textbook_evidence"]
    binding["review_input_sha256"] = request.request_sha256
    binding.pop("binding_sha256")
    binding["binding_sha256"] = content_sha256(binding)
    return envelope, request


@pytest.mark.parametrize("page_count", [33, 86])
def test_extended_transport_keeps_the_page_manifest_and_policy_pins(page_count: int) -> None:
    envelope, request = _extended_input(page_count)
    assert isinstance(request, PdfDocumentReviewRequestV2)
    validate_role_input(envelope, "support", PROTOCOL)
    worker = RoleWorkerInput.model_validate(envelope)
    assert isinstance(worker.request, PdfDocumentReviewWorkerRequestV7)
    assert worker.request.review_request.document.pages[-1].page_number == page_count
    persisted = WorkflowRequest.model_validate(
        {
            "request_name": "PDF_DOCUMENT_REVIEW_REQUEST",
            "image_mode": "skip",
            "execution_preset_key": "pdf-document-review",
            "pdf_document_review_request": envelope["request"]["review_request"],
            "document_review_textbook_evidence": envelope["request"]["textbook_evidence"],
        }
    )
    assert WorkflowRequest.model_validate_json(persisted.model_dump_json()).worker_request() == (
        worker.request
    )
    projected = constrained_result_schema(RESULT, worker)
    assert projected["$defs"]["anchor"]["properties"]["page_number"]["maximum"] == page_count
    assert "enum" not in projected["$defs"]["anchor"]["properties"]["page_image_sha256"]
    workflow = (
        Path(__file__).resolve().parents[2] / "config/workflows/pdf-document-review.v1.6.yaml"
    )
    assert compile_definition(workflow, {"support"}).definition.definition_version == "1.6.0"


def test_historical_contract_and_hash_are_unchanged() -> None:
    original = _request()
    regenerated = build_pdf_document_review_request(
        document=original.document,
        preset_key=original.preset.preset_key,
        additional_guidance=original.additional_guidance,
    )
    assert regenerated == original
    new, _ = _extended_input(33)
    old_schema = load_role_input_schema("support", "workflow-role/1.31.0")
    assert not Draft202012Validator(old_schema).is_valid(new)
    raw = new["request"]["review_request"]
    raw["schema_version"] = "pdf-document-review-request/1.0"
    raw.pop("request_sha256")
    raw["request_sha256"] = content_sha256(raw)
    with pytest.raises(ValidationError, match="at most 32 pages"):
        PdfDocumentReviewRequest.model_validate(raw)


@pytest.mark.parametrize("shared", [False, True])
def test_extended_resolution_reuses_released_review_policy_and_plan(
    shared: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    envelope, request = _extended_input(86)
    binding = ReviewTextbookEvidence.model_validate(envelope["request"]["textbook_evidence"])
    preset = _v2_preset_document()
    preset["compatible_workflow_protocols"].append("workflow-role/1.31.0")
    preset["retrieval_policy"].update(
        allowed_source_classes=["TEXTBOOK"],
        allowed_corpus_keys=[binding.requirement.corpus_key],
        access_policy_revision_id=binding.publication.access_policy_revision_id,
        access_policy_sha256=binding.publication.access_policy_sha256,
    )
    preset.pop("content_sha256")
    preset["content_sha256"] = content_sha256(preset)
    fake = FakeSession(preset_document=preset)
    monkeypatch.setattr(
        "eom_orchestrator.execution_resolver.uses_shared_ordinary_slots",
        lambda session, reviewed: shared,
    )
    arguments: dict[str, Any] = {
        "workflow_id": envelope["workflow_id"],
        "workflow_definition_version": "1.6.0",
        "workflow_definition_sha256": "sha256:" + "2" * 64,
        "workflow_role_schema_version": PROTOCOL,
        "review_request": request,
        "textbook_evidence": binding,
        "resolved_at": NOW,
    }
    plan = resolve_pdf_document_review_plan(cast(Session, fake), **arguments)
    assert plan.preset_sha256 == preset["content_sha256"]
    assert plan.document.pages[-1].page_number == 86
    plan_schema = f"resolved-execution-plan-v{38 if shared else 25}"
    canonical = plan.model_dump(mode="json")
    validate_control_contract(plan_schema, canonical)
    with pytest.raises(JsonSchemaValidationError, match="greater than the maximum of 32"):
        validate_control_contract(plan_schema, dict(canonical, workflow_definition_version="1.4.0"))
    assert resolve_pdf_document_review_plan(cast(Session, fake), **arguments) == plan
    assert len(fake.steps) == 1
    with pytest.raises(ControlPlaneError, match="pinned definition"):
        resolve_pdf_document_review_plan(
            cast(Session, fake),
            **{**arguments, "workflow_role_schema_version": "workflow-role/1.31.0"},
        )


@pytest.mark.parametrize("wrong_page", [False, True])
def test_86_page_result_requires_all_pages_and_exact_anchor_hash(wrong_page: bool) -> None:
    envelope, request = _extended_input(86)
    value = _result_v5()
    value["protocol_version"] = PROTOCOL
    output = value["output"]
    output["review_request_sha256"] = request.request_sha256
    usage = output["textbook_usage"]
    usage["binding_sha256"] = envelope["request"]["textbook_evidence"]["binding_sha256"]
    usage.pop("usage_sha256")
    target = output["verification_targets"][0]
    target["anchors"] = deepcopy(target["anchors"])
    target["page_numbers"] = list(range(1, 87))
    for anchor in target["anchors"]:
        anchor["page_number"] = 86
        if wrong_page:
            anchor["page_image_sha256"] = "sha256:" + "0" * 64
    result = validate_role_result(value, "support", RESULT)
    assert isinstance(result, PdfDocumentReviewRoleResultV7)
    if wrong_page:
        with pytest.raises(ValueError, match="pinned page image"):
            validate_pdf_document_review_output_against_request(result.output, request)
        return
    validate_pdf_document_review_output_against_request(result.output, request)
    workflow = _workflow()
    workflow.definition_version = "1.6.0"
    workflow.state = "COMPLETED"
    workflow.initial_request = WorkflowRequest(
        request_name="PDF_DOCUMENT_REVIEW_REQUEST",
        image_mode="skip",
        execution_preset_key="pdf-document-review",
        pdf_document_review_request=request,
        document_review_textbook_evidence=envelope["request"]["textbook_evidence"],
    ).model_dump(mode="json")
    view = QueryAdapter._pdf_document_review(workflow, result)
    assert view.pages[-1].image_url.endswith("/86/image")
    studio = PdfDocumentReviewView.model_validate(view.model_dump(mode="json"))
    assert studio.result is not None
    assert studio.result.textbook_usage is not None
    assert studio.result.verification_targets[0].page_numbers[-1] == 86
    root = Path(__file__).resolve().parents[2]
    api_schema = root / "schemas/api/v1/pdf-document-review-result-view-v2.schema.json"
    registry = Registry().with_resources(
        (
            schema["$id"],
            Resource.from_contents(schema),
        )
        for schema in (
            load_role_result_schema(f"pdf-document-review-result@{version}.0")
            for version in (1, 4, 5, 7)
        )
    )
    Draft202012Validator(
        json.loads(api_schema.read_text(encoding="utf-8")), registry=registry
    ).validate(view.model_dump(mode="json"))
    target["page_numbers"].pop()
    for anchor in target["anchors"]:
        anchor["page_number"] = 85
    truncated = validate_role_result(value, "support", RESULT)
    assert isinstance(truncated, PdfDocumentReviewRoleResultV7)
    with pytest.raises(ValueError, match="whole-document coverage"):
        validate_pdf_document_review_output_against_request(truncated.output, request)


def test_long_review_materializes_every_page_with_one_revision_lookup(tmp_path: Path) -> None:
    document = document_with_pages(86)
    raw = document.model_dump(mode="json")
    artifact = document.source_pdf
    nas = tmp_path / "artifacts"
    revision_root = nas / artifact.artifact_id / artifact.artifact_revision_id
    (revision_root / "pages").mkdir(parents=True)
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    files = []
    for page in raw["pages"]:
        img = page["page_image"]
        png_header = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
            + page["width_px"].to_bytes(4, "big")
            + page["height_px"].to_bytes(4, "big")
        )
        img["sha256"] = sha256_bytes(png_header)
        img["content_length"] = len(png_header)
        (revision_root / img["member_path"]).write_bytes(png_header)
        files.append(
            {
                "file_name": img["member_path"],
                "sha256": img["sha256"],
                "media_type": img["media_type"],
                "schema_ref": img["schema_ref"],
                "bytes": img["content_length"],
            }
        )
    document = PdfReviewDocumentPointer.model_validate(raw)
    revision = SimpleNamespace(
        revision_id=artifact.artifact_revision_id,
        approved=True,
        logical_artifact_id=artifact.artifact_id,
        nas_path=str(revision_root),
        manifest={"files": files},
    )
    calls: list[object] = []

    def get(kind: type[object], identity: str) -> object:
        calls.append((kind, identity))
        return revision if kind is ArtifactRevisionRecord else SimpleNamespace(approved=True)

    def materialize() -> tuple[int, int]:
        return _materialize_pdf_review_document(
            cast(Session, SimpleNamespace(get=get)),
            document=document,
            document_role=None,
            workspace=workspace,
            artifact_root=nas,
            worker_group_id=getgid(),
            authorized_artifact_revision_ids=frozenset({artifact.artifact_revision_id}),
        )

    assert materialize() == (86 * len(png_header), 86)
    assert calls == [
        (ArtifactRecord, artifact.artifact_id),
        (ArtifactRevisionRecord, artifact.artifact_revision_id),
    ]
    assert (workspace / "source/document/images/page-000086.png").read_bytes() == png_header
    files.append(files[-1].copy())
    with pytest.raises(ControlPlaneError, match="not unique"):
        materialize()
