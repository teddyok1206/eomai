"""Authenticated HTTP and API-peer socket verification, not provider login."""

import json
import os
import socket
import threading
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from eom_api.app import create_app
from eom_api.dependencies import get_authentication
from eom_api.services.catalog_application_client import (
    CatalogApplicationClient,
    CatalogApplicationClientError,
)
from eom_catalog_contracts.kakao_manual import KakaoManualEnd, KakaoManualMutation, KakaoManualRenew
from eom_catalog_contracts.kakao_manual_rpc import KakaoManualWindowAttached
from eom_catalog_contracts.kakao_manual_window import KakaoManualWindowStatus
from eom_catalog_service.application_server import CatalogApplicationServer
from eom_catalog_service.kakao_manual_dispatch import KakaoManualApplication
from eom_kakao_archive_contracts.supervised_view import KakaoSupervisedView, ReadSupervisedRoom
from eom_operator_identity import ActorContext, ActorSource, ActorType, PermissionKey
from fastapi import Request
from fastapi.testclient import TestClient

from tests.api.helpers import disconnected_services
from tests.api.test_hwpx_endpoints import OPERATOR_ID, _authentication
from tests.unit.kakao_manual_fixtures import BINDING, KEY, LEASE, NOW, WINDOW, session, start
from tests.unit.test_kakao_supervised_room import OP, ROOM

ROOT = "/api/v1/kakao-archive/manual-sessions"


@pytest.fixture
def manual_client():
    services = disconnected_services()
    catalog = SimpleNamespace(
        start_kakao_manual=Mock(return_value=KakaoManualMutation(session=session(), replayed=True)),
        read_kakao_manual=Mock(return_value=session()),
        authorize_kakao_manual=Mock(return_value=session("ACTIVE", 3, 1)),
        command_kakao_manual=Mock(),
        kakao_supervised_room=Mock(),
        kakao_manual_window=Mock(),
    )
    services.catalog_application, services.audit = catalog, Mock()
    app = create_app(services)
    state = SimpleNamespace(
        authentication=replace(_authentication(admin=True), permissions=frozenset(PermissionKey))
    )

    def authenticated(request: Request):
        request.state.request_context.authentication = state.authentication
        return state.authentication

    app.dependency_overrides[get_authentication] = authenticated
    with TestClient(app, base_url="http://localhost") as client:
        yield client, catalog, state
    services.engine.dispose()


def test_start_is_accepted_not_ready_and_get_is_read_only(manual_client):
    client, catalog, _ = manual_client
    response = client.post(
        ROOT, json=start().model_dump(mode="json"), headers={"Idempotency-Key": KEY}
    )
    assert response.status_code == 202, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["etag"] == '"v1"'
    assert response.json()["data"]["session"]["ready"] is False
    assert catalog.start_kakao_manual.call_args.kwargs["actor"].operator_id == OPERATOR_ID
    catalog.start_kakao_manual.reset_mock()
    for _ in range(2):
        read = client.get(ROOT + "/" + LEASE)
        assert read.status_code == 200 and read.json()["data"]["phase"] == "PREPARING"
    catalog.start_kakao_manual.assert_not_called()
    catalog.command_kakao_manual.assert_not_called()


@pytest.mark.parametrize(
    "admin,permissions", [(False, frozenset(PermissionKey)), (True, frozenset())]
)
def test_remote_operations_require_actual_admin_and_permission(manual_client, admin, permissions):
    client, catalog, state = manual_client
    state.authentication = replace(_authentication(admin=admin), permissions=permissions)
    assert client.get(ROOT + "/" + LEASE).status_code == 403
    assert (
        client.post(
            ROOT, json=start().model_dump(mode="json"), headers={"Idempotency-Key": KEY}
        ).status_code
        == 403
    )
    catalog.start_kakao_manual.assert_not_called()
    catalog.read_kakao_manual.assert_not_called()
    assert client.get(ROOT + "/" + LEASE + "/authorize").status_code == 403
    catalog.authorize_kakao_manual.assert_not_called()


def test_proxy_admission_is_empty_204_and_does_not_start_or_renew(manual_client):
    client, catalog, _ = manual_client
    for _ in range(2):
        response = client.get(ROOT + "/" + LEASE + "/authorize")
        assert response.status_code == 204 and response.content == b""
        assert response.headers["cache-control"] == "no-store"
    actor = catalog.authorize_kakao_manual.call_args.kwargs["actor"]
    assert actor.operator_id == OPERATOR_ID
    assert actor.session_id is not None
    catalog.start_kakao_manual.assert_not_called()
    catalog.command_kakao_manual.assert_not_called()
    catalog.read_kakao_manual.assert_not_called()


def test_window_read_attach_and_end_use_exact_id_and_only_current_http_authority(manual_client):
    client, catalog, state = manual_client
    window = ROOT + "/window"
    fixed = {"source_binding_id": BINDING, "window_run_id": WINDOW}
    body = {**fixed, "schema_version": "kakao-manual-window-command/1.0"}
    catalog.kakao_manual_window.return_value = KakaoManualWindowStatus(
        **fixed, resource_version=2, phase="OPEN", viewer_state="DETACHED"
    )
    status = client.get(window, params={"source_binding_id": BINDING})
    assert status.status_code == 200 and status.headers["cache-control"] == "no-store"
    assert status.json()["data"]["session"] is None
    assert client.get(window, params={**fixed, "window_run_id": "bad"}).status_code == 422
    catalog.kakao_manual_window.return_value = KakaoManualWindowAttached(
        window_run_id=WINDOW, mutation=KakaoManualMutation(session=session(), replayed=False)
    )
    response = client.post(
        window + "/attach", json=body | {"action": "ATTACH"}, headers={"Idempotency-Key": KEY}
    )
    assert response.status_code == 202, response.text
    assert catalog.kakao_manual_window.call_args.kwargs["actor"].operator_id == OPERATOR_ID
    assert catalog.kakao_manual_window.call_args.kwargs["idempotency_key"] == KEY
    command = body | {"action": "END", "expected_resource_version": 2}
    catalog.kakao_manual_window.return_value = KakaoManualWindowStatus(
        **fixed, resource_version=3, phase="CLOSING"
    )
    assert client.post(window + "/end", json=command).status_code == 412
    assert (
        client.post(window + "/end", json=command, headers={"If-Match": '"v2"'}).status_code == 202
    )
    state.authentication = replace(
        _authentication(admin=False), permissions=frozenset(PermissionKey)
    )
    assert client.get(window, params=fixed).status_code == 403
    catalog.start_kakao_manual.assert_not_called()


def test_supervised_endpoint_uses_current_actor_and_cannot_take_arbitrary_controls(manual_client):
    client, catalog, state = manual_client
    path = ROOT + "/" + LEASE + "/room-read"
    body = {"action": "START", "room_id": ROOM, "expected_binding_version": 1}
    headers = {"Idempotency-Key": KEY}
    catalog.kakao_supervised_room.return_value = KakaoSupervisedView(
        lease_id=LEASE,
        room_id=ROOM,
        operation_id=OP,
        state="ACTIVE",
    )
    assert client.post(path, headers=headers, json=body | {"selector": "#write"}).status_code == 422
    assert client.post(path, headers=headers, json=body | {"action": "SEND"}).status_code == 422
    catalog.kakao_supervised_room.assert_not_called()
    received = client.post(path, headers=headers, json=body)
    assert received.status_code == 200 and received.json()["data"]["operation_id"] == OP
    assert received.headers["cache-control"] == "no-store"
    assert catalog.kakao_supervised_room.call_args.kwargs["actor"].operator_id == OPERATOR_ID
    assert catalog.kakao_supervised_room.call_args.kwargs["idempotency_key"] == KEY
    for _ in range(2):
        assert client.get(path, params={"room_id": ROOM, "operation_id": OP}).status_code == 200
        assert catalog.kakao_supervised_room.call_args.args[1] == ReadSupervisedRoom(
            room_id=ROOM, operation_id=OP
        )
        assert catalog.kakao_supervised_room.call_args.kwargs["idempotency_key"] is None
    assert (
        client.post(
            path, headers=headers, json={"action": "STOP", "room_id": ROOM, "operation_id": OP}
        ).status_code
        == 200
    )
    assert catalog.kakao_supervised_room.call_args.args[1].action == "STOP"
    catalog.start_kakao_manual.assert_not_called()
    catalog.command_kakao_manual.assert_not_called()
    state.authentication = replace(
        _authentication(admin=False), permissions=frozenset(PermissionKey)
    )
    assert client.get(path, params={"room_id": ROOM}).status_code == 403


@pytest.mark.parametrize(
    "code,status",
    [
        ("KAKAO_ARCHIVE_PERMISSION_DENIED", 403),
        ("KAKAO_ARCHIVE_RESOURCE_NOT_FOUND", 404),
        ("KAKAO_ARCHIVE_REMOTE_LEASE_EXPIRED", 409),
        ("KAKAO_ARCHIVE_REMOTE_RUNTIME_UNAVAILABLE", 503),
        ("KAKAO_ARCHIVE_REMOTE_OBSERVATION_MISMATCH", 503),
        ("CATALOG_APPLICATION_INTERNAL_ERROR", 503),
    ],
)
def test_proxy_admission_failure_never_returns_success(manual_client, code, status):
    client, catalog, _ = manual_client
    catalog.authorize_kakao_manual.side_effect = CatalogApplicationClientError(
        code, "private runtime details must not be exposed"
    )
    response = client.get(ROOT + "/" + LEASE + "/authorize")
    assert response.status_code == status
    assert "private runtime details" not in response.text


def test_end_uses_resource_etag_renew_uses_grant_revision(manual_client):
    client, catalog, _ = manual_client
    path = ROOT + "/" + LEASE + "/commands"
    end = KakaoManualEnd(expected_resource_version=3).model_dump(mode="json")
    for tag in (None, '"v2"', 'W/"v3"'):
        headers = {"Idempotency-Key": KEY, **({"If-Match": tag} if tag else {})}
        assert client.post(path, json=end, headers=headers).status_code == 412
    catalog.command_kakao_manual.assert_not_called()
    catalog.command_kakao_manual.return_value = KakaoManualMutation(
        session=session("STOPPING", 4, 1), replayed=True
    )
    response = client.post(path, json=end, headers={"Idempotency-Key": KEY, "If-Match": '"v3"'})
    assert response.status_code == 200 and response.headers["etag"] == '"v4"'
    catalog.command_kakao_manual.return_value = KakaoManualMutation(
        session=session("ACTIVE", 4, 2), replayed=True
    )
    response = client.post(
        path,
        json=KakaoManualRenew(expected_grant_revision=1).model_dump(mode="json"),
        headers={"Idempotency-Key": KEY},
    )
    assert response.status_code == 200 and response.json()["data"]["session"]["grant_revision"] == 2


@pytest.mark.parametrize("field", ["actor_id", "profile_id", "fence_epoch", "upstream", "duration"])
def test_browser_cannot_claim_identity_runtime_or_longer_lifetime(manual_client, field):
    client, catalog, _ = manual_client
    response = client.post(
        ROOT,
        json={**start().model_dump(mode="json"), field: "untrusted"},
        headers={"Idempotency-Key": KEY},
    )
    assert response.status_code == 422
    catalog.start_kakao_manual.assert_not_called()


@contextmanager
def manual_socket(tmp_path, *, api_peer=True, supervised=None):
    directory = tmp_path / "manual-runtime"
    directory.mkdir(mode=0o750)
    owner = Mock()
    owner.get_session.return_value = session()
    owner.authorize_session.return_value = session("ACTIVE", 3, 1)
    owner.start_session.return_value = KakaoManualMutation(session=session(), replayed=True)
    application = KakaoManualApplication(owner, Mock(), Mock(), supervised=supervised)
    server = CatalogApplicationServer(
        *(SimpleNamespace() for _ in range(5)),
        kakao_manual=application,
        socket_path=directory / "manager.sock",
        allowed_uid=os.getuid() if api_peer else os.getuid() + 100000,
        chat_owner_uid=os.getuid() + 200000 if api_peer else os.getuid(),
        expected_uid=os.getuid(),
        expected_gid=os.getgid(),
    )
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield server, owner
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive()


def test_same_api_request_reaches_same_intent_and_read_does_not_start(tmp_path):
    actor = ActorContext(
        actor_type=ActorType.OPERATOR,
        operator_id=OPERATOR_ID,
        session_id="apisession_" + "6" * 32,
        request_id="webreq_manual_socket",
        authentication_time=NOW,
        permissions=frozenset(),
        source=ActorSource.APPLICATION_API,
    )
    with manual_socket(tmp_path) as (server, owner):
        client = CatalogApplicationClient(
            server.socket_path, expected_uid=os.getuid(), expected_gid=os.getgid()
        )
        for _ in range(2):
            assert client.start_kakao_manual(start(), actor=actor, idempotency_key=KEY).replayed
        assert owner.start_session.call_args_list[0] == owner.start_session.call_args_list[1]
        count = owner.start_session.call_count
        assert client.read_kakao_manual(LEASE, actor=actor) == session()
        assert client.authorize_kakao_manual(LEASE, actor=actor) == session("ACTIVE", 3, 1)
        assert owner.authorize_session.call_args.args[0].session_id == actor.session_id
        assert owner.start_session.call_count == count


@pytest.mark.parametrize(
    "operation",
    [
        "START_KAKAO_MANUAL",
        "COMMAND_KAKAO_MANUAL",
        "READ_KAKAO_MANUAL",
        "AUTHORIZE_KAKAO_MANUAL",
        "KAKAO_SUPERVISED_ROOM",
    ],
)
def test_chat_peer_cannot_control_remote_browser(tmp_path, operation):
    with manual_socket(tmp_path, api_peer=False) as (server, owner):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(3)
            connection.connect(str(server.socket_path))
            connection.sendall(json.dumps({"operation": operation}).encode() + b"\n")
            assert connection.recv(1024) == b""
        assert not owner.mock_calls


def test_supervised_socket_reads_scope_without_forging_actor_or_starting(tmp_path):
    actor = ActorContext(
        actor_type=ActorType.OPERATOR,
        operator_id=OPERATOR_ID,
        session_id="apisession_" + "6" * 32,
        request_id="webreq_supervised_fixture",
        authentication_time=NOW,
        permissions=frozenset(),
        source=ActorSource.APPLICATION_API,
    )
    view = KakaoSupervisedView(lease_id=LEASE, room_id=ROOM, operation_id=OP, state="ACTIVE")
    read = ReadSupervisedRoom(room_id=ROOM, operation_id=OP)
    supervised = SimpleNamespace(execute=Mock(return_value=view))
    with manual_socket(tmp_path, supervised=supervised) as (server, owner):
        client = CatalogApplicationClient(
            server.socket_path, expected_uid=os.getuid(), expected_gid=os.getgid()
        )
        assert client.kakao_supervised_room(LEASE, read, actor=actor, idempotency_key=None) == view
        assert supervised.execute.call_args.args == (actor, LEASE, read)
        owner.start_session.assert_not_called()
        supervised.execute.return_value = view.model_copy(
            update={"operation_id": "kakaosupervised_" + "d" * 32}
        )
        with pytest.raises(CatalogApplicationClientError, match="Supervised room request failed"):
            client.kakao_supervised_room(LEASE, read, actor=actor, idempotency_key=None)
