"""Opt-in Chromium validation of the ZIP/XLSX form and distinct registration receipts."""

from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path
from unicodedata import normalize
from urllib.parse import urlparse
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest
from eom_api.services.external_ai_hwpx import inspect_external_ai_template
from eom_api.services.external_ai_workbook import inspect_external_ai_workbook
from eom_identifiers import sha256_bytes

from tests.unit.test_external_ai_item_intake import sample_hwpx, sample_png, workbook_bytes

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "apps/web_gui/eom_web_gui/static"
ORIGIN = "http://127.0.0.1:18455"


def _archive(entries):
    target = io.BytesIO()
    with ZipFile(target, "w") as opened:
        for index, (name, value) in enumerate(entries.items()):
            opened.writestr(name, value, compress_type=ZIP_DEFLATED if index % 2 else ZIP_STORED)
    return target.getvalue()


def test_two_files_match_exact_single_and_labelled_picture_slots_in_real_browser():
    executable = os.environ.get("EOM_EXTERNAL_AI_CHROMIUM")
    if not executable:
        pytest.skip("opt in using an installed local Chromium")
    playwright = pytest.importorskip("playwright.sync_api")
    exam45, exam48 = sample_hwpx(), sample_hwpx(48, ("",))
    ga, na, single = sample_png(3), sample_png(4), sample_png(5)
    entries = {
        normalize("NFD", "모의/48번/48번.png"): single,
        "모의/45번/45번_나.png": na,
        "모의/45번/45번.hwpx": exam45,
        "모의/48번/48번.hwpx": exam48,
        "모의/45번/45번_가.png": ga,
    }
    rows = (
        ("45번.hwpx", "45", "첫 문항", "중력장 내의 운동", None, None),
        ("48번.hwpx", "48", "둘째 문항", None, "모의고사", None),
    )
    workbook = workbook_bytes(rows)
    archive = _archive(entries)
    invalid_entries = {
        name.replace(normalize("NFD", "48번.png"), "아무그림.png"): body
        for name, body in entries.items()
    }
    invalid_archive = _archive(invalid_entries)
    calls = []
    first_try = True
    html = re.sub(r"<script\b.*?</script>", "", (STATIC / "index.html").read_text(), flags=re.S)

    def serve(route):
        nonlocal first_try
        request = route.request
        url = urlparse(request.url)
        path = url.path
        if path == "/studio/":
            route.fulfill(content_type="text/html; charset=utf-8", body=html)
        elif path.startswith("/studio/assets/"):
            candidate = STATIC / Path(path).name
            if candidate.is_file():
                route.fulfill(path=str(candidate))
            else:
                route.fulfill(status=404)
        elif path.endswith("/curriculum/editorial-outline"):
            route.fulfill(
                json={
                    "subject_label": "통합과학",
                    "units": [
                        {"key": "1", "parent_key": None, "label": "시스템과 상호작용", "code": "1"},
                        {
                            "key": "1-1",
                            "parent_key": "1",
                            "label": "중력장 내의 운동",
                            "code": "1-1",
                        },
                    ],
                }
            )
        elif path.endswith("/external-ai-items/metadata"):
            assert request.post_data_buffer == workbook
            route.fulfill(json=inspect_external_ai_workbook(workbook).model_dump(mode="json"))
        elif path.endswith("/external-ai-items/inspect"):
            body = request.post_data_buffer
            number, labels = inspect_external_ai_template(body)
            route.fulfill(
                json={
                    "item_number": number,
                    "source_sha256": sha256_bytes(body),
                    "slots": [{"label": label, "ordinal": i} for i, label in enumerate(labels, 1)],
                }
            )
        elif path.endswith("/external-ai-items"):
            wire, raw = request.post_data_buffer.split(b"\n", 1)
            spec = json.loads(wire)
            number = spec["metadata"]["item_number"]
            calls.append((number, request.headers["idempotency-key"], raw))
            assert raw == (exam45 + ga + na if number == 45 else exam48 + single)
            if number == 45 and first_try:
                first_try = False
                route.fulfill(status=502)
            else:
                route.fulfill(status=202, json={"run_id": "materialrun_" + str(number) * 16})
        else:
            route.fulfill(status=404)

    with playwright.sync_playwright() as manager:
        browser = manager.chromium.launch(executable_path=executable, args=["--no-sandbox"])
        page = browser.new_page()
        page.route(ORIGIN + "/**", serve)
        try:
            page.goto(ORIGIN + "/studio/")
            page.evaluate("""async () => {
              const {createExternalAiItemIntake} =
                await import('/studio/assets/external-ai-item.js');
              const api = async (path, options = {}) => {
                const response = await fetch('/studio/api/v1' + path, options);
                if (!response.ok) throw new Error('test HTTP ' + response.status);
                return response.json();
              };
              const ui = createExternalAiItemIntake({
                document, api, showRun: id => {window.run = id;},
              });
              ui.install(); ui.setOwner('fixture-admin');
              const view = document.querySelector('[data-view="external-ai-item"]');
              view.classList.add('active'); view.hidden = false;
            }""")
            page.locator("#external-ai-unit-guide > summary").click()
            playwright.expect(page.get_by_text("중력장 내의 운동", exact=True)).to_be_visible()
            page.locator("#external-ai-workbook").set_input_files(
                {
                    "name": "문항.xlsx",
                    "mimeType": "application/octet-stream",
                    "buffer": workbook,
                }
            )
            page.locator("#external-ai-archive").set_input_files(
                {
                    "name": "자료.zip",
                    "mimeType": "application/zip",
                    "buffer": invalid_archive,
                }
            )
            page.get_by_role("button", name="문항 연결 확인").click()
            playwright.expect(page.locator("#external-ai-message")).to_contain_text("1문항을 연결")
            playwright.expect(page.locator("#external-ai-rows")).to_contain_text("48번.png")
            page.locator("#external-ai-archive").set_input_files(
                {
                    "name": "자료.zip",
                    "mimeType": "application/zip",
                    "buffer": archive,
                }
            )
            assert page.locator("#external-ai-items-panel").is_hidden()
            page.get_by_role("button", name="문항 연결 확인").click()
            playwright.expect(page.locator("#external-ai-message")).to_contain_text("2문항을 연결")
            playwright.expect(page.locator("#external-ai-rows")).to_contain_text(
                "(가) → 45번_가.png"
            )
            playwright.expect(page.locator("#external-ai-rows")).to_contain_text(
                "그림 1 → 48번.png"
            )
            page.locator("#external-ai-rights").check()
            page.locator("#external-ai-submit").click()
            playwright.expect(page.locator("#external-ai-submit")).to_contain_text("같은 등록 요청")
            page.locator("#external-ai-submit").click()
            playwright.expect(page.locator("#external-ai-count")).to_contain_text("접수 2")
            assert [call[0] for call in calls] == [45, 48, 45]
            assert calls[0] == calls[2] and calls[0][1] != calls[1][1]
            page.get_by_role("button", name="등록 진행 보기").first.click()
            assert page.evaluate("window.run") == "materialrun_" + "45" * 16
        finally:
            browser.close()
