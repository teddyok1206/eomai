"""Serve bounded report projections and authorized image streams over the Catalog socket."""

from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING, BinaryIO

from eom_catalog_contracts.application import CATALOG_APPLICATION_MAX_MESSAGE_BYTES
from eom_catalog_contracts.kakao_archive_rpc import KAKAO_REPORT_WORKSPACE_OPERATION, RequestId
from eom_identifiers import canonical_json_bytes
from eom_operator_identity import ActorContext, ActorSource, ActorType
from jsonschema import ValidationError as SchemaError
from pydantic import TypeAdapter

from .kakao_archive_authorization import KakaoArchiveError

if TYPE_CHECKING:
    from .kakao_report_workspace import KakaoReportWorkspace


def dispatch_kakao_report(
    service: KakaoReportWorkspace | None, value: dict[str, object], output: BinaryIO
) -> None:
    request_id = "invalid-request"
    with suppress(ValueError):
        request_id = TypeAdapter(RequestId).validate_python(value.get("request_id"))
    if service is None:
        # A disabled worker feature must not import the optional contracts wheel.
        output.write(
            canonical_json_bytes(
                {
                    "operation": KAKAO_REPORT_WORKSPACE_OPERATION,
                    "request_id": request_id,
                    "status": "ERROR",
                    "error_code": "CATALOG_APPLICATION_UNAVAILABLE",
                }
            )
            + b"\n"
        )
        output.flush()
        return

    from eom_catalog_contracts.kakao_report_rpc import (
        REPORT_RPC_ERRORS,
        KakaoReportFailure,
        KakaoReportReply,
        KakaoReportSuccess,
        parse_report_reply,
        parse_report_request,
    )
    from eom_kakao_archive_contracts.report_workspace import parse_report_outcome

    from .kakao_report_workspace import ReportPhotoStream

    def failure(code: str) -> KakaoReportFailure:
        return KakaoReportFailure(
            request_id=request_id,
            error_code=code if code in REPORT_RPC_ERRORS else "CATALOG_APPLICATION_INTERNAL_ERROR",
        )

    photo: ReportPhotoStream | None = None
    reply: KakaoReportReply
    try:
        request = parse_report_request(value)
    except (ValueError, SchemaError):
        reply = failure("KAKAO_ARCHIVE_REQUEST_INVALID")
    else:
        actor = ActorContext(
            actor_type=ActorType.OPERATOR,
            operator_id=request.actor_id,
            session_id=request.session_id,
            request_id=request_id,
            authentication_time=request.authentication_time,
            permissions=frozenset(),
            source=ActorSource.APPLICATION_API,
        )
        try:
            result = service.execute(actor, request.intent)
            if isinstance(result, ReportPhotoStream):
                photo = result
                result = result.descriptor
            outcome = parse_report_outcome(result.model_dump(mode="json"), request.intent)
            wire = KakaoReportSuccess(request_id=request_id, outcome=outcome)
            reply = parse_report_reply(wire.model_dump(mode="json"))
        except KakaoArchiveError as error:
            reply = failure(error.code)
        except (ValueError, SchemaError):
            reply = failure("KAKAO_ARCHIVE_RESULT_INVALID")
        except Exception:
            reply = failure("CATALOG_APPLICATION_INTERNAL_ERROR")

    try:
        raw = canonical_json_bytes(reply.model_dump(mode="json")) + b"\n"
        if len(raw) > CATALOG_APPLICATION_MAX_MESSAGE_BYTES:
            reply = failure("KAKAO_ARCHIVE_RESULT_TOO_LARGE")
            raw = canonical_json_bytes(reply.model_dump(mode="json")) + b"\n"
        output.write(raw)
        if photo is not None and isinstance(reply, KakaoReportSuccess):
            for chunk in photo.member.iter_chunks():
                output.write(chunk)
        output.flush()
    finally:
        if photo is not None:
            photo.member.stream.close()
