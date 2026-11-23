"""Studio credential fence and HTTP transport for variation lists."""

import json
from unittest.mock import AsyncMock

import httpx
import pytest
from eom_web_gui.gateways import GatewayError
from eom_web_gui.item_variation_list_contracts import VariationListInput, VariationListView

from tests.api.test_item_variation_lists import _KEY, _LIST, _payload
from tests.web_gui.helpers import login, make_client
from tests.web_gui.test_gateway import _session, _single
from tests.web_gui.test_item_db_similarity import gateway_for

PATH = "/studio/api/v1/item-variation-lists"


def _saved():
    return VariationListView(
        list_id=_LIST,
        updated_at="2026-11-23T00:00:00Z",
        version=2,
        input=VariationListInput.model_validate(_payload()),
    )


def test_save_requires_same_origin_csrf_and_preserves_edit_precondition():
    client, gateway = make_client()
    gateway.write_variation_list = AsyncMock(return_value=_saved())
    with client:
        assert client.get(PATH).status_code == 401
        session = login(client)
        assert client.post(PATH, json=_payload()).status_code == 403
        headers = {"X-CSRF-Token": session["csrf_token"], "Idempotency-Key": _KEY}
        assert client.put(PATH + f"/{_LIST}", headers=headers, json=_payload()).status_code == 422
        response = client.put(
            PATH + f"/{_LIST}", headers=headers | {"If-Match": '"v1"'}, json=_payload()
        )
    assert response.status_code == 200
    assert response.json() == _saved().model_dump(mode="json")
    assert gateway.write_variation_list.await_args.kwargs["target"] == (_LIST, '"v1"')


@pytest.mark.anyio
async def test_gateway_uses_fixed_paths_and_rejects_wrong_response_identity():
    calls = []

    def handle(request):
        calls.append(request)
        saved = _saved()
        return httpx.Response(200, json=_single(saved.model_dump(mode="json")))

    gateway = gateway_for(handle)
    try:
        assert await gateway.read_variation_list(_session(), _LIST) == _saved()
        assert (
            await gateway.write_variation_list(
                _session(), _saved().input, _KEY, target=(_LIST, '"v1"')
            )
            == _saved()
        )
        with pytest.raises(GatewayError) as wrong:
            await gateway.read_variation_list(_session(), "variationlist_" + "e" * 32)
        assert wrong.value.status == 502
    finally:
        await gateway.close()
    assert [call.method for call in calls] == ["GET", "PUT", "GET"]
    assert calls[1].headers["If-Match"] == '"v1"'
    assert calls[1].headers["Idempotency-Key"] == _KEY
    assert json.loads(calls[1].content) == _payload()
