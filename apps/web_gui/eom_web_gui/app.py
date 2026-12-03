"""FastAPI routes and security boundary for EOM Scientific Studio."""

import asyncio
import hashlib
import json
import logging
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, TypedDict
from urllib.parse import urlsplit

from eom_kakao_archive_contracts.kakao_remote import RemoteTransportPolicy
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.exceptions import HTTPException as StarletteHTTPException

from eom_web_gui.chat_grounding_contracts import ChatGroundedTurnSubmission, ChatGroundingSubmission
from eom_web_gui.chat_knowledge_contracts import ChatKnowledgeRequest
from eom_web_gui.chat_model_settings_contracts import ChatModelSettingsSubmission
from eom_web_gui.content_lifecycle_contracts import ChangeLifecycle, LifecycleQuery
from eom_web_gui.content_planning_contracts import (
    PlanningCommand,
    PlanningQuery,
    PrepareDelivery,
    PrintCommand,
)
from eom_web_gui.content_workbook_routes import install_content_workbook_routes
from eom_web_gui.contracts import (
    CodexAccountAdminCommand,
    CodexAuthChallengeReveal,
    CodexAuthEnrollmentStart,
    ContentTeamMaterialRequirementV2,
    CuratedAssemblyRemovalSubmission,
    CustomerSupportSubmission,
    DocumentReviewAnnotationSubmission,
    DocumentReviewCorrectionSubmission,
    DraftSubmission,
    EducationalQualityCommandSubmission,
    ExecutionPresetDraftSubmission,
    ExecutionPresetLifecycleCommand,
    ExecutionPresetValidationSubmission,
    ExplorerQuery,
    ExternalItemDbFilterSubmission,
    HwpxBuildRequest,
    HwpxBuildView,
    ItemPreview,
    ItemRevisionApprovalSubmission,
    MockExamAssemblySubmission,
    MockExamHwpxBuildRequest,
    PairedDocumentReviewSubmission,
    PdfDocumentReviewSubmission,
    PlannedMockExamAssemblySubmission,
    RequestDraftInput,
    RequestDraftUpdate,
    StructuredItemImportRequest,
    StudioIdempotencyKey,
    StudioOperatorCreate,
    StudioOperatorReasonCommand,
    StudioOperatorRoleAssignment,
    StudioOperatorRoleRevocation,
    StudioOperatorVersionCommand,
    StudioProblem,
    StudioSelfCredentialUpdate,
    StudioWorkbenchOverview,
)
from eom_web_gui.curated_hwpx_contracts import CuratedHwpxSubmission
from eom_web_gui.downloads import download_response
from eom_web_gui.external_ai_item_routes import install_external_ai_item_routes
from eom_web_gui.gateways import ApplicationGateway, GatewayError, HttpApplicationGateway
from eom_web_gui.general_chat_contracts import (
    ChatCreateSubmission,
    ChatDeleteSubmission,
    ChatTurnSubmission,
)
from eom_web_gui.item_db_similarity_contracts import (
    ItemDbSimilarityListSubmission,
    ItemDbSimilaritySubmission,
)
from eom_web_gui.item_variation_list_routes import install_item_variation_list_routes
from eom_web_gui.kakao_archive_routes import install_kakao_archive_routes
from eom_web_gui.kakao_capture_routes import install_kakao_capture_routes
from eom_web_gui.kakao_collection_routes import install_kakao_collection_routes
from eom_web_gui.kakao_concept_routes import install_kakao_concept_routes
from eom_web_gui.kakao_delivery_routes import install_kakao_delivery_routes
from eom_web_gui.kakao_manual_routes import install_kakao_manual_routes
from eom_web_gui.kakao_question_routes import install_kakao_question_routes
from eom_web_gui.kakao_report_routes import install_kakao_report_routes
from eom_web_gui.kakao_room_routes import install_kakao_room_routes
from eom_web_gui.kakao_roster_routes import install_kakao_roster_routes
from eom_web_gui.kakao_student_routes import install_kakao_student_routes
from eom_web_gui.knowledge_map_contracts import EdgeId as MapEdgeId
from eom_web_gui.knowledge_map_contracts import MapHash, MapLayer
from eom_web_gui.knowledge_map_contracts import NodeId as MapNodeId
from eom_web_gui.material_learning_contracts import (
    MaterialLearningControl,
    MaterialLearningRetry,
    MaterialLearningSubmission,
)
from eom_web_gui.request_limits import (
    MAX_NATIVE_EXAM_BODY_BYTES,
    MAX_PDF_REVIEW_BODY_BYTES,
    RequestBodyLimitMiddleware,
    request_body_limit,
)
from eom_web_gui.resources import installed_web_source_commit, static_resource
from eom_web_gui.services import WebServices, build_services, validate_download_request
from eom_web_gui.sessions import WebSession, utc_now
from eom_web_gui.settings import WebSecrets, WebSettings, load_secrets, load_settings

COOKIE_NAME = "eom_studio_session"
API_PREFIX = "/studio/api/v1"
ITEM_DB_INLINE_PDF_PATH = re.compile(
    r"^/studio/api/v1/item-db/external-sources/extitem_[0-9a-f]{32}/editions/[1-3]/preview\.pdf$"
)


class LoginPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    username: str = Field(min_length=3, max_length=64)
    password: SecretStr = Field(min_length=1, max_length=128)


class _ItemDbOptionalFilters(TypedDict, total=False):
    usage_state: str
    usage_year: int | None


class _ItemDbApprovalFilter(TypedDict, total=False):
    approval_state: str


def _item_db_optional_filters(
    usage_state: str | None, usage_year: int | None
) -> _ItemDbOptionalFilters:
    result: _ItemDbOptionalFilters = {}
    if usage_state:
        result["usage_state"] = usage_state
        result["usage_year"] = usage_year
    elif usage_year is not None:
        raise GatewayError(status=422, code="CONTENT_USAGE_FILTER_INVALID")
    return result


def create_app(
    services: WebServices | None = None,
    *,
    settings: WebSettings | None = None,
    secrets_config: WebSecrets | None = None,
    gateway: ApplicationGateway | None = None,
    remote_transport_policy: RemoteTransportPolicy | None = None,
) -> FastAPI:
    actual_settings = settings or (services.settings if services else load_settings())
    if remote_transport_policy is not None:
        actual_settings = WebSettings.model_validate(
            {**actual_settings.model_dump(), "kakao_remote_transport": remote_transport_policy}
        )
    installed_remote_policy = actual_settings.kakao_remote_transport
    owned_gateway = gateway
    if services is None:
        secret_values = secrets_config or load_secrets()
        owned_gateway = owned_gateway or HttpApplicationGateway(
            application_api_url=actual_settings.upstreams.application_api_url,
            observability_url=actual_settings.upstreams.observability_url,
            timeout=actual_settings.upstreams.request_timeout_seconds,
            workflow_start_timeout=actual_settings.upstreams.workflow_start_timeout_seconds,
            reference_item_start_enabled=actual_settings.reference_item_start_enabled,
            observability_access_token=(
                secret_values.observability_access_token.get_secret_value()
                if secret_values.observability_access_token is not None
                else None
            ),
        )
        services = build_services(actual_settings, owned_gateway)
    actual = services

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await actual.gateway.close()

    app = FastAPI(
        title="EOM Scientific Studio",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.services = actual
    app.add_middleware(RequestBodyLimitMiddleware)
    app.mount("/studio/assets", StaticFiles(directory=str(static_resource())), name="studio-assets")

    @app.middleware("http")
    async def request_boundary(request: Request, call_next: Any) -> Response:
        request_id = f"webreq_{secrets.token_hex(12)}"
        request.state.request_id = request_id
        host = request.headers.get("host", "").rsplit(":", 1)[0]
        if host not in actual_settings.server.allowed_hosts:
            response: Response = _problem(400, "WEB_HOST_INVALID", request_id)
        else:
            content_length = request.headers.get("content-length")
            body_limit = request_body_limit(request.method, request.url.path)
            if content_length and content_length.isdigit() and int(content_length) > body_limit:
                response = _problem(413, "WEB_BODY_TOO_LARGE", request_id)
            else:
                response = await call_next(request)
        # The source preview may be embedded only by this same Studio. Keep
        # login/admin pages, errors and arbitrary downloads non-frameable.
        inline_pdf = (
            request.method == "GET"
            and response.status_code == 200
            and response.headers.get("content-type", "").split(";", 1)[0] == "application/pdf"
            and ITEM_DB_INLINE_PDF_PATH.fullmatch(request.url.path) is not None
        )
        frame_ancestors = "'self'" if inline_pdf else "'none'"
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Content-Security-Policy": (
                    "default-src 'self'; script-src 'self'; style-src 'self'; "
                    "img-src 'self' data:; "
                    f"connect-src 'self'; font-src 'self'; frame-ancestors {frame_ancestors}; "
                    "base-uri 'none'; "
                    "form-action 'self'; object-src 'none'"
                ),
                "Cross-Origin-Opener-Policy": "same-origin",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "SAMEORIGIN" if inline_pdf else "DENY",
                "X-Request-ID": request_id,
            }
        )
        logging.getLogger("eom_web_gui").info(
            "web request completed",
            extra={
                "event": "WEB_REQUEST",
                "request_id": request_id,
                "http_status": response.status_code,
            },
        )
        return response

    @app.exception_handler(GatewayError)
    async def gateway_error(request: Request, exc: GatewayError) -> JSONResponse:
        return _problem(exc.status, exc.code, request.state.request_id)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, _: RequestValidationError) -> JSONResponse:
        return _problem(422, "WEB_REQUEST_INVALID", request.state.request_id)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 413 and exc.detail == "WEB_BODY_TOO_LARGE":
            return _problem(413, "WEB_BODY_TOO_LARGE", request.state.request_id)
        return JSONResponse(
            {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
        )

    def require_session(
        session_cookie: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
    ) -> WebSession:
        session = actual.sessions.get(session_cookie, now=utc_now())
        if session is None:
            raise HTTPException(status_code=401, detail="authentication required")
        return session

    def require_csrf(
        session: Annotated[WebSession, Depends(require_session)],
        csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
    ) -> WebSession:
        if not csrf_token or not secrets.compare_digest(csrf_token, session.csrf_token):
            raise GatewayError(status=403, code="CSRF_TOKEN_INVALID")
        return session

    def require_admin_session(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> WebSession:
        roles = session.operator.get("roles")
        if not isinstance(roles, list) or "ADMIN" not in roles:
            raise GatewayError(status=403, code="OPERATOR_ADMIN_REQUIRED")
        return session

    def require_admin_csrf(
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> WebSession:
        roles = session.operator.get("roles")
        if not isinstance(roles, list) or "ADMIN" not in roles:
            raise GatewayError(status=403, code="OPERATOR_ADMIN_REQUIRED")
        return session

    install_content_workbook_routes(app, actual.gateway, require_session, require_csrf)
    install_external_ai_item_routes(app, actual.gateway, require_admin_session, require_admin_csrf)
    install_item_variation_list_routes(app, actual.gateway, require_session, require_csrf)
    install_kakao_archive_routes(app, actual.gateway, require_session, require_admin_csrf)
    install_kakao_capture_routes(app, actual.gateway, require_admin_session, require_admin_csrf)
    install_kakao_collection_routes(
        app, actual.gateway, require_session, require_admin_session, require_admin_csrf
    )
    install_kakao_student_routes(app, actual.gateway, require_session, require_csrf)
    install_kakao_roster_routes(app, actual.gateway, require_csrf)
    install_kakao_room_routes(app, actual.gateway, require_session, require_csrf)
    install_kakao_question_routes(app, actual.gateway, require_session, require_csrf)
    install_kakao_report_routes(app, actual.gateway, require_session, require_csrf)
    install_kakao_delivery_routes(app, actual.gateway, require_session, require_csrf)
    install_kakao_concept_routes(app, actual.gateway, require_session, require_csrf)
    install_kakao_manual_routes(
        app,
        actual.gateway,
        require_admin_session,
        require_admin_csrf,
        remote_transport_policy=installed_remote_policy,
    )

    @app.get("/studio", include_in_schema=False)
    async def studio_redirect() -> RedirectResponse:
        return RedirectResponse("/studio/", status_code=308)

    @app.get("/studio/", include_in_schema=False)
    async def studio_page(
        session_cookie: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
    ) -> Response:
        if actual.sessions.get(session_cookie, now=utc_now()) is None:
            return RedirectResponse("/studio/login", status_code=303)
        return FileResponse(str(static_resource("index.html")))

    @app.get("/studio/login", include_in_schema=False)
    async def login_page() -> FileResponse:
        return FileResponse(str(static_resource("login.html")))

    @app.get(f"{API_PREFIX}/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "LIVE", "timestamp_utc": datetime.now(UTC).isoformat()}

    @app.get(f"{API_PREFIX}/health/ready")
    async def health_ready(response: Response) -> dict[str, str]:
        status = await actual.gateway.health()
        ready = all(
            status.get(key) == "ACTIVE" for key in ("application_api", "application_api_ready")
        )
        if not ready:
            response.status_code = 503
        return {"status": "READY" if ready else "DEGRADED", **status}

    @app.post(f"{API_PREFIX}/session", status_code=201)
    async def login(payload: LoginPayload, request: Request, response: Response) -> dict[str, Any]:
        _require_same_origin(request)
        session = await actual.login(payload.username, payload.password.get_secret_value())
        response.set_cookie(
            COOKIE_NAME,
            session.session_id,
            httponly=True,
            secure=actual_settings.sessions.cookie_secure,
            samesite="strict",
            path="/studio",
            max_age=actual_settings.sessions.ttl_seconds,
        )
        return _session_view(session)

    @app.get(f"{API_PREFIX}/session")
    async def session_view(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return _session_view(session)

    @app.post(f"{API_PREFIX}/logout", status_code=204, response_model=None)
    async def logout(
        response: Response, session: Annotated[WebSession, Depends(require_csrf)]
    ) -> None:
        await actual.logout(session)
        response.delete_cookie(
            COOKIE_NAME,
            path="/studio",
            secure=actual_settings.sessions.cookie_secure,
            httponly=True,
            samesite="strict",
        )

    @app.post(f"{API_PREFIX}/account/credentials")
    async def update_own_credentials(
        value: StudioSelfCredentialUpdate,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        updated = await actual.update_own_credentials(session, value)
        return _session_view(updated)

    @app.get(f"{API_PREFIX}/admin/operators")
    async def list_operators(
        session: Annotated[WebSession, Depends(require_admin_session)],
    ) -> list[dict[str, Any]]:
        return [value.model_dump(mode="json") for value in await actual.operators(session)]

    @app.post(f"{API_PREFIX}/admin/operators", status_code=201)
    async def create_operator(
        value: StudioOperatorCreate,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
    ) -> dict[str, Any]:
        return await actual.create_operator(session, value)

    @app.post(f"{API_PREFIX}/admin/operators/{{operator_id}}/roles")
    async def assign_operator_role(
        operator_id: str,
        value: StudioOperatorRoleAssignment,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
    ) -> dict[str, Any]:
        return await actual.assign_operator_role(session, operator_id, value)

    @app.post(f"{API_PREFIX}/admin/operators/{{operator_id}}/role-revocations")
    async def revoke_operator_role(
        operator_id: str,
        value: StudioOperatorRoleRevocation,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
    ) -> dict[str, Any]:
        return await actual.revoke_operator_role(session, operator_id, value)

    @app.post(f"{API_PREFIX}/admin/operators/{{operator_id}}/disable")
    async def disable_operator(
        operator_id: str,
        value: StudioOperatorReasonCommand,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
    ) -> dict[str, Any]:
        return await actual.disable_operator(session, operator_id, value)

    @app.delete(f"{API_PREFIX}/admin/operators/{{operator_id}}")
    async def delete_operator(
        operator_id: str,
        value: StudioOperatorReasonCommand,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
    ) -> dict[str, Any]:
        return await actual.delete_operator(session, operator_id, value)

    @app.post(f"{API_PREFIX}/admin/operators/{{operator_id}}/enable")
    async def enable_operator(
        operator_id: str,
        value: StudioOperatorVersionCommand,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
    ) -> dict[str, Any]:
        return await actual.enable_operator(session, operator_id, value)

    @app.post(f"{API_PREFIX}/admin/operators/{{operator_id}}/revoke-sessions")
    async def revoke_operator_sessions(
        operator_id: str,
        value: StudioOperatorVersionCommand,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
    ) -> dict[str, Any]:
        return await actual.revoke_operator_sessions(session, operator_id, value)

    @app.post(f"{API_PREFIX}/request-drafts", status_code=201)
    async def create_draft(
        value: RequestDraftInput, session: Annotated[WebSession, Depends(require_csrf)]
    ) -> dict[str, Any]:
        draft = actual.create_draft(session, value)
        return draft.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/general-chat/knowledge/search")
    async def general_chat_knowledge_search(
        value: ChatKnowledgeRequest,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (await actual.gateway.general_chat_knowledge_search(session, value)).model_dump(
            mode="json"
        )

    @app.get(f"{API_PREFIX}/general-chat/slot")
    async def general_chat_slot(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.gateway.general_chat_slot(session)).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/general-chat/conversations")
    async def general_chat_list(
        session: Annotated[WebSession, Depends(require_session)],
        cursor: str | None = Query(default=None, min_length=1, max_length=1024),
    ) -> dict[str, Any]:
        return (await actual.gateway.general_chat_list(session, cursor)).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/general-chat/conversations", status_code=201)
    async def general_chat_create(
        value: ChatCreateSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (await actual.gateway.general_chat_create(session, value)).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/general-chat/conversations/{{conversation_id}}")
    async def general_chat_get(
        conversation_id: Annotated[str, Path(pattern=r"^chat_[0-9a-f]{32}$")],
        session: Annotated[WebSession, Depends(require_session)],
        cursor: str | None = Query(default=None, min_length=1, max_length=1024),
    ) -> dict[str, Any]:
        return (await actual.gateway.general_chat_get(session, conversation_id, cursor)).model_dump(
            mode="json"
        )

    @app.post(f"{API_PREFIX}/general-chat/conversations/{{conversation_id}}/turns", status_code=202)
    async def general_chat_submit(
        conversation_id: Annotated[str, Path(pattern=r"^chat_[0-9a-f]{32}$")],
        value: ChatTurnSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (
            await actual.gateway.general_chat_submit(session, conversation_id, value)
        ).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/general-chat/conversations/{{conversation_id}}/deletion")
    async def general_chat_delete(
        conversation_id: Annotated[str, Path(pattern=r"^chat_[0-9a-f]{32}$")],
        value: ChatDeleteSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (
            await actual.gateway.general_chat_delete(session, conversation_id, value)
        ).model_dump(mode="json")

    @app.post(
        f"{API_PREFIX}/general-chat/conversations/{{conversation_id}}/grounded-turns",
        status_code=202,
    )
    async def general_chat_grounded_submit(
        conversation_id: Annotated[str, Path(pattern=r"^chat_[0-9a-f]{32}$")],
        value: ChatGroundedTurnSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (
            await actual.gateway.general_chat_grounded_submit(session, conversation_id, value)
        ).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/general-chat/conversations/{{conversation_id}}/grounding")
    async def general_chat_grounding(
        conversation_id: Annotated[str, Path(pattern=r"^chat_[0-9a-f]{32}$")],
        value: ChatGroundingSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (
            await actual.gateway.general_chat_grounding(session, conversation_id, value)
        ).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/customer-support/cases")
    async def customer_support_cases(
        session: Annotated[WebSession, Depends(require_session)],
        cursor: str | None = Query(default=None, min_length=1, max_length=1024),
    ) -> dict[str, object]:
        values, next_cursor, has_more = await actual.customer_support_cases(
            session,
            cursor=cursor,
        )
        return {
            "values": tuple(value.model_dump(mode="json") for value in values),
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    @app.post(f"{API_PREFIX}/customer-support/cases", status_code=202)
    async def create_customer_support_case(
        value: CustomerSupportSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        inquiry_id = (
            "webreq_" + hashlib.sha256(value.idempotency_key.encode("ascii")).hexdigest()[:24]
        )
        return await actual.create_customer_support_case(
            session,
            value,
            inquiry_id=inquiry_id,
            web_release_commit=installed_web_source_commit(),
        )

    @app.get(f"{API_PREFIX}/customer-support/cases/{{workflow_id}}")
    async def customer_support_case(
        workflow_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.customer_support_case(session, workflow_id)).model_dump(mode="json")

    @app.put(f"{API_PREFIX}/material-learning/sources", status_code=201)
    async def upload_material_learning_source(
        request: Request,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
        original_filename: str = Query(min_length=1, max_length=255),
        content_length: int = Header(ge=8, le=MAX_PDF_REVIEW_BODY_BYTES),
        idempotency_key: str = Header(
            alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_.:-]{16,128}$"
        ),
        rights_confirmed: str = Header(alias="X-EOM-Rights-Confirmed"),
    ) -> dict[str, Any]:
        media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type not in {
            "application/octet-stream",
            "application/pdf",
            "application/vnd.hancom.hwp",
            "application/vnd.hancom.hwpx",
        }:
            raise GatewayError(status=415, code="MATERIAL_LEARNING_MEDIA_TYPE_INVALID")
        if rights_confirmed != "true":
            raise GatewayError(status=422, code="MATERIAL_LEARNING_RIGHTS_CONFIRMATION_REQUIRED")
        reply = await actual.material_learning_source(
            session,
            original_filename=original_filename,
            content_length=content_length,
            media_type=media_type,
            content=request.stream(),
            idempotency_key=idempotency_key,
        )
        return reply.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/material-learning/native-exams", status_code=202)
    async def prepare_native_material_exam(
        request: Request,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
        content_length: int = Header(ge=10, le=MAX_NATIVE_EXAM_BODY_BYTES),
        idempotency_key: str = Header(
            alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_.:-]{16,128}$"
        ),
    ) -> dict[str, Any]:
        media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/vnd.eom.native-exam":
            raise GatewayError(status=415, code="MATERIAL_NATIVE_EXAM_MEDIA_TYPE_INVALID")
        reply = await actual.prepare_native_material_exam(
            session,
            content_length=content_length,
            content=request.stream(),
            idempotency_key=idempotency_key,
        )
        return reply.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/content-planning/lifecycle/query")
    async def content_planning_lifecycle_query(
        body: LifecycleQuery,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (await actual.gateway.content_planning_lifecycle(session, body)).model_dump(
            mode="json"
        )

    @app.post(f"{API_PREFIX}/content-planning/lifecycle")
    async def content_planning_lifecycle_change(
        body: ChangeLifecycle,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[StudioIdempotencyKey, Header(alias="Idempotency-Key")],
    ) -> dict[str, Any]:
        return (
            await actual.gateway.content_planning_lifecycle(session, body, idempotency_key)
        ).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/content-planning/commands")
    async def content_planning_write(
        body: PlanningCommand,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[StudioIdempotencyKey, Header(alias="Idempotency-Key")],
    ) -> dict[str, Any]:
        return (
            await actual.gateway.content_planning_write(session, body, idempotency_key)
        ).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/content-planning/query")
    async def content_planning_query(
        body: PlanningQuery,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (await actual.gateway.content_planning_query(session, body)).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/content-planning/prints")
    async def content_planning_print(
        body: PrintCommand,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[StudioIdempotencyKey, Header(alias="Idempotency-Key")],
    ) -> dict[str, Any]:
        return (
            await actual.gateway.content_planning_print(session, body, idempotency_key)
        ).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/content-planning/deliveries")
    async def content_planning_delivery(
        body: PrepareDelivery,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[StudioIdempotencyKey, Header(alias="Idempotency-Key")],
    ) -> dict[str, Any]:
        return (
            await actual.gateway.content_planning_delivery(session, body, idempotency_key)
        ).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/material-learning", status_code=202)
    async def create_material_learning(
        body: MaterialLearningSubmission,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
    ) -> dict[str, Any]:
        return (await actual.create_material_learning(session, body)).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/material-learning/{{run_id}}/control")
    async def control_material_learning(
        body: MaterialLearningControl,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
        run_id: str = Path(pattern=r"^materialrun_[0-9a-f]{32}$"),
    ) -> dict[str, Any]:
        return (await actual.control_material_learning(session, run_id, body)).model_dump(
            mode="json"
        )

    @app.post(f"{API_PREFIX}/material-learning/{{run_id}}/retry")
    async def retry_material_learning(
        body: MaterialLearningRetry,
        session: Annotated[WebSession, Depends(require_admin_csrf)],
        run_id: str = Path(pattern=r"^materialrun_[0-9a-f]{32}$"),
    ) -> dict[str, Any]:
        return (await actual.retry_material_learning(session, run_id, body)).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/material-learning/{{run_id}}/tasks/{{task_id}}")
    async def get_material_learning_task(
        session: Annotated[WebSession, Depends(require_admin_session)],
        run_id: str = Path(pattern=r"^materialrun_[0-9a-f]{32}$"),
        task_id: str = Path(pattern=r"^materialtask_[0-9a-f]{32}$"),
    ) -> dict[str, Any]:
        return (await actual.material_learning_task(session, run_id, task_id)).model_dump(
            mode="json"
        )

    @app.get(f"{API_PREFIX}/material-learning")
    async def list_material_learning(
        session: Annotated[WebSession, Depends(require_admin_session)],
    ) -> dict[str, Any]:
        return (await actual.material_learning_runs(session)).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/material-learning/{{run_id}}")
    async def get_material_learning(
        session: Annotated[WebSession, Depends(require_admin_session)],
        run_id: str = Path(pattern=r"^materialrun_[0-9a-f]{32}$"),
        after_ordinal: int = Query(default=0, ge=0, le=1_000_000),
    ) -> dict[str, Any]:
        return (
            await actual.material_learning_run(session, run_id, after_ordinal=after_ordinal)
        ).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/pdf-document-reviews")
    async def pdf_document_reviews(
        session: Annotated[WebSession, Depends(require_session)],
        cursor: str | None = Query(default=None, min_length=1, max_length=1024),
    ) -> dict[str, object]:
        values, next_cursor, has_more = await actual.pdf_document_reviews(session, cursor=cursor)
        return {
            "values": tuple(value.model_dump(mode="json") for value in values),
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    @app.post(f"{API_PREFIX}/pdf-document-reviews/upload-intents", status_code=201)
    async def create_pdf_document_review_upload_intent(
        value: PdfDocumentReviewSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        result = await actual.create_pdf_document_review_upload_intent(session, value)
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/pdf-document-reviews/upload-intents/{{upload_intent_id}}")
    async def pdf_document_review_upload_intent(
        upload_intent_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (
            await actual.pdf_document_review_upload_intent(session, upload_intent_id)
        ).model_dump(mode="json")

    @app.put(
        f"{API_PREFIX}/pdf-document-reviews/upload-intents/{{upload_intent_id}}/content",
        status_code=202,
    )
    async def upload_pdf_document_review_content(
        request: Request,
        upload_intent_id: str,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        content_type = request.headers.get("content-type", "").split(";", 1)[0]
        content_length = request.headers.get("content-length", "")
        if content_type not in {
            "application/pdf",
            "application/vnd.hancom.hwp",
            "application/vnd.hancom.hwpx",
        }:
            raise GatewayError(status=415, code="PDF_DOCUMENT_REVIEW_MEDIA_TYPE_INVALID")
        if (
            not content_length.isdigit()
            or not 8 <= int(content_length) <= MAX_PDF_REVIEW_BODY_BYTES
        ):
            raise GatewayError(status=422, code="PDF_DOCUMENT_REVIEW_UPLOAD_LENGTH_INVALID")
        if (
            idempotency_key is None
            or re.fullmatch(r"[A-Za-z0-9_.:-]{16,128}", idempotency_key) is None
        ):
            raise GatewayError(status=422, code="IDEMPOTENCY_KEY_INVALID")
        result = await actual.upload_pdf_document_review_content(
            session,
            upload_intent_id,
            content_length=int(content_length),
            media_type=content_type,
            content=request.stream(),
            idempotency_key=idempotency_key,
        )
        return result.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/pdf-document-reviews/sets", status_code=201)
    async def create_paired_document_review_set(
        value: PairedDocumentReviewSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        result = await actual.create_paired_document_review_set(session, value)
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/pdf-document-reviews/sets/{{review_set_id}}")
    async def paired_document_review_set(
        review_set_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.paired_document_review_set(session, review_set_id)).model_dump(
            mode="json"
        )

    @app.put(
        (
            f"{API_PREFIX}/pdf-document-reviews/sets/{{review_set_id}}/documents/"
            "{document_role}/content"
        ),
        status_code=202,
    )
    async def upload_paired_document_review_member(
        request: Request,
        review_set_id: str,
        document_role: Literal["QUESTION", "SOLUTION"],
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> dict[str, Any]:
        content_type = request.headers.get("content-type", "").split(";", 1)[0]
        content_length = request.headers.get("content-length", "")
        if content_type not in {
            "application/pdf",
            "application/vnd.hancom.hwp",
            "application/vnd.hancom.hwpx",
        }:
            raise GatewayError(status=415, code="PDF_DOCUMENT_REVIEW_MEDIA_TYPE_INVALID")
        if (
            not content_length.isdigit()
            or not 8 <= int(content_length) <= MAX_PDF_REVIEW_BODY_BYTES
        ):
            raise GatewayError(status=422, code="PDF_DOCUMENT_REVIEW_UPLOAD_LENGTH_INVALID")
        if (
            idempotency_key is None
            or re.fullmatch(r"[A-Za-z0-9_.:-]{16,128}", idempotency_key) is None
        ):
            raise GatewayError(status=422, code="IDEMPOTENCY_KEY_INVALID")
        result = await actual.upload_paired_document_review_member(
            session,
            review_set_id,
            document_role,
            content_length=int(content_length),
            media_type=content_type,
            content=request.stream(),
            idempotency_key=idempotency_key,
        )
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}")
    async def pdf_document_review(
        workflow_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.pdf_document_review(session, workflow_id)).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/corrections/eligibility")
    async def document_review_correction_eligibility(
        workflow_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (
            await actual.document_review_correction_eligibility(session, workflow_id)
        ).model_dump(mode="json")

    @app.post(
        f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/corrections",
        status_code=201,
    )
    async def apply_document_review_correction(
        workflow_id: str,
        value: DocumentReviewCorrectionSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (
            await actual.apply_document_review_correction(session, workflow_id, value)
        ).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/corrections/{{correction_id}}")
    async def document_review_correction(
        workflow_id: str,
        correction_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (
            await actual.document_review_correction(
                session,
                workflow_id,
                correction_id,
            )
        ).model_dump(mode="json")

    @app.get(
        f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/corrections/{{correction_id}}/download"
    )
    async def document_review_correction_download(
        workflow_id: str,
        correction_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        correction = await actual.document_review_correction(
            session,
            workflow_id,
            correction_id,
        )
        value = await actual.gateway.document_review_correction_download(session, correction)
        return download_response(
            content=value.content,
            media_type=value.content_type,
            headers={"Content-Disposition": value.content_disposition},
        )

    @app.post(
        f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/annotations",
        status_code=201,
    )
    async def create_document_review_annotation(
        workflow_id: str,
        value: DocumentReviewAnnotationSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return (
            await actual.create_document_review_annotation(session, workflow_id, value)
        ).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/annotations/{{annotation_id}}")
    async def document_review_annotation(
        workflow_id: str,
        annotation_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (
            await actual.document_review_annotation(
                session,
                workflow_id,
                annotation_id,
            )
        ).model_dump(mode="json")

    @app.get(
        f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/annotations/{{annotation_id}}/"
        "documents/{document_role}/download"
    )
    async def document_review_annotation_download(
        workflow_id: str,
        annotation_id: str,
        document_role: Literal["DOCUMENT", "QUESTION", "SOLUTION"],
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        annotation = await actual.document_review_annotation(
            session,
            workflow_id,
            annotation_id,
        )
        value = await actual.gateway.document_review_annotation_download(
            session,
            annotation,
            document_role,
        )
        return download_response(
            content=value.content,
            media_type=value.content_type,
            headers={"Content-Disposition": value.content_disposition},
        )

    @app.get(f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/pages/{{page_number}}/image")
    async def pdf_document_review_page_media(
        workflow_id: str,
        page_number: int,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        value = await actual.pdf_document_review_page_media(session, workflow_id, page_number)
        return Response(
            content=value.content,
            media_type=value.content_type,
            headers={
                "Cache-Control": "private, no-store",
                "ETag": value.etag,
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(
        f"{API_PREFIX}/pdf-document-reviews/{{workflow_id}}/documents/"
        "{document_role}/pages/{page_number}/image"
    )
    async def paired_document_review_page_media(
        workflow_id: str,
        document_role: Literal["QUESTION", "SOLUTION"],
        page_number: int,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        value = await actual.paired_document_review_page_media(
            session,
            workflow_id,
            document_role,
            page_number,
        )
        return Response(
            content=value.content,
            media_type=value.content_type,
            headers={
                "Cache-Control": "private, no-store",
                "ETag": value.etag,
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(f"{API_PREFIX}/knowledge-map")
    async def knowledge_map(
        session: Annotated[WebSession, Depends(require_admin_session)],
        graph_snapshot_revision_id: str | None = Query(
            default=None, pattern=r"^graphrev_[0-9a-f]{32}$"
        ),
        snapshot_sha256: Annotated[MapHash | None, Query()] = None,
        query: str = Query(default="", max_length=80),
        node_id: Annotated[MapNodeId | None, Query()] = None,
        edge_id: Annotated[MapEdgeId | None, Query()] = None,
        layer: Annotated[MapLayer | None, Query()] = None,
    ) -> dict[str, Any]:
        value = await actual.gateway.knowledge_map(
            session,
            graph_snapshot_revision_id=graph_snapshot_revision_id,
            snapshot_sha256=snapshot_sha256,
            query=query,
            node_id=node_id,
            edge_id=edge_id,
            layer=layer,
        )
        return value.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/knowledge-map/items/{{revision_id}}")
    async def knowledge_map_item(
        session: Annotated[WebSession, Depends(require_admin_session)],
        snapshot_sha256: Annotated[MapHash, Query()],
        manifest_sha256: Annotated[MapHash, Query()],
        revision_id: str = Path(pattern=r"^itemrev_[0-9a-f]{32}$"),
        graph_snapshot_revision_id: str = Query(pattern=r"^graphrev_[0-9a-f]{32}$"),
    ) -> dict[str, Any]:
        value = await actual.gateway.knowledge_map_item(
            session, revision_id, graph_snapshot_revision_id, snapshot_sha256, manifest_sha256
        )
        return value.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/curriculum/editorial-outline")
    async def curriculum_editorial_outline(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.curriculum_editorial_outline(session)).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-bank/entries")
    async def item_bank_entries(
        session: Annotated[WebSession, Depends(require_session)],
        curriculum_unit_key: str | None = Query(
            default=None, pattern=r"^[a-z0-9][a-z0-9._:-]{0,191}$"
        ),
        administration_year: int | None = Query(default=None, ge=1900, le=2200),
        administration_month: int | None = Query(default=None, ge=1, le=12),
        item_number: int | None = Query(default=None, ge=1, le=200),
        cursor: str | None = Query(default=None, min_length=1, max_length=1024),
    ) -> dict[str, object]:
        page = await actual.item_bank_entries(
            session,
            curriculum_unit_key=curriculum_unit_key,
            administration_year=administration_year,
            administration_month=administration_month,
            item_number=item_number,
            cursor=cursor,
        )
        return {
            "values": tuple(value.model_dump(mode="json") for value in page.values),
            "next_cursor": page.next_cursor,
            "has_more": page.has_more,
        }

    @app.get(f"{API_PREFIX}/item-db/graph-items")
    async def graph_item_db_entries(
        session: Annotated[WebSession, Depends(require_session)],
        usage_state: Literal["USED", "UNUSED"] | None = Query(default=None),
        usage_year: int | None = Query(default=None, ge=1900, le=3000),
        source_class: Literal["APPROVED_ITEM", "PAST_EXAM"] = Query(),
        curriculum_unit_key: str | None = Query(
            default=None, pattern=r"^[a-z0-9][a-z0-9._:-]{0,191}$"
        ),
        cursor: str | None = Query(default=None, min_length=1, max_length=1024),
        administration_year: int | None = Query(default=None, ge=1900, le=2200),
        administration_month: int | None = Query(default=None, ge=1, le=12),
        item_number: int | None = Query(default=None, ge=1, le=200),
        approval_state: Literal[
            "UNREGISTERED", "DRAFT", "IN_REVIEW", "APPROVED", "REJECTED", "SUPERSEDED", "RETIRED"
        ]
        | None = Query(default=None),
        item_revision_id: str | None = Query(default=None, pattern=r"^itemrev_[0-9a-f]{32}$"),
        manifest_sha256: str | None = Query(default=None, pattern=r"^sha256:[0-9a-f]{64}$"),
    ) -> dict[str, object]:
        approval: _ItemDbApprovalFilter = (
            {"approval_state": approval_state} if approval_state else {}
        )
        page = await actual.gateway.graph_item_db_entries(
            session,
            source_class=source_class,
            curriculum_unit_key=curriculum_unit_key,
            cursor=cursor,
            administration_year=administration_year,
            administration_month=administration_month,
            item_number=item_number,
            **approval,
            **_item_db_optional_filters(usage_state, usage_year),
            **(
                {"item_revision_id": item_revision_id, "manifest_sha256": manifest_sha256}
                if item_revision_id is not None or manifest_sha256 is not None
                else {}
            ),
        )
        return {
            "values": tuple(value.model_dump(mode="json") for value in page.values),
            "next_cursor": page.next_cursor,
            "has_more": page.has_more,
        }

    @app.get(f"{API_PREFIX}/item-db/external-sources")
    async def external_item_db_entries(
        session: Annotated[WebSession, Depends(require_session)],
        exact_number: str | None = Query(default=None, pattern=r"^[0-9]{5}$"),
        major_unit: str | None = Query(default=None, min_length=1, max_length=255),
        field_label: str | None = Query(default=None, min_length=1, max_length=255),
        match_status: str | None = Query(default=None, min_length=1, max_length=32),
        cursor: str | None = Query(default=None, min_length=1, max_length=1024),
    ) -> dict[str, object]:
        page = await actual.gateway.external_item_db_entries(
            session,
            exact_number=exact_number,
            major_unit=major_unit,
            field_label=field_label,
            match_status=match_status,
            cursor=cursor,
        )
        return {
            "values": tuple(value.model_dump(mode="json") for value in page.values),
            "next_cursor": page.next_cursor,
            "has_more": page.has_more,
        }

    @app.get(f"{API_PREFIX}/item-db/external-sources/filter-options")
    async def item_db_filter_options(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, object]:
        result = await actual.gateway.item_db_filter_options(session)
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/external-sources/{{source_id}}")
    async def external_item_db_detail(
        session: Annotated[WebSession, Depends(require_session)],
        source_id: str = Path(pattern=r"^extitem_[0-9a-f]{32}$"),
    ) -> dict[str, object]:
        value = await actual.gateway.external_item_db_detail(session, source_id)
        return value.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/registrations/{{revision_id}}/source")
    async def item_db_registration_source(
        session: Annotated[WebSession, Depends(require_session)],
        revision_id: str = Path(pattern=r"^itemrev_[0-9a-f]{32}$"),
        manifest_sha256: str = Query(pattern=r"^sha256:[0-9a-f]{64}$"),
    ) -> dict[str, object] | None:
        value = await actual.gateway.item_db_registration_source(
            session, revision_id, manifest_sha256
        )
        return value.model_dump(mode="json") if value is not None else None

    @app.get(f"{API_PREFIX}/item-db/registrations/{{revision_id}}/graph")
    async def item_db_registration_graph(
        revision_id: str,
        session: Annotated[WebSession, Depends(require_session)],
        manifest_sha256: str = Query(pattern=r"^sha256:[0-9a-f]{64}$"),
        source_class: Literal["APPROVED_ITEM", "PAST_EXAM"] | None = Query(default=None),
        score_evidence: bool = Query(default=False),
    ) -> dict[str, object] | None:
        if not re.fullmatch(r"itemrev_[0-9a-f]{32}", revision_id):
            raise GatewayError(status=422, code="ITEM_DB_REVISION_INVALID")
        value = await actual.gateway.item_db_registration_graph(
            session,
            revision_id,
            manifest_sha256,
            source_class=source_class,
            score_evidence=score_evidence,
        )
        return value.model_dump(mode="json") if value else None

    @app.get(f"{API_PREFIX}/item-db/registrations/{{revision_id}}/native-document")
    async def material_native_item_document_download(
        session: Annotated[WebSession, Depends(require_session)],
        revision_id: str = Path(pattern=r"^itemrev_[0-9a-f]{32}$"),
        manifest_sha256: str = Query(pattern=r"^sha256:[0-9a-f]{64}$"),
        source_role: Literal["MAIN", "SOLUTIONS"] = Query(),
    ) -> Response:
        value = await actual.gateway.material_native_item_document_download(
            session, revision_id, manifest_sha256, source_role
        )
        return download_response(
            content=value.content,
            media_type=value.content_type,
            headers={
                "Content-Disposition": value.content_disposition,
                "Content-Length": str(len(value.content)),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "ETag": value.etag,
            },
        )

    @app.post(f"{API_PREFIX}/item-db/registered/search")
    async def registered_item_db_search(
        filters: ExternalItemDbFilterSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
        kind: Literal["CREATIVE", "AI", "EXTERNAL", "EXTERNAL_AI"] = Query(),
        assigned_number: str | None = Query(default=None, pattern=r"^[0-9]{5}$"),
        usage_state: Literal["USED", "UNUSED"] | None = Query(default=None),
        usage_year: int | None = Query(default=None, ge=1900, le=3000),
        approval_state: Literal[
            "UNREGISTERED", "DRAFT", "IN_REVIEW", "APPROVED", "REJECTED", "SUPERSEDED", "RETIRED"
        ]
        | None = Query(default=None),
    ) -> dict[str, object]:
        page = await actual.gateway.registered_item_db_entries(
            session,
            kind,
            approval_state,
            filters,
            **_item_db_optional_filters(usage_state, usage_year),
            **({"assigned_number": assigned_number} if assigned_number else {}),
        )
        return {
            "values": tuple(value.model_dump(mode="json") for value in page.values),
            "next_cursor": page.next_cursor,
            "has_more": page.has_more,
        }

    @app.post(f"{API_PREFIX}/item-db/external-sources/search")
    async def external_item_db_search(
        filters: ExternalItemDbFilterSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, object]:
        page = await actual.gateway.external_item_db_search(session, filters)
        return {
            "values": tuple(value.model_dump(mode="json") for value in page.values),
            "next_cursor": page.next_cursor,
            "has_more": page.has_more,
        }

    @app.post(f"{API_PREFIX}/item-db/external-sources/export")
    async def external_item_db_export(
        filters: ExternalItemDbFilterSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
        usage_state: Literal["USED", "UNUSED"] | None = Query(default=None),
        usage_year: int | None = Query(default=None, ge=1900, le=3000),
        approval_state: Literal[
            "UNREGISTERED", "DRAFT", "IN_REVIEW", "APPROVED", "REJECTED", "SUPERSEDED", "RETIRED"
        ]
        | None = Query(default=None),
    ) -> Response:
        approval: _ItemDbApprovalFilter = (
            {"approval_state": approval_state} if approval_state else {}
        )
        value = await actual.gateway.external_item_db_export(
            session,
            filters,
            **approval,
            **_item_db_optional_filters(usage_state, usage_year),
        )
        return Response(
            content=value.content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": "attachment; filename=EOM-item-database.xlsx",
                "Content-Length": str(len(value.content)),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "ETag": value.etag,
                "X-EOM-Row-Count": str(value.row_count),
            },
        )

    @app.post(f"{API_PREFIX}/item-db/assemblies/{{assembly_id}}/hwpx-builds")
    async def create_curated_hwpx(
        assembly_id: str,
        value: CuratedHwpxSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=16, max_length=128)
        ],
    ) -> dict[str, object]:
        result = await actual.gateway.create_curated_hwpx(
            session, assembly_id, value, idempotency_key
        )
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/assemblies/{{assembly_id}}/hwpx-builds/latest")
    async def latest_curated_hwpx(
        assembly_id: str,
        assembly_revision_id: str,
        manifest_sha256: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, object] | None:
        result = await actual.gateway.latest_curated_hwpx(
            session,
            assembly_id,
            CuratedHwpxSubmission(
                assembly_revision_id=assembly_revision_id, manifest_sha256=manifest_sha256
            ),
        )
        return result.model_dump(mode="json") if result else None

    @app.get(f"{API_PREFIX}/item-db/assemblies/{{assembly_id}}/hwpx-builds/{{build_id}}")
    async def read_curated_hwpx(
        assembly_id: str,
        build_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, object]:
        result = await actual.gateway.read_curated_hwpx(session, assembly_id, build_id)
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/assemblies/{{assembly_id}}/hwpx-builds/{{build_id}}/download")
    async def download_curated_hwpx(
        assembly_id: str,
        build_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        result = await actual.gateway.download_curated_hwpx(session, assembly_id, build_id)
        return download_response(
            content=result.content,
            media_type=result.content_type,
            headers={
                "Content-Disposition": result.content_disposition,
                "Content-Length": str(len(result.content)),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post(f"{API_PREFIX}/item-db/assemblies")
    async def save_curated_assembly(
        draft: dict[str, object],
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    ) -> dict[str, object]:
        value = await actual.gateway.save_curated_assembly(session, draft, idempotency_key)
        return value.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/item-db/assemblies/{{assembly_id}}/remove")
    async def remove_curated_assembly(
        assembly_id: Annotated[str, Path(pattern=r"^assembly_[0-9a-f]{32}$")],
        value: CuratedAssemblyRemovalSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    ) -> dict[str, object]:
        receipt = await actual.gateway.remove_curated_assembly(
            session, assembly_id, value, idempotency_key
        )
        return receipt.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/item-db/similarity")
    async def item_db_similarity_search(
        value: ItemDbSimilaritySubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[
            str,
            Header(
                alias="Idempotency-Key",
                pattern=r"^[A-Za-z0-9_.:-]{8,128}$",
            ),
        ],
    ) -> dict[str, object]:
        result = await actual.gateway.item_db_similarity_search(session, value, idempotency_key)
        return result.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/item-db/similarity/searches")
    async def item_db_similarity_list_submit(
        value: ItemDbSimilarityListSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_.:-]{8,128}$")
        ],
    ) -> dict[str, object]:
        result = await actual.gateway.item_db_similarity_list_submit(
            session, value, idempotency_key
        )
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/similarity/searches")
    async def item_db_similarity_list_recent(
        session: Annotated[WebSession, Depends(require_session)],
        cursor: str | None = Query(default=None, max_length=2048),
    ) -> dict[str, object]:
        result = await actual.gateway.item_db_similarity_list_recent(session, cursor)
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/similarity/searches/{{search_id}}")
    async def item_db_similarity_list_read(
        search_id: Annotated[str, Path(pattern=r"^dbsearch_[0-9a-f]{32}$")],
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, object]:
        result = await actual.gateway.item_db_similarity_list_read(session, search_id)
        return result.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/item-db/similarity/searches/{{search_id}}/check")
    async def item_db_similarity_list_check(
        search_id: Annotated[str, Path(pattern=r"^dbsearch_[0-9a-f]{32}$")],
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", pattern=r"^dbsearch_[0-9a-f]{32}$")
        ],
    ) -> dict[str, object]:
        result = await actual.gateway.item_db_similarity_list_check(
            session, search_id, idempotency_key
        )
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/similarity/searches/{{search_id}}/results/{{ordinal}}")
    async def item_db_similarity_list_result(
        search_id: Annotated[str, Path(pattern=r"^dbsearch_[0-9a-f]{32}$")],
        ordinal: Annotated[int, Path(ge=0, le=31)],
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, object]:
        result = await actual.gateway.item_db_similarity_list_result(session, search_id, ordinal)
        return result.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/assemblies")
    async def list_curated_assemblies(
        session: Annotated[WebSession, Depends(require_session)],
        limit: int = Query(default=20, ge=1, le=50),
        cursor: str | None = Query(default=None, max_length=70),
    ) -> dict[str, object]:
        value = await actual.gateway.list_curated_assemblies(session, limit, cursor)
        return value.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/assemblies/{{assembly_id}}")
    async def read_curated_assembly(
        session: Annotated[WebSession, Depends(require_session)],
        assembly_id: str = Path(pattern=r"^assembly_[0-9a-f]{32}$"),
    ) -> dict[str, object]:
        value = await actual.gateway.read_curated_assembly(session, assembly_id)
        return value.model_dump(mode="json")

    @app.get(f"{API_PREFIX}/item-db/external-sources/{{source_id}}/editions/{{edition}}/download")
    async def external_item_db_document_download(
        session: Annotated[WebSession, Depends(require_session)],
        source_id: str = Path(pattern=r"^extitem_[0-9a-f]{32}$"),
        edition: int = Path(ge=1, le=3),
        source_revision_id: str = Query(pattern=r"^extitemrev_[0-9a-f]{32}$"),
    ) -> Response:
        value = await actual.gateway.external_item_db_document_download(
            session, source_id, source_revision_id, edition
        )
        return download_response(
            content=value.content,
            media_type=value.content_type,
            headers={
                "Content-Disposition": value.content_disposition,
                "Content-Length": str(len(value.content)),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "ETag": value.etag,
            },
        )

    @app.get(
        f"{API_PREFIX}/item-db/external-sources/{{source_id}}/editions/{{edition}}/preview.pdf"
    )
    async def external_item_db_preview_download(
        session: Annotated[WebSession, Depends(require_session)],
        source_id: str = Path(pattern=r"^extitem_[0-9a-f]{32}$"),
        edition: int = Path(ge=1, le=3),
        source_revision_id: str = Query(pattern=r"^extitemrev_[0-9a-f]{32}$"),
    ) -> Response:
        value = await actual.gateway.external_item_db_preview_download(
            session, source_id, source_revision_id, edition
        )
        return download_response(
            content=value.content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'inline; filename="external-item-preview.pdf"',
                "Content-Length": str(len(value.content)),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "ETag": value.etag,
            },
        )

    @app.post(f"{API_PREFIX}/item-db/external-sources/{{source_id}}/editions/{{edition}}/preview")
    async def external_item_db_prepare_preview(
        session: Annotated[WebSession, Depends(require_csrf)],
        source_id: str = Path(pattern=r"^extitem_[0-9a-f]{32}$"),
        edition: int = Path(ge=1, le=3),
        source_revision_id: str = Query(pattern=r"^extitemrev_[0-9a-f]{32}$"),
    ) -> dict[str, str]:
        sha256 = await actual.gateway.external_item_db_prepare_preview(
            session, source_id, source_revision_id, edition
        )
        return {"sha256": sha256}

    @app.get(f"{API_PREFIX}/mock-exam-assemblies/policy")
    async def mock_exam_assembly_policy(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return await actual.mock_exam_assembly_policy(session)

    @app.get(f"{API_PREFIX}/educational-quality-reviews/workbench")
    async def educational_quality_workbench(
        session: Annotated[WebSession, Depends(require_session)],
        plan_id: Annotated[
            str | None,
            Query(pattern=r"^qualityplan_[0-9a-f]{32}$"),
        ] = None,
    ) -> dict[str, Any]:
        return await actual.gateway.educational_quality_workbench(session, plan_id)

    @app.get(
        f"{API_PREFIX}/workbench/overview",
        response_model=StudioWorkbenchOverview,
    )
    async def studio_workbench_overview(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> StudioWorkbenchOverview:
        return await actual.gateway.studio_workbench_overview(session)

    @app.get(
        f"{API_PREFIX}/items/revisions/{{item_revision_id}}/latest-hwpx-build",
        response_model=HwpxBuildView | None,
    )
    async def latest_valid_hwpx_build(
        item_revision_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> HwpxBuildView | None:
        return await actual.gateway.latest_valid_hwpx_build(session, item_revision_id)

    @app.post(f"{API_PREFIX}/educational-quality-reviews/commands")
    async def educational_quality_command(
        value: EducationalQualityCommandSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.gateway.submit_educational_quality_command(session, value)

    @app.get(f"{API_PREFIX}/mock-exam-assemblies/plan")
    async def mock_exam_assembly_plan(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return await actual.mock_exam_assembly_plan(session)

    @app.post(f"{API_PREFIX}/mock-exam-assemblies", status_code=201)
    async def create_mock_exam_assembly(
        value: MockExamAssemblySubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.create_mock_exam_assembly(session, value)

    @app.post(f"{API_PREFIX}/mock-exam-assemblies/planned", status_code=201)
    async def create_planned_mock_exam_assembly(
        value: PlannedMockExamAssemblySubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.create_planned_mock_exam_assembly(session, value)

    @app.post(f"{API_PREFIX}/mock-exam-hwpx/builds", status_code=202)
    async def create_mock_exam_hwpx_build(
        value: MockExamHwpxBuildRequest,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.create_mock_exam_hwpx_build(session, value)

    @app.get(f"{API_PREFIX}/mock-exam-hwpx/builds/{{build_id}}")
    async def mock_exam_hwpx_build_status(
        build_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.mock_exam_hwpx_build(session, build_id)).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/mock-exam-hwpx/builds/{{build_id}}/download")
    async def mock_exam_hwpx_download(
        build_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        validate_download_request(build_id)
        value = await actual.gateway.mock_exam_hwpx_download(session, build_id)
        return download_response(
            content=value.content,
            media_type=value.content_type,
            headers={"Content-Disposition": value.content_disposition},
        )

    @app.get(f"{API_PREFIX}/content-intakes/accepted")
    async def accepted_content_intakes(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> list[dict[str, Any]]:
        return [value.model_dump(mode="json") for value in await actual.accepted_intakes(session)]

    @app.get(f"{API_PREFIX}/content-intakes/{{intake_id}}/sources")
    async def content_intake_sources(
        intake_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> list[dict[str, Any]]:
        return [
            value.model_dump(mode="json")
            for value in await actual.intake_sources(session, intake_id)
        ]

    @app.get(f"{API_PREFIX}/request-drafts/{{draft_id}}")
    async def get_draft(
        draft_id: str, session: Annotated[WebSession, Depends(require_session)]
    ) -> dict[str, Any]:
        return actual.draft(session, draft_id).model_dump(mode="json")

    @app.put(f"{API_PREFIX}/request-drafts/{{draft_id}}")
    async def replace_draft(
        draft_id: str,
        value: RequestDraftUpdate,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return actual.update_draft(session, draft_id, value).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/request-drafts/{{draft_id}}/submissions", status_code=202)
    async def submit_draft(
        draft_id: str,
        value: DraftSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.submit_draft(session, draft_id, value.idempotency_key)

    @app.get(f"{API_PREFIX}/workflows/{{workflow_id}}")
    async def workflow(
        workflow_id: str, session: Annotated[WebSession, Depends(require_session)]
    ) -> dict[str, Any]:
        return await actual.workflow(session, workflow_id)

    @app.get(f"{API_PREFIX}/workflows/{{workflow_id}}/stream")
    async def workflow_stream(
        request: Request,
        workflow_id: str,
        session: Annotated[WebSession, Depends(require_session)],
        last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    ) -> StreamingResponse:
        async def generate() -> AsyncIterator[str]:
            previous = last_event_id
            while not await request.is_disconnected():
                value = await actual.workflow(session, workflow_id)
                encoded = json.dumps(
                    value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
                )
                event_id = f"snapshot_{hashlib.sha256(encoded.encode()).hexdigest()[:24]}"
                if event_id != previous:
                    yield f"id: {event_id}\nevent: workflow\ndata: {encoded}\n\n"
                    previous = event_id
                else:
                    timestamp = datetime.now(UTC).isoformat()
                    yield f'event: heartbeat\ndata: {{"timestamp_utc":"{timestamp}"}}\n\n'
                await asyncio.sleep(2)

        return StreamingResponse(generate(), media_type="text/event-stream")

    @app.get(f"{API_PREFIX}/items/{{item_id}}/revisions/{{item_revision_id}}/preview")
    async def item_preview(
        item_id: str,
        item_revision_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> ItemPreview:
        return await actual.preview(session, item_id, item_revision_id)

    @app.get(f"{API_PREFIX}/items/{{item_id}}/revisions/{{item_revision_id}}/material-requirement")
    async def item_material_requirement(
        item_id: str,
        item_revision_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> ContentTeamMaterialRequirementV2:
        return await actual.item_material_requirement(session, item_id, item_revision_id)

    @app.get(f"{API_PREFIX}/items/{{item_id}}/revisions/{{item_revision_id}}/media/{{block_id}}")
    async def item_media(
        item_id: str,
        item_revision_id: str,
        block_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        value = await actual.gateway.item_media(
            session,
            item_id,
            item_revision_id,
            block_id,
        )
        return Response(
            content=value.content,
            media_type=value.content_type,
            headers={
                "Cache-Control": "private, no-store",
                "ETag": value.etag,
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(f"{API_PREFIX}/items/{{item_id}}/revisions/{{item_revision_id}}/visuals/{{ordinal}}")
    async def item_visual(
        item_id: str,
        item_revision_id: str,
        ordinal: int,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        value = await actual.gateway.item_visual(
            session,
            item_id,
            item_revision_id,
            ordinal,
        )
        return Response(
            content=value.content,
            media_type=value.content_type,
            headers={
                "Cache-Control": "private, no-store",
                "ETag": value.etag,
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(f"{API_PREFIX}/items/recent")
    async def recent_items(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, object], ...]:
        return await actual.recent_items(session)

    @app.get(
        f"{API_PREFIX}/admin/assessment-learning-corpus/exams/{{occurrence_revision_id}}/pages"
    )
    async def assessment_learning_corpus_pages(
        occurrence_revision_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, object], ...]:
        return tuple(
            value.model_dump(mode="json")
            for value in await actual.assessment_learning_corpus_pages(
                session, occurrence_revision_id
            )
        )

    @app.get(
        f"{API_PREFIX}/admin/assessment-learning-corpus/exams/{{occurrence_revision_id}}/items"
    )
    async def assessment_learning_corpus_items(
        occurrence_revision_id: str,
        session: Annotated[WebSession, Depends(require_session)],
        item_number: int | None = None,
    ) -> tuple[dict[str, object], ...]:
        return tuple(
            value.model_dump(mode="json")
            for value in await actual.assessment_learning_corpus_items(
                session,
                occurrence_revision_id,
                item_number=item_number,
            )
        )

    @app.get(
        f"{API_PREFIX}/admin/assessment-learning-corpus/exams/"
        "{occurrence_revision_id}/pages/{page_input_id}/image"
    )
    async def assessment_learning_corpus_page_media(
        occurrence_revision_id: str,
        page_input_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        value = await actual.gateway.assessment_learning_corpus_page_media(
            session,
            occurrence_revision_id,
            page_input_id,
        )
        return Response(
            content=value.content,
            media_type=value.content_type,
            headers={
                "Cache-Control": "private, no-store",
                "ETag": value.etag,
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(
        f"{API_PREFIX}/admin/assessment-learning-batches/{{batch_id}}/exams/"
        "{occurrence_revision_id}/pages"
    )
    async def assessment_learning_pages(
        batch_id: str,
        occurrence_revision_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, object], ...]:
        return tuple(
            value.model_dump(mode="json")
            for value in await actual.assessment_learning_pages(
                session, batch_id, occurrence_revision_id
            )
        )

    @app.get(
        f"{API_PREFIX}/admin/assessment-learning-batches/{{batch_id}}/exams/"
        "{occurrence_revision_id}/items"
    )
    async def assessment_learning_items(
        batch_id: str,
        occurrence_revision_id: str,
        session: Annotated[WebSession, Depends(require_session)],
        item_number: int | None = None,
    ) -> tuple[dict[str, object], ...]:
        return tuple(
            value.model_dump(mode="json")
            for value in await actual.assessment_learning_items(
                session,
                batch_id,
                occurrence_revision_id,
                item_number=item_number,
            )
        )

    @app.get(
        f"{API_PREFIX}/admin/assessment-learning-batches/{{batch_id}}/exams/"
        "{occurrence_revision_id}/pages/{page_input_id}/image"
    )
    async def assessment_learning_page_media(
        batch_id: str,
        occurrence_revision_id: str,
        page_input_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        value = await actual.gateway.assessment_learning_page_media(
            session,
            batch_id,
            occurrence_revision_id,
            page_input_id,
        )
        return Response(
            content=value.content,
            media_type=value.content_type,
            headers={
                "Cache-Control": "private, no-store",
                "ETag": value.etag,
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post(f"{API_PREFIX}/items/structured-content-imports")
    async def structured_item_import(
        value: StructuredItemImportRequest,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.import_structured_item(session, value)

    @app.get(f"{API_PREFIX}/hwpx/capability")
    async def hwpx_capability(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.hwpx_capability(session)).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/hwpx/builds", status_code=202)
    async def hwpx_build(
        value: HwpxBuildRequest,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.create_hwpx_build(session, value)

    @app.get(f"{API_PREFIX}/hwpx/builds/{{build_id}}")
    async def hwpx_build_status(
        build_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.hwpx_build(session, build_id)).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/items/revision-approvals")
    async def item_revision_approval(
        value: ItemRevisionApprovalSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.approve_item_revision(session, value)

    @app.get(f"{API_PREFIX}/hwpx/builds/{{build_id}}/download")
    async def hwpx_download(
        build_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> Response:
        validate_download_request(build_id)
        value = await actual.gateway.hwpx_download(session, build_id)
        return download_response(
            content=value.content,
            media_type=value.content_type,
            headers={"Content-Disposition": value.content_disposition},
        )

    @app.get(f"{API_PREFIX}/admin/codex-accounts")
    async def codex_accounts(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, Any], ...]:
        return await actual.codex_accounts(session)

    @app.get(f"{API_PREFIX}/admin/knowledge-analysis-batches")
    async def knowledge_analysis_batches(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, Any], ...]:
        return tuple(
            value.model_dump(mode="json")
            for value in await actual.knowledge_analysis_batches(session)
        )

    @app.get(f"{API_PREFIX}/admin/assessment-learning-batches")
    async def assessment_learning_batches(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, Any], ...]:
        return tuple(
            value.model_dump(mode="json")
            for value in await actual.assessment_learning_batches(session)
        )

    @app.get(f"{API_PREFIX}/admin/assessment-learning-corpus")
    async def assessment_learning_corpus(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, object]:
        return (await actual.assessment_learning_corpus(session)).model_dump(mode="json")

    @app.get(f"{API_PREFIX}/admin/assessment-learning-corpus/exams")
    async def assessment_learning_corpus_exams(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, object], ...]:
        return tuple(
            value.model_dump(mode="json")
            for value in await actual.assessment_learning_corpus_exams(session)
        )

    @app.get(f"{API_PREFIX}/admin/assessment-learning-batches/{{batch_id}}/exams")
    async def assessment_learning_exams(
        batch_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, Any], ...]:
        return tuple(
            value.model_dump(mode="json")
            for value in await actual.assessment_learning_exams(session, batch_id)
        )

    @app.get(f"{API_PREFIX}/admin/knowledge-analysis-batches/{{batch_id}}/quality")
    async def knowledge_analysis_quality(
        batch_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return (await actual.knowledge_analysis_quality(session, batch_id)).model_dump(mode="json")

    @app.post(f"{API_PREFIX}/admin/codex-accounts/{{binding_id}}/commands", status_code=202)
    async def codex_account_command(
        binding_id: str,
        value: CodexAccountAdminCommand,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.codex_account_command(session, binding_id, value)

    @app.get(f"{API_PREFIX}/admin/codex-control-commands/{{command_id}}")
    async def codex_control_command(
        command_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return await actual.codex_control_command(session, command_id)

    @app.post(
        f"{API_PREFIX}/admin/codex-accounts/{{binding_id}}/reauthentications",
        status_code=202,
    )
    async def start_codex_auth_enrollment(
        binding_id: str,
        value: CodexAuthEnrollmentStart,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> JSONResponse:
        result = await actual.start_codex_auth_enrollment(session, binding_id, value)
        return JSONResponse(content=result, headers={"Cache-Control": "no-store"}, status_code=202)

    @app.get(f"{API_PREFIX}/admin/codex-auth-enrollments/{{enrollment_id}}")
    async def codex_auth_enrollment(
        enrollment_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> JSONResponse:
        value = await actual.codex_auth_enrollment(session, enrollment_id)
        return JSONResponse(
            content=value.model_dump(mode="json"),
            headers={"Cache-Control": "no-store"},
        )

    @app.post(f"{API_PREFIX}/admin/codex-auth-enrollments/{{enrollment_id}}/challenge")
    async def reveal_codex_auth_challenge(
        enrollment_id: str,
        value: CodexAuthChallengeReveal,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> JSONResponse:
        challenge = await actual.reveal_codex_auth_challenge(
            session,
            enrollment_id,
            value,
        )
        return JSONResponse(
            content=challenge.model_dump(mode="json"),
            headers={"Cache-Control": "no-store"},
        )

    @app.get(f"{API_PREFIX}/admin/general-chat/model-settings")
    async def chat_model_settings(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        value = await actual.chat_model_settings(session)
        return value.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/admin/general-chat/model-settings")
    async def change_chat_model_settings(
        value: ChatModelSettingsSubmission, session: Annotated[WebSession, Depends(require_csrf)]
    ) -> dict[str, Any]:
        return await actual.change_chat_model_settings(session, value)

    @app.get(f"{API_PREFIX}/admin/feature-model-settings")
    async def feature_model_settings(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, Any], ...]:
        return await actual.feature_model_settings(session)

    @app.get(f"{API_PREFIX}/admin/execution-presets")
    async def execution_presets(
        session: Annotated[WebSession, Depends(require_session)],
    ) -> tuple[dict[str, Any], ...]:
        return await actual.execution_presets(session)

    @app.post(f"{API_PREFIX}/admin/execution-presets", status_code=201)
    async def create_execution_preset_draft(
        value: ExecutionPresetDraftSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.create_execution_preset_draft(session, value)

    @app.get(f"{API_PREFIX}/admin/execution-presets/{{preset_id}}")
    async def execution_preset(
        preset_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        return await actual.execution_preset(session, preset_id)

    @app.get(f"{API_PREFIX}/admin/execution-presets/{{preset_id}}/model-options")
    async def execution_preset_model_options(
        preset_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        result = await actual.execution_preset_model_options(session, preset_id)
        return result.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/admin/execution-preset-revisions/{{draft_revision_id}}/evaluations")
    async def evaluate_execution_preset(
        draft_revision_id: str,
        value: ExecutionPresetValidationSubmission,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.evaluate_execution_preset(session, draft_revision_id, value)

    @app.get(f"{API_PREFIX}/admin/execution-preset-validations/{{validation_id}}")
    async def execution_preset_validation(
        validation_id: str,
        session: Annotated[WebSession, Depends(require_session)],
    ) -> dict[str, Any]:
        result = await actual.execution_preset_validation(session, validation_id)
        return result.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/admin/execution-preset-revisions/{{draft_revision_id}}/releases")
    async def release_execution_preset(
        draft_revision_id: str,
        value: ExecutionPresetLifecycleCommand,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.release_execution_preset(session, draft_revision_id, value)

    @app.post(f"{API_PREFIX}/admin/execution-presets/{{preset_id}}/deprecations")
    async def deprecate_execution_preset(
        preset_id: str,
        value: ExecutionPresetLifecycleCommand,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, Any]:
        return await actual.deprecate_execution_preset(session, preset_id, value)

    @app.post(f"{API_PREFIX}/explorer/query")
    async def explorer(
        value: ExplorerQuery, session: Annotated[WebSession, Depends(require_csrf)]
    ) -> dict[str, Any]:
        result = await actual.explore(session, value)
        return result.model_dump(mode="json")

    return app


def _session_view(session: WebSession) -> dict[str, Any]:
    return {
        "operator": session.operator,
        "csrf_token": session.csrf_token,
        "expires_at": session.expires_at.isoformat(),
        "mode": "GENERIC_DEMO",
    }


def _problem(status: int, code: str, request_id: str) -> JSONResponse:
    body = StudioProblem(
        error_code=code,
        message="request could not be completed",
        request_id=request_id,
    )
    return JSONResponse(
        status_code=status,
        content=body.model_dump(mode="json"),
    )


def _require_same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is None:
        raise GatewayError(status=403, code="ORIGIN_REQUIRED")
    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or parsed.netloc != request.headers.get("host"):
        raise GatewayError(status=403, code="ORIGIN_INVALID")
