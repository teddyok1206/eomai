"""Count actual ASGI request bytes, including chunked uploads and false lengths."""

from __future__ import annotations

import re

from eom_kakao_archive_contracts.study_http import STUDY_SAVE_HTTP_MAX_BYTES, is_study_save
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from eom_web_gui.external_ai_item_contracts import (
    EXTERNAL_AI_INSPECTIONS,
    EXTERNAL_AI_ITEM_PATH,
    MAX_EXTERNAL_AI_ITEM_BYTES,
)

MAX_BODY_BYTES = 262_144
MAX_PDF_REVIEW_BODY_BYTES = 256 * 1024 * 1024
MAX_NATIVE_EXAM_BODY_BYTES = 8 * 1024 * 1024 + 64 * 1024 + 1
MAX_ITEM_PRODUCTION_LIST_BODY_BYTES = 655_360
_EXTERNAL_AI_LIMITS = {
    "/studio/api/v1" + EXTERNAL_AI_ITEM_PATH: MAX_EXTERNAL_AI_ITEM_BYTES,
    **{
        f"/studio/api/v1{EXTERNAL_AI_ITEM_PATH}/{kind}": profile.maximum_bytes
        for kind, profile in EXTERNAL_AI_INSPECTIONS.items()
    },
}
ITEM_PRODUCTION_LIST_PATH = "/studio/api/v1/item-variation-lists"
ITEM_PRODUCTION_LIST_REPLACE_PATH = re.compile(
    ITEM_PRODUCTION_LIST_PATH + r"/variationlist_[0-9a-f]{32}"
)
PDF_REVIEW_CONTENT_PATH = re.compile(
    r"^/studio/api/v1/pdf-document-reviews/(?:"
    r"upload-intents/pdfreviewintent_[0-9a-f]{32}/content|"
    r"sets/docreviewset_[0-9a-f]{32}/documents/(?:QUESTION|SOLUTION)/content"
    r")$"
)


def request_body_limit(method: str, path: str) -> int:
    if is_study_save(method, path, prefix="/studio/api/v1"):
        return STUDY_SAVE_HTTP_MAX_BYTES
    if (method == "POST" and path == ITEM_PRODUCTION_LIST_PATH) or (
        method == "PUT" and ITEM_PRODUCTION_LIST_REPLACE_PATH.fullmatch(path)
    ):
        return MAX_ITEM_PRODUCTION_LIST_BODY_BYTES
    if method == "POST" and path == "/studio/api/v1/material-learning/native-exams":
        return MAX_NATIVE_EXAM_BODY_BYTES
    if method == "POST" and path in _EXTERNAL_AI_LIMITS:
        return _EXTERNAL_AI_LIMITS[path]
    if method == "PUT" and path == "/studio/api/v1/content-planning/imports":
        return 8 * 1024 * 1024
    if method == "POST" and path == "/studio/api/v1/content-planning/commands":
        # Large final arrays contain only small pointers, never uploaded files.
        return 4 * 1024 * 1024
    return (
        MAX_PDF_REVIEW_BODY_BYTES
        if method == "PUT"
        and (
            PDF_REVIEW_CONTENT_PATH.fullmatch(path)
            or path == "/studio/api/v1/material-learning/sources"
        )
        else MAX_BODY_BYTES
    )


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = request_body_limit(scope["method"], scope["path"])
        received = 0

        async def bounded_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # HTTPException survives FastAPI's JSON parsing boundary;
                    # generic exceptions would be misreported as malformed JSON.
                    raise HTTPException(status_code=413, detail="WEB_BODY_TOO_LARGE")
            return message

        await self.app(scope, bounded_receive, send)
