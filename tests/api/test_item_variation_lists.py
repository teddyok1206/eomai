"""List contract and API ownership; no Workflow, HR approval, or model use."""

from datetime import UTC, datetime
from types import SimpleNamespace as Namespace
from unittest.mock import Mock

import pytest
from eom_api.app import create_app
from eom_api.dependencies import get_authentication
from eom_api_contracts.item_variation_execution import (
    DirectItemProductionRunInput,
    ItemProductionPreparationView,
    ItemVariationRunInput,
    ItemVariationRunView,
)
from eom_api_contracts.item_variation_lists import ItemVariationListInput, ItemVariationListView
from eom_hwpx_contracts.variation_merge import VariationHwpxDownloadRequest
from eom_operator_identity import PermissionKey
from fastapi import Request
from fastapi.testclient import TestClient

from tests.api.helpers import disconnected_services
from tests.api.test_hwpx_endpoints import FakeAudit

_ROOT = "/api/v1/item-variation-lists"
_OWNER = "operator_" + "b" * 32
_LIST = "variationlist_" + "a" * 32
_KEY = "synthetic-variation-list-key"


def _target(symbol: str) -> dict[str, str]:
    return {
        "item_id": "item_" + symbol * 32,
        "item_revision_id": "itemrev_" + symbol * 32,
        "item_manifest_sha256": "sha256:" + symbol * 64,
        "label": f"문항 {symbol}",
    }


def _payload() -> dict[str, object]:
    return {
        "schema_version": "item-variation-list-input/1.0",
        "title": "주간지 변형 2회",
        "variation_level": "DEEP",
        "targets": [_target("a"), _target("c")],
    }


@pytest.fixture
def access():
    services = disconnected_services()
    services.audit = FakeAudit()
    store = Mock()
    services.item_variation_lists = store
    app = create_app(services)
    permissions = {PermissionKey.ITEM_READ, PermissionKey.WORKFLOW_START}

    def authenticated(request: Request):
        value = Namespace(
            operator=Namespace(operator_id=_OWNER),
            session_id="apisession_" + "f" * 32,
            authenticated_at=datetime.now(UTC),
            permissions=tuple(sorted(permissions)),
        )
        request.state.request_context.authentication = value
        return value

    app.dependency_overrides[get_authentication] = authenticated
    with TestClient(app, base_url="http://localhost") as client:
        yield client, store, permissions


def _view(version=1):
    return ItemVariationListView(
        list_id=_LIST,
        version=version,
        updated_at=datetime.now(UTC),
        input=ItemVariationListInput.model_validate(_payload()),
    )


def test_save_and_edit_bind_ownership_and_revision_headers(access):
    client, store, _permissions = access
    store.create.return_value = _view()
    store.get.return_value = _view()
    store.replace.return_value = _view(2)
    saved = client.post(_ROOT, headers={"Idempotency-Key": _KEY}, json=_payload())
    assert saved.status_code == 201 and saved.headers["ETag"] == '"v1"'
    assert saved.json()["data"]["input"]["targets"] == [_target("a"), _target("c")]
    store.create.assert_called_once_with(_OWNER, _KEY, _view().input)
    assert client.get(f"{_ROOT}/{_LIST}").status_code == 200
    store.get.assert_called_once_with(_OWNER, _LIST)
    result = client.put(
        f"{_ROOT}/{_LIST}", headers={"If-Match": '"v1"', "Idempotency-Key": _KEY}, json=_payload()
    )
    assert result.status_code == 200 and result.headers["ETag"] == '"v2"'
    store.replace.assert_called_once_with(_OWNER, _LIST, 1, _KEY, _view().input)


def test_prepare_settings_requires_current_graph_access_and_version(access):
    client, _store, permissions = access
    service = Mock()
    ready = ItemProductionPreparationView(list_id=_LIST, list_version=3, state="PREPARING")
    service.prepare.return_value = service.read.return_value = ready
    client.app.state.services.item_production_preparation = service
    path = f"{_ROOT}/{_LIST}/preparation"
    assert client.post(path, headers={"If-Match": '"v3"'}).status_code == 403
    service.prepare.assert_not_called()
    permissions.add(PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE)
    assert client.post(path).status_code == 428
    accepted = client.post(path, headers={"If-Match": '"v3"'})
    assert accepted.status_code == 202
    assert service.prepare.call_args.args[0].actor_id == _OWNER
    assert service.prepare.call_args.kwargs == {"list_id": _LIST, "list_version": 3}
    assert client.get(path).json()["data"] == accepted.json()["data"]
    service.read.assert_called_once_with(_OWNER, _LIST)
    assert service.prepare.call_count == 1


@pytest.mark.parametrize("direct", [False, True])
def test_start_run_separates_saved_list_permission_and_observes_without_resubmitting(
    access, direct
):
    client, _store, permissions = access
    services = client.app.state.services
    payload = (
        {"schema_version": "item-production-run-input/3.0", "list_version": 1}
        if direct
        else {
            "schema_version": "item-variation-run-input/1.0",
            "list_version": 1,
            "curriculum_fallback_key": "eom.is.large.1",
        }
    )
    run = ItemVariationRunView(
        run_id="variationrun_" + "f" * 32,
        list_id=_LIST,
        list_version=1,
        title="두 문항",
        variation_level="NEW" if direct else "DEEP",
        created_at=datetime.now(UTC),
        children=(
            {
                "ordinal": 1,
                "source_label": "기출",
                "state": "QUEUED",
                "registration": None,
                "error_code": None,
            },
        ),
    )
    services.item_variation_generation = Mock()
    services.item_variation_generation.start.return_value = run
    services.item_variation_generation.read.return_value = run
    path = f"{_ROOT}/{_LIST}/runs"
    assert client.post(path, headers={"Idempotency-Key": _KEY}, json=payload).status_code == 403
    services.item_variation_generation.start.assert_not_called()
    permissions.update(
        {
            PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE,
            PermissionKey.HWPX_BUILD_CREATE,
            PermissionKey.WORKFLOW_READ,
        }
    )
    if direct:
        for invalid in (
            {"entries": []},
            {"list_version": "1"},
            {"corpus_key": "some-other-corpus"},
        ):
            assert (
                client.post(
                    path, headers={"Idempotency-Key": _KEY}, json=payload | invalid
                ).status_code
                == 422
            )
        services.item_variation_generation.start.assert_not_called()
    accepted = client.post(path, headers={"Idempotency-Key": _KEY}, json=payload)
    assert accepted.status_code == 202
    args, kwargs = services.item_variation_generation.start.call_args
    assert args[0].actor_id == _OWNER
    assert kwargs == {
        "list_id": _LIST,
        "key": _KEY,
        "value": (DirectItemProductionRunInput if direct else ItemVariationRunInput).model_validate(
            payload
        ),
    }
    assert client.get(f"{_ROOT}/runs/{run.run_id}").json()["data"] == accepted.json()["data"]
    services.item_variation_generation.read.assert_called_once_with(_OWNER, run.run_id)
    assert services.item_variation_generation.start.call_count == 1


def test_combined_download_passes_only_authenticated_owner_and_run_to_broker(access):
    client, _store, permissions = access
    services = client.app.state.services
    run_id = "variationrun_" + "f" * 32
    build_id = "hwpxbuild_" + "2" * 32
    endpoint = f"{_ROOT}/runs/{run_id}/hwpx"
    services.item_variation_documents = Mock()
    services.item_variation_documents.merged_download_id.return_value = build_id
    services.hwpx_downloads = Mock()
    services.hwpx_downloads.download_variation.return_value = Namespace(
        iter_chunks=lambda: iter((b"fixture-document",)),
        filename="eom-variation-f.hwpx",
        content_length=len(b"fixture-document"),
    )
    assert client.get(endpoint).status_code == 403
    services.hwpx_downloads.download_variation.assert_not_called()
    permissions.add(PermissionKey.HWPX_READ)
    result = client.get(endpoint)
    assert result.status_code == 200 and result.content == b"fixture-document"
    services.item_variation_documents.merged_download_id.assert_called_once_with(_OWNER, run_id)
    services.hwpx_downloads.download_variation.assert_called_once_with(
        VariationHwpxDownloadRequest(build_id=build_id, run_id=run_id, operator_id=_OWNER)
    )


@pytest.mark.parametrize(
    "change",
    [
        {"operator_id": _OWNER},
        {"variation_level": "LEVEL_3"},
        {"title": "  "},
        {"title": "bad\nlabel"},
        {"targets": []},
        {"targets": [_target("a"), _target("a")]},
        {"targets": [_target("a") | {"item_revision_id": "latest"}]},
        {"targets": [_target("a") | {"item_manifest_sha256": "0" * 64}]},
    ],
)
def test_only_bounded_exact_targets_can_be_saved(access, change):
    client, store, _permissions = access
    result = client.post(_ROOT, headers={"Idempotency-Key": _KEY}, json=_payload() | change)
    assert result.status_code == 422
    store.create.assert_not_called()


@pytest.mark.parametrize("denied", [PermissionKey.ITEM_READ, PermissionKey.WORKFLOW_START])
def test_both_permissions_are_required(access, denied):
    client, store, permissions = access
    permissions.remove(denied)
    result = client.post(_ROOT, headers={"Idempotency-Key": _KEY}, json=_payload())
    assert result.status_code == 403
    store.create.assert_not_called()
