"""Authorized view of a browser run, distinct from bounded viewer authority."""

from typing import Literal, Self

from pydantic import model_validator

from .kakao_archive import KakaoBindingId
from .kakao_archive_binding import KakaoResourceVersion
from .kakao_manual import KakaoBrowserRunId, KakaoManualSession
from .models import FrozenModel
from .validation import validate_contract

WindowPhase = Literal["ABSENT", "STARTING", "OPEN", "CLOSING", "CLOSED"]
ViewerState = Literal["NONE", "ATTACHING", "ATTACHED", "DETACHING", "DETACHED"]


class _WindowCommand(FrozenModel):
    schema_version: Literal["kakao-manual-window-command/1.0"] = "kakao-manual-window-command/1.0"
    source_binding_id: KakaoBindingId

    @model_validator(mode="after")
    def checked(self) -> Self:
        validate_contract("kakao-manual-window-v1", self.model_dump(mode="json"))
        return self


class ReadManualWindow(_WindowCommand):
    action: Literal["READ"] = "READ"
    window_run_id: KakaoBrowserRunId | None = None


class AttachManualWindow(_WindowCommand):
    action: Literal["ATTACH"] = "ATTACH"
    window_run_id: KakaoBrowserRunId


class EndManualWindow(_WindowCommand):
    action: Literal["END"] = "END"
    window_run_id: KakaoBrowserRunId
    expected_resource_version: KakaoResourceVersion


class KakaoManualWindowStatus(FrozenModel):
    schema_version: Literal["kakao-manual-window-status/1.0"] = "kakao-manual-window-status/1.0"
    source_binding_id: KakaoBindingId
    window_run_id: KakaoBrowserRunId | None = None
    resource_version: KakaoResourceVersion | None = None
    phase: WindowPhase
    viewer_state: ViewerState = "NONE"
    session: KakaoManualSession | None = None

    @model_validator(mode="after")
    def checked(self) -> Self:
        validate_contract("kakao-manual-window-v1", self.model_dump(mode="json"))
        if self.session is not None and (
            self.session.source_binding_id != self.source_binding_id
            or (self.viewer_state == "ATTACHED" and not self.session.ready)
            or (self.viewer_state == "ATTACHING" and self.session.phase != "PREPARING")
        ):
            raise ValueError("KAKAO_MANUAL_WINDOW_STATUS_INVALID")
        return self
