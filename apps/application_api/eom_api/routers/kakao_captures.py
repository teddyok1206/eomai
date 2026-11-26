"""Manual received-input metadata/room confirmation; never launches collection."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from eom_api_contracts import SingleResponse
from eom_api_contracts.kakao_capture_intake import (
    AdoptSupervisedSource,
    AdoptSupervisedSourceResult,
    ConfirmKakaoManualCapture,
    KakaoManualCapturePage,
    KakaoPhotoCheckResult,
    KakaoPhotoCheckSelection,
    SupervisedSourcePage,
    SupervisedSourceScope,
)
from eom_api_contracts.kakao_rooms import KakaoRoomMutation
from eom_operator_identity import PermissionKey
from fastapi import APIRouter, Depends, Header, Query, Request, Response

from eom_api.dependencies import Auth, IdempotencyKey, etag, require_permission
from eom_api.errors import ApiError
from eom_api.routers.common import one
from eom_api.services.catalog_application_client import CatalogApplicationClientError

router = APIRouter(prefix="/kakao-archive/manual-captures", tags=["kakao-archive"])
COLLECT = require_permission(PermissionKey.KAKAO_ARCHIVE_COLLECT, admin_only=True)
ERROR_STATUS = {
    "KAKAO_ARCHIVE_REQUEST_INVALID": 422,
    "KAKAO_ARCHIVE_PERMISSION_DENIED": 403,
    "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND": 404,
    "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT": 409,
    "KAKAO_ARCHIVE_PRECONDITION_FAILED": 412,
    "KAKAO_ARCHIVE_BINDING_RETIRED": 409,
    "KAKAO_ARCHIVE_MANUAL_CAPTURE_UNAVAILABLE": 409,
    "KAKAO_ARCHIVE_MANUAL_CAPTURE_STALE": 409,
    "KAKAO_ARCHIVE_MANUAL_CAPTURE_UNCONFIRMED": 409,
    "KAKAO_ARCHIVE_ROOM_IDENTITY_UNAVAILABLE": 409,
    "KAKAO_ARCHIVE_ROOM_IDENTITY_MISMATCH": 409,
    "KAKAO_ARCHIVE_CHANNEL_IDENTITY_MISMATCH": 409,
    "KAKAO_ARCHIVE_ROOM_RETIRED": 409,
    "KAKAO_ARCHIVE_CAPABILITY_UNVERIFIED": 409,
    "KAKAO_ARCHIVE_SUPERVISED_SOURCE_INVALID": 409,
    "KAKAO_ARCHIVE_SOURCE_ARTIFACT_UNAVAILABLE": 503,
}


@contextmanager
def _boundary() -> Iterator[None]:
    try:
        yield
    except CatalogApplicationClientError as error:
        code = error.code if error.code in ERROR_STATUS else "KAKAO_ARCHIVE_UNAVAILABLE"
        raise ApiError(
            ERROR_STATUS.get(code, 503),
            code,
            "KakaoTalk input request failed",
            "The received input could not be verified.",
        ) from error


@router.get(
    "",
    operation_id="kakao_capture_list",
    response_model=SingleResponse[KakaoManualCapturePage],
    dependencies=[Depends(COLLECT)],
)
def list_captures(
    request: Request,
    response: Response,
    authentication: Auth,
    source_binding_id: Annotated[str, Query(pattern=r"^kakaobinding_[0-9a-f]{32}$")],
) -> SingleResponse[KakaoManualCapturePage]:
    with _boundary():
        result = request.app.state.services.catalog_application.list_kakao_manual_captures(
            source_binding_id, actor=request.state.request_context.actor()
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.get(
    "/photo-occurrence",
    operation_id="kakao_capture_check_photo",
    response_model=SingleResponse[KakaoPhotoCheckResult],
    dependencies=[Depends(COLLECT)],
)
def check_photo(
    request: Request,
    response: Response,
    authentication: Auth,
    selection: Annotated[KakaoPhotoCheckSelection, Query()],
) -> SingleResponse[KakaoPhotoCheckResult]:
    with _boundary():
        result = request.app.state.services.catalog_application.check_kakao_manual_photo(
            selection, actor=request.state.request_context.actor()
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.get(
    "/supervised-sources",
    operation_id="kakao_capture_list_supervised_sources",
    response_model=SingleResponse[SupervisedSourcePage],
    dependencies=[Depends(COLLECT)],
)
def list_supervised_sources(
    request: Request,
    response: Response,
    authentication: Auth,
    scope: Annotated[SupervisedSourceScope, Query()],
) -> SingleResponse[SupervisedSourcePage]:
    with _boundary():
        result = request.app.state.services.catalog_application.list_kakao_supervised_sources(
            scope,
            actor=request.state.request_context.actor(),
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = etag(result.head.resource_version)
    return one(request, result)


@router.post(
    "/supervised-sources",
    operation_id="kakao_capture_adopt_supervised_source",
    response_model=SingleResponse[AdoptSupervisedSourceResult],
    dependencies=[Depends(COLLECT)],
)
def adopt_supervised_source(
    request: Request,
    response: Response,
    body: AdoptSupervisedSource,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> SingleResponse[AdoptSupervisedSourceResult]:
    if idempotency_key != body.pin.idempotency_key:
        raise ApiError(
            422,
            "API_REQUEST_INVALID",
            "Invalid idempotency key",
            "The key must match the protected capture operation.",
        )
    if if_match != etag(body.expected_head.resource_version):
        raise ApiError(
            412, "API_PRECONDITION_FAILED", "Precondition failed", "The archive ETag must match."
        )
    with _boundary():
        result = request.app.state.services.catalog_application.adopt_kakao_supervised_source(
            body,
            actor=request.state.request_context.actor(),
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = etag(result.receipt.resource_version)
    return one(request, result)


@router.post(
    "/confirm-room",
    operation_id="kakao_capture_confirm_room",
    response_model=SingleResponse[KakaoRoomMutation],
    dependencies=[Depends(COLLECT)],
)
def confirm_capture(
    request: Request,
    response: Response,
    body: ConfirmKakaoManualCapture,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> SingleResponse[KakaoRoomMutation]:
    if if_match != etag(body.expected_binding_version):
        raise ApiError(
            412, "API_PRECONDITION_FAILED", "Precondition failed", "The binding ETag must match."
        )
    with _boundary():
        result = request.app.state.services.catalog_application.confirm_kakao_manual_capture(
            body, actor=request.state.request_context.actor(), idempotency_key=idempotency_key
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = etag(result.room.resource_version)
    return one(request, result)
