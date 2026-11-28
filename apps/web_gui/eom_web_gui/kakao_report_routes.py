"""Session, CSRF and no-store transport for the private report workspace."""

from collections.abc import Callable
from typing import Annotated

from eom_kakao_archive_contracts.report_workspace import (
    ReportAdoptInput,
    ReportAdoptIntent,
    ReportCreateInput,
    ReportCreateIntent,
    ReportPhotoQuery,
    ReportQuery,
)
from fastapi import Depends, FastAPI, Header, Path, Query, Response

from .contracts import StudioIdempotencyKey
from .downloads import download_response
from .gateways import ApplicationGateway
from .sessions import WebSession

Batch = Annotated[str, Path(pattern=r"^kakaoreportbatch_[0-9a-f]{32}$")]
Child = Annotated[str, Path(pattern=r"^kakaoreportchild_[0-9a-f]{32}$")]
Photo = Annotated[str, Path(pattern=r"^[PU][0-9]{4}$")]
Binding = Annotated[str, Query(pattern=r"^kakaobinding_[0-9a-f]{32}$")]


def install_kakao_report_routes(
    app: FastAPI,
    gateway: ApplicationGateway,
    require_session: Callable[..., WebSession],
    require_csrf: Callable[..., WebSession],
) -> None:
    prefix = "/studio/api/v1/kakao-archive/reports"

    @app.post(prefix + "/query")
    async def query(
        response: Response, body: ReportQuery, session: Annotated[WebSession, Depends(require_csrf)]
    ) -> dict[str, object]:
        outcome = await gateway.kakao_report(session, body)
        response.headers["Cache-Control"] = "no-store"
        return outcome.model_dump(mode="json")

    @app.post(prefix + "/adopt", status_code=201)
    async def adopt(
        response: Response,
        body: ReportAdoptInput,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[StudioIdempotencyKey, Header(alias="Idempotency-Key")],
    ) -> dict[str, object]:
        outcome = await gateway.kakao_report(
            session, ReportAdoptIntent(command=body, idempotency_key=idempotency_key)
        )
        response.headers["Cache-Control"] = "no-store"
        return outcome.model_dump(mode="json")

    @app.post(prefix, status_code=201)
    async def create(
        response: Response,
        body: ReportCreateInput,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[StudioIdempotencyKey, Header(alias="Idempotency-Key")],
    ) -> dict[str, object]:
        outcome = await gateway.kakao_report(
            session, ReportCreateIntent(command=body, idempotency_key=idempotency_key)
        )
        response.headers["Cache-Control"] = "no-store"
        return outcome.model_dump(mode="json")

    @app.get(prefix + "/{batch_id}/children/{child_id}/photos/{photo_key}")
    async def photo(
        batch_id: Batch,
        child_id: Child,
        photo_key: Photo,
        source_binding_id: Binding,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        value = await gateway.kakao_report_photo(
            session,
            ReportPhotoQuery(
                source_binding_id=source_binding_id,
                batch_id=batch_id,
                child_id=child_id,
                photo_key=photo_key,
            ),
        )
        return download_response(
            value.content,
            media_type=value.content_type,
            headers={"Content-Disposition": "inline", "ETag": value.etag},
        )
