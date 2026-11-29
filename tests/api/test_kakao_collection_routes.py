"""Actual HTTP→protected API-peer socket, without browser or provider operations."""

import os
import threading
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

from eom_api.app import create_app
from eom_api.dependencies import get_authentication
from eom_api.services.catalog_application_client import CatalogApplicationClient
from eom_catalog_contracts.kakao_collection import KakaoCollectionStatus, KakaoCollectionStatusView
from eom_catalog_service.application_server import CatalogApplicationServer
from eom_catalog_service.kakao_periodic_window_service import PeriodicWindowStatus
from eom_catalog_service.kakao_scheduled_roster_recovery import RosterScheduleResumeReceipt
from eom_operator_identity import PermissionKey
from fastapi import Request
from fastapi.testclient import TestClient

from tests.api.helpers import disconnected_services
from tests.api.test_hwpx_endpoints import _authentication
from tests.unit.kakao_room_fixtures import BINDING_ID, KEY, NOW, ROOM_ID

ROOT = "/api/v1/kakao-archive/collections"
RUN = "kakaorun_" + "a" * 32
WINDOW = "sha256:" + "a" * 64
PROOF = "periodic-confirmation-key"


def test_http_collection_start_and_read_use_separate_api_peer_operations(tmp_path):
    owner = Mock()
    published = KakaoCollectionStatus(
        run_id=RUN,
        source_binding_id=BINDING_ID,
        state="QUEUED",
        resource_version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    owner.start_registered_room.return_value = published
    owner.get_status.return_value = published
    owner.get_status_view.return_value = KakaoCollectionStatusView(
        collection=published.model_copy(update={"state": "FAILED"}),
        failure_reason="KAKAO_LOGIN_REQUIRED",
    )
    directory = tmp_path / "collection-runtime"
    directory.mkdir()
    directory.chmod(0o750)
    server = CatalogApplicationServer(
        *(SimpleNamespace() for _ in range(5)),
        kakao_collections=owner,
        socket_path=directory / "manager.sock",
        allowed_uid=os.getuid(),
        expected_uid=os.getuid(),
        expected_gid=os.getgid(),
    )
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    services = disconnected_services()
    services.catalog_application = CatalogApplicationClient(
        server.socket_path,
        expected_uid=os.getuid(),
        expected_gid=os.getgid(),
    )
    services.audit = Mock()
    app = create_app(services)
    auth = replace(_authentication(admin=True), permissions=frozenset(PermissionKey))

    def authenticated(request: Request):
        request.state.request_context.authentication = auth
        return auth

    app.dependency_overrides[get_authentication] = authenticated
    body = dict(
        selection=dict(
            schema_version="kakao-capability-confirmation/1.0",
            source_binding_id=BINDING_ID,
            room_id=ROOM_ID,
            expected_binding_version=1,
        ),
        expected_policy_revision_id="kakaopolicyrev_" + "c" * 32,
    )
    headers = {"Idempotency-Key": KEY, "If-Match": '"v1"'}
    try:
        with TestClient(app, base_url="http://localhost") as client:
            assert (
                client.post(ROOT, json=body, headers=headers | {"If-Match": '"v2"'}).status_code
                == 412
            )
            assert (
                client.post(
                    ROOT, json=body | {"browser_url": "not accepted"}, headers=headers
                ).status_code
                == 422
            )
            owner.start_registered_room.assert_not_called()
            started = client.post(ROOT, json=body, headers=headers)
            assert started.status_code == 202, started.text
            assert started.headers["cache-control"] == "no-store"
            assert started.json()["data"]["run_id"] == RUN
            for _ in range(2):
                result = client.get(ROOT + "/" + RUN, params={"source_binding_id": BINDING_ID})
                assert result.status_code == 200 and result.json()["data"]["state"] == "QUEUED"
            owner.start_registered_room.assert_called_once()
            assert owner.get_status.call_count == 2
            result = client.get(
                ROOT + "/" + RUN,
                params={"source_binding_id": BINDING_ID, "include_failure_reason": "true"},
            )
            assert result.status_code == 200, result.text
            assert result.json()["data"]["failure_reason"] == "KAKAO_LOGIN_REQUIRED"
            assert result.json()["data"]["collection"]["state"] == "FAILED"
            owner.get_status_view.assert_called_once()
            disabled = client.get(
                ROOT + "/periodic/active", params={"source_binding_id": BINDING_ID}
            )
            assert disabled.status_code == 404
            assert disabled.json()["error_code"] == "KAKAO_ARCHIVE_PERIODIC_DISABLED"
            assert (
                client.get(
                    ROOT + "/periodic/roster-auth", params={"source_binding_id": BINDING_ID}
                ).json()["error_code"]
                == "KAKAO_ARCHIVE_PERIODIC_DISABLED"
            )
            auth = replace(auth, permissions=frozenset({PermissionKey.KAKAO_ARCHIVE_READ}))
            assert client.post(ROOT, json=body, headers=headers).status_code == 403
            owner.start_registered_room.assert_called_once()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        services.engine.dispose()


def test_periodic_http_replay_on_api_peer_with_current_actor(tmp_path):
    directory = tmp_path / "periodic-runtime"
    directory.mkdir(mode=0o750)
    periodic = Mock()
    paused = PeriodicWindowStatus(WINDOW, "AUTH_REQUIRED", 1, 3, 0, 6)
    reopened = replace(paused, state="OPEN", resource_version=7)
    periodic.get_active_window.side_effect = [paused, None]
    periodic.resume_after_manual_confirmation.return_value = reopened
    roster = Mock()
    roster.blocked_run.side_effect = [RUN, None]
    roster.resume_after_manual_confirmation.return_value = RosterScheduleResumeReceipt(
        BINDING_ID, RUN, NOW
    )
    intake = object()
    server = CatalogApplicationServer(
        *(SimpleNamespace() for _ in range(5)),
        kakao_periodic_windows=periodic,
        kakao_roster_recovery=roster,
        kakao_captures=SimpleNamespace(intake=intake),
        socket_path=directory / "manager.sock",
        allowed_uid=os.getuid(),
        expected_uid=os.getuid(),
        expected_gid=os.getgid(),
    )
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    services = disconnected_services()
    services.catalog_application = CatalogApplicationClient(
        server.socket_path, expected_uid=os.getuid(), expected_gid=os.getgid()
    )
    services.audit = Mock()
    app = create_app(services)
    auth = replace(_authentication(admin=True), permissions=frozenset(PermissionKey))

    def authenticated(request: Request):
        request.state.request_context.authentication = auth
        return auth

    app.dependency_overrides[get_authentication] = authenticated
    active, resume = ROOT + "/periodic/active", ROOT + "/periodic/resume"
    body = dict(
        schema_version="kakao-periodic-resume/1.0",
        source_binding_id=BINDING_ID,
        window_key=WINDOW,
        expected_window_version=6,
        confirmation_idempotency_key=PROOF,
    )
    headers = {"Idempotency-Key": PROOF, "If-Match": '"v6"'}
    params = {"source_binding_id": BINDING_ID}
    roster_path = ROOT + "/periodic/roster-auth"
    roster_body = dict(
        schema_version="kakao-roster-schedule-resume/1.0",
        source_binding_id=BINDING_ID,
        failed_roster_run_id=RUN,
        confirmation_idempotency_key=PROOF,
    )
    try:
        with TestClient(app, base_url="http://localhost") as client:
            result = client.get(active, params=params)
            assert result.status_code == 200, result.text
            assert result.headers["cache-control"] == "no-store"
            assert result.json()["data"]["window"]["state"] == "AUTH_REQUIRED"
            assert (
                client.post(resume, json=body, headers=headers | {"If-Match": '"v7"'}).status_code
                == 412
            )
            assert (
                client.post(
                    resume, json=body, headers=headers | {"Idempotency-Key": KEY}
                ).status_code
                == 422
            )
            assert (
                client.post(
                    resume, json=body | {"authenticated": True}, headers=headers
                ).status_code
                == 422
            )
            periodic.resume_after_manual_confirmation.assert_not_called()
            for _ in range(2):
                result = client.post(resume, json=body, headers=headers)
                assert result.status_code == 200, result.text
                assert result.json()["data"]["window"]["resource_version"] == 7
            actor, command = periodic.resume_after_manual_confirmation.call_args.args
            assert actor.operator_id == auth.operator.operator_id
            assert command.model_dump(mode="json") == body
            assert periodic.resume_after_manual_confirmation.call_args.kwargs == {"intake": intake}
            assert client.get(active, params=params).json()["data"]["window"] is None
            held = client.get(roster_path, params=params)
            assert held.status_code == 200 and held.headers["cache-control"] == "no-store"
            assert held.json()["data"]["failed_roster_run_id"] == RUN
            assert held.json()["data"]["accepted_at"] is None
            assert client.post(roster_path, json=roster_body).status_code == 400
            assert (
                client.post(
                    roster_path, json=roster_body | {"approval": "invented"}, headers=headers
                ).status_code
                == 422
            )
            roster.resume_after_manual_confirmation.assert_not_called()
            for _ in range(2):
                accepted = client.post(roster_path, json=roster_body, headers=headers)
                assert accepted.status_code == 200, accepted.text
                assert accepted.json()["data"]["accepted_at"]
                assert accepted.json()["data"]["failed_roster_run_id"] == RUN
            assert (
                roster.resume_after_manual_confirmation.call_args.args[1].model_dump(mode="json")
                == roster_body
            )
            assert (
                client.get(roster_path, params=params).json()["data"]["failed_roster_run_id"]
                is None
            )
            auth = replace(auth, permissions=frozenset({PermissionKey.KAKAO_ARCHIVE_COLLECT}))
            assert client.get(active, params=params).status_code == 403
            assert client.post(resume, json=body, headers=headers).status_code == 403
            assert periodic.resume_after_manual_confirmation.call_count == 2
            assert client.get(roster_path, params=params).status_code == 403
            assert client.post(roster_path, json=roster_body, headers=headers).status_code == 403
            assert roster.resume_after_manual_confirmation.call_count == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        services.engine.dispose()
