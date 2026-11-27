"""Closed packet/PDF messages, exact result correlation and bounded wake-up ownership."""

import io
import json
import threading
from importlib.resources import files
from pathlib import Path
from unittest.mock import Mock

import pytest
from eom_catalog_contracts.kakao_delivery_rpc import (
    CreateKakaoExportRequest,
    KakaoPacketStudent,
    KakaoPacketView,
    ListKakaoExportsRequest,
    ListKakaoPacketsRequest,
    ReadKakaoExportPdfRequest,
    ReadKakaoExportRequest,
    ReadKakaoPacketRequest,
    SaveKakaoPacketRequest,
    parse_kakao_delivery_reply,
    parse_kakao_delivery_request,
)
from eom_catalog_contracts.kakao_export_store import KakaoExportMutation, KakaoExportPage
from eom_catalog_contracts.kakao_packet_store import KakaoPacketMutation, KakaoPacketPage
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_delivery_dispatch import dispatch_kakao_delivery
from eom_catalog_service.kakao_pdf_coordinator import KakaoPdfCoordinator
from eom_catalog_service.kakao_pdf_delivery import KakaoPdfDelivery
from eom_catalog_service.kakao_pdf_wakeup import KakaoPdfWakeup, KakaoPdfWakeupStore
from eom_identifiers import sha256_bytes
from eom_operator_identity import ActorContext
from pydantic import ValidationError

from tests.unit.test_kakao_export_store_contracts import export_request, pending_export
from tests.unit.test_kakao_packet_store_contracts import create_packet, stored_packet
from tests.unit.test_kakao_question_editing import packet, question
from tests.unit.test_kakao_question_rpc import IDENTITY


def packet_view():
    return KakaoPacketView(
        packet=stored_packet(),
        questions=create_packet().questions,
        students=(
            KakaoPacketStudent(
                student_id="kakaostudent_" + "1" * 32,
                student_display_revision_id="kakaostudentrev_" + "1" * 32,
                display_name="학생",
                question_count=1,
            ),
        ),
    )


def test_feature_disabled_composition_imports_without_renderer_identity():
    from eom_catalog_service.kakao_delivery_composition import build_kakao_delivery_application

    composition = build_kakao_delivery_application(Mock(), Mock(), {})
    assert composition.coordinator is None
    with pytest.raises(KakaoArchiveError, match="PDF_RUNTIME_UNAVAILABLE"):
        composition.application.export_owner()


def case(name):
    packet, export = stored_packet(), pending_export()
    if name == "save":
        return SaveKakaoPacketRequest(
            **IDENTITY, command=create_packet(), idempotency_key="delivery-fixture-0001"
        ), KakaoPacketMutation(packet=packet, replayed=True)
    if name == "read-packet":
        return ReadKakaoPacketRequest(
            **IDENTITY,
            source_binding_id=packet.source_binding_id,
            packet_id=packet.packet_id,
            packet_revision_id=packet.packet_revision_id,
        ), packet_view()
    if name == "list-packets":
        return ListKakaoPacketsRequest(
            **IDENTITY, source_binding_id=packet.source_binding_id
        ), KakaoPacketPage(items=(packet,), next_cursor=None)
    if name == "create-export":
        return CreateKakaoExportRequest(
            **IDENTITY, command=export_request(), idempotency_key="delivery-fixture-0001"
        ), KakaoExportMutation(export=export, replayed=True)
    if name == "read-export":
        return ReadKakaoExportRequest(
            **IDENTITY, source_binding_id=export.source_binding_id, export_id=export.export_id
        ), export
    if name == "list-exports":
        return ListKakaoExportsRequest(
            **IDENTITY, source_binding_id=export.source_binding_id
        ), KakaoExportPage(items=(export,), next_cursor=None)
    return ReadKakaoExportPdfRequest(
        **IDENTITY,
        source_binding_id=export.source_binding_id,
        export_id=export.export_id,
        export_revision_id="kakaoexportrev_" + "1" * 32,
    ), None


def owner(name, result):
    application = Mock()
    method = {
        "save": application.packets.save_packet,
        "read-packet": application.read_packet,
        "list-packets": application.packets.list_packets,
        "create-export": application.request_export,
        "read-export": application.export_owner.return_value.get_export,
        "list-exports": application.export_owner.return_value.list_exports,
        "pdf": application.export_owner.return_value.open_pdf,
    }[name]
    method.return_value = result
    return application, method


@pytest.mark.parametrize(
    "name", ["save", "read-packet", "list-packets", "create-export", "read-export", "list-exports"]
)
def test_dispatch_uses_existing_owner_with_no_claimed_authority(name):
    request, result = case(name)
    application, method = owner(name, result)
    out = io.BytesIO()
    payload = request.model_dump(mode="json")
    assert parse_kakao_delivery_request(payload) == request
    dispatch_kakao_delivery(application, payload, out)
    reply = parse_kakao_delivery_reply(json.loads(out.getvalue()))
    assert reply.status == "OK" and reply.result == result
    actor = method.call_args.args[0]
    assert actor.operator_id == IDENTITY["actor_id"] and not actor.permissions


@pytest.mark.parametrize(
    "field,value",
    [("roles", ["ADMIN"]), ("font_path", "/private/font"), ("profile", {}), ("worker_uid", 0)],
)
def test_browser_cannot_supply_runtime_or_role_grants(field, value):
    request, _ = case("create-export")
    app = Mock()
    out = io.BytesIO()
    dispatch_kakao_delivery(app, {**request.model_dump(mode="json"), field: value}, out)
    assert json.loads(out.getvalue())["error_code"] == "KAKAO_ARCHIVE_REQUEST_INVALID"
    assert not app.mock_calls


@pytest.mark.parametrize(
    "name", ["read-packet", "read-export", "list-packets", "list-exports", "save", "create-export"]
)
def test_valid_but_unrelated_result_never_reaches_caller(name):
    request, result = case(name)
    if name == "read-packet":
        result = result.model_copy(
            update={
                "packet": result.packet.model_copy(
                    update={"packet_revision_id": "kakaopacketrev_" + "9" * 32}
                )
            }
        )
    elif name == "read-export":
        result = result.model_copy(update={"export_id": "kakaoexport_" + "9" * 32})
    elif name == "save":
        result = result.model_copy(
            update={"packet": result.packet.model_copy(update={"title": "other"})}
        )
    elif name == "create-export":
        result = result.model_copy(
            update={
                "export": result.export.model_copy(
                    update={"student_id": "kakaostudent_" + "9" * 32}
                )
            }
        )
    else:
        result = result.model_copy(
            update={
                "items": tuple(
                    row.model_copy(update={"source_binding_id": "kakaobinding_" + "9" * 32})
                    for row in result.items
                )
            }
        )
    app, _ = owner(name, result)
    out = io.BytesIO()
    dispatch_kakao_delivery(app, request.model_dump(mode="json"), out)
    assert json.loads(out.getvalue())["error_code"] == "KAKAO_ARCHIVE_RESULT_INVALID"


def test_pdf_is_streamed_only_after_correlated_descriptor_and_always_closed():
    request, _ = case("pdf")
    raw = b"%PDF-synthetic"
    stream = io.BytesIO(raw)
    member = Mock(content_length=len(raw), sha256=sha256_bytes(raw), stream=stream)
    member.iter_chunks.return_value = iter((raw,))
    app, _ = owner("pdf", member)
    out = io.BytesIO()
    dispatch_kakao_delivery(app, request.model_dump(mode="json"), out)
    header, data = out.getvalue().split(b"\n", 1)
    result = parse_kakao_delivery_reply(json.loads(header))
    assert result.status == "OK" and result.result.export_revision_id == request.export_revision_id
    assert data == raw and stream.closed
    member.stream = io.BytesIO(raw)
    broken = Mock()
    broken.write.side_effect = BrokenPipeError()
    with pytest.raises(BrokenPipeError):
        dispatch_kakao_delivery(app, request.model_dump(mode="json"), broken)
    assert member.stream.closed


def test_unknown_error_has_no_private_content():
    request, result = case("save")
    app, method = owner("save", result)
    method.side_effect = RuntimeError("private student and message")
    out = io.BytesIO()
    dispatch_kakao_delivery(app, request.model_dump(mode="json"), out)
    assert b"private student" not in out.getvalue()
    assert json.loads(out.getvalue())["error_code"] == "CATALOG_APPLICATION_INTERNAL_ERROR"


def test_root_domain_refusal_is_preserved_without_validation_input():
    with pytest.raises(ValidationError) as caught:
        packet((question(),), mode="FINAL")
    request, result = case("save")
    app, method = owner("save", result)
    method.side_effect = caught.value
    out = io.BytesIO()
    dispatch_kakao_delivery(app, request.model_dump(mode="json"), out)
    assert json.loads(out.getvalue())["error_code"] == "KAKAO_ARCHIVE_FINAL_BLOCKED"
    assert b"input_value" not in out.getvalue()


def _accepted_actor():
    return ActorContext.model_validate(
        dict(
            actor_type="OPERATOR",
            source="APPLICATION_API",
            operator_id=IDENTITY["actor_id"],
            session_id=IDENTITY["session_id"],
            request_id=IDENTITY["request_id"],
            authentication_time=IDENTITY["authentication_time"],
            permissions=[],
        )
    )


def test_coordinator_bounds_deduplicates_and_never_overlaps_execution(tmp_path):
    root = tmp_path / "inputs"
    root.mkdir(mode=0o700)
    delivery = Mock(spec=KakaoPdfDelivery, input_root=root)
    queued = KakaoPdfCoordinator(delivery, capacity=1)
    actor, export = _accepted_actor(), pending_export()
    queued.submit(actor, export.source_binding_id, export.export_id)
    queued.submit(actor, export.source_binding_id, export.export_id)
    with pytest.raises(KakaoArchiveError, match="CAPACITY_BUSY"):
        queued.submit(actor, export.source_binding_id, "kakaoexport_" + "9" * 32)
    entered, release = threading.Event(), threading.Event()

    def run(*_args):
        entered.set()
        assert release.wait(timeout=5)
        return Mock(state="FAILED")

    delivery.run.side_effect = run
    worker = threading.Thread(target=queued.advance_once)
    worker.start()
    assert entered.wait(timeout=5)
    try:
        assert queued.advance_once() == "WAITING"
        queued.submit(actor, export.source_binding_id, export.export_id)
    finally:
        release.set()
        worker.join(timeout=5)
    assert not worker.is_alive() and delivery.run.call_count == 1
    assert queued.advance_once() == "IDLE"
    assert KakaoPdfWakeupStore(root).load() == ()


def test_restart_restores_only_the_same_authorized_export(tmp_path):
    root = tmp_path / "inputs"
    root.mkdir(mode=0o700)
    delivery = Mock(spec=KakaoPdfDelivery, input_root=root)
    actor, export = _accepted_actor(), pending_export()
    KakaoPdfCoordinator(delivery).submit(actor, export.source_binding_id, export.export_id)
    delivery.run.return_value = Mock(state="COMPLETED")
    started_again = KakaoPdfCoordinator(delivery)
    assert started_again.advance_once() == "COMPLETED"
    delivery.run.assert_called_once_with(actor, export.source_binding_id, export.export_id)
    assert KakaoPdfCoordinator(delivery).advance_once() == "IDLE"


def test_revocation_and_undecided_attempts_never_reassign_identity(tmp_path, monkeypatch):
    from eom_catalog_service import kakao_pdf_coordinator

    root = tmp_path / "inputs"
    root.mkdir(mode=0o700)
    delivery = Mock(spec=KakaoPdfDelivery, input_root=root)
    actor, export = _accepted_actor(), pending_export()
    other = "kakaoexport_" + "9" * 32
    coordinator = KakaoPdfCoordinator(delivery)
    coordinator.submit(actor, export.source_binding_id, export.export_id)
    coordinator.submit(actor, export.source_binding_id, other)
    clock = [100.0]
    monkeypatch.setattr(kakao_pdf_coordinator, "monotonic", lambda: clock[0])
    delivery.run.side_effect = [
        OSError("synthetic interruption"),
        Mock(state="COMPLETED"),
        KakaoArchiveError("KAKAO_ARCHIVE_PERMISSION_DENIED"),
    ]
    assert coordinator.advance_once() == "ERROR"
    assert coordinator.advance_once() == "COMPLETED"
    assert coordinator.advance_once() == "IDLE"
    assert tuple(value.export_id for value in KakaoPdfWakeupStore(root).load()) == (
        export.export_id,
    )
    clock[0] += 31
    assert coordinator.advance_once() == "ERROR"
    assert [call.args for call in delivery.run.call_args_list] == [
        (actor, export.source_binding_id, export.export_id),
        (actor, export.source_binding_id, other),
        (actor, export.source_binding_id, export.export_id),
    ]
    assert KakaoPdfWakeupStore(root).load() == ()


def test_local_wakeup_contract_is_canonical_and_accepts_no_token_or_foreign_scope(tmp_path):
    resource = files("eom_kakao_archive_contracts").joinpath(
        "schemas/local-pdf-wakeup-v1.schema.json"
    )
    canonical = (
        Path(__file__).resolve().parents[2]
        / "schemas/kakao-archive/local-pdf-wakeup-v1.schema.json"
    )
    assert canonical.read_bytes() == resource.read_bytes()
    root = tmp_path / "inputs"
    root.mkdir(mode=0o700)
    store = KakaoPdfWakeupStore(root)
    actor, export = _accepted_actor(), pending_export()
    wakeup = KakaoPdfWakeup.accepted(actor, export.source_binding_id, export.export_id)
    assert KakaoPdfWakeup.decode(wakeup.encode()) == wakeup
    with pytest.raises(ValueError):
        KakaoPdfWakeup.decode(
            json.dumps(wakeup.model_dump(mode="json") | {"token": "fixture"}).encode()
        )
    with pytest.raises(KakaoArchiveError, match="PERMISSION_DENIED"):
        KakaoPdfWakeup.accepted(
            actor.model_copy(update={"session_id": None}),
            export.source_binding_id,
            export.export_id,
        )
    store.save(wakeup)
    assert store.load() == (wakeup,)
