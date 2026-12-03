"""Authenticated native external AI item intake; Catalog owns durable work."""

from typing import Annotated
from urllib.parse import quote

from eom_api_contracts import SingleResponse
from eom_api_contracts.external_ai_item import (
    HWPX_BYTES,
    HWPX_MEDIA,
    ROUTE,
    UPLOAD_BYTES,
    UPLOAD_MEDIA,
    WORKBOOK_BYTES,
    XLSX_MEDIA,
    ExternalAiItemInspection,
    ExternalAiItemPictureSlot,
    ExternalAiItemWorkbook,
)
from eom_catalog_contracts.material_learning_intake import MaterialLearningAcceptance
from eom_identifiers import sha256_bytes
from eom_operator_identity import PermissionKey
from fastapi import APIRouter, Depends, Header, Request, Response
from starlette.concurrency import run_in_threadpool

from eom_api.dependencies import Auth, IdempotencyKey, get_services, require_permission
from eom_api.errors import ApiError
from eom_api.routers.common import one
from eom_api.services.external_ai_hwpx import ExternalAiHwpxError, inspect_external_ai_template
from eom_api.services.external_ai_item_intake import ExternalAiUploadError, submit_external_ai_item
from eom_api.services.external_ai_workbook import (
    external_ai_workbook_template,
    inspect_external_ai_workbook,
)

router = APIRouter(prefix=ROUTE, tags=["external-ai-items"])
_ADMIN = [Depends(require_permission(PermissionKey.KNOWLEDGE_ANALYSIS_CREATE, admin_only=True))]


def _binary(media: str) -> dict[str, object]:
    return {"content": {media: {"schema": {"type": "string", "format": "binary"}}}}


async def _upload_bytes(request: Request, content_length: int) -> bytes:
    payload = await request.body()  # middleware bounds actual and declared length
    if len(payload) != content_length:
        raise ApiError(
            400, "EXTERNAL_AI_ITEM_UPLOAD_LENGTH_INVALID", "Invalid upload", "Size differs"
        )
    return payload


def _invalid_source(code: str) -> ApiError:
    return ApiError(422, code, "Invalid external AI item input", "Check the selected source files.")


@router.get(
    "/template",
    operation_id="external_ai_item_template",
    dependencies=_ADMIN,
    response_class=Response,
    responses={200: _binary(XLSX_MEDIA)},
)
def download_external_ai_item_template() -> Response:
    filename = quote("EOM_외부_AI_문항_입력양식_v1.xlsx")
    return Response(
        external_ai_workbook_template(),
        media_type=XLSX_MEDIA,
        headers={
            "Content-Disposition": (
                'attachment; filename="eom-external-ai-item-template-v1.xlsx"; '
                f"filename*=UTF-8''{filename}"
            ),
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/metadata",
    operation_id="external_ai_item_workbook_inspect",
    dependencies=_ADMIN,
    response_model=SingleResponse[ExternalAiItemWorkbook],
    openapi_extra={
        "requestBody": {"required": True, **_binary(XLSX_MEDIA)},
        "x-eom-read-only": True,
    },
)
async def inspect_metadata(
    request: Request, content_length: Annotated[int, Header(ge=8, le=WORKBOOK_BYTES)]
) -> SingleResponse[ExternalAiItemWorkbook]:
    body = await _upload_bytes(request, content_length)
    return one(request, await run_in_threadpool(inspect_external_ai_workbook, body))


@router.post(
    "/inspect",
    operation_id="external_ai_item_hwpx_inspect",
    dependencies=_ADMIN,
    response_model=SingleResponse[ExternalAiItemInspection],
    openapi_extra={
        "requestBody": {"required": True, **_binary(HWPX_MEDIA)},
        "x-eom-read-only": True,
    },
)
async def inspect_external_ai_item(
    request: Request, content_length: Annotated[int, Header(ge=8, le=HWPX_BYTES)]
) -> SingleResponse[ExternalAiItemInspection]:
    body = await _upload_bytes(request, content_length)
    try:
        number, labels = await run_in_threadpool(inspect_external_ai_template, body)
    except ExternalAiHwpxError as exc:
        raise _invalid_source(exc.code) from exc
    return one(
        request,
        ExternalAiItemInspection(
            source_sha256=sha256_bytes(body),
            item_number=number,
            slots=tuple(
                ExternalAiItemPictureSlot(ordinal=ordinal, label=label)
                for ordinal, label in enumerate(labels, 1)
            ),
        ),
    )


@router.post(
    "",
    operation_id="external_ai_item_submit",
    dependencies=_ADMIN,
    status_code=202,
    response_model=SingleResponse[MaterialLearningAcceptance],
    openapi_extra={"requestBody": {"required": True, **_binary(UPLOAD_MEDIA)}},
)
async def submit_external_ai(
    request: Request,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
    content_length: Annotated[int, Header(ge=9, le=UPLOAD_BYTES)],
) -> SingleResponse[MaterialLearningAcceptance]:
    body = await _upload_bytes(request, content_length)
    try:
        result = await run_in_threadpool(
            submit_external_ai_item,
            body,
            catalog=get_services(request).catalog_application,
            actor_id=authentication.operator.operator_id,
            idempotency_key=idempotency_key,
        )
    except ExternalAiHwpxError as exc:
        raise _invalid_source(exc.code) from exc
    except ExternalAiUploadError as exc:
        raise _invalid_source(str(exc)) from exc
    return one(request, result)
