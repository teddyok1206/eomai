"""Connect the existing capture reader and source owner without exposing raw inputs."""

from eom_catalog_contracts.kakao_supervised_intake import (
    MAX_SUPERVISED_SOURCE_HISTORY,
    AdoptSupervisedSource,
    AdoptSupervisedSourceResult,
    SupervisedSourceCandidate,
    SupervisedSourceEvidencePin,
    SupervisedSourcePage,
    SupervisedSourceReceipt,
    SupervisedSourceScope,
)
from eom_identifiers import sha256_bytes
from eom_operator_identity import ActorContext
from eom_orchestrator.kakao_supervised_control import FixedKakaoSupervisedControl
from sqlalchemy import Engine

from .kakao_capability_service import KakaoCapabilityService
from .kakao_capture_intake_service import KakaoCaptureIntakeService
from .kakao_source_service import KakaoSourceService
from .kakao_supervised_source_publication import KakaoSupervisedSourcePublication


class KakaoSupervisedSourceWorkspace:
    def __init__(
        self,
        engine: Engine,
        *,
        intake: KakaoCaptureIntakeService,
        sources: KakaoSourceService,
        capabilities: KakaoCapabilityService,
        control: FixedKakaoSupervisedControl,
    ) -> None:
        self._intake, self._sources = intake, sources
        self._capabilities, self._control = capabilities, control
        self._publication = KakaoSupervisedSourcePublication(
            engine,
            intake=intake,
            sources=sources,
            capabilities=capabilities,
            control=control,
        )

    def list_sources(
        self, actor: ActorContext, scope: SupervisedSourceScope
    ) -> SupervisedSourcePage:
        history = self._sources.supervised_source_history(actor, scope)
        if history.mapped_at is None:
            return SupervisedSourcePage(
                scope=scope,
                head=history.head,
                ready=(),
                registered=history.registered,
                truncated=history.truncated,
            )
        transfers, partial = self._intake.list_supervised_transfers(
            actor,
            binding=scope.source_binding_id,
            room=scope.room_id,
            capabilities=self._capabilities,
            control=self._control,
            registered=frozenset(entry.operation_id for entry in history.registered),
        )
        # Read again after protected files to pick up commits and current student mappings.
        current = self._sources.supervised_source_history(actor, scope)
        registered = {entry.operation_id for entry in current.registered}
        ready = []
        for group in transfers:
            start, result = group.start, group.result
            if (
                start.operation_id in registered
                or current.mapped_at is None
                or start.created_at < current.mapped_at
                or (
                    current.head_observed_at is not None
                    and result.finished_at < current.head_observed_at
                )
                or current.head.resource_version >= 2147483647
            ):
                continue
            ready.append(
                SupervisedSourceCandidate(
                    pin=SupervisedSourceEvidencePin(
                        operation_id=start.operation_id,
                        manual_lease_id=start.lease_id,
                        handoff_sha256=sha256_bytes(group.evidence.encoded()),
                    ),
                    observed_at=result.finished_at,
                    terminal_state=result.state,
                    received_photos=len(group.evidence.photos),
                )
            )
        ready.sort(key=lambda entry: (entry.observed_at, entry.pin.operation_id))
        return SupervisedSourcePage(
            scope=scope,
            head=current.head,
            ready=tuple(ready[-MAX_SUPERVISED_SOURCE_HISTORY:]),
            registered=current.registered,
            truncated=partial or current.truncated or len(ready) > MAX_SUPERVISED_SOURCE_HISTORY,
        )

    def adopt_source(
        self, actor: ActorContext, command: AdoptSupervisedSource
    ) -> AdoptSupervisedSourceResult:
        accepted = self._publication.adopt(actor, command)
        resolved = accepted.resolution
        return AdoptSupervisedSourceResult(
            scope=command.scope,
            replayed=accepted.replayed,
            receipt=SupervisedSourceReceipt(
                operation_id=resolved.admission.capture_identity,
                source_revision_id=resolved.source_revision_id,
                resource_version=resolved.resource_version,
                observed_at=resolved.observed_at,
                row_count=len(resolved.rows),
            ),
        )
