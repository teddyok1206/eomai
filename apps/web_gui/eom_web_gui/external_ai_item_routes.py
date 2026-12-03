"""Authenticated Studio proxy for the external AI registration form."""

from collections.abc import Callable
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, Request, Response

from eom_web_gui.external_ai_item_contracts import (
    EXTERNAL_AI_INSPECTIONS,
    EXTERNAL_AI_ITEM_MEDIA,
    EXTERNAL_AI_ITEM_PATH,
    EXTERNAL_AI_XLSX,
    MAX_EXTERNAL_AI_ITEM_BYTES,
    ExternalAiInspectionKind,
)
from eom_web_gui.gateways import ApplicationGateway, GatewayError
from eom_web_gui.sessions import WebSession


def _require_media(request: Request, media_type: str) -> None:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != media_type:
        raise GatewayError(status=415, code="EXTERNAL_AI_ITEM_MEDIA_TYPE_INVALID")
    if request.headers.get("transfer-encoding"):
        raise GatewayError(status=400, code="EXTERNAL_AI_ITEM_UPLOAD_LENGTH_INVALID")


def install_external_ai_item_routes(
    app: FastAPI,
    gateway: ApplicationGateway,
    require_admin: Callable[..., WebSession],
    require_admin_csrf: Callable[..., WebSession],
) -> None:
    prefix = f"/studio/api/v1{EXTERNAL_AI_ITEM_PATH}"

    @app.get(f"{prefix}/template")
    async def download_template(session: Annotated[WebSession, Depends(require_admin)]) -> Response:
        filename = quote("EOM_외부_AI_문항_입력양식_v1.xlsx")
        return Response(
            await gateway.external_ai_item_template(session),
            media_type=EXTERNAL_AI_XLSX,
            headers={
                "Content-Disposition": (
                    'attachment; filename="eom-external-ai-item-template-v1.xlsx"; '
                    f"filename*=UTF-8''{filename}"
                ),
                "Cache-Control": "no-store",
            },
        )

    @app.post(f"{prefix}/{{kind}}")
    async def inspect_file(
        request: Request,
        kind: ExternalAiInspectionKind,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
        content_length: Annotated[int, Header(ge=8)],
    ) -> dict[str, Any]:
        media, maximum = EXTERNAL_AI_INSPECTIONS[kind]
        _require_media(request, media)
        if content_length > maximum:
            raise GatewayError(status=413, code="WEB_BODY_TOO_LARGE")
        reply = await gateway.inspect_external_ai_item(
            session, kind=kind, content=request.stream(), content_length=content_length
        )
        return reply.model_dump(mode="json")

    @app.post(prefix, status_code=202)
    async def submit_item(
        request: Request,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
        content_length: Annotated[int, Header(ge=9, le=MAX_EXTERNAL_AI_ITEM_BYTES)],
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_.:-]{16,128}$")
        ],
    ) -> dict[str, Any]:
        _require_media(request, EXTERNAL_AI_ITEM_MEDIA)
        reply = await gateway.submit_external_ai_item(
            session,
            content=request.stream(),
            content_length=content_length,
            idempotency_key=idempotency_key,
        )
        return reply.model_dump(mode="json")
