"""Expose the fixed variation-list operations to Studio with its normal CSRF fence."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Path, Query, Response

from eom_web_gui.contracts import StudioIdempotencyKey
from eom_web_gui.downloads import download_response
from eom_web_gui.gateways import ApplicationGateway
from eom_web_gui.item_variation_list_contracts import (
    ItemProductionPreparationView,
    ListVersion,
    SupportedProductionList,
    SupportedProductionRun,
    VariationListPage,
    VariationListView,
    VariationRunId,
    VariationRunView,
)
from eom_web_gui.sessions import WebSession

ListId = Annotated[str, Path(pattern=r"^variationlist_[0-9a-f]{32}$")]
Key = Annotated[StudioIdempotencyKey, Header(alias="Idempotency-Key")]


def install_item_variation_list_routes(
    app: FastAPI,
    gateway: ApplicationGateway,
    require_session: Callable[..., WebSession],
    require_csrf: Callable[..., WebSession],
) -> None:
    prefix = "/studio/api/v1/item-variation-lists"

    @app.get(prefix)
    async def recent(
        session: Annotated[WebSession, Depends(require_session)],
        cursor: Annotated[str | None, Query(max_length=1024)] = None,
    ) -> VariationListPage:
        return await gateway.recent_variation_lists(session, cursor)

    @app.get(f"{prefix}/{{list_id}}")
    async def read(
        list_id: ListId, session: Annotated[WebSession, Depends(require_session)]
    ) -> VariationListView:
        return await gateway.read_variation_list(session, list_id)

    @app.post(prefix, status_code=201)
    async def create(
        body: SupportedProductionList,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Key,
    ) -> VariationListView:
        return await gateway.write_variation_list(session, body, idempotency_key)

    @app.put(f"{prefix}/{{list_id}}")
    async def replace(
        list_id: ListId,
        body: SupportedProductionList,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Key,
        if_match: Annotated[ListVersion, Header()],
    ) -> VariationListView:
        return await gateway.write_variation_list(
            session, body, idempotency_key, target=(list_id, if_match)
        )

    @app.post(f"{prefix}/{{list_id}}/runs", status_code=202)
    async def start_run(
        list_id: ListId,
        body: SupportedProductionRun,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Key,
    ) -> VariationRunView:
        return await gateway.start_variation_run(session, list_id, body, idempotency_key)

    @app.post(f"{prefix}/{{list_id}}/preparation", status_code=202)
    async def prepare(
        list_id: ListId,
        session: Annotated[WebSession, Depends(require_csrf)],
        if_match: Annotated[ListVersion, Header()],
    ) -> ItemProductionPreparationView:
        return await gateway.variation_preparation(session, list_id, if_match=if_match)

    @app.get(f"{prefix}/{{list_id}}/preparation")
    async def preparation(
        list_id: ListId,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> ItemProductionPreparationView:
        return await gateway.variation_preparation(session, list_id)

    @app.get(f"{prefix}/runs/{{run_id}}")
    async def get_run(
        run_id: Annotated[VariationRunId, Path()],
        session: Annotated[WebSession, Depends(require_session)],
    ) -> VariationRunView:
        return await gateway.read_variation_run(session, run_id)

    @app.get(f"{prefix}/{{list_id}}/runs/latest")
    async def latest_run(
        list_id: ListId, session: Annotated[WebSession, Depends(require_session)]
    ) -> VariationRunView:
        return await gateway.latest_variation_run(session, list_id)

    @app.get(f"{prefix}/runs/{{run_id}}/hwpx")
    async def download_run(
        run_id: Annotated[VariationRunId, Path()],
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        result = await gateway.download_variation_run(session, run_id)
        return download_response(
            content=result.content,
            media_type=result.content_type,
            headers={
                "Content-Disposition": result.content_disposition,
                "Content-Length": str(len(result.content)),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
