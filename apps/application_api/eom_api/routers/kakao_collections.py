"""Accept or read a registered-room collection. HTTP never runs a browser."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from eom_api_contracts import SingleResponse
from eom_api_contracts.kakao_collection import (
    KakaoCollectionStatus,
    KakaoCollectionStatusView,
    KakaoPeriodicResume,
    KakaoPeriodicWindowView,
    KakaoRoomCollectionSelection,
    KakaoRosterAuthHoldView,
    KakaoRosterScheduleResume,
)
from eom_operator_identity import PermissionKey
from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from eom_api.dependencies import Auth, IdempotencyKey, etag, require_permission
from eom_api.errors import ApiError
from eom_api.routers.common import one
from eom_api.services.catalog_application_client import CatalogApplicationClientError

router = APIRouter(prefix="/kakao-archive/collections", tags=["kakao-archive"])
COLLECT = require_permission(PermissionKey.KAKAO_ARCHIVE_COLLECT, admin_only=True)
READ = require_permission(PermissionKey.KAKAO_ARCHIVE_READ)
_ALSO_READ = {"x-eom-additional-permissions": [PermissionKey.KAKAO_ARCHIVE_READ.value]}
ERROR_STATUS = {
    "KAKAO_ARCHIVE_REQUEST_INVALID": 422,
    "KAKAO_ARCHIVE_PERMISSION_DENIED": 403,
    "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND": 404,
    "KAKAO_ARCHIVE_PRECONDITION_FAILED": 412,
    "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT": 409,
    "KAKAO_ARCHIVE_BINDING_RETIRED": 409,
    "KAKAO_ARCHIVE_ROOM_RETIRED": 409,
    "KAKAO_ARCHIVE_COLLECTION_ALREADY_PENDING": 409,
    "KAKAO_ARCHIVE_COLLECTION_CAPABILITY_MISMATCH": 409,
    "KAKAO_ARCHIVE_CAPABILITY_EVIDENCE_INVALID": 409,
    "KAKAO_ARCHIVE_PERIODIC_DISABLED": 404,
    "KAKAO_ARCHIVE_PERIODIC_PLAN_STALE": 409,
    "KAKAO_ARCHIVE_PERIODIC_REAUTH_UNVERIFIED": 409,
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
            "KakaoTalk collection request failed",
            "The collection request could not be handled.",
        ) from error


def _confirmation_key_matches(actual: str, expected: str) -> None:
    if actual != expected:
        raise ApiError(
            422,
            "KAKAO_ARCHIVE_REQUEST_INVALID",
            "Invalid recovery request",
            "The confirmation key must match the request header.",
        )


@router.post(
    "",
    status_code=202,
    operation_id="kakao_collection_start",
    response_model=SingleResponse[KakaoCollectionStatus],
    dependencies=[Depends(COLLECT)],
)
def start_collection(
    request: Request,
    response: Response,
    body: KakaoRoomCollectionSelection,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> SingleResponse[KakaoCollectionStatus]:
    if if_match != etag(body.selection.expected_binding_version):
        raise ApiError(
            412, "API_PRECONDITION_FAILED", "Precondition failed", "The binding ETag must match."
        )
    with _boundary():
        result = request.app.state.services.catalog_application.start_kakao_room_collection(
            body.selection,
            expected_policy_revision_id=body.expected_policy_revision_id,
            actor=request.state.request_context.actor(),
            idempotency_key=idempotency_key,
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.get(
    "/periodic/active",
    operation_id="kakao_periodic_window",
    response_model=SingleResponse[KakaoPeriodicWindowView],
    dependencies=[Depends(COLLECT)],
    openapi_extra=_ALSO_READ,
)
def read_periodic_window(
    request: Request,
    response: Response,
    authentication: Auth,
    source_binding_id: Annotated[str, Query(pattern=r"^kakaobinding_[0-9a-f]{32}$")],
) -> SingleResponse[KakaoPeriodicWindowView]:
    READ(request, authentication)
    with _boundary():
        result = request.app.state.services.catalog_application.get_kakao_periodic_window(
            source_binding_id, actor=request.state.request_context.actor()
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.post(
    "/periodic/resume",
    operation_id="kakao_periodic_resume",
    response_model=SingleResponse[KakaoPeriodicWindowView],
    dependencies=[Depends(COLLECT)],
    openapi_extra=_ALSO_READ,
)
def resume_periodic_window(
    request: Request,
    response: Response,
    body: KakaoPeriodicResume,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> SingleResponse[KakaoPeriodicWindowView]:
    READ(request, authentication)
    if if_match != etag(body.expected_window_version):
        raise ApiError(
            412, "API_PRECONDITION_FAILED", "Precondition failed", "The window ETag must match."
        )
    _confirmation_key_matches(idempotency_key, body.confirmation_idempotency_key)
    with _boundary():
        result = request.app.state.services.catalog_application.resume_kakao_periodic_window(
            body, actor=request.state.request_context.actor()
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.get(
    "/periodic/roster-auth",
    operation_id="kakao_periodic_roster_auth_hold",
    response_model=SingleResponse[KakaoRosterAuthHoldView],
    dependencies=[Depends(COLLECT)],
    openapi_extra=_ALSO_READ,
)
def read_roster_hold(
    request: Request,
    response: Response,
    authentication: Auth,
    source_binding_id: Annotated[str, Query(pattern=r"^kakaobinding_[0-9a-f]{32}$")],
) -> SingleResponse[KakaoRosterAuthHoldView]:
    READ(request, authentication)
    with _boundary():
        result = request.app.state.services.catalog_application.get_kakao_roster_auth_hold(
            source_binding_id, actor=request.state.request_context.actor()
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.post(
    "/periodic/roster-auth",
    operation_id="kakao_periodic_roster_resume",
    response_model=SingleResponse[KakaoRosterAuthHoldView],
    dependencies=[Depends(COLLECT)],
    openapi_extra=_ALSO_READ,
)
def resume_roster_schedule(
    request: Request,
    response: Response,
    body: KakaoRosterScheduleResume,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[KakaoRosterAuthHoldView]:
    READ(request, authentication)
    _confirmation_key_matches(idempotency_key, body.confirmation_idempotency_key)
    with _boundary():
        result = request.app.state.services.catalog_application.resume_kakao_roster_schedule(
            body, actor=request.state.request_context.actor()
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.get(
    "/{run_id}",
    operation_id="kakao_collection_status",
    response_model=SingleResponse[KakaoCollectionStatus | KakaoCollectionStatusView],
    dependencies=[Depends(READ)],
)
def read_collection(
    request: Request,
    response: Response,
    authentication: Auth,
    run_id: Annotated[str, Path(pattern=r"^kakaorun_[0-9a-f]{32}$")],
    source_binding_id: Annotated[str, Query(pattern=r"^kakaobinding_[0-9a-f]{32}$")],
    include_failure_reason: Annotated[bool, Query()] = False,
) -> SingleResponse[KakaoCollectionStatus | KakaoCollectionStatusView]:
    with _boundary():
        catalog = request.app.state.services.catalog_application
        read = (
            catalog.get_kakao_room_collection_view
            if include_failure_reason
            else catalog.get_kakao_room_collection
        )
        result = read(
            source_binding_id,
            run_id,
            actor=request.state.request_context.actor(),
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)
