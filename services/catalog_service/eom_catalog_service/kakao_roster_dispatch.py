"""Adapt the API peer identity to the private roster owner, without credential handling."""

from contextlib import suppress
from typing import cast

from eom_catalog_contracts.application import CATALOG_APPLICATION_MAX_MESSAGE_BYTES
from eom_catalog_contracts.kakao_archive_rpc import RequestId
from eom_catalog_contracts.kakao_roster_rpc import (
    KAKAO_ROSTER_ERROR_CODES,
    AddRosterSchool,
    EnrollRosterStudent,
    FindRosterSchools,
    KakaoRosterErrorCode,
    KakaoRosterFailure,
    KakaoRosterIntent,
    KakaoRosterOutcome,
    KakaoRosterReply,
    KakaoRosterSuccess,
    ListRosterChannels,
    ListRosterStaff,
    ListRosterStudents,
    RosterChannels,
    RosterEnrolled,
    RosterSchoolAdded,
    RosterSchools,
    RosterStaff,
    RosterStaffSet,
    RosterStudents,
    parse_roster_outcome,
    parse_roster_request,
    validate_roster_outcome,
)
from eom_identifiers import canonical_json_bytes
from eom_operator_identity import ActorContext, ActorSource, ActorType
from jsonschema import ValidationError as SchemaError
from pydantic import TypeAdapter

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_student_roster_service import KakaoStudentRosterService


def _complete(
    service: KakaoStudentRosterService, actor: ActorContext, intent: KakaoRosterIntent
) -> KakaoRosterOutcome:
    if isinstance(intent, ListRosterChannels):
        return RosterChannels(items=service.list_channels(actor))
    if isinstance(intent, AddRosterSchool):
        return RosterSchoolAdded(
            source_binding_id=intent.command.source_binding_id,
            school=service.create_school(actor, intent.command),
        )
    if isinstance(intent, EnrollRosterStudent):
        return RosterEnrolled(
            source_binding_id=intent.command.source_binding_id,
            student=service.register_student(
                actor, intent.command, idempotency_key=intent.idempotency_key
            ),
        )
    binding = intent.source_binding_id
    if isinstance(intent, FindRosterSchools):
        return RosterSchools(
            source_binding_id=binding,
            items=service.list_schools(actor, binding, search=intent.search),
        )
    if isinstance(intent, ListRosterStudents):
        items, cursor = service.list_students(actor, binding, cursor=intent.cursor)
        return RosterStudents(source_binding_id=binding, items=items, next_cursor=cursor)
    if isinstance(intent, ListRosterStaff):
        return RosterStaff(source_binding_id=binding, items=service.list_staff(actor, binding))
    return RosterStaffSet(
        source_binding_id=binding,
        operator_id=intent.operator_id,
        granted=intent.grant,
        resource_version=service.manage_staff(
            actor,
            binding,
            intent.operator_id,
            grant_access=intent.grant,
            expected_resource_version=intent.expected_resource_version,
        ),
    )


def dispatch_kakao_roster(
    service: KakaoStudentRosterService | None, value: dict[str, object]
) -> bytes:
    request_id = "invalid-request"
    with suppress(ValueError):
        request_id = TypeAdapter(RequestId).validate_python(value.get("request_id"))

    def failure(code: str) -> KakaoRosterFailure:
        safe = code if code in KAKAO_ROSTER_ERROR_CODES else "CATALOG_APPLICATION_INTERNAL_ERROR"
        return KakaoRosterFailure(
            request_id=request_id, error_code=cast(KakaoRosterErrorCode, safe)
        )

    reply: KakaoRosterReply
    try:
        request = parse_roster_request(value)
    except (SchemaError, ValueError):
        reply = failure("KAKAO_ARCHIVE_REQUEST_INVALID")
    else:
        if service is None:
            reply = failure("CATALOG_APPLICATION_UNAVAILABLE")
        else:
            actor = ActorContext(
                actor_type=ActorType.OPERATOR,
                operator_id=request.actor_id,
                session_id=request.session_id,
                request_id=request.request_id,
                authentication_time=request.authentication_time,
                permissions=frozenset(),
                source=ActorSource.APPLICATION_API,
            )
            try:
                data = _complete(service, actor, request.intent)
                outcome = parse_roster_outcome(data.model_dump(mode="json"))
                validate_roster_outcome(request.intent, outcome)
                reply = KakaoRosterSuccess(request_id=request_id, outcome=outcome)
            except KakaoArchiveError as error:
                reply = failure(error.code)
            except (SchemaError, ValueError):
                reply = failure("KAKAO_ARCHIVE_RESULT_INVALID")
            except Exception:
                reply = failure("CATALOG_APPLICATION_INTERNAL_ERROR")

    encoded = canonical_json_bytes(reply.model_dump(mode="json")) + b"\n"
    if len(encoded) > CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
        return (
            canonical_json_bytes(failure("KAKAO_ARCHIVE_RESULT_TOO_LARGE").model_dump(mode="json"))
            + b"\n"
        )
    return encoded
