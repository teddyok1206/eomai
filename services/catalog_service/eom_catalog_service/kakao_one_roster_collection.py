"""One approved, read-only roster pass on the shared browser owner."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from eom_catalog_contracts.kakao_manual import KakaoManualFreshProfile
from eom_kakao_archive_contracts.capture import CaptureResult
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.kakao_capture_inputs import KakaoCaptureInputError, KakaoCaptureOutputReader
from eom_orchestrator.kakao_collection_browser_runtime import (
    FixedKakaoCollectionBrowserRuntime,
    KakaoCollectionBrowserRuntimeError,
    collection_profile_fence,
)
from sqlalchemy import Engine

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_browser_history import closed_kakao_browser_pin
from .kakao_collection_browser_service import KakaoCollectionBrowserService
from .kakao_room_service import KakaoRoomService
from .kakao_roster_inventory_publication import publish_staged_roster_inventory
from .kakao_roster_run_authorization import RosterExecutionPrincipal
from .kakao_roster_run_service import KakaoRosterRunService, RosterRunStatus

_CLOSED = "KAKAO_COLLECTION_BROWSER_ATTEMPT_CLOSED"
_MISSING = "KAKAO_CAPTURE_INPUT_MISSING"
_INVALID = "KAKAO_ARCHIVE_ROSTER_RESULT_INVALID"


def _auth_refusal(reader: KakaoCaptureOutputReader) -> CaptureResult | None:
    try:
        raw = reader.read_room_auth_refusal()
    except KakaoCaptureInputError as error:
        if str(error) == _MISSING:
            return None
        raise
    try:
        value = CaptureResult.model_validate_json(raw)
    except ValueError:
        raise KakaoArchiveError(_INVALID) from None
    try:
        reader.read_roster_observation()
    except KakaoCaptureInputError as error:
        if str(error) == _MISSING:
            return value
        raise
    raise KakaoArchiveError(_INVALID)


@dataclass(frozen=True, slots=True)
class KakaoOneRosterCollection:
    engine: Engine = field(repr=False)
    runs: KakaoRosterRunService
    browsers: KakaoCollectionBrowserService
    runtime: FixedKakaoCollectionBrowserRuntime
    observe_profile: Callable[[], KakaoManualFreshProfile]
    directory: KakaoRoomService
    publisher: ControlFileSetPublisher
    source_commit: str
    output_root: Path = field(repr=False)
    worker_uid: int
    control_gid: int

    def advance(self, actor: RosterExecutionPrincipal, run_id: str) -> RosterRunStatus:
        """Advance/recover an accepted operation. No new epoch on polling or process exit."""
        status = self.runs.status(actor, run_id)
        if status.state != "QUEUED":
            return status
        intent = self.browsers.reserve_roster_browser(run_id, observe_profile=self.observe_profile)
        browser_id = intent.browser_run_id
        if intent.phase in {"PREPARING", "RUNNING"}:
            try:
                if intent.phase == "PREPARING":
                    actual = self.runtime.ensure_started(
                        intent,
                        assert_current=self.browsers.assert_current_start,
                        resolve_predecessor=lambda previous: closed_kakao_browser_pin(
                            self.engine, collection_profile_fence(intent), previous
                        ),
                    )
                    self.browsers.accept_running(
                        browser_id, observe_runtime=self.runtime.observe_running
                    )
                else:
                    actual = self.runtime.running_handle(intent)
                prepared = self.runs.prepare(run_id, browser_id, phase="RUNNING")
                self.runtime.browser.stage_auto_inventory(
                    actual,
                    prepared.request,
                    assert_current=lambda: self.runs.assert_current(prepared, phase="RUNNING"),
                )
            except KakaoCollectionBrowserRuntimeError as stopped:
                if stopped.code != _CLOSED:
                    raise
            else:
                return status
        self.close(browser_id)
        prepared = self.runs.prepare(run_id, browser_id, phase="CLOSED")
        reader = KakaoCaptureOutputReader(
            self.output_root,
            prepared.request.command.execution.attempt_id,
            self.worker_uid,
            self.control_gid,
        )
        try:
            refusal = _auth_refusal(reader)
            if refusal is not None:
                return self.runs.finish(actor, prepared, refusal)
            inventory = publish_staged_roster_inventory(
                prepared.request,
                coverage=prepared.coverage,
                accepted_fence=prepared.fence,
                actor=actor,
                expected_binding_version=prepared.binding_version,
                directory=self.directory,
                reader=reader,
                publisher=self.publisher,
                source_commit=self.source_commit,
                authorize=lambda: self.runs.assert_current(prepared, phase="CLOSED"),
            )
        except KakaoCaptureInputError as error:
            if str(error) != _MISSING:
                raise
        except KakaoArchiveError as error:
            if error.code not in {_INVALID, "KAKAO_ARCHIVE_ROSTER_OBSERVATION_INVALID"}:
                raise
        else:
            return self.runs.finish(actor, prepared, inventory)
        return self.runs.finish(actor, prepared, "FAILED")

    def close(self, browser_id: str) -> None:
        intent = self.browsers.request_stop(browser_id)
        if intent.phase != "CLOSED":
            self.browsers.accept_closed(browser_id, observe_stopped=self.runtime.close)
