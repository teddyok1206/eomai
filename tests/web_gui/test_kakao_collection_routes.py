"""Studio cookie and CSRF boundary plus exact downstream identity checks."""

import json

import httpx
import pytest
from eom_web_gui.gateways import GatewayError
from eom_web_gui.kakao_collection_contracts import (
    PeriodicResume,
    PeriodicWindowView,
    RoomCollectionStart,
    RoomCollectionStatus,
    RoomCollectionStatusView,
    RosterAuthHoldView,
    RosterScheduleResume,
)

from tests.unit.kakao_room_fixtures import BINDING_ID, KEY, ROOM_ID
from tests.web_gui.helpers import FakeGateway, login, make_client
from tests.web_gui.test_gateway import _session, _single
from tests.web_gui.test_kakao_archive_routes import http_gateway

ROOT = "/studio/api/v1/kakao-archive/collections"
RUN = "kakaorun_" + "a" * 32
BODY = dict(
    selection=dict(
        schema_version="kakao-capability-confirmation/1.0",
        source_binding_id=BINDING_ID,
        room_id=ROOM_ID,
        expected_binding_version=1,
    ),
    expected_policy_revision_id="kakaopolicyrev_" + "d" * 32,
)
VALUE = dict(
    schema_version="kakao-collection-status/1.0",
    run_id=RUN,
    source_binding_id=BINDING_ID,
    state="QUEUED",
    resource_version=1,
    created_at="2026-11-18T01:02:03Z",
    updated_at="2026-11-18T01:02:03Z",
)
VIEW = dict(
    schema_version="kakao-collection-status-view/1.0",
    collection=VALUE | {"state": "FAILED"},
    failure_reason="KAKAO_LOGIN_REQUIRED",
)
WINDOW = dict(
    window_key="sha256:" + "1" * 64,
    state="AUTH_REQUIRED",
    room_count=3,
    next_ordinal=1,
    unresolved_rooms=0,
    resource_version=8,
)
PERIODIC = dict(
    schema_version="kakao-periodic-window-view/1.0", source_binding_id=BINDING_ID, window=WINDOW
)
RECOVERY = dict(
    schema_version="kakao-periodic-resume/1.0",
    source_binding_id=BINDING_ID,
    window_key=WINDOW["window_key"],
    expected_window_version=8,
    confirmation_idempotency_key="actual-confirmation-key",
)
RECOVERED = PERIODIC | {"window": WINDOW | {"state": "OPEN", "resource_version": 9}}
ROSTER_BODY = dict(
    schema_version="kakao-roster-schedule-resume/1.0",
    source_binding_id=BINDING_ID,
    failed_roster_run_id=RUN,
    confirmation_idempotency_key="confirmed-roster-proof",
)
ROSTER_HOLD = dict(
    schema_version="kakao-roster-auth-hold-view/1.0",
    source_binding_id=BINDING_ID,
    failed_roster_run_id=RUN,
    accepted_at=None,
)
ROSTER_RESUMED = ROSTER_HOLD | {"accepted_at": "2026-11-29T03:05:10Z"}


class CollectionGateway(FakeGateway):
    def __init__(self, *, roles):
        super().__init__(roles=roles)
        self.calls = []

    async def kakao_collection_start(self, session, value, idempotency_key, if_match):
        self.calls.append(("start", value, idempotency_key, if_match))
        return RoomCollectionStatus.model_validate(VALUE)

    async def kakao_collection_status(
        self, session, binding, run_id, *, include_failure_reason=False
    ):
        if include_failure_reason:
            self.calls.append(("get-view", binding, run_id))
            return RoomCollectionStatusView.model_validate(VIEW)
        self.calls.append(("get", binding, run_id))
        return RoomCollectionStatus.model_validate(VALUE)

    async def kakao_periodic_window(self, session, binding):
        self.calls.append(("window", binding))
        return PeriodicWindowView.model_validate(PERIODIC)

    async def kakao_periodic_resume(self, session, command, if_match):
        self.calls.append(("resume", command, if_match))
        return PeriodicWindowView.model_validate(RECOVERED)

    async def kakao_roster_auth_hold(self, session, binding):
        self.calls.append(("roster-hold", binding))
        return RosterAuthHoldView.model_validate(ROSTER_HOLD)

    async def kakao_roster_schedule_resume(self, session, body):
        self.calls.append(("roster-resume", body))
        return RosterAuthHoldView.model_validate(ROSTER_RESUMED)


@pytest.mark.parametrize("roles, expected", [(["ADMIN"], 202), (["VIEWER"], 403)])
def test_studio_collection_post_requires_admin_cookie_csrf_and_original_pins(roles, expected):
    gateway = CollectionGateway(roles=roles)
    client, _ = make_client(gateway=gateway)
    with client:
        assert (
            client.get(ROOT + "/" + RUN, params={"source_binding_id": BINDING_ID}).status_code
            == 401
        )
        session = login(client)
        headers = {"Idempotency-Key": KEY, "If-Match": '"v1"'}
        assert client.post(ROOT, json=BODY, headers=headers).status_code == 403
        assert not gateway.calls
        headers["X-CSRF-Token"] = session["csrf_token"]
        sent = client.post(ROOT, json=BODY, headers=headers)
        assert sent.status_code == expected, sent.text
        if expected == 202:
            assert sent.headers["cache-control"] == "no-store"
            assert sent.json()["run_id"] == RUN
            assert gateway.calls == [
                ("start", RoomCollectionStart.model_validate(BODY), KEY, '"v1"')
            ]
        read = client.get(ROOT + "/" + RUN, params={"source_binding_id": BINDING_ID})
        assert read.status_code == 200 and read.headers["cache-control"] == "no-store"
        assert gateway.calls[-1] == ("get", BINDING_ID, RUN)
        view = client.get(
            ROOT + "/" + RUN,
            params={"source_binding_id": BINDING_ID, "include_failure_reason": "true"},
        )
        assert view.status_code == 200 and view.json() == VIEW
        assert gateway.calls[-1] == ("get-view", BINDING_ID, RUN)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.parametrize("roles, expected", [(["ADMIN"], 200), (["VIEWER"], 403)])
def test_periodic_studio_admin_only_with_csrf_on_explicit_resume(roles, expected):
    gateway = CollectionGateway(roles=roles)
    client, _ = make_client(gateway=gateway)
    with client:
        params = {"source_binding_id": BINDING_ID}
        assert client.get(ROOT + "/periodic/active", params=params).status_code == 401
        session = login(client)
        active = client.get(ROOT + "/periodic/active", params=params)
        assert active.status_code == expected
        if expected == 200:
            assert active.json() == PERIODIC
            assert active.headers["cache-control"] == "no-store"
        headers = {"If-Match": '"v8"'}
        assert (
            client.post(ROOT + "/periodic/resume", json=RECOVERY, headers=headers).status_code
            == 403
        )
        headers["X-CSRF-Token"] = session["csrf_token"]
        result = client.post(ROOT + "/periodic/resume", json=RECOVERY, headers=headers)
        assert result.status_code == expected, result.text
        if expected == 200:
            assert result.json() == RECOVERED
            assert result.headers["cache-control"] == "no-store"
            assert gateway.calls == [
                ("window", BINDING_ID),
                ("resume", PeriodicResume.model_validate(RECOVERY), '"v8"'),
            ]
        else:
            assert not gateway.calls

        roster_path = ROOT + "/periodic/roster-auth"
        assert client.get(roster_path, params=params).status_code == expected
        assert client.post(roster_path, json=ROSTER_BODY).status_code == 403
        resumed = client.post(
            roster_path, json=ROSTER_BODY, headers={"X-CSRF-Token": session["csrf_token"]}
        )
        assert resumed.status_code == expected
        if expected == 200:
            assert resumed.json() == ROSTER_RESUMED
            assert gateway.calls[-2:] == [
                ("roster-hold", BINDING_ID),
                ("roster-resume", RosterScheduleResume.model_validate(ROSTER_BODY)),
            ]
        else:
            assert not gateway.calls


@pytest.mark.anyio
async def test_periodic_gateway_forwards_pins_and_rejects_another_window():
    replies = iter((RECOVERED, RECOVERED | {"window": None}))

    def handle(request):
        assert request.method == "POST"
        assert request.url.path == "/api/v1/kakao-archive/collections/periodic/resume"
        assert request.headers["If-Match"] == '"v8"'
        assert request.headers["Idempotency-Key"] == RECOVERY["confirmation_idempotency_key"]
        assert json.loads(request.content) == RECOVERY
        return httpx.Response(200, json=_single(next(replies)))

    gateway = http_gateway(handle)
    command = PeriodicResume.model_validate(RECOVERY)
    try:
        result = await gateway.kakao_periodic_resume(_session(), command, '"v8"')
        assert result.model_dump(mode="json") == RECOVERED
        with pytest.raises(GatewayError, match="APPLICATION_API_RESPONSE_INVALID"):
            await gateway.kakao_periodic_resume(_session(), command, '"v8"')
    finally:
        await gateway.close()


@pytest.mark.anyio
async def test_roster_gateway_rejects_another_rosters_recovery_receipt():
    replies = iter((ROSTER_HOLD, ROSTER_RESUMED | {"failed_roster_run_id": "kakaorun_" + "b" * 32}))

    def handle(request):
        assert request.url.path == "/api/v1/kakao-archive/collections/periodic/roster-auth"
        if request.method == "GET":
            assert request.url.params["source_binding_id"] == BINDING_ID
        else:
            assert request.headers["Idempotency-Key"] == ROSTER_BODY["confirmation_idempotency_key"]
            assert json.loads(request.content) == ROSTER_BODY
        return httpx.Response(200, json=_single(next(replies)))

    gateway = http_gateway(handle)
    try:
        hold = await gateway.kakao_roster_auth_hold(_session(), BINDING_ID)
        assert hold.model_dump(mode="json") == ROSTER_HOLD
        with pytest.raises(GatewayError, match="APPLICATION_API_RESPONSE_INVALID"):
            await gateway.kakao_roster_schedule_resume(
                _session(), RosterScheduleResume.model_validate(ROSTER_BODY)
            )
    finally:
        await gateway.close()


@pytest.mark.anyio
async def test_gateway_rejects_other_run_and_binds_start_headers():
    calls = []

    def handle(request):
        calls.append(request)
        value = VALUE if request.method == "POST" else VALUE | {"run_id": "kakaorun_" + "b" * 32}
        return httpx.Response(200, json=_single(value))

    gateway = http_gateway(handle)
    try:
        reply = await gateway.kakao_collection_start(
            _session(), RoomCollectionStart.model_validate(BODY), KEY, '"v1"'
        )
        assert reply.run_id == RUN
        assert calls[0].headers["Idempotency-Key"] == KEY
        assert calls[0].headers["If-Match"] == '"v1"'
        with pytest.raises(GatewayError, match="APPLICATION_API_RESPONSE_INVALID"):
            await gateway.kakao_collection_status(_session(), BINDING_ID, RUN)
    finally:
        await gateway.close()


@pytest.mark.anyio
async def test_gateway_checks_exact_status_view_identity_and_reason():
    cases = iter(
        (
            VIEW,
            VIEW | {"collection": VALUE},
            VIEW | {"collection": VALUE | {"state": "FAILED", "run_id": "kakaorun_" + "b" * 32}},
        )
    )

    def handle(request):
        assert request.url.params["include_failure_reason"] == "true"
        return httpx.Response(200, json=_single(next(cases)))

    gateway = http_gateway(handle)
    try:
        view = await gateway.kakao_collection_status(
            _session(), BINDING_ID, RUN, include_failure_reason=True
        )
        assert isinstance(view, RoomCollectionStatusView)
        assert view.failure_reason == "KAKAO_LOGIN_REQUIRED"
        for _ in range(2):
            with pytest.raises(GatewayError, match="APPLICATION_API_RESPONSE_INVALID"):
                await gateway.kakao_collection_status(
                    _session(), BINDING_ID, RUN, include_failure_reason=True
                )
    finally:
        await gateway.close()
