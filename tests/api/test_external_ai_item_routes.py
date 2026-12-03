"""Two-file source aliases cannot bypass the authenticated native upload boundary."""

import json
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from eom_api.app import create_app
from eom_api.dependencies import get_authentication
from eom_api_contracts.external_ai_item import HWPX_MEDIA, UPLOAD_MEDIA, XLSX_MEDIA
from eom_catalog_contracts.material_learning_intake import (
    MaterialLearningAcceptance,
    MaterialSourceUploadReceipt,
)
from eom_catalog_contracts.material_native_files import EXTERNAL_AI_ITEM_NAMESPACE
from eom_catalog_service.native_exam_workbook import read_native_exam_workbook
from eom_identifiers import sha256_bytes
from fastapi import Request
from fastapi.testclient import TestClient

from tests.api.helpers import disconnected_services
from tests.api.test_hwpx_endpoints import OPERATOR_ID, _authentication
from tests.unit.test_external_ai_item_intake import sample_hwpx, sample_png, workbook_bytes
from tests.unit.test_material_learning_intake import source_receipt

PREFIX = "/api/v1/external-ai-items"
ROW = ("45번.hwpx", "45", "외부 샘플", "중력장 내의 운동", "기출연습 편집", "자료 해석")
PICTURES = (sample_png(2), sample_png(3))


@pytest.fixture
def client_and_catalog():
    services = disconnected_services()
    catalog = Mock()
    services.catalog_application = catalog
    services.audit = Mock()
    app = create_app(services)

    def authenticated(request: Request):
        auth = _authentication(admin="viewer" not in request.headers)
        request.state.request_context.authentication = auth
        return auth

    app.dependency_overrides[get_authentication] = authenticated
    with TestClient(app, base_url="http://localhost") as client:
        yield client, catalog
    services.engine.dispose()


def envelope(source, pictures=PICTURES, **overrides):
    manifest = {
        "schema_version": "external-ai-item-upload/1.0",
        "source_sha256": sha256_bytes(source),
        "source_bytes": len(source),
        "image_bytes": [len(image) for image in pictures],
        "metadata": {
            "filename": ROW[0],
            "item_number": int(ROW[1]),
            "title": ROW[2],
            "unit": ROW[3],
            "source": ROW[4],
            "classification": ROW[5],
        },
        "rights_confirmed": True,
        **overrides,
    }
    return b"".join((json.dumps(manifest).encode(), b"\n", source, *pictures))


def test_external_ai_intake_reuses_the_catalog_owners_and_exact_metadata(client_and_catalog):
    client, catalog = client_and_catalog
    source = sample_hwpx()
    template = client.get(PREFIX + "/template")
    assert template.status_code == 200 and template.content.startswith(b"PK")
    assert template.headers["content-type"] == XLSX_MEDIA
    workbook = client.post(
        PREFIX + "/metadata",
        content=workbook_bytes((ROW, ("48번.hwpx", "48", "둘째", None, None, None))),
        headers={"Content-Type": XLSX_MEDIA},
    )
    assert workbook.status_code == 200, workbook.text
    assert [row["metadata"]["item_number"] for row in workbook.json()["data"]["rows"]] == [45, 48]
    inspected = client.post(
        PREFIX + "/inspect", content=source, headers={"Content-Type": HWPX_MEDIA}
    )
    expected = {"source_sha256": sha256_bytes(source), "item_number": 45}
    assert inspected.status_code == 200 and inspected.json()["data"].items() >= expected.items()
    assert [s["label"] for s in inspected.json()["data"]["slots"]] == ["(가)", "(나)"]
    catalog.ingest_material_learning_source.assert_not_called()

    staged = []

    def ingest(path, command):
        assert path.is_file() and path.stat().st_mode & 0o777 == 0o600
        assert sha256_bytes(path.read_bytes()) == command.sha256
        with ZipFile(path) as archive:
            staged.append(
                (
                    command,
                    tuple(
                        archive.read(name)
                        for name in archive.namelist()
                        if name.startswith("BinData/")
                    ),
                )
            )
        raw = source_receipt("HWPX", command.actor_id)
        raw["original"].update(bytes=command.content_length, sha256=command.sha256)
        raw["original_filename"] = command.original_filename
        return MaterialSourceUploadReceipt.model_validate(raw)

    catalog.ingest_material_learning_source.side_effect = ingest
    catalog.prepare_native_material_exam.return_value = MaterialLearningAcceptance(
        material_id="material_" + "1" * 32,
        material_revision_id="materialrev_" + "2" * 32,
        run_id="materialrun_" + "3" * 32,
        request_sha256="sha256:" + "4" * 64,
        replayed=False,
    )
    headers = {"Content-Type": UPLOAD_MEDIA, "Idempotency-Key": "external-ai-test-request-01"}
    for _ in range(2):
        accepted = client.post(PREFIX, content=envelope(source), headers=headers)
        assert accepted.status_code == 202, accepted.text
    assert [figures for _, figures in staged] == [PICTURES, (), PICTURES, ()]
    assert [command.idempotency_key for command, _ in staged[:2]] == [
        command.idempotency_key for command, _ in staged[2:]
    ]
    first, second = catalog.prepare_native_material_exam.call_args_list
    assert first == second
    command = first.args[0]
    assert command.actor_id == OPERATOR_ID
    assert command.source_namespace == EXTERNAL_AI_ITEM_NAMESPACE
    assert command.upload.title == ROW[2]
    assert command.upload.curriculum_unit_hints == (ROW[3],)
    (book_row,) = read_native_exam_workbook(first.kwargs["content"]).worksheets[0].rows
    assert (book_row.question_number, book_row.external_number, book_row.unit_raw) == (
        45,
        None,
        ROW[3],
    )


def test_permissions_bad_format_and_number_mismatch_do_not_publish(client_and_catalog):
    client, catalog = client_and_catalog
    source = sample_hwpx()
    assert client.get(PREFIX + "/template", headers={"Viewer": "true"}).status_code == 403
    assert client.post(PREFIX + "/inspect", content=source).status_code == 415
    assert (
        client.post(
            PREFIX + "/inspect",
            content=source,
            headers={"Content-Type": HWPX_MEDIA, "Viewer": "true"},
        ).status_code
        == 403
    )
    headers = {"Content-Type": UPLOAD_MEDIA, "Idempotency-Key": "external-ai-test-request-02"}
    payload = envelope(
        source,
        metadata={
            "filename": ROW[0],
            "item_number": 48,
            "title": ROW[2],
            "unit": None,
            "source": None,
            "classification": None,
        },
    )
    mismatch = client.post(PREFIX, content=payload, headers=headers)
    assert mismatch.status_code == 422
    assert mismatch.json()["error_code"] == "EXTERNAL_AI_ITEM_NUMBER_MISMATCH"
    denied = client.post(PREFIX, content=envelope(source, rights_confirmed=1), headers=headers)
    assert denied.status_code == 422
    catalog.ingest_material_learning_source.assert_not_called()
    catalog.prepare_native_material_exam.assert_not_called()
