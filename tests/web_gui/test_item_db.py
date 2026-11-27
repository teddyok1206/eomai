"""Legacy source DB BFF and visible-key boundary."""

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.web_gui.helpers import login, make_client

ROOT = Path(__file__).resolve().parents[2]


def test_registered_source_read_requires_session_and_preserves_original_units() -> None:
    client, _gateway = make_client()
    path = "/studio/api/v1/item-db/registrations/itemrev_" + "2" * 32 + "/source"
    params = {"manifest_sha256": "sha256:" + "3" * 64}
    with client:
        assert client.get(path, params=params).status_code == 401
        login(client)
        response = client.get(path, params=params)
        assert response.status_code == 200
        assert response.json()["minor_unit"] == "원소"
        assert "curriculum_units" not in response.json()
        assert client.get(path, params={"manifest_sha256": "bad"}).status_code == 422


def test_db_list_and_detail_are_available_to_a_logged_in_operator() -> None:
    client, _gateway = make_client()
    with client:
        login(client)
        listing = client.get("/studio/api/v1/item-db/external-sources")
        assert listing.status_code == 200
        entry = listing.json()["values"][0]
        assert entry["external_number"] == "12345"
        assert entry["graph_state"] == "NOT_PUBLISHED"
        assert entry["similarity_state"] == "NOT_INDEXED"
        detail = client.get(f"/studio/api/v1/item-db/external-sources/{entry['source_id']}")
        assert detail.status_code == 200
        assert detail.json()["entry"]["source_revision_id"] == entry["source_revision_id"]
        assert len(detail.json()["cells"]) == 32


def test_db_graph_search_uses_published_candidate_contract_without_archive_promotion() -> None:
    client, _gateway = make_client()
    with client:
        login(client)
        path = "/studio/api/v1/item-db/graph-items"
        assert client.get(path, params={"source_class": "CREATED"}).status_code == 422
        for source_class in ("PAST_EXAM", "APPROVED_ITEM"):
            response = client.get(path, params={"source_class": source_class})
            assert response.status_code == 200
            entry = response.json()["values"][0]
            assert entry["source_class"] == source_class
            assert entry["graph_snapshot_revision_id"].startswith("graphrev_")
            assert entry["source_display_label"]
            assert "external_number" not in entry
            assert isinstance(entry["hwpx_exam_eligible"], bool)
            assert (entry["past_exam_context"] is not None) == (source_class == "PAST_EXAM")
        scoped = client.get(
            path,
            params={
                "source_class": "PAST_EXAM",
                "administration_year": 2025,
                "administration_month": 6,
                "item_number": 12,
            },
        )
        assert scoped.status_code == 200
        assert scoped.json()["values"][0]["past_exam_context"]["item_number"] == 12
        assert (
            client.get(
                path, params={"source_class": "PAST_EXAM", "administration_month": 13}
            ).status_code
            == 422
        )


def test_db_advanced_filter_search_is_bounded_and_session_protected() -> None:
    client, _gateway = make_client()
    with client:
        session = login(client)
        body = {
            "schema_version": "external-item-db-filter/1.0",
            "match_mode": "ALL",
            "conditions": [{"field": "U", "operator": "EQ", "value": "12345"}],
            "limit": 50,
            "cursor": None,
        }
        path = "/studio/api/v1/item-db/external-sources/search"
        assert client.post(path, json=body).status_code == 403
        response = client.post(path, json=body, headers={"X-CSRF-Token": session["csrf_token"]})
        assert response.status_code == 200
        assert response.json()["values"][0]["external_number"] == "12345"


def test_db_document_filename_link_download_proxies_original_bytes() -> None:
    client, _gateway = make_client()
    with client:
        login(client)
        response = client.get(
            "/studio/api/v1/item-db/external-sources/"
            + "extitem_"
            + "1" * 32
            + "/editions/3/download",
            params={"source_revision_id": "extitemrev_" + "2" * 32},
        )
        assert response.status_code == 200
        assert response.content == b"test-hwp"
        assert response.headers["content-disposition"].startswith("attachment;")


def test_db_pdf_preview_preparation_needs_csrf_and_download_is_inline() -> None:
    client, _gateway = make_client()
    path = (
        "/studio/api/v1/item-db/external-sources/" + "extitem_" + "1" * 32 + "/editions/3/preview"
    )
    params = {"source_revision_id": "extitemrev_" + "2" * 32}
    with client:
        session = login(client)
        assert client.post(path, params=params).status_code == 403
        prepared = client.post(path, params=params, headers={"X-CSRF-Token": session["csrf_token"]})
        pdf = client.get(path + ".pdf", params=params)
    assert prepared.status_code == 200
    assert prepared.json()["sha256"].startswith("sha256:")
    assert pdf.status_code == 200
    assert pdf.content == b"%PDF-1.7\n%%EOF"
    assert pdf.headers["content-disposition"].startswith("inline;")
    assert pdf.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "frame-ancestors 'self'" in pdf.headers["Content-Security-Policy"]
    assert "PDF 미리보기 준비" in (ROOT / "apps/web_gui/eom_web_gui/static/item-db.js").read_text(
        encoding="utf-8"
    )


def test_only_authorized_pdf_preview_can_be_framed_by_the_same_studio() -> None:
    client, _gateway = make_client()
    prefix = "/studio/api/v1/item-db/external-sources/extitem_" + "1" * 32
    params = {"source_revision_id": "extitemrev_" + "2" * 32}
    with client:
        anonymous = client.get(prefix + "/editions/3/preview.pdf", params=params)
        assert anonymous.status_code == 401
        assert anonymous.headers["X-Frame-Options"] == "DENY"
        login(client)
        pdf = client.get(prefix + "/editions/3/preview.pdf", params=params)
        assert pdf.status_code == 200
        assert pdf.headers["X-Frame-Options"] == "SAMEORIGIN"
        assert "frame-ancestors 'self'" in pdf.headers["Content-Security-Policy"]
        assert "frame-ancestors *" not in pdf.headers["Content-Security-Policy"]
        for path in (
            "/studio/",
            prefix + "/editions/3/download",
            prefix + "/editions/4/preview.pdf",
            prefix + "/editions/3/preview.pdf/extra",
        ):
            response = client.get(path, params=params)
            assert response.headers["X-Frame-Options"] == "DENY"
            assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_db_excel_export_uses_same_filter_and_csrf_boundary() -> None:
    client, _gateway = make_client()
    with client:
        session = login(client)
        body = {
            "schema_version": "external-item-db-filter/1.0",
            "match_mode": "ANY",
            "conditions": [{"field": "Z", "operator": "EQ", "value": "화학"}],
            "limit": 50,
            "cursor": None,
        }
        path = "/studio/api/v1/item-db/external-sources/export"
        assert client.post(path, json=body).status_code == 403
        response = client.post(path, json=body, headers={"X-CSRF-Token": session["csrf_token"]})
        assert response.status_code == 200
        assert response.content.startswith(b"PK\x03\x04")
        assert response.headers["x-eom-row-count"] == "1"
        assert response.headers["content-disposition"] == (
            "attachment; filename=EOM-item-database.xlsx"
        )


def test_db_ordered_selection_save_requires_session_csrf_and_retry_key() -> None:
    client, _gateway = make_client()
    path = "/studio/api/v1/item-db/assemblies"
    body = {"schema_version": "curated-document-assembly-draft/1.0", "placements": [{}]}
    with client:
        session = login(client)
        assert client.post(path, json=body).status_code == 403
        missing_key = client.post(path, json=body, headers={"X-CSRF-Token": session["csrf_token"]})
        saved = client.post(
            path,
            json=body,
            headers={
                "X-CSRF-Token": session["csrf_token"],
                "Idempotency-Key": "curated-web-key-1",
            },
        )
    assert missing_key.status_code == 422
    assert saved.status_code == 200
    assert saved.json()["state"] == "INPUT_PINNED"
    assert saved.json()["placement_count"] == 1
    assert "document_artifact" not in saved.json()


def test_db_screen_shows_business_number_but_hides_internal_db_ids() -> None:
    html = (ROOT / "apps/web_gui/eom_web_gui/static/index.html").read_text(encoding="utf-8")
    javascript = (ROOT / "apps/web_gui/eom_web_gui/static/item-db.js").read_text(encoding="utf-8")
    application = (ROOT / "apps/web_gui/eom_web_gui/static/app.js").read_text(encoding="utf-8")
    assert 'data-view="item-db"' in html
    assert html.index(">데이터</p>") < html.index('data-view-target="item-db"')
    assert html.index('data-view-target="item-db"') < html.index('data-view-target="learning"')
    assert html.index('data-view-target="learning"') < html.index(">운영 도구</p>")
    assert html.index(">운영 도구</p>") < html.index('data-view-target="explorer"')
    assert html.count('data-view-target="item-db"') == 2
    assert 'data-view="item-bank"' not in html
    assert 'id="item-db-search-tab"' in html
    assert 'id="item-db-assembly-tab"' in html
    assert 'aria-selected="true">조회</button>' in html
    assert 'id="item-db-similarity-tab"' in html
    assert 'id="item-db-similarity-panel"' in html
    assert 'id="item-db-similarity-start"' in html
    assert 'id="item-db-similarity-progress"' in html
    assert 'id="item-db-similarity-tab-progress"' in html
    assert html.index('id="item-db-assembly-panel"') < html.index('id="item-db-draft-list"')
    assert 'id="mock-exam-selections"' not in html
    assert 'id="item-db-quick-create"' in html
    assert 'id="item-db-quick-result"' in html
    assert 'id="item-db-draft-save"' not in html
    assert 'id="item-db-assembly-name"' not in html
    assert 'id="item-db-saved-list"' not in html
    assert 'id="item-db-filter-rows"' in html
    assert 'id="item-db-match-mode"' in html
    assert 'id="item-db-source"' in html
    assert 'id="item-db-graph-unit"' in html
    assert html.index('id="item-db-results"') < html.index('id="item-db-detail-panel"')
    assert (
        '<aside id="item-db-detail-panel" class="panel item-db-detail-panel" tabindex="-1"' in html
    )
    assert '<table class="item-db-table"' in html
    assert '<tbody id="item-db-results"' in html
    assert 'id="item-db-filter-quick"' in html
    assert 'id="item-db-filter-clear"' in html
    assert 'panel.scrollIntoView({block: "start"});' in javascript
    assert "panel.focus({preventScroll: true});" in javascript
    assert "/item-db/graph-items?" in javascript
    assert (
        'canReadSource: () => hasPermission(state.operator, "content_intake:read")' in application
    )
    assert '"U", "Q", "R", "Z"' in javascript
    assert 'method: "POST", mutation: true' in javascript
    assert "entry.external_number" in javascript
    assert "detail.entry.source_revision_id" in javascript  # pinned only in authenticated URL
    assert 'node(document, "p", "", detail.entry.source_revision_id)' not in javascript
    assert 'if (["U", "L", "M", "N"].includes(cell.column)) continue;' in javascript


def test_db_quick_output_keeps_exact_inputs_and_excel_selection_separate() -> None:
    html = (ROOT / "apps/web_gui/eom_web_gui/static/index.html").read_text(encoding="utf-8")
    javascript = (ROOT / "apps/web_gui/eom_web_gui/static/item-db.js").read_text(encoding="utf-8")
    draft = (ROOT / "apps/web_gui/eom_web_gui/static/item-db-draft.js").read_text(encoding="utf-8")
    assembly = (ROOT / "apps/web_gui/eom_web_gui/static/item-db-assembly.js").read_text(
        encoding="utf-8"
    )
    assert 'id="item-db-draft-list"' in html
    assert 'id="item-db-quick-create"' in html
    assert 'id="item-db-quick-result"' in html
    assert "간편 출력" in html
    assert 'placement_kind: "EXTERNAL_SOURCE_DOCUMENT"' in draft
    assert '"PAST_EXAM_ITEM_REVISION" : "REGISTERED_ITEM_REVISION"' in javascript
    assert "source_revision_id: detail.entry.source_revision_id" in draft
    assert "graph_snapshot_revision_id: graph.graph_snapshot_revision_id" in javascript
    assert "item_revision_id: content.item_revision_id" in javascript
    assert "createItemDbDraft()" in assembly
    assert "createItemDbAssembly({document, api, activate: activateTab, message," in javascript
    assert "planningSelectionHint, onPlanningSelections" in javascript
    assert "canPlan = () => false" in javascript
    assert "await onPlanningSelection(pointer, label, current)" in javascript
    assert "await onPlanningSelections(values, current)" in assembly
    assert "if (mode) resetCollector();" in assembly
    app = (ROOT / "apps/web_gui/eom_web_gui/static/app.js").read_text(encoding="utf-8")
    assert 'hasPermission(state.operator, "deliverable:read")' in app
    assert 'hasPermission(state.operator, "deliverable:update")' in app
    assert "await contentPlanning.placeSelections(selections, current)" in app
    assert "navigation === state.navigationVersion && isCurrent()" in app
    assert "const keys = new Set()" in draft
    assert "ordered.splice(index, 1)" in draft


def test_db_quick_output_reuses_existing_saved_input_and_delivery_boundaries() -> None:
    assembly = (ROOT / "apps/web_gui/eom_web_gui/static/item-db-assembly.js").read_text(
        encoding="utf-8"
    )
    assert '"/item-db/assemblies"' in assembly
    assert '"curated-document-assembly-draft/2.0"' in assembly
    assert "createCuratedDeliveryControl" in assembly
    assert "/content-planning/prints" not in assembly
    assert "/content-planning/commands" not in assembly
    assert "loadSaved" not in assembly
    assert "removeSaved" not in assembly


def test_db_assembly_draft_order_and_deduplication_in_browser_model() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node runtime is unavailable")
    completed = subprocess.run(
        [node, "--experimental-default-type=module", "tests/web_gui/item_db_draft_checks.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "item_db_draft=PASS" in completed.stdout


def test_db_similarity_selection_preserves_exact_pointers_and_does_not_activate_a_fixture() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node runtime is unavailable")
    completed = subprocess.run(
        [node, "--experimental-default-type=module", "tests/web_gui/item_db_similarity_checks.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "item_db_similarity_selection=PASS live_writes=0" in completed.stdout
