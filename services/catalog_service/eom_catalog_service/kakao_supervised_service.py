"""Bind safe room reads to a currently authorized existing manual session."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid5

from eom_catalog_contracts.kakao_manual_runtime_values import manual_profile_fence
from eom_identifiers import canonical_json_bytes
from eom_kakao_archive_contracts.supervised_room import SUPERVISED_COMMAND_TTL, SupervisedRoomStart
from eom_kakao_archive_contracts.supervised_view import (
    KakaoSupervisedCommand,
    KakaoSupervisedView,
    StartSupervisedRoom,
    StopSupervisedRoom,
)
from eom_operator_identity import ActorContext
from eom_orchestrator.kakao_browser_runtime import KakaoBrowserRuntimeError
from eom_orchestrator.kakao_supervised_control import (
    FixedKakaoSupervisedControl,
    SupervisedControlError,
    SupervisedObservation,
)
from sqlalchemy import Engine

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_capability_service import KakaoCapabilityService

if TYPE_CHECKING:
    from .kakao_collection_attempt_service import KakaoCollectionAttemptService
    from .kakao_manual_composition import ManualRuntimeComposition
    from .kakao_manual_dispatch import KakaoManualApplication

_NAMESPACE = UUID("e5a6c333-d4eb-45e4-b532-b0a45f359bfb")


def _error(code: str) -> KakaoArchiveError:
    return KakaoArchiveError("KAKAO_ARCHIVE_" + code)


def _view(
    lease: str, room: str, attempt: SupervisedObservation | None, *, phase: str
) -> KakaoSupervisedView:
    if attempt is None:
        return KakaoSupervisedView(lease_id=lease, room_id=room, operation_id=None, state="IDLE")
    operation = attempt.start.operation_id
    result = attempt.result
    if result:
        return KakaoSupervisedView(
            lease_id=lease,
            room_id=room,
            operation_id=operation,
            state=result.state,
            reason=result.reason,
            control_restored=result.control_restored,
            csv_received=result.csv_capture_id is not None,
            photos_received=len(result.photo_capture_ids),
            unresolved_photo_count=result.unresolved_photo_count,
        )
    if phase == "ENDED":  # The owner confirmed the physical closure, not merely a timeout.
        return KakaoSupervisedView(
            lease_id=lease,
            room_id=room,
            operation_id=operation,
            state="STOPPED",
            reason="SESSION_ENDING",
            control_restored=False,
        )
    ending = (
        attempt.stopping
        or phase in {"STOPPING", "ERROR"}
        or datetime.now(UTC) >= attempt.start.expires_at
    )
    return KakaoSupervisedView(
        lease_id=lease,
        room_id=room,
        operation_id=operation,
        state="STOPPING" if ending else "ACTIVE",
    )


class KakaoSupervisedRoomService:
    def __init__(
        self,
        manual: KakaoManualApplication,
        capabilities: KakaoCapabilityService,
        control: FixedKakaoSupervisedControl,
    ) -> None:
        self.manual, self.capabilities, self.control = manual, capabilities, control

    def execute(
        self,
        actor: ActorContext,
        lease: str,
        command: KakaoSupervisedCommand,
        *,
        idempotency_key: str | None,
    ) -> KakaoSupervisedView:
        try:
            return self._execute(actor, lease, command, idempotency_key=idempotency_key)
        except SupervisedControlError as error:
            raise _error(str(error)) from None
        except KakaoBrowserRuntimeError as error:
            raise _error(
                "SUPERVISED_BUSY"
                if error.code.endswith("CONTROL_BUSY")
                else "REMOTE_RUNTIME_UNAVAILABLE"
            ) from None
        except KakaoArchiveError:
            raise
        except (ValueError, OSError, KeyError):
            raise _error("REMOTE_RUNTIME_UNAVAILABLE") from None

    def _execute(
        self,
        actor: ActorContext,
        lease: str,
        command: KakaoSupervisedCommand,
        *,
        idempotency_key: str | None,
    ) -> KakaoSupervisedView:
        session, fence = self.manual.service.observe_owned_fence(actor, lease)
        binding, room = session.source_binding_id, command.room_id
        self.capabilities.authorize_supervised_scope(
            actor,
            binding,
            room,
            mutate=isinstance(command, (StartSupervisedRoom, StopSupervisedRoom)),
        )
        attempts = self.control.observations(fence)
        attempt: SupervisedObservation | None

        def live() -> None:
            current = self.manual.service.get_session(actor, lease)
            installed = self.manual.service.get_intent(lease)
            if (
                current.phase != "ACTIVE"
                or not current.ready
                or manual_profile_fence(installed) != fence
            ):
                raise _error("REMOTE_NOT_READY")

        if isinstance(command, StartSupervisedRoom):
            if idempotency_key is None:
                raise _error("REQUEST_INVALID")
            name = canonical_json_bytes(
                [actor.operator_id, actor.session_id, lease, idempotency_key]
            )
            operation = "kakaosupervised_" + uuid5(_NAMESPACE, name.decode()).hex
            for prior in attempts:
                start = prior.start
                if start.operation_id != operation:
                    continue
                if (
                    start.lease_id,
                    start.source_binding_id,
                    start.room_id,
                    start.binding_version,
                ) != (
                    lease,
                    binding,
                    room,
                    command.expected_binding_version,
                ):
                    raise _error("IDEMPOTENCY_CONFLICT")
                return _view(lease, room, prior, phase=session.phase)

            # NAS proof resolution is outside the short profile control lock and does
            # not create a new AUTO intent or authorize history by a UI-supplied name.
            selected = self.capabilities.select_supervised_room(
                actor, binding, room, expected_version=command.expected_binding_version
            )
            active = self.manual.service.authorize_session(
                actor, lease, observe_runtime=self.manual.observe_runtime
            )
            now = datetime.now(UTC)
            if active.expires_at is None or active.expires_at <= now:
                raise _error("REMOTE_LEASE_EXPIRED")
            requested = SupervisedRoomStart(
                operation_id=operation,
                lease_id=lease,
                slot=1,
                fence=fence,
                source_binding_id=binding,
                room_id=room,
                binding_version=command.expected_binding_version,
                space_key=selected.space_key,
                channel_key=selected.channel_key,
                room_key=selected.room_key,
                created_at=now,
                expires_at=min(active.expires_at, now + SUPERVISED_COMMAND_TTL),
            )

            def authorize_publish() -> None:
                live()
                self.capabilities.authorize_supervised_scope(
                    actor, binding, room, mutate=True, selection=selected
                )

            attempt = self.control.start(requested, assert_current=authorize_publish)
        else:
            attempt = next(
                (
                    row
                    for row in reversed(attempts)
                    if (
                        row.start.lease_id == lease
                        and row.start.source_binding_id == binding
                        and row.start.room_id == room
                        and (
                            command.operation_id is None
                            or row.start.operation_id == command.operation_id
                        )
                    )
                ),
                None,
            )
            if attempt is None and command.operation_id is not None:
                raise _error("RESOURCE_NOT_FOUND")
            if (
                isinstance(command, StopSupervisedRoom)
                and attempt is not None
                and attempt.result is None
                and session.phase == "ACTIVE"
            ):

                def authorize_stop() -> None:
                    live()
                    self.capabilities.authorize_supervised_scope(actor, binding, room, mutate=True)

                attempt = self.control.stop(attempt.start, assert_current=authorize_stop)
        return _view(lease, room, attempt, phase=session.phase)


def build_kakao_supervised_service(
    engine: Engine,
    environment: Mapping[str, str],
    *,
    manual: ManualRuntimeComposition | None,
    attempts: KakaoCollectionAttemptService | None,
) -> KakaoSupervisedRoomService | None:
    mode = environment.get("EOM_KAKAO_SUPERVISED_ROOM_MODE", "DISABLED")
    if mode == "DISABLED":
        return None
    if mode != "ONE_ROOM" or manual is None or manual.fixed_runtime is None or attempts is None:
        raise ValueError("KAKAO_ARCHIVE_SUPERVISED_CONFIGURATION_INVALID")
    return KakaoSupervisedRoomService(
        manual.application,
        KakaoCapabilityService(
            engine, artifacts=attempts.artifacts, adapter_release_sha256=attempts.adapter_sha256
        ),
        FixedKakaoSupervisedControl(manual.fixed_runtime.browser),
    )
