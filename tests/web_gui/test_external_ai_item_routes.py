"""Studio transports uploaded files without changing bytes or losing CSRF/replay identity."""

from dataclasses import dataclass

from eom_api.services.external_ai_workbook import (
    external_ai_workbook_template,
    inspect_external_ai_workbook,
)
from eom_web_gui.external_ai_item_contracts import (
    EXTERNAL_AI_ITEM_MEDIA,
    EXTERNAL_AI_XLSX,
    ExternalAiWorkbook,
)
from eom_web_gui.material_learning_contracts import MaterialLearningAcceptance

from tests.unit.test_external_ai_item_intake import workbook_bytes
from tests.web_gui.helpers import FakeGateway, login, make_client

BASE = "/studio/api/v1/external-ai-items"


@dataclass
class Transfer:
    channel: str
    data: bytes
    key: str | None


class IntakeGateway(FakeGateway):
    def __init__(self):
        super().__init__()
        self.transfers: list[Transfer] = []

    async def external_ai_item_template(self, session):
        return external_ai_workbook_template()

    async def inspect_external_ai_item(self, session, *, kind, content, content_length):
        data = b"".join([chunk async for chunk in content])
        assert len(data) == content_length
        self.transfers.append(Transfer(kind, data, None))
        return ExternalAiWorkbook.model_validate(inspect_external_ai_workbook(data).model_dump())

    async def submit_external_ai_item(self, session, *, content, content_length, idempotency_key):
        data = b"".join([chunk async for chunk in content])
        assert len(data) == content_length
        self.transfers.append(Transfer("submit", data, idempotency_key))
        return MaterialLearningAcceptance(
            schema_version="material-learning-acceptance/1.0",
            material_id="material_" + "1" * 32,
            material_revision_id="materialrev_" + "2" * 32,
            run_id="materialrun_" + "3" * 32,
            request_sha256="sha256:" + "a" * 64,
            replayed=False,
        )


def test_proxy_checks_admin_csrf_and_preserves_file_bytes():
    fake = IntakeGateway()
    client, _ = make_client(gateway=fake)
    assert client.get(BASE + "/template").status_code == 401
    session = login(client)
    with client:
        assert client.get(BASE + "/template").content == external_ai_workbook_template()
        workbook = workbook_bytes((("45번.hwpx", "45", "제목", None, None, None),))
        headers = {"Content-Type": EXTERNAL_AI_XLSX, "Origin": "http://testserver.local"}
        assert client.post(BASE + "/metadata", content=workbook, headers=headers).status_code == 403
        headers["X-CSRF-Token"] = session["csrf_token"]
        preview = client.post(BASE + "/metadata", content=workbook, headers=headers)
        assert preview.status_code == 200, preview.text
        assert preview.json()["rows"][0]["metadata"]["filename"] == "45번.hwpx"
        headers.update(
            {
                "Content-Type": EXTERNAL_AI_ITEM_MEDIA,
                "Idempotency-Key": "external-ai-proxy-test-1234",
            }
        )
        payload = b"uninterpreted-typed-payload"
        assert client.post(BASE, content=payload, headers=headers).status_code == 202
        assert fake.transfers == [
            Transfer("metadata", workbook, None),
            Transfer("submit", payload, headers["Idempotency-Key"]),
        ]
