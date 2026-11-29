"""Accept a synthetic real-shaped manual capture through the same Catalog intake."""

from datetime import UTC, datetime
from time import sleep
from uuid import uuid4

from eom_catalog_contracts.kakao_room_intake import ConfirmKakaoManualRoom
from eom_catalog_service.kakao_room_intake import KakaoRoomIntakeService
from eom_catalog_service.kakao_room_service import KakaoRoomService
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_kakao_archive_contracts.manual_download import ManualDownloadResult
from eom_kakao_archive_contracts.manual_observation import ManualPageObservation
from eom_orchestrator.kakao_download_inputs import ReceivedKakaoDownload


def confirm_fresh_manual_room(h, *, artifacts, binding_version, room_id):
    # The shared browser fixture advances its synthetic clock by a second.
    # Intake also checks wall time, so let that closed observation become past.
    ahead = (h.now - datetime.now(UTC)).total_seconds()
    if ahead > 0:
        assert ahead < 2
        sleep(ahead + 0.01)
    h.now = datetime.now(UTC)
    fresh = h.ready()
    occurred_at = max(h.now, datetime.now(UTC))
    raw = b"synthetic protected payload; never a live account"
    common = dict(
        capture_id="kakaodownload_" + uuid4().hex,
        profile_id=fresh.profile_id,
        browser_run_id=fresh.browser_run_id,
        fence_epoch=fresh.fence_epoch,
        page_instance_id="kakaopage_" + uuid4().hex,
    )
    receipt = ManualDownloadResult.model_validate(
        dict(
            **common,
            phase="RECEIVED",
            started_at=occurred_at,
            completed_at=occurred_at,
            error_code=None,
            suggested_filename="fixture.bin",
            member=dict(relative_path="payload.bin", size_bytes=len(raw), sha256=sha256_bytes(raw)),
        )
    )
    observation = ManualPageObservation.model_validate(
        dict(
            **common,
            observed_at=occurred_at,
            error_code=None,
            status="OBSERVED",
            target=dict(
                kind="SAME_ORIGIN_PATH", path="/api/profiles/channel-one/chats/room-one/a/b/image"
            ),
            document=dict(
                origin="https://business.kakao.com",
                path="/space/workspace/channel/channel-one/chats",
                truncated=False,
                nodes=[],
            ),
        )
    )
    downloaded = ReceivedKakaoDownload(
        receipt,
        raw,
        observation,
        canonical_json_bytes(receipt.model_dump(mode="json")),
        canonical_json_bytes(observation.model_dump(mode="json", by_alias=True)),
    )

    def read(fence, capture):
        assert (fence.browser_run_id, capture) == (fresh.browser_run_id, receipt.capture_id)
        return downloaded

    intake = KakaoRoomIntakeService(
        h.engine,
        artifacts=artifacts,
        rooms=KakaoRoomService(h.engine),
        read_download=read,
    )
    key = "periodic-reauth-proof-" + uuid4().hex
    result = intake.confirm_room(
        h.actor,
        ConfirmKakaoManualRoom(
            source_binding_id=h.binding,
            manual_lease_id=fresh.lease_id,
            capture_id=receipt.capture_id,
            expected_channel_key="channel-one",
            expected_room_key="room-one",
            display_name="합성 관측 방",
            expected_binding_version=binding_version,
        ),
        idempotency_key=key,
    )
    assert result.room.room_id == room_id
    return key, fresh
