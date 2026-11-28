"""Current-authorized Kakao report request, history, draft and original photo aliases."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from eom_api_contracts import SingleResponse
from eom_kakao_archive_contracts.report_workspace import (
    ReportAdoptInput,
    ReportAdoptIntent,
    ReportAdoptOutcome,
    ReportBatchOutcome,
    ReportCreateInput,
    ReportCreateIntent,
    ReportPhotoQuery,
    ReportQuery,
    ReportQueryOutcome,
)
from eom_operator_identity import PermissionKey
from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import StreamingResponse

from eom_api.dependencies import Auth, IdempotencyKey, require_permission
from eom_api.errors import ApiError
from eom_api.routers.common import one
from eom_api.services.catalog_application_client import CatalogApplicationClientError

router = APIRouter(
    prefix="/kakao-archive/reports",
    tags=["kakao-archive"],
    # The Catalog use case additionally checks current READ, ownership and each source pin.
    dependencies=[Depends(require_permission(PermissionKey.KAKAO_ARCHIVE_EDIT))],
)
Batch = Annotated[str, Path(pattern=r"^kakaoreportbatch_[0-9a-f]{32}$")]
Child = Annotated[str, Path(pattern=r"^kakaoreportchild_[0-9a-f]{32}$")]
Photo = Annotated[str, Path(pattern=r"^[PU][0-9]{4}$")]
Binding = Annotated[str, Query(pattern=r"^kakaobinding_[0-9a-f]{32}$")]
_STATUS = {
    "KAKAO_ARCHIVE_REQUEST_INVALID": 422,
    "KAKAO_ARCHIVE_PERMISSION_DENIED": 403,
    "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND": 404,
    "KAKAO_REPORT_PHOTO_UNAVAILABLE": 404,
    "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT": 409,
    "KAKAO_ARCHIVE_BINDING_RETIRED": 409,
    "KAKAO_ARCHIVE_ROOM_RETIRED": 409,
    "KAKAO_REPORT_DRAFT_NOT_READY": 409,
    "KAKAO_REPORT_SOURCE_SCOPE_CHANGED": 409,
    "KAKAO_ARCHIVE_CANDIDATE_ALREADY_REGISTERED": 409,
    "KAKAO_ARCHIVE_PRECONDITION_FAILED": 409,
    "KAKAO_REPORT_REVIEW_SELECTION_INVALID": 422,
    "KAKAO_REPORT_REVIEW_SOURCE_MISMATCH": 409,
    "KAKAO_ARCHIVE_SOURCE_REFERENCE_INVALID": 409,
    "KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID": 409,
    "CATALOG_APPLICATION_UNAVAILABLE": 503,
}


@contextmanager
def _boundary() -> Iterator[None]:
    try:
        yield
    except CatalogApplicationClientError as error:
        code = error.code if error.code in _STATUS else "KAKAO_ARCHIVE_UNAVAILABLE"
        raise ApiError(
            _STATUS.get(code, 503),
            code,
            "Private Kakao report operation failed",
            "The requested report data could not be read or prepared.",
        ) from error


@router.post(
    "/query",
    response_model=SingleResponse[ReportQueryOutcome],
    operation_id="kakao_report_query",
    openapi_extra={"x-eom-read-only": True},
)
def query_report(
    request: Request, response: Response, body: ReportQuery, authentication: Auth
) -> SingleResponse[ReportQueryOutcome]:
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_report(
            body, actor=request.state.request_context.actor()
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.post(
    "",
    response_model=SingleResponse[ReportBatchOutcome],
    status_code=201,
    operation_id="kakao_report_create",
)
def create_report(
    request: Request,
    response: Response,
    body: ReportCreateInput,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[ReportBatchOutcome]:
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_report(
            ReportCreateIntent(command=body, idempotency_key=idempotency_key),
            actor=request.state.request_context.actor(),
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.post(
    "/adopt",
    response_model=SingleResponse[ReportAdoptOutcome],
    status_code=201,
    operation_id="kakao_report_adopt",
)
def adopt_report_question(
    request: Request,
    response: Response,
    body: ReportAdoptInput,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[ReportAdoptOutcome]:
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_report(
            ReportAdoptIntent(command=body, idempotency_key=idempotency_key),
            actor=request.state.request_context.actor(),
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.get(
    "/{batch_id}/children/{child_id}/photos/{photo_key}",
    operation_id="kakao_report_photo",
    response_class=StreamingResponse,
)
def read_report_photo(
    request: Request,
    batch_id: Batch,
    child_id: Child,
    photo_key: Photo,
    source_binding_id: Binding,
    authentication: Auth,
) -> StreamingResponse:
    intent = ReportPhotoQuery(
        source_binding_id=source_binding_id,
        batch_id=batch_id,
        child_id=child_id,
        photo_key=photo_key,
    )
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_report_photo(
            intent, actor=request.state.request_context.actor()
        )
    return StreamingResponse(
        result.iter_chunks(),
        media_type=result.media_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": "inline",
            "Content-Length": str(result.content_length),
            "ETag": f'"{result.sha256}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
