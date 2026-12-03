"""FastAPI application factory for EOM Application API V1."""

from __future__ import annotations

from typing import Any

from eom_api_contracts import ProblemDetails
from fastapi import FastAPI

from eom_api.lifespan import AppServices, build_services, lifespan_for
from eom_api.middleware import RequestBoundaryMiddleware
from eom_api.openapi import build_openapi, install_route_metadata
from eom_api.problem_details import install_exception_handlers
from eom_api.routers import (
    assessment_assemblies,
    assessment_learning,
    auth,
    content_intakes,
    content_packs,
    content_planning,
    content_workbook_import,
    control_plane,
    curated_document_assemblies,
    curriculum,
    customer_support,
    deliverables,
    educational_quality_reviews,
    events,
    external_ai_items,
    general_chat,
    health,
    hwpx,
    inference_transfer,
    item_bank,
    item_db,
    item_db_similarity,
    item_variation_lists,
    items,
    kakao_archive,
    kakao_captures,
    kakao_collections,
    kakao_concepts,
    kakao_deliveries,
    kakao_manual,
    kakao_questions,
    kakao_reports,
    kakao_rooms,
    kakao_roster,
    kakao_students,
    knowledge_analysis,
    knowledge_analysis_batches,
    knowledge_map,
    knowledge_retrieval,
    material_learning,
    operators,
    owner_session_capture,
    pdf_document_reviews,
    reference_queries,
    system,
    usage,
    workflows,
)

API_PREFIX = "/api/v1"
PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ProblemDetails, "description": description}
    for status, description in {
        400: "Malformed request",
        401: "Authentication failure",
        403: "Permission or freshness failure",
        404: "Resource not found",
        409: "Domain or idempotency conflict",
        412: "Resource version mismatch",
        415: "Unsupported media type",
        422: "Schema validation failure",
        428: "Missing precondition",
        429: "Rate limit exceeded",
        500: "Unexpected internal error",
        503: "Dependency unavailable",
    }.items()
}


def create_app(services: AppServices | None = None) -> FastAPI:
    actual = services or build_services()
    docs = actual.settings.server.docs_enabled
    app = FastAPI(
        title="EOM Application API",
        version="0.1.0",
        openapi_version="3.1.0",
        docs_url="/api/v1/docs" if docs else None,
        redoc_url="/api/v1/redoc" if docs else None,
        openapi_url="/api/v1/openapi.json" if docs else None,
        lifespan=lifespan_for(actual),
        responses=PROBLEM_RESPONSES,
        strict_content_type=True,
    )
    app.state.services = actual
    for module in (
        general_chat,
        health,
        assessment_assemblies,
        assessment_learning,
        hwpx,
        inference_transfer,
        auth,
        owner_session_capture,
        operators,
        content_intakes,
        content_packs,
        content_planning,
        content_workbook_import,
        control_plane,
        external_ai_items,
        customer_support,
        pdf_document_reviews,
        reference_queries,
        curriculum,
        workflows,
        item_bank,
        item_db,
        item_db_similarity,
        item_variation_lists,
        curated_document_assemblies,
        items,
        kakao_archive,
        kakao_captures,
        kakao_collections,
        kakao_concepts,
        kakao_manual,
        kakao_students,
        kakao_roster,
        kakao_reports,
        kakao_rooms,
        kakao_questions,
        kakao_deliveries,
        knowledge_analysis,
        knowledge_analysis_batches,
        knowledge_map,
        knowledge_retrieval,
        material_learning,
        deliverables,
        educational_quality_reviews,
        usage,
        events,
        system,
    ):
        app.include_router(module.router, prefix=API_PREFIX)
    app.include_router(assessment_learning.corpus_router, prefix=API_PREFIX)
    install_route_metadata(app)
    install_exception_handlers(app)
    app.add_middleware(
        RequestBoundaryMiddleware,
        body_limit=actual.settings.server.request_body_limit_bytes,
        pdf_review_upload_limit=actual.settings.pdf_document_review.max_upload_bytes,
        fingerprint_key=actual.fingerprint_key,
        allowed_hosts=actual.settings.security.allowed_hosts,
    )
    app.openapi = lambda: build_openapi(app)  # type: ignore[method-assign]
    return app
