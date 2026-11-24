"""Named variation work lists. Saving a list does not start production."""

from typing import Annotated

from eom_api_contracts import ListResponse, SingleResponse
from eom_api_contracts.item_variation_execution import (
    ItemProductionPreparationView,
    ItemVariationRunView,
    SupportedItemProductionRun,
)
from eom_api_contracts.item_variation_lists import (
    ItemVariationListSummary,
    ItemVariationListView,
    SupportedItemProductionList,
)
from eom_hwpx_contracts.variation_merge import VariationHwpxDownloadRequest
from eom_operator_identity import PermissionKey
from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import StreamingResponse

from eom_api.dependencies import Auth, ExpectedVersion, IdempotencyKey, etag, require_permission
from eom_api.routers.common import context, many, one

router = APIRouter(prefix="/item-variation-lists", tags=["item-production"])
ListId = Annotated[str, Path(pattern=r"^variationlist_[0-9a-f]{32}$")]
ItemRead = Annotated[object, Depends(require_permission(PermissionKey.ITEM_READ))]
GraphRead = Annotated[object, Depends(require_permission(PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE))]
HwpxCreate = Annotated[object, Depends(require_permission(PermissionKey.HWPX_BUILD_CREATE))]
_PERMISSION = [Depends(require_permission(PermissionKey.WORKFLOW_START))]
_ADDITIONAL = {"x-eom-additional-permissions": [PermissionKey.ITEM_READ.value]}
RunId = Annotated[str, Path(pattern=r"^variationrun_[0-9a-f]{32}$")]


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
    body: SupportedItemProductionList,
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
    body: SupportedItemProductionList,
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


@router.post(
    "/{list_id}/preparation",
    status_code=202,
    operation_id="item_production_preparation_start",
    response_model=SingleResponse[ItemProductionPreparationView],
    dependencies=_PERMISSION,
    openapi_extra={
        "x-eom-additional-permissions": [
            PermissionKey.ITEM_READ.value,
            PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE.value,
        ]
    },
)
def prepare_list(
    request: Request,
    list_id: ListId,
    authentication: Auth,
    item_read: ItemRead,
    graph_read: GraphRead,
    expected_version: ExpectedVersion,
) -> SingleResponse[ItemProductionPreparationView]:
    del authentication, item_read, graph_read
    value = request.app.state.services.item_production_preparation.prepare(
        context(request).actor(), list_id=list_id, list_version=expected_version
    )
    return one(request, value)


@router.get(
    "/{list_id}/preparation",
    operation_id="item_production_preparation_read",
    response_model=SingleResponse[ItemProductionPreparationView],
    dependencies=_PERMISSION,
    openapi_extra=_ADDITIONAL,
)
def read_preparation(
    request: Request,
    list_id: ListId,
    authentication: Auth,
    item_read: ItemRead,
) -> SingleResponse[ItemProductionPreparationView]:
    del authentication, item_read
    value = request.app.state.services.item_production_preparation.read(
        context(request).actor().actor_id, list_id
    )
    return one(request, value)


@router.post(
    "/{list_id}/runs",
    status_code=202,
    operation_id="item_variation_run_start",
    response_model=SingleResponse[ItemVariationRunView],
    dependencies=_PERMISSION,
    openapi_extra={
        "x-eom-additional-permissions": [
            PermissionKey.ITEM_READ.value,
            PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE.value,
            PermissionKey.HWPX_BUILD_CREATE.value,
        ],
    },
)
def start_run(
    request: Request,
    list_id: ListId,
    body: SupportedItemProductionRun,
    authentication: Auth,
    item_read: ItemRead,
    graph_read: GraphRead,
    hwpx_create: HwpxCreate,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[ItemVariationRunView]:
    del authentication, item_read, graph_read, hwpx_create
    value = request.app.state.services.item_variation_generation.start(
        context(request).actor(),
        key=idempotency_key,
        list_id=list_id,
        value=body,
    )
    return one(request, value)


@router.get(
    "/runs/{run_id}",
    operation_id="item_variation_run_get",
    response_model=SingleResponse[ItemVariationRunView],
    dependencies=[Depends(require_permission(PermissionKey.WORKFLOW_READ))],
    openapi_extra=_ADDITIONAL,
)
def get_run(
    request: Request,
    run_id: RunId,
    authentication: Auth,
    item_read: ItemRead,
) -> SingleResponse[ItemVariationRunView]:
    del authentication, item_read
    value = request.app.state.services.item_variation_generation.read(
        context(request).actor().actor_id, run_id
    )
    return one(request, value)


@router.get(
    "/{list_id}/runs/latest",
    operation_id="item_variation_run_latest",
    response_model=SingleResponse[ItemVariationRunView],
    dependencies=[Depends(require_permission(PermissionKey.WORKFLOW_READ))],
    openapi_extra=_ADDITIONAL,
)
def latest_run(
    request: Request,
    list_id: ListId,
    authentication: Auth,
    item_read: ItemRead,
) -> SingleResponse[ItemVariationRunView]:
    del authentication, item_read
    value = request.app.state.services.item_variation_generation.latest(
        context(request).actor().actor_id, list_id
    )
    return one(request, value)


@router.get(
    "/runs/{run_id}/hwpx",
    operation_id="item_variation_run_hwpx_download",
    dependencies=[Depends(require_permission(PermissionKey.HWPX_READ))],
    openapi_extra=_ADDITIONAL,
)
def download_run(
    request: Request,
    run_id: RunId,
    authentication: Auth,
    item_read: ItemRead,
) -> StreamingResponse:
    del authentication, item_read
    actor = context(request).actor()
    services = request.app.state.services
    build_id = services.item_variation_documents.merged_download_id(actor.actor_id, run_id)
    value = services.hwpx_downloads.download_variation(
        VariationHwpxDownloadRequest(
            build_id=build_id,
            operator_id=actor.actor_id,
            run_id=run_id,
        )
    )
    return StreamingResponse(
        value.iter_chunks(),
        media_type="application/vnd.hancom.hwpx",
        headers={
            "Content-Disposition": f'attachment; filename="{value.filename}"',
            "Content-Length": str(value.content_length),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
