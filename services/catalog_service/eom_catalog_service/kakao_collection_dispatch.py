"""Accept one durable collection intent or observe status without executing work."""

from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING, cast

from eom_catalog_contracts.kakao_archive_rpc import RequestId
from eom_catalog_contracts.kakao_collection_rpc import (
    KAKAO_COLLECTION_ERRORS,
    KAKAO_COLLECTION_OPERATIONS,
    CollectionReply,
    CollectionResult,
    ErrorCode,
    GetKakaoPeriodicWindowRequest,
    GetKakaoRoomCollectionViewRequest,
    GetKakaoRosterAuthHoldRequest,
    KakaoRoomCollectionFailure,
    KakaoRoomCollectionReply,
    Operation,
    ResumeKakaoPeriodicWindowRequest,
    ResumeKakaoRosterScheduleRequest,
    StartKakaoRoomCollectionRequest,
    check_collection_reply,
    parse_collection_reply,
    parse_collection_request,
)
from eom_catalog_contracts.kakao_periodic_resume import (
    KakaoPeriodicCheckpoint,
    KakaoPeriodicWindowView,
    KakaoRosterAuthHoldView,
)
from eom_identifiers import canonical_json_bytes
from eom_operator_identity import ActorContext, ActorSource, ActorType
from jsonschema.exceptions import ValidationError as SchemaError
from pydantic import TypeAdapter

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_collection_service import KakaoCollectionService

if TYPE_CHECKING:
    from .kakao_periodic_window_service import KakaoPeriodicWindowService
    from .kakao_room_intake import KakaoRoomIntakeService
    from .kakao_scheduled_roster_recovery import KakaoScheduledRosterRecovery

_REAUTH_EVIDENCE_ERRORS = {
    "KAKAO_ARCHIVE_ADMISSION_EVIDENCE_INVALID",
    "KAKAO_ARCHIVE_MANUAL_CAPTURE_UNCONFIRMED",
    "KAKAO_ARCHIVE_MANUAL_CAPTURE_STALE",
    "KAKAO_ARCHIVE_PERIODIC_CHANNEL_UNVERIFIED",
}


def _periodic_result(
    actor: ActorContext,
    request: GetKakaoPeriodicWindowRequest | ResumeKakaoPeriodicWindowRequest,
    periodic: KakaoPeriodicWindowService | None,
    intake: KakaoRoomIntakeService | None,
) -> KakaoPeriodicWindowView:
    if periodic is None or intake is None:
        raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_DISABLED")
    if isinstance(request, GetKakaoPeriodicWindowRequest):
        binding = request.source_binding_id
        state = periodic.get_active_window(actor, binding)
    else:
        binding = request.command.source_binding_id
        state = periodic.resume_after_manual_confirmation(actor, request.command, intake=intake)
    checkpoint = (
        KakaoPeriodicCheckpoint.model_validate(state, from_attributes=True) if state else None
    )
    return KakaoPeriodicWindowView(source_binding_id=binding, window=checkpoint)


def _roster_result(
    actor: ActorContext,
    request: GetKakaoRosterAuthHoldRequest | ResumeKakaoRosterScheduleRequest,
    recovery: KakaoScheduledRosterRecovery | None,
    intake: KakaoRoomIntakeService | None,
) -> KakaoRosterAuthHoldView:
    if recovery is None or intake is None:
        raise KakaoArchiveError("KAKAO_ARCHIVE_PERIODIC_DISABLED")
    if isinstance(request, GetKakaoRosterAuthHoldRequest):
        binding = request.source_binding_id
        return KakaoRosterAuthHoldView(
            source_binding_id=binding,
            failed_roster_run_id=recovery.blocked_run(actor, binding),
            accepted_at=None,
        )
    receipt = recovery.resume_after_manual_confirmation(actor, request.command, intake=intake)
    return KakaoRosterAuthHoldView.model_validate(receipt, from_attributes=True)


def dispatch_kakao_collection(
    service: KakaoCollectionService | None,
    value: dict[str, object],
    *,
    periodic: KakaoPeriodicWindowService | None = None,
    roster_recovery: KakaoScheduledRosterRecovery | None = None,
    intake: KakaoRoomIntakeService | None = None,
) -> bytes:
    operation = value.get("operation")
    if not isinstance(operation, str) or operation not in KAKAO_COLLECTION_OPERATIONS:
        raise ValueError("KAKAO_ARCHIVE_REQUEST_INVALID")
    request_id = "invalid-request"
    with suppress(ValueError):
        request_id = TypeAdapter(RequestId).validate_python(value.get("request_id"))

    def failure(code: str) -> KakaoRoomCollectionFailure:
        return KakaoRoomCollectionFailure(
            operation=cast(Operation, operation),
            request_id=request_id,
            error_code=cast(
                ErrorCode,
                code if code in KAKAO_COLLECTION_ERRORS else "CATALOG_APPLICATION_INTERNAL_ERROR",
            ),
        )

    reply: CollectionReply
    try:
        request = parse_collection_request(value)
    except (ValueError, SchemaError):
        reply = failure("KAKAO_ARCHIVE_REQUEST_INVALID")
    else:
        try:
            actor = ActorContext(
                actor_type=ActorType.OPERATOR,
                operator_id=request.actor_id,
                session_id=request.session_id,
                request_id=request.request_id,
                authentication_time=request.authentication_time,
                permissions=frozenset(),
                source=ActorSource.APPLICATION_API,
            )
            result: CollectionResult
            if isinstance(
                request, (GetKakaoPeriodicWindowRequest, ResumeKakaoPeriodicWindowRequest)
            ):
                result = _periodic_result(actor, request, periodic, intake)
            elif isinstance(
                request, (GetKakaoRosterAuthHoldRequest, ResumeKakaoRosterScheduleRequest)
            ):
                result = _roster_result(actor, request, roster_recovery, intake)
            elif service is None:
                raise KakaoArchiveError("CATALOG_APPLICATION_UNAVAILABLE")
            elif isinstance(request, StartKakaoRoomCollectionRequest):
                result = service.start_registered_room(
                    actor,
                    request.selection,
                    expected_policy_revision_id=request.expected_policy_revision_id,
                    idempotency_key=request.idempotency_key,
                )
            elif isinstance(request, GetKakaoRoomCollectionViewRequest):
                result = service.get_status_view(actor, request.source_binding_id, request.run_id)
            else:
                result = service.get_status(actor, request.source_binding_id, request.run_id)
            reply = KakaoRoomCollectionReply(
                operation=request.operation,
                request_id=request_id,
                result=result,
            )
            reply = parse_collection_reply(reply.model_dump(mode="json"))
            check_collection_reply(request, reply)
        except KakaoArchiveError as error:
            code = error.code
            if code in _REAUTH_EVIDENCE_ERRORS and isinstance(
                request, (ResumeKakaoPeriodicWindowRequest, ResumeKakaoRosterScheduleRequest)
            ):
                code = "KAKAO_ARCHIVE_PERIODIC_REAUTH_UNVERIFIED"
            if code == "KAKAO_ARCHIVE_ROSTER_PIN_STALE" and isinstance(
                request, (GetKakaoRosterAuthHoldRequest, ResumeKakaoRosterScheduleRequest)
            ):
                code = "KAKAO_ARCHIVE_PERIODIC_PLAN_STALE"
            reply = failure(code)
        except Exception:
            reply = failure("CATALOG_APPLICATION_INTERNAL_ERROR")
    return canonical_json_bytes(reply.model_dump(mode="json")) + b"\n"
