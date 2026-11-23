"""List contract and API ownership; no Workflow, HR approval, or model use."""

from datetime import UTC, datetime
from types import SimpleNamespace as Namespace
from unittest.mock import Mock

import pytest
from eom_api.app import create_app
from eom_api.dependencies import get_authentication
from eom_api_contracts.item_variation_lists import ItemVariationListInput, ItemVariationListView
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
        "variation_level": "LEVEL_2",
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
