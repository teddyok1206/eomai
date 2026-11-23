"""Named variation work lists. Saving a list does not start production."""

from typing import Annotated

from eom_api_contracts import ListResponse, SingleResponse
from eom_api_contracts.item_variation_lists import (
    ItemVariationListInput,
    ItemVariationListSummary,
    ItemVariationListView,
)
from eom_operator_identity import PermissionKey
from fastapi import APIRouter, Depends, Path, Query, Request, Response

from eom_api.dependencies import Auth, ExpectedVersion, IdempotencyKey, etag, require_permission
from eom_api.routers.common import context, many, one

router = APIRouter(prefix="/item-variation-lists", tags=["item-production"])
ListId = Annotated[str, Path(pattern=r"^variationlist_[0-9a-f]{32}$")]
ItemRead = Annotated[object, Depends(require_permission(PermissionKey.ITEM_READ))]
_PERMISSION = [Depends(require_permission(PermissionKey.WORKFLOW_START))]
_ADDITIONAL = {"x-eom-additional-permissions": [PermissionKey.ITEM_READ.value]}


@router.post(
    "",
    status_code=201,
    operation_id="item_variation_list_create",
    response_model=SingleResponse[ItemVariationListView],
    dependencies=_PERMISSION,
    openapi_extra=_ADDITIONAL,
)
def create_list(
    request: Request,
    response: Response,
    body: ItemVariationListInput,
    authentication: Auth,
    item_read: ItemRead,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[ItemVariationListView]:
    del authentication, item_read
    result = request.app.state.services.item_variation_lists.create(
        context(request).actor().actor_id, idempotency_key, body
    )
    response.headers["ETag"] = etag(result.version)
    return one(request, result)


@router.get(
    "",
    operation_id="item_variation_list_recent",
    response_model=ListResponse[ItemVariationListSummary],
    dependencies=_PERMISSION,
    openapi_extra=_ADDITIONAL,
)
def recent_lists(
    request: Request,
    authentication: Auth,
    item_read: ItemRead,
    limit: int = Query(default=20, ge=1, le=50),
    cursor: str | None = Query(default=None, max_length=1024),
) -> ListResponse[ItemVariationListSummary]:
    del authentication, item_read
    result = request.app.state.services.item_variation_lists.recent(
        context(request).actor().actor_id, limit=limit, cursor=cursor
    )
    return many(
        request, result.data, limit=limit, next_cursor=result.next_cursor, has_more=result.has_more
    )


@router.get(
    "/{list_id}",
    operation_id="item_variation_list_get",
    response_model=SingleResponse[ItemVariationListView],
    dependencies=_PERMISSION,
    openapi_extra=_ADDITIONAL,
)
def get_list(
    request: Request,
    response: Response,
    list_id: ListId,
    authentication: Auth,
    item_read: ItemRead,
) -> SingleResponse[ItemVariationListView]:
    del authentication, item_read
    result = request.app.state.services.item_variation_lists.get(
        context(request).actor().actor_id, list_id
    )
    response.headers["ETag"] = etag(result.version)
    return one(request, result)


@router.put(
    "/{list_id}",
    operation_id="item_variation_list_replace",
    response_model=SingleResponse[ItemVariationListView],
    dependencies=_PERMISSION,
    openapi_extra=_ADDITIONAL,
)
def replace_list(
    request: Request,
    response: Response,
    list_id: ListId,
    body: ItemVariationListInput,
    authentication: Auth,
    item_read: ItemRead,
    expected_version: ExpectedVersion,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[ItemVariationListView]:
    del authentication, item_read
    result = request.app.state.services.item_variation_lists.replace(
        context(request).actor().actor_id, list_id, expected_version, idempotency_key, body
    )
    response.headers["ETag"] = etag(result.version)
    return one(request, result)
