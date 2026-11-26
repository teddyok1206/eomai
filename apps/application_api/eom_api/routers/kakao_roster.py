"""Private Kakao student roster; no collector, artifact or full-phone API."""

from eom_api_contracts import SingleResponse
from eom_catalog_contracts.kakao_roster_rpc import (
    EnrollRosterStudent,
    KakaoRosterIntent,
    KakaoRosterMutation,
    KakaoRosterOutcome,
    KakaoRosterQuery,
    RosterEnrollment,
)
from eom_operator_identity import PermissionKey
from fastapi import APIRouter, Depends, Request, Response

from eom_api.dependencies import Auth, IdempotencyKey, require_permission
from eom_api.errors import ApiError
from eom_api.routers.common import one
from eom_api.services.catalog_application_client import CatalogApplicationClientError

router = APIRouter(prefix="/kakao-archive/roster", tags=["kakao-archive"])
QA = require_permission(PermissionKey.KAKAO_ARCHIVE_QA)
_STATUS = {
    "KAKAO_ARCHIVE_REQUEST_INVALID": 422,
    "KAKAO_ARCHIVE_PERMISSION_DENIED": 403,
    "KAKAO_ARCHIVE_PRECONDITION_FAILED": 412,
    "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT": 409,
    "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND": 404,
    "KAKAO_ROSTER_PHONE_PROTECTION_UNAVAILABLE": 503,
}


@router.post(
    "/query",
    operation_id="kakao_roster_query",
    response_model=SingleResponse[KakaoRosterOutcome],
    dependencies=[Depends(QA)],
    openapi_extra={"x-eom-read-only": True},
)
def roster_query(
    request: Request,
    response: Response,
    body: KakaoRosterQuery,
    authentication: Auth,
) -> SingleResponse[KakaoRosterOutcome]:
    return _dispatch(request, response, body)


@router.post(
    "/commands",
    operation_id="kakao_roster_command",
    response_model=SingleResponse[KakaoRosterOutcome],
    dependencies=[Depends(QA)],
)
def roster_command(
    request: Request,
    response: Response,
    body: KakaoRosterMutation,
    authentication: Auth,
    idempotency_key: IdempotencyKey,
) -> SingleResponse[KakaoRosterOutcome]:
    intent = (
        EnrollRosterStudent(
            action=body.action, command=body.command, idempotency_key=idempotency_key
        )
        if isinstance(body, RosterEnrollment)
        else body
    )
    return _dispatch(request, response, intent)


def _dispatch(
    request: Request, response: Response, body: KakaoRosterIntent
) -> SingleResponse[KakaoRosterOutcome]:
    try:
        result = request.app.state.services.catalog_application.kakao_roster(
            body, actor=request.state.request_context.actor()
        )
    except CatalogApplicationClientError as error:
        code = error.code if error.code in _STATUS else "KAKAO_ARCHIVE_UNAVAILABLE"
        raise ApiError(
            _STATUS.get(code, 503),
            code,
            "KakaoTalk roster request failed",
            "The private roster operation could not be completed.",
        ) from error
    response.headers["Cache-Control"] = "no-store"
    return one(request, result)
