"""Request context, size/content checks, security headers, and safe access logging."""

from __future__ import annotations

import logging
import re
import secrets
import time
from datetime import UTC, datetime

from eom_api_contracts.external_ai_item import (
    HWPX_BYTES,
    HWPX_MEDIA,
    ROUTE,
    UPLOAD_BYTES,
    UPLOAD_MEDIA,
    WORKBOOK_BYTES,
    XLSX_MEDIA,
)
from eom_catalog_contracts.content_workbook_import import CONTENT_WORKBOOK_MAX_BYTES
from eom_catalog_contracts.material_native_prepare import (
    MATERIAL_NATIVE_UPLOAD_MAX_BYTES,
    MATERIAL_NATIVE_UPLOAD_MEDIA_TYPE,
)
from eom_kakao_archive_contracts.study_http import STUDY_SAVE_HTTP_MAX_BYTES, is_study_save
from fastapi import Request
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from eom_api.problem_details import problem_response
from eom_api.redaction import fingerprint
from eom_api.request_context import RequestContext
from eom_api.security_headers import SECURITY_HEADERS

REQUEST_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{15,127}$")
JSON_METHODS = frozenset({"POST", "PUT", "PATCH"})
DOCUMENT_REVIEW_UPLOAD_PATH = re.compile(
    r"^/api/v1/pdf-document-reviews/(?:"
    r"upload-intents/pdfreviewintent_[0-9a-f]{32}/content|"
    r"sets/docreviewset_[0-9a-f]{32}/documents/(?:QUESTION|SOLUTION)/content"
    r")$"
)
DOCUMENT_REVIEW_UPLOAD_MEDIA_TYPES = frozenset(
    {
        "application/pdf",
        "application/vnd.hancom.hwp",
        "application/vnd.hancom.hwpx",
    }
)
CONTENT_WORKBOOK_UPLOAD_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)
_EXTERNAL_AI_UPLOADS = {
    f"/api/v1{ROUTE}": (UPLOAD_MEDIA, UPLOAD_BYTES),
    f"/api/v1{ROUTE}/inspect": (HWPX_MEDIA, HWPX_BYTES),
    f"/api/v1{ROUTE}/metadata": (XLSX_MEDIA, WORKBOOK_BYTES),
}


class RequestBoundaryMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        body_limit: int,
        pdf_review_upload_limit: int,
        fingerprint_key: bytes,
        allowed_hosts: tuple[str, ...],
    ) -> None:
        self.app = app
        self.body_limit = body_limit
        self.pdf_review_upload_limit = pdf_review_upload_limit
        self.fingerprint_key = fingerprint_key
        self.allowed_hosts = frozenset(allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        supplied = headers.get("x-request-id", "")
        request_id = supplied if REQUEST_ID.fullmatch(supplied) else f"req_{secrets.token_hex(16)}"
        started = datetime.now(UTC)
        scope.setdefault("state", {})["request_context"] = RequestContext(
            request_id=request_id,
            started_at=started,
            route_template=scope.get("path", ""),
            method=scope.get("method", ""),
            client_name=headers.get("x-eom-client-name"),
            source_address_hash=fingerprint(
                self.fingerprint_key,
                scope.get("client", (None,))[0] if scope.get("client") else None,
            ),
            user_agent_hash=fingerprint(self.fingerprint_key, headers.get("user-agent")),
        )

        response_started = False

        async def secured_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                mutable = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    mutable[name] = value
                mutable["X-EOM-API-Version"] = "1"
                mutable["X-Request-ID"] = request_id
            await send(message)

        host = headers.get("host", "").rsplit(":", 1)[0]
        if host not in self.allowed_hosts:
            await self._send_problem(scope, receive, secured_send, 400, "API_REQUEST_INVALID")
            return
        method = scope.get("method", "")
        is_pdf_review_upload = method == "PUT" and DOCUMENT_REVIEW_UPLOAD_PATH.fullmatch(
            scope.get("path", "")
        )
        is_material_upload = (
            method == "PUT" and scope.get("path") == "/api/v1/material-learning/sources"
        )
        is_workbook_upload = (
            method == "PUT" and scope.get("path") == "/api/v1/content-planning/imports"
        )
        is_native_exam_upload = (
            method == "POST" and scope.get("path") == "/api/v1/material-learning/native-exams"
        )
        external_ai_upload = (
            _EXTERNAL_AI_UPLOADS.get(scope.get("path", "")) if method == "POST" else None
        )
        is_binary_upload = (
            is_pdf_review_upload
            or is_material_upload
            or is_workbook_upload
            or is_native_exam_upload
            or external_ai_upload is not None
        )
        content_length = headers.get("content-length")
        has_body = bool(
            (content_length and content_length.isdigit() and int(content_length) > 0)
            or headers.get("transfer-encoding")
        )
        if is_binary_upload:
            if (
                headers.get("transfer-encoding")
                or not content_length
                or not content_length.isdigit()
            ):
                await self._send_problem(scope, receive, secured_send, 400, "API_REQUEST_INVALID")
                return
            if external_ai_upload is not None:
                allowed_media = frozenset({external_ai_upload[0]})
            elif is_native_exam_upload:
                allowed_media = frozenset({MATERIAL_NATIVE_UPLOAD_MEDIA_TYPE})
            elif is_workbook_upload:
                allowed_media = frozenset({CONTENT_WORKBOOK_UPLOAD_MEDIA_TYPE})
            elif is_material_upload:
                allowed_media = DOCUMENT_REVIEW_UPLOAD_MEDIA_TYPES | {"application/octet-stream"}
            else:
                allowed_media = DOCUMENT_REVIEW_UPLOAD_MEDIA_TYPES
            if (
                headers.get("content-type", "").split(";", 1)[0].strip().lower()
                not in allowed_media
            ):
                await self._send_problem(
                    scope, receive, secured_send, 415, "API_CONTENT_TYPE_UNSUPPORTED"
                )
                return
        elif method in JSON_METHODS and has_body:
            media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media_type != "application/json" and not (
                media_type.startswith("application/") and media_type.endswith("+json")
            ):
                await self._send_problem(
                    scope, receive, secured_send, 415, "API_CONTENT_TYPE_UNSUPPORTED"
                )
                return
        effective_limit = self.pdf_review_upload_limit if is_binary_upload else self.body_limit
        if is_study_save(method, scope.get("path", ""), prefix="/api/v1"):
            effective_limit = STUDY_SAVE_HTTP_MAX_BYTES
        if is_workbook_upload:
            effective_limit = CONTENT_WORKBOOK_MAX_BYTES
        if is_native_exam_upload:
            effective_limit = MATERIAL_NATIVE_UPLOAD_MAX_BYTES
        if external_ai_upload is not None:
            effective_limit = external_ai_upload[1]
        if method == "POST" and scope.get("path") == "/api/v1/content-planning/commands":
            # Final ordered pointer arrays may exceed the normal small command budget.
            effective_limit = 4 * 1024 * 1024
        if content_length and content_length.isdigit() and int(content_length) > effective_limit:
            await self._send_problem(scope, receive, secured_send, 413, "API_BODY_TOO_LARGE")
            return
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > effective_limit:
                    raise BodyTooLarge
            return message

        began = time.monotonic()

        try:
            await self.app(scope, limited_receive, secured_send)
        except BodyTooLarge:
            if response_started:
                raise
            await self._send_problem(scope, receive, secured_send, 413, "API_BODY_TOO_LARGE")
        finally:
            logging.getLogger("eom_api").info(
                "request completed",
                extra={
                    "event": "HTTP_REQUEST_COMPLETED",
                    "request_id": request_id,
                    "route_template": getattr(scope.get("route"), "path", scope.get("path")),
                    "http_method": method,
                    "duration_ms": round((time.monotonic() - began) * 1000, 3),
                },
            )

    async def _send_problem(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        status: int,
        code: str,
    ) -> None:
        request = Request(scope, receive)
        response: JSONResponse = problem_response(
            request,
            status=status,
            error_code=code,
            title="Request rejected",
            detail="The request does not meet the API transport requirements.",
        )
        await response(scope, receive, send)


class BodyTooLarge(HTTPException):
    def __init__(self) -> None:
        # FastAPI otherwise catches receive errors as generic malformed JSON,
        # losing the transport-level 413 and its stable error code.
        super().__init__(status_code=413, detail="API_BODY_TOO_LARGE")
