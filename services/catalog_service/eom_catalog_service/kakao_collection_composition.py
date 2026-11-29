"""Feature-off by default; only the existing installed Catalog owner may enable AUTO."""

import grp
import pwd
import re
from collections.abc import Mapping
from pathlib import Path

from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.kakao_collection_browser_runtime import FixedKakaoCollectionBrowserRuntime
from eom_orchestrator.settings import Settings
from sqlalchemy import Engine

from .kakao_capability_service import KakaoCapabilityService
from .kakao_collection_attempt_service import KakaoCollectionAttemptService
from .kakao_collection_browser_service import KakaoCollectionBrowserService
from .kakao_collection_continuation import KakaoCollectionContinuation
from .kakao_collection_service import KakaoCollectionService
from .kakao_manual_composition import ManualRuntimeComposition
from .kakao_one_room_collection import KakaoOneRoomCollection
from .kakao_one_roster_collection import KakaoOneRosterCollection
from .kakao_periodic_window_service import KakaoPeriodicWindowService
from .kakao_room_service import KakaoRoomService
from .kakao_roster_periodic_promotion import KakaoRosterPeriodicPromotion
from .kakao_roster_run_service import KakaoRosterRunService
from .kakao_scheduled_roster import KakaoScheduledRoster, configured_roster_schedule
from .kakao_scheduled_roster_recovery import KakaoScheduledRosterRecovery


def build_kakao_collection_continuation(
    engine: Engine,
    environment: Mapping[str, str],
    *,
    manual: ManualRuntimeComposition | None,
    attempts: KakaoCollectionAttemptService | None,
) -> KakaoCollectionContinuation | None:
    mode = environment.get("EOM_KAKAO_COLLECTION_MODE", "DISABLED")
    if mode == "DISABLED":
        return None
    commit = environment.get("EOM_RUNTIME_SOURCE_COMMIT", "")
    if (
        mode not in {"ONE_ROOM", "PERIODIC"}
        or attempts is None
        or manual is None
        or manual.fixed_runtime is None
        or attempts.profile_id != manual.fixed_runtime.profile.profile_id
        or re.fullmatch(r"[0-9a-f]{40}", commit) is None
    ):
        raise ValueError("KAKAO_ARCHIVE_COLLECTION_RUNTIME_CONFIGURATION_INVALID")
    runtime = manual.fixed_runtime
    uid = pwd.getpwnam("eom-kakao").pw_uid
    gid = grp.getgrnam("eom-kakao-control").gr_gid
    if uid <= 0 or gid <= 0:
        raise ValueError("KAKAO_ARCHIVE_COLLECTION_RUNTIME_CONFIGURATION_INVALID")
    collections = KakaoCollectionService(
        engine,
        capabilities=KakaoCapabilityService(
            engine,
            artifacts=attempts.artifacts,
            adapter_release_sha256=attempts.adapter_sha256,
        ),
    )
    publisher = ControlFileSetPublisher(
        engine,
        Settings(
            staging_root=attempts.artifacts.settings.staging_root,
            nas_artifact_root=attempts.artifacts.settings.nas_artifact_root,
        ),
    )
    periodic = (
        KakaoPeriodicWindowService(engine, collections=collections) if mode == "PERIODIC" else None
    )
    roster_runs = (
        KakaoRosterRunService(
            engine,
            artifacts=attempts.artifacts,
            profile_id=attempts.profile_id,
            adapter_release_sha256=attempts.adapter_sha256,
        )
        if periodic is not None
        else None
    )
    activation = configured_roster_schedule(environment) if periodic is not None else None
    browsers = KakaoCollectionBrowserService(
        engine,
        profile_id=attempts.profile_id,
        adapter_release_sha256=attempts.adapter_sha256,
    )
    fixed = FixedKakaoCollectionBrowserRuntime(runtime.browser, runtime.gateway)
    downloads = Path("/var/lib/eom-kakao/downloads")
    roster_promotion = (
        KakaoRosterPeriodicPromotion(
            roster_runs,
            collections.capabilities.roster,
            periodic,
            publisher=publisher,
            source_commit=commit,
        )
        if periodic is not None and roster_runs is not None
        else None
    )
    schedule = (
        KakaoScheduledRoster(
            KakaoOneRosterCollection(
                engine=engine,
                runs=roster_runs,
                browsers=browsers,
                runtime=fixed,
                observe_profile=manual.application.observe_profile,
                directory=KakaoRoomService(engine),
                publisher=publisher,
                source_commit=commit,
                output_root=downloads,
                worker_uid=uid,
                control_gid=gid,
            ),
            activation,
        )
        if roster_runs is not None and activation is not None
        else None
    )
    return KakaoCollectionContinuation(
        KakaoOneRoomCollection(
            engine=engine,
            collections=collections,
            browsers=browsers,
            attempts=attempts,
            runtime=fixed,
            observe_profile=manual.application.observe_profile,
            result_publisher=publisher,
            source_commit=commit,
            output_root=downloads,
            worker_uid=uid,
            control_gid=gid,
        ),
        periodic=periodic,
        roster_promotion=roster_promotion,
        scheduled_roster=schedule,
        roster_recovery=(
            KakaoScheduledRosterRecovery(engine, activation=schedule.activation)
            if schedule is not None
            else None
        ),
    )
