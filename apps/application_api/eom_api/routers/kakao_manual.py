"""Start accepts an intent; a read never launches or renews a remote browser."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from eom_api_contracts import SingleResponse
from eom_api_contracts.kakao_manual import (
    AttachManualWindow,
    EndManualWindow,
    KakaoManualEnd,
    KakaoManualMutation,
    KakaoManualRenew,
    KakaoManualSession,
    KakaoManualStart,
    KakaoManualWindowAttached,
    KakaoManualWindowStatus,
    ReadManualWindow,
)
from eom_kakao_archive_contracts.supervised_room import SupervisedOperationId, SupervisedRoomId
from eom_kakao_archive_contracts.supervised_view import (
    KakaoSupervisedView,
    ReadSupervisedRoom,
    StartSupervisedRoom,
    StopSupervisedRoom,
)
from eom_operator_identity import PermissionKey
from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from pydantic import Field

from eom_api.dependencies import Auth, IdempotencyKey, etag, require_permission
from eom_api.errors import ApiError
from eom_api.routers.common import one
from eom_api.services.catalog_application_client import CatalogApplicationClientError

router = APIRouter(prefix="/kakao-archive/manual-sessions", tags=["kakao-archive"])
LeaseId = Annotated[str, Path(pattern=r"^kakaoremotelease_[0-9a-f]{32}$")]
BindingId = Annotated[str, Query(pattern=r"^kakaobinding_[0-9a-f]{32}$")]
WindowIdQuery = Annotated[str | None, Query(pattern=r"^kakaobrowserrun_[0-9a-f]{32}$")]
Command = Annotated[KakaoManualRenew | KakaoManualEnd, Field(discriminator="action")]
RoomCommand = Annotated[StartSupervisedRoom | StopSupervisedRoom, Field(discriminator="action")]
REMOTE = require_permission(PermissionKey.KAKAO_ARCHIVE_REMOTE, admin_only=True)
_ERROR_STATUS = {
    "KAKAO_ARCHIVE_PERMISSION_DENIED": 403,
    "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND": 404,
    "KAKAO_ARCHIVE_PRECONDITION_FAILED": 412,
    "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT": 409,
    "KAKAO_ARCHIVE_BINDING_RETIRED": 409,
    "KAKAO_ARCHIVE_REQUEST_INVALID": 422,
    "KAKAO_ARCHIVE_REMOTE_PROFILE_BUSY": 409,
    "KAKAO_ARCHIVE_REMOTE_PROFILE_UNASSIGNED": 409,
    "KAKAO_ARCHIVE_REMOTE_FENCE_STALE": 409,
    "KAKAO_ARCHIVE_REMOTE_LEASE_EXPIRED": 409,
    "KAKAO_ARCHIVE_REMOTE_NOT_READY": 409,
    "KAKAO_ARCHIVE_REMOTE_PROFILE_UNAVAILABLE": 503,
    "KAKAO_ARCHIVE_REMOTE_RUNTIME_UNAVAILABLE": 503,
    "KAKAO_ARCHIVE_REMOTE_OBSERVATION_STALE": 503,
    "KAKAO_ARCHIVE_REMOTE_OBSERVATION_MISMATCH": 503,
    "KAKAO_ARCHIVE_REMOTE_STOP_UNCONFIRMED": 503,
    "KAKAO_ARCHIVE_STORED_MANUAL_SESSION_INVALID": 503,
    "KAKAO_ARCHIVE_SUPERVISED_BUSY": 409,
    "KAKAO_ARCHIVE_SUPERVISED_LIMIT": 409,
    "KAKAO_ARCHIVE_ROOM_RETIRED": 409,
    "KAKAO_ARCHIVE_CAPABILITY_UNVERIFIED": 409,
    "KAKAO_ARCHIVE_CAPABILITY_EVIDENCE_INVALID": 409,
}


@contextmanager
def _boundary() -> Iterator[None]:
    try:
        yield
    except CatalogApplicationClientError as error:
        code = error.code if error.code in _ERROR_STATUS else "KAKAO_ARCHIVE_UNAVAILABLE"
        raise ApiError(
            _ERROR_STATUS.get(code, 503),
            code,
            "KakaoTalk remote request failed",
            "The private manual session could not be completed.",
        ) from error


def _headers(response: Response, session: KakaoManualSession) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = etag(session.resource_version)


@router.post(
    "",
    operation_id="kakao_manual_start",
    status_code=202,
    response_model=SingleResponse[KakaoManualMutation],
    dependencies=[Depends(REMOTE)],
)
def start_session(
    request: Request,
    response: Response,
    body: KakaoManualStart,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[KakaoManualMutation]:
    with _boundary():
        result = request.app.state.services.catalog_application.start_kakao_manual(
            body, actor=request.state.request_context.actor(), idempotency_key=idempotency_key
        )
    _headers(response, result.session)
    return one(request, result)


@router.get(
    "/window",
    operation_id="kakao_manual_window_read",
    response_model=SingleResponse[KakaoManualWindowStatus],
    dependencies=[Depends(REMOTE)],
)
def read_window(
    request: Request,
    response: Response,
    authentication: Auth,
    source_binding_id: BindingId,
    window_run_id: WindowIdQuery = None,
) -> SingleResponse[KakaoManualWindowStatus]:
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_manual_window(
            ReadManualWindow(source_binding_id=source_binding_id, window_run_id=window_run_id),
            actor=request.state.request_context.actor(),
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.post(
    "/window/attach",
    operation_id="kakao_manual_window_attach",
    status_code=202,
    response_model=SingleResponse[KakaoManualWindowAttached],
    dependencies=[Depends(REMOTE)],
)
def attach_window(
    request: Request,
    response: Response,
    body: AttachManualWindow,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[KakaoManualWindowAttached]:
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_manual_window(
            body,
            actor=request.state.request_context.actor(),
            idempotency_key=idempotency_key,
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.post(
    "/window/end",
    operation_id="kakao_manual_window_end",
    status_code=202,
    response_model=SingleResponse[KakaoManualWindowStatus],
    dependencies=[Depends(REMOTE)],
)
def end_window(
    request: Request,
    response: Response,
    body: EndManualWindow,
    authentication: Auth,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> SingleResponse[KakaoManualWindowStatus]:
    if if_match != etag(body.expected_resource_version):
        raise ApiError(
            412, "API_PRECONDITION_FAILED", "Precondition failed", "The window ETag must match."
        )
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_manual_window(
            body,
            actor=request.state.request_context.actor(),
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.get(
    "/{lease_id}",
    operation_id="kakao_manual_read",
    response_model=SingleResponse[KakaoManualSession],
    dependencies=[Depends(REMOTE)],
)
def read_session(
    request: Request, response: Response, lease_id: LeaseId, authentication: Auth
) -> SingleResponse[KakaoManualSession]:
    with _boundary():
        result = request.app.state.services.catalog_application.read_kakao_manual(
            lease_id, actor=request.state.request_context.actor()
        )
    _headers(response, result)
    return one(request, result)


@router.get(
    "/{lease_id}/room-read",
    operation_id="kakao_supervised_room_status",
    response_model=SingleResponse[KakaoSupervisedView],
    dependencies=[Depends(REMOTE)],
)
def read_supervised_room(
    request: Request,
    response: Response,
    lease_id: LeaseId,
    authentication: Auth,
    room_id: Annotated[SupervisedRoomId, Query()],
    operation_id: Annotated[SupervisedOperationId | None, Query()] = None,
) -> SingleResponse[KakaoSupervisedView]:
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_supervised_room(
            lease_id,
            ReadSupervisedRoom(room_id=room_id, operation_id=operation_id),
            actor=request.state.request_context.actor(),
            idempotency_key=None,
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.post(
    "/{lease_id}/room-read",
    operation_id="kakao_supervised_room_command",
    response_model=SingleResponse[KakaoSupervisedView],
    dependencies=[Depends(REMOTE)],
)
def command_supervised_room(
    request: Request,
    response: Response,
    lease_id: LeaseId,
    body: RoomCommand,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[KakaoSupervisedView]:
    with _boundary():
        result = request.app.state.services.catalog_application.kakao_supervised_room(
            lease_id,
            body,
            actor=request.state.request_context.actor(),
            idempotency_key=idempotency_key if isinstance(body, StartSupervisedRoom) else None,
        )
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)


@router.get(
    "/{lease_id}/authorize",
    operation_id="kakao_manual_authorize",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(REMOTE)],
)
def authorize_session(request: Request, lease_id: LeaseId, authentication: Auth) -> Response:
    """Deny by status; a false HTTP 200 response would authorize a proxy request."""
    with _boundary():
        request.app.state.services.catalog_application.authorize_kakao_manual(
            lease_id, actor=request.state.request_context.actor()
        )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/{lease_id}/commands",
    operation_id="kakao_manual_command",
    response_model=SingleResponse[KakaoManualMutation],
    dependencies=[Depends(REMOTE)],
)
def command_session(
    request: Request,
    response: Response,
    lease_id: LeaseId,
    body: Command,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> SingleResponse[KakaoManualMutation]:
    if isinstance(body, KakaoManualEnd) and if_match != etag(body.expected_resource_version):
        raise ApiError(
            412, "API_PRECONDITION_FAILED", "Precondition failed", "The session ETag must match."
        )
    with _boundary():
        result = request.app.state.services.catalog_application.command_kakao_manual(
            lease_id,
            body,
            actor=request.state.request_context.actor(),
            idempotency_key=idempotency_key,
        )
    _headers(response, result.session)
    return one(request, result)
