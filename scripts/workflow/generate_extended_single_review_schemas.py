"""Generate new single-review transport schemas without rewriting predecessors."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / "schemas/workflow/roles"
WORKFLOW_PACKAGE = ROOT / "packages/workflow/eom_workflow/resources/roles"
API = ROOT / "schemas/api/v1"
API_PACKAGE = ROOT / "packages/api_contracts/eom_api_contracts/schemas"
PROTOCOL = "workflow-role/1.44.0"
INTAKE_PAGE_MAX = 2000


def _load(root: Path, name: str) -> dict[str, Any]:
    value = json.loads((root / name).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{name} must contain a JSON Schema object")
    return value


def _write(canonical: Path, packaged: Path, name: str, document: dict[str, Any]) -> None:
    serialized = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    for root in (canonical, packaged):
        (root / name).write_text(serialized, encoding="utf-8")


def main() -> None:
    input_name = "pdf-document-review-input-v7.schema.json"
    worker_input = _load(WORKFLOW, "pdf-document-review-input-v5.schema.json")
    worker_input["$id"] = f"https://eom.local/schemas/workflow/roles/{input_name}"
    worker_input["title"] = "EOM Extended Textbook-Grounded Single Document Review Input"
    worker_input["properties"]["protocol_version"]["const"] = PROTOCOL
    definitions = worker_input["$defs"]
    doc = definitions["document"]["properties"]
    doc["page_count"]["maximum"] = INTAKE_PAGE_MAX
    doc["pages"]["maxItems"] = INTAKE_PAGE_MAX
    definitions["page"]["properties"]["page_number"]["maximum"] = INTAKE_PAGE_MAX
    request = definitions["review_request"]["properties"]
    request["schema_version"]["const"] = "pdf-document-review-request/2.0"
    _write(WORKFLOW, WORKFLOW_PACKAGE, input_name, worker_input)

    result_name = "pdf-document-review-result-v7.schema.json"
    worker_result = _load(WORKFLOW, "pdf-document-review-result-v5.schema.json")
    worker_result["$id"] = f"https://eom.local/schemas/workflow/roles/{result_name}"
    worker_result["title"] = "EOM Extended Textbook-Grounded Single Document Review Result"
    worker_result["properties"]["protocol_version"]["const"] = PROTOCOL
    _write(WORKFLOW, WORKFLOW_PACKAGE, result_name, worker_result)

    view_name = "pdf-document-review-result-view-v2.schema.json"
    view = _load(API, "pdf-document-review-result-view-v1.schema.json")
    view["$id"] = "eom://schemas/api/pdf-document-review-result-view/2.0"
    view["title"] = "EOM PDF Document Review Result View V2"
    props = view["properties"]
    props["original_filename"]["pattern"] = (
        r"^[^/\\\u0000-\u001F]+\.(?:[Pp][Dd][Ff]|[Hh][Ww][Pp](?:[Xx])?)$"
    )
    props["source_format"] = {"enum": ["PDF", "HWP", "HWPX"]}
    view["required"].append("source_format")
    props["page_count"]["maximum"] = INTAKE_PAGE_MAX
    props["pages"]["maxItems"] = INTAKE_PAGE_MAX
    page = view["$defs"]["page"]["properties"]
    page["page_number"]["maximum"] = INTAKE_PAGE_MAX
    page["image_url"]["pattern"] = (
        r"^/api/v1/pdf-document-reviews/workflow_[0-9a-f]{32}/pages/[1-9][0-9]{0,3}/image$"
    )
    prefix = "https://eom.local/schemas/workflow/roles/pdf-document-review-result-v"
    result = {
        "anyOf": [
            {"$ref": f"{prefix}{version}.schema.json#/$defs/output"} for version in (1, 4, 5, 7)
        ]
    }
    props["result"] = {"anyOf": [*result["anyOf"], {"type": "null"}]}
    view["allOf"][0]["then"]["properties"]["result"] = result
    _write(API, API_PACKAGE, view_name, view)


if __name__ == "__main__":
    main()
