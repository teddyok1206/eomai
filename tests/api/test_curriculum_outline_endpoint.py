from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, cast

from eom_api.app import create_app
from eom_api.routers.curriculum import (
    assessment_occurrence_items,
    curriculum_unit_past_exam_items,
    integrated_science_editorial_outline,
    integrated_science_graph_capability,
)
from eom_api.routers.item_bank import (
    item_bank_entries,
    past_exam_item_db_entries,
    production_item_candidates,
)
from eom_api.services.query_adapter import QueryAdapter, _production_content_profile
from eom_api_contracts import (
    AssessmentItemOccurrenceViewV2,
    CurriculumGraphCapabilityView,
    ItemBankCurriculumUnitView,
    ItemBankEntryView,
)
from eom_catalog_contracts import (
    INTEGRATED_SCIENCE_EDITORIAL_OUTLINE_SHA256,
    IntegratedScienceEditorialOutline,
)
from eom_catalog_service.past_exam_original_units import NotionPastExamUnit, PastExamOriginalUnits
from eom_operator_identity import PermissionKey
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from tests.api.helpers import disconnected_services

PATH = "/api/v1/curriculum/integrated-science-editorial-outline"
CAPABILITY_PATH = "/api/v1/curriculum/integrated-science-graph-capability"
EXAM_ITEMS_PATH = "/api/v1/curriculum/assessment-occurrences/items"
UNIT_ITEMS_PATH = "/api/v1/curriculum/integrated-science-units/{curriculum_unit_id}/past-exam-items"
ITEM_BANK_PATH = "/api/v1/item-bank/entries"
PRODUCTION_CANDIDATES_PATH = "/api/v1/item-bank/production-candidates"
MOCK_EXAM_PLAN_PATH = "/api/v1/assessment-assemblies/plan"
MOCK_EXAM_PLANNED_CREATE_PATH = "/api/v1/assessment-assemblies/planned"
MOCK_EXAM_GET_PATH = "/api/v1/assessment-assemblies/{assembly_revision_id}"


def test_curriculum_outline_endpoint_is_authenticated_and_author_permissioned() -> None:
    services = cast(Any, disconnected_services())
    try:
        app = create_app(services)
        operation = app.openapi()["paths"][PATH]["get"]
        assert operation["operationId"] == "integrated_science_editorial_outline_get"
        assert operation["x-eom-permission"] == "workflow:start"
        capability_operation = app.openapi()["paths"][CAPABILITY_PATH]["get"]
        assert capability_operation["operationId"] == "integrated_science_graph_capability_get"
        assert capability_operation["x-eom-permission"] == "workflow:start"
        exam_items_operation = app.openapi()["paths"][EXAM_ITEMS_PATH]["get"]
        assert exam_items_operation["operationId"] == "assessment_occurrence_item_list"
        assert exam_items_operation["x-eom-permission"] == "workflow:start"
        unit_items_operation = app.openapi()["paths"][UNIT_ITEMS_PATH]["get"]
        assert unit_items_operation["operationId"] == "curriculum_unit_past_exam_item_list"
        assert unit_items_operation["x-eom-permission"] == "workflow:start"
        item_bank_operation = app.openapi()["paths"][ITEM_BANK_PATH]["get"]
        assert item_bank_operation["operationId"] == "item_bank_entry_list"
        assert item_bank_operation["x-eom-permission"] == "item:read"
        production_operation = app.openapi()["paths"][PRODUCTION_CANDIDATES_PATH]["get"]
        assert production_operation["operationId"] == "production_item_candidate_list"
        assert production_operation["x-eom-permission"] == "item:read"
        assert app.openapi()["paths"]["/api/v1/item-db/past-exams"]["get"]["x-eom-permission"] == (
            "item:read"
        )
        content_profile_parameter = next(
            row for row in production_operation["parameters"] if row["name"] == "content_profile"
        )
        assert set(content_profile_parameter["schema"]["anyOf"][0]["enum"]) == {
            "LEGACY_ITEM_CONTENT_V1",
            "CONTENT_TEAM_ITEM_CONTENT_V2",
            "CONTENT_TEAM_ITEM_CONTENT_V3",
            "UNSUPPORTED",
        }
        candidate_response_ref = production_operation["responses"]["200"]["content"][
            "application/json"
        ]["schema"]["$ref"]
        candidate_response = app.openapi()["components"]["schemas"][
            candidate_response_ref.rsplit("/", 1)[-1]
        ]
        candidate_items = candidate_response["properties"]["data"]["items"]
        assert candidate_items["discriminator"]["mapping"] == {
            "production-item-candidate-view/1.0": (
                "#/components/schemas/ProductionItemCandidateView"
            ),
            "production-item-candidate-view/2.0": (
                "#/components/schemas/ProductionItemCandidateViewV2"
            ),
        }
        plan_operation = app.openapi()["paths"][MOCK_EXAM_PLAN_PATH]["get"]
        assert plan_operation["operationId"] == "mock_exam_assembly_plan_preview"
        assert plan_operation["x-eom-permission"] == "deliverable:read"
        openapi = app.openapi()
        components = openapi["components"]["schemas"]
        assert set(components["MockExamAssemblyPlanView"]["discriminator"]["mapping"]) == {
            "mock-exam-assembly-plan/1.0",
            "mock-exam-assembly-plan/2.0",
        }
        assembly_operation = openapi["paths"][MOCK_EXAM_GET_PATH]["get"]
        assert assembly_operation["operationId"] == "mock_exam_assembly_get"
        assert set(components["MockExamAssemblyViewContract"]["discriminator"]["mapping"]) == {
            "mock-exam-assembly-manifest/1.0",
            "mock-exam-assembly-manifest/2.0",
            "mock-exam-assembly-manifest/3.0",
        }
        create_operation = app.openapi()["paths"][MOCK_EXAM_PLANNED_CREATE_PATH]["post"]
        assert create_operation["operationId"] == "planned_mock_exam_assembly_create"
        assert create_operation["x-eom-permission"] == "deliverable:create"
        with TestClient(app, base_url="http://localhost") as client:
            response = client.get(PATH)
        assert response.status_code == 401
        assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"
    finally:
        services.engine.dispose()


def test_curriculum_outline_endpoint_returns_the_typed_pinned_catalog() -> None:
    request = cast(
        Request,
        SimpleNamespace(
            state=SimpleNamespace(
                request_context=SimpleNamespace(request_id="req_curriculum_outline")
            )
        ),
    )
    response = integrated_science_editorial_outline(request)
    data: IntegratedScienceEditorialOutline = response.data
    assert data.outline_key == "eom-integrated-science-editorial-outline"
    assert len(data.units) == 41
    assert tuple(data.supported_product_levels) == ("LARGE", "MIDDLE")
    assert INTEGRATED_SCIENCE_EDITORIAL_OUTLINE_SHA256 == (
        "sha256:f11389c8ab26c2bd5b93acf66fe92d30fea9c1d0bc7e6b91a6b6751fdccb5108"
    )


def test_curriculum_graph_capability_endpoint_returns_query_projection() -> None:
    value = CurriculumGraphCapabilityView(
        outline_sha256=INTEGRATED_SCIENCE_EDITORIAL_OUTLINE_SHA256,
        capability_state="READY",
        graph_grounding_available=True,
        reason="READY",
        graph_snapshot_revision_id="graphrev_" + "1" * 32,
        snapshot_sha256="sha256:" + "2" * 64,
        framework_revision_id="curriculumrev_" + "3" * 32,
        unit_count=43,
        closure_count=119,
    )
    request = cast(
        Request,
        SimpleNamespace(
            state=SimpleNamespace(
                request_context=SimpleNamespace(request_id="req_curriculum_capability")
            ),
            app=SimpleNamespace(
                state=SimpleNamespace(
                    services=SimpleNamespace(
                        queries=SimpleNamespace(integrated_science_graph_capability=lambda: value)
                    )
                )
            ),
        ),
    )
    response = integrated_science_graph_capability(request)
    assert response.data == value


def _past_exam_item() -> AssessmentItemOccurrenceViewV2:
    return AssessmentItemOccurrenceViewV2(
        graph_snapshot_revision_id="graphrev_" + "1" * 32,
        placement_node_id="knode_" + "2" * 32,
        occurrence_node_id="knode_" + "3" * 32,
        item_node_id="knode_" + "4" * 32,
        analysis_run_id="analysisrun_" + "5" * 32,
        assessment_occurrence_id="occurrence_" + "6" * 32,
        assessment_occurrence_revision_id="occurrev_" + "7" * 32,
        assessment_occurrence_revision_sha256="sha256:" + "8" * 64,
        occurrence_display_label="2025년 고1 6월 통합과학",
        administration_year=2025,
        administration_month=6,
        target_school_level="HIGH_SCHOOL",
        target_grade=1,
        subject_key="integrated-science",
        item_number=12,
        item_id="item_" + "9" * 32,
        item_revision_id="itemrev_" + "a" * 32,
        curriculum_unit_ids=("currunit_" + "b" * 32,),
        placement_sha256="sha256:" + "c" * 64,
    )


def test_curriculum_item_routes_forward_exact_exam_and_unit_keys() -> None:
    item = _past_exam_item()

    class Queries:
        exam_kwargs: dict[str, object] | None = None
        unit_kwargs: dict[str, object] | None = None

        def assessment_items_by_exam(self, **kwargs: object) -> SimpleNamespace:
            self.exam_kwargs = kwargs
            return SimpleNamespace(data=(item,), next_cursor=None, has_more=False)

        def assessment_items_by_curriculum_unit(self, **kwargs: object) -> SimpleNamespace:
            self.unit_kwargs = kwargs
            return SimpleNamespace(data=(item,), next_cursor=None, has_more=False)

    queries = Queries()
    request = cast(
        Request,
        SimpleNamespace(
            state=SimpleNamespace(request_context=SimpleNamespace(request_id="req_items")),
            app=SimpleNamespace(state=SimpleNamespace(services=SimpleNamespace(queries=queries))),
        ),
    )
    exam = assessment_occurrence_items(
        request,
        administration_year=2025,
        target_school_level="HIGH_SCHOOL",
        target_grade=1,
        administration_month=6,
        subject_key="integrated-science",
        assessment_occurrence_revision_id="occurrev_" + "7" * 32,
        item_number=12,
        limit=50,
        cursor=None,
    )
    unit_id = "currunit_" + "b" * 32
    unit = curriculum_unit_past_exam_items(request, unit_id, limit=50, cursor=None)
    assert exam.data == unit.data == (item,)
    assert queries.exam_kwargs == {
        "administration_year": 2025,
        "target_school_level": "HIGH_SCHOOL",
        "target_grade": 1,
        "administration_month": 6,
        "subject_key": "integrated-science",
        "assessment_occurrence_revision_id": "occurrev_" + "7" * 32,
        "item_number": 12,
        "limit": 50,
        "cursor": None,
    }
    assert queries.unit_kwargs == {
        "curriculum_unit_id": unit_id,
        "limit": 50,
        "cursor": None,
    }


def test_item_bank_route_forwards_optional_graph_and_exam_filters() -> None:
    entry = ItemBankEntryView(
        graph_snapshot_revision_id="graphrev_" + "1" * 32,
        snapshot_sha256="sha256:" + "2" * 64,
        analysis_run_id="analysisrun_" + "3" * 32,
        graph_placement_node_id="knode_" + "d" * 32,
        assessment_occurrence_id="occurrence_" + "4" * 32,
        assessment_occurrence_revision_id="occurrev_" + "5" * 32,
        assessment_occurrence_revision_sha256="sha256:" + "6" * 64,
        occurrence_display_label="2025년 고1 6월 통합과학",
        administration_year=2025,
        administration_month=6,
        target_school_level="HIGH_SCHOOL",
        target_grade=1,
        subject_key="integrated-science",
        item_number=12,
        item_id="item_" + "7" * 32,
        item_revision_id="itemrev_" + "8" * 32,
        item_revision_state="APPROVED",
        item_type_key="multiple-choice",
        difficulty_band=None,
        item_manifest_sha256="sha256:" + "9" * 64,
        curriculum_units=(
            ItemBankCurriculumUnitView(
                curriculum_unit_id="currunit_" + "a" * 32,
                unit_key="eom.is.middle.3-3",
                unit_code="3-(3)",
                label="중력장 내의 운동",
                unit_level="MINOR",
                parent_unit_id="currunit_" + "b" * 32,
            ),
        ),
        placement_sha256="sha256:" + "c" * 64,
    )

    class Queries:
        kwargs: dict[str, object] | None = None

        def item_bank_entries(self, **kwargs: object) -> SimpleNamespace:
            self.kwargs = kwargs
            return SimpleNamespace(data=(entry,), next_cursor="next", has_more=True)

    queries = Queries()
    request = cast(
        Request,
        SimpleNamespace(
            state=SimpleNamespace(request_context=SimpleNamespace(request_id="req_item_bank")),
            app=SimpleNamespace(state=SimpleNamespace(services=SimpleNamespace(queries=queries))),
        ),
    )
    response = item_bank_entries(
        request,
        curriculum_unit_key="eom.is.middle.3-3",
        administration_year=2025,
        administration_month=6,
        target_school_level="HIGH_SCHOOL",
        target_grade=1,
        assessment_occurrence_revision_id="occurrev_" + "5" * 32,
        item_number=12,
        item_type_key=None,
        difficulty_band=None,
        limit=50,
        cursor=None,
    )
    assert response.data == (entry,)
    assert response.page.has_more is True
    assert queries.kwargs == {
        "curriculum_unit_key": "eom.is.middle.3-3",
        "administration_year": 2025,
        "administration_month": 6,
        "target_school_level": "HIGH_SCHOOL",
        "target_grade": 1,
        "assessment_occurrence_revision_id": "occurrev_" + "5" * 32,
        "item_number": 12,
        "item_type_key": None,
        "difficulty_band": None,
        "limit": 50,
        "cursor": None,
    }


def test_production_candidate_route_forwards_server_owned_capability_filters() -> None:
    class Queries:
        kwargs: dict[str, object] | None = None

        def production_item_candidates(self, **kwargs: object) -> SimpleNamespace:
            self.kwargs = kwargs
            return SimpleNamespace(data=(), next_cursor=None, has_more=False)

    queries = Queries()
    request = cast(
        Request,
        SimpleNamespace(
            state=SimpleNamespace(request_context=SimpleNamespace(request_id="req_candidates")),
            app=SimpleNamespace(state=SimpleNamespace(services=SimpleNamespace(queries=queries))),
        ),
    )
    response = production_item_candidates(
        request,
        usage_filter=None,
        curriculum_unit_key="eom.is.middle.3-3",
        source_class="APPROVED_ITEM",
        content_profile="CONTENT_TEAM_ITEM_CONTENT_V3",
        eligible=True,
        item_type_key="multiple-choice",
        difficulty_band="MEDIUM",
        limit=25,
        cursor=None,
        administration_year=2025,
        administration_month=6,
        item_number=12,
    )
    assert response.data == ()
    assert queries.kwargs == {
        "curriculum_unit_key": "eom.is.middle.3-3",
        "source_class": "APPROVED_ITEM",
        "content_profile": "CONTENT_TEAM_ITEM_CONTENT_V3",
        "eligible": True,
        "item_type_key": "multiple-choice",
        "difficulty_band": "MEDIUM",
        "limit": 25,
        "cursor": None,
        "administration_year": 2025,
        "administration_month": 6,
        "item_number": 12,
    }


def test_production_candidate_exam_filters_use_the_graph_occurrence_index() -> None:
    """The occurrence filter is part of the bounded SQL query, not a client scan."""

    class EmptyRows:
        def all(self) -> tuple[()]:
            return ()

    class CaptureSession:
        statement: Any = None

        def get(self, _model: object, _key: str) -> SimpleNamespace:
            return SimpleNamespace()

        def execute(self, statement: object) -> EmptyRows:
            self.statement = statement
            return EmptyRows()

        def scalars(self, _statement: object) -> tuple[()]:
            return ()

    session = CaptureSession()

    @contextmanager
    def sessions() -> Any:
        yield session

    query = object.__new__(QueryAdapter)
    query.sessions = sessions
    query._current_assessment_snapshot_id = lambda _session: "graphrev_" + "1" * 32
    page = query.production_item_candidates(
        curriculum_unit_key=None,
        source_class="PAST_EXAM",
        content_profile=None,
        eligible=None,
        item_type_key=None,
        difficulty_band=None,
        administration_year=2025,
        administration_month=6,
        item_number=12,
        limit=50,
        cursor=None,
    )
    assert page.data == ()
    sql = str(
        session.statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "EXISTS (SELECT" in sql
    assert "assessment_item_occurrence_references.administration_year = 2025" in sql
    assert "assessment_item_occurrence_references.administration_month = 6" in sql
    assert "assessment_item_occurrence_references.item_number = 12" in sql
    assert (
        "assessment_item_occurrence_references.analysis_run_id = "
        "knowledge_snapshot_analyses.analysis_run_id"
    ) in sql


def test_past_exam_db_forwards_exact_item_and_respects_source_read_permission() -> None:
    from unittest.mock import Mock

    queries = Mock()
    queries.past_exam_db_entries.return_value = SimpleNamespace(
        data=(), next_cursor=None, has_more=False
    )
    request = cast(
        Request,
        SimpleNamespace(
            state=SimpleNamespace(request_context=SimpleNamespace(request_id="req_past_db")),
            app=SimpleNamespace(state=SimpleNamespace(services=SimpleNamespace(queries=queries))),
        ),
    )
    for permitted in (frozenset(), frozenset({PermissionKey.CONTENT_INTAKE_READ})):
        past_exam_item_db_entries(
            request,
            cast(Any, SimpleNamespace(permissions=permitted)),
            usage_filter=None,
            curriculum_unit_key=None,
            administration_year=None,
            administration_month=None,
            item_number=None,
            approval_state=None,
            item_revision_id="itemrev_" + "a" * 32,
            manifest_sha256="sha256:" + "b" * 64,
            limit=1,
            cursor=None,
        )
        kwargs = queries.past_exam_db_entries.call_args.kwargs
        assert kwargs["source_read_permitted"] is bool(permitted)
        assert kwargs["exact_item"] == ("itemrev_" + "a" * 32, "sha256:" + "b" * 64)


def test_original_past_exam_units_take_precedence_before_the_query_limit() -> None:
    from unittest.mock import MagicMock, Mock

    session = Mock()
    session.execute.return_value.all.return_value = ()
    session.scalars.return_value = ()
    query = object.__new__(QueryAdapter)
    query.sessions = MagicMock()
    query.sessions.return_value.__enter__.return_value = session
    query._current_assessment_snapshot_id = Mock(return_value="graphrev_" + "1" * 32)
    query._curriculum_descendant_node_ids = Mock(return_value=("node-graph-unit",))
    units = PastExamOriginalUnits(
        "graphrev_" + "1" * 32,
        {
            "matched-original": NotionPastExamUnit(
                "extitemrev_" + "1" * 32,
                "sha256:" + "2" * 64,
                "시스템과 상호작용",
                "중력장 내의 운동",
                frozenset({"eom.is.middle.3-3"}),
            ),
            "conflicting-graph-unit": NotionPastExamUnit(
                "extitemrev_" + "3" * 32,
                "sha256:" + "4" * 64,
                "시스템과 상호작용",
                "충격량과 운동량",
                frozenset({"eom.is.middle.3-4"}),
            ),
        },
    )
    kwargs = dict(
        curriculum_unit_key="eom.is.middle.3-3",
        source_class="PAST_EXAM",
        content_profile=None,
        eligible=None,
        item_type_key=None,
        difficulty_band=None,
        limit=2,
        cursor=None,
    )
    query.production_item_candidates(**kwargs, _past_exam_units=units)
    scope = session.execute.call_args.args[0].compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )
    sql = str(scope).replace("\n", " ")
    assert "analysis_run_id IN ('matched-original')" in sql
    assert "analysis_run_id NOT IN ('matched-original', 'conflicting-graph-unit')" in sql
    assert "ALIGNS_WITH_CURRICULUM" in sql and "LIMIT 3" in sql
    query.production_item_candidates(**kwargs)
    shared_sql = str(session.execute.call_args.args[0])
    assert "conflicting-graph-unit" not in shared_sql
    assert "ALIGNS_WITH_CURRICULUM" in str(
        session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True})
    )


def test_production_candidate_query_classifies_v3_only_by_the_exact_pointer_family() -> None:
    assert (
        _production_content_profile("application/json", "eom.assessment.item-content/3.0")
        == "CONTENT_TEAM_ITEM_CONTENT_V3"
    )
    assert (
        _production_content_profile(
            "application/json", "eom://schemas/item-registry/assessment-item-content-v3"
        )
        == "CONTENT_TEAM_ITEM_CONTENT_V3"
    )
    assert (
        _production_content_profile("application/json", "eom.assessment.item-content/2.0")
        == "CONTENT_TEAM_ITEM_CONTENT_V2"
    )
    assert _production_content_profile("text/plain", "eom.assessment.item-content/3.0") == (
        "UNSUPPORTED"
    )
