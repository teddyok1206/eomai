"""Release only the latest scheduled roster's authentication hold."""

from dataclasses import dataclass
from datetime import UTC, datetime

from eom_catalog_contracts.kakao_periodic_resume import KakaoRosterScheduleResume
from eom_operator_identity import ActorContext, PermissionKey
from eom_orchestrator.database import build_session_factory
from sqlalchemy import Engine, literal_column, select
from sqlalchemy.orm import Session

from .kakao_archive_authorization import (
    KakaoArchiveError,
    authorize_kakao_actor,
    authorize_kakao_binding_scope,
)
from .kakao_archive_commands import kakao_command_sha256
from .kakao_archive_models import KakaoChannelBindingRecord
from .kakao_collection_browser_models import KakaoCollectionBrowserRecord
from .kakao_collection_reauthentication import (
    REAUTH_UNVERIFIED,
    lock_reauthentication_profile,
    require_fresh_collection_reauthentication,
)
from .kakao_room_intake import KakaoRoomIntakeService
from .kakao_room_intake_models import KakaoManualChannelPinRecord
from .kakao_room_models import KakaoRoomAdmissionRecord as Admission
from .kakao_roster_run_authorization import (
    ScheduledRosterActivation,
    authorize_installed_roster_activation,
)
from .kakao_roster_run_models import KakaoRosterRunRecord as Run
from .kakao_roster_run_models import KakaoRosterScheduleResumeRecord as Resume

_NOT_FOUND = "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND"


def latest_scheduled_roster_refusal(session: Session, binding_id: str) -> tuple[Run, bool] | None:
    """Find the latest terminal refusal regardless of the currently installed approval."""
    recovered = select(Resume.failed_run_id).where(Resume.failed_run_id == Run.run_id).exists()
    result = session.execute(
        select(Run, recovered)
        .where(
            Run.source_binding_id == binding_id,
            Run.state == literal_column("'AUTH_REQUIRED'"),
            Run.due_window_started_at.is_not(None),
        )
        .order_by(Run.finished_at.desc(), Run.run_id.desc())
        .limit(1)
    ).one_or_none()
    return (result[0], result[1]) if result is not None else None


def _unrecovered(session: Session, binding_id: str) -> Run | None:
    result = latest_scheduled_roster_refusal(session, binding_id)
    return result[0] if result is not None and not result[1] else None


@dataclass(frozen=True, slots=True)
class RosterScheduleResumeReceipt:
    source_binding_id: str
    failed_roster_run_id: str
    accepted_at: datetime


def _receipt(row: Resume) -> RosterScheduleResumeReceipt:
    return RosterScheduleResumeReceipt(row.source_binding_id, row.failed_run_id, row.accepted_at)


def _prior(
    session: Session, binding_id: str, run_id: str, digest: str
) -> RosterScheduleResumeReceipt | None:
    run = session.get(Run, run_id)
    if run is None or run.source_binding_id != binding_id:
        raise KakaoArchiveError(_NOT_FOUND)
    prior = session.get(Resume, run_id)
    if prior is not None:
        if prior.request_sha256 != digest:
            raise KakaoArchiveError("KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT")
        return _receipt(prior)
    return None


def _require_latest_refusal(session: Session, binding_id: str, run_id: str) -> Run:
    row = _unrecovered(session, binding_id)
    if row is None or row.run_id != run_id:
        raise KakaoArchiveError("KAKAO_ARCHIVE_PRECONDITION_FAILED")
    return row


class KakaoScheduledRosterRecovery:
    def __init__(self, engine: Engine, *, activation: ScheduledRosterActivation) -> None:
        self._sessions = build_session_factory(engine)
        self._activation = activation

    def _owned_binding(
        self, session: Session, actor: ActorContext, binding_id: str, *, lock: bool
    ) -> KakaoChannelBindingRecord:
        authorize_kakao_actor(
            session,
            actor,
            PermissionKey.KAKAO_ARCHIVE_COLLECT,
            now=datetime.now(UTC),
            admin_only=True,
        )
        if binding_id != self._activation.source_binding_id:
            raise KakaoArchiveError(_NOT_FOUND)
        _, binding = authorize_kakao_binding_scope(
            session, actor, binding_id, PermissionKey.KAKAO_ARCHIVE_READ, lock=lock
        )
        authorize_installed_roster_activation(session, self._activation, lock=False)
        return binding

    def blocked_run(self, actor: ActorContext, binding_id: str) -> str | None:
        """Status is content-free and never reads another administrator's channel."""
        with self._sessions.begin() as session:
            self._owned_binding(session, actor, binding_id, lock=False)
            row = _unrecovered(session, binding_id)
            return row.run_id if row is not None else None

    def resume_after_manual_confirmation(
        self,
        actor: ActorContext,
        command: KakaoRosterScheduleResume,
        *,
        intake: KakaoRoomIntakeService,
    ) -> RosterScheduleResumeReceipt:
        command = KakaoRosterScheduleResume.model_validate(command.model_dump(mode="json"))
        digest = kakao_command_sha256(command)
        binding_id, run_id = command.source_binding_id, command.failed_roster_run_id
        with self._sessions.begin() as session:
            self._owned_binding(session, actor, binding_id, lock=False)
            if (prior := _prior(session, binding_id, run_id, digest)) is not None:
                return prior
            _require_latest_refusal(session, binding_id, run_id)
        proof = intake.get_confirmation(
            actor, binding_id, idempotency_key=command.confirmation_idempotency_key
        )
        if proof is None or proof.proof.confirmation.source_binding_id != binding_id:
            raise KakaoArchiveError(REAUTH_UNVERIFIED)

        with self._sessions.begin() as session:
            binding = self._owned_binding(session, actor, binding_id, lock=True)
            profile = lock_reauthentication_profile(session, binding, proof)
            if (prior := _prior(session, binding_id, run_id, digest)) is not None:
                return prior
            refused = _require_latest_refusal(session, binding_id, run_id)
            browser = session.scalar(
                select(KakaoCollectionBrowserRecord).where(
                    KakaoCollectionBrowserRecord.roster_run_id == run_id
                )
            )
            channel = session.get(KakaoManualChannelPinRecord, binding_id)
            now = datetime.now(UTC)
            if (
                browser is None
                or refused.finished_at is None
                or browser.browser_invocation_id is None
                or browser.closed_at is None
                or browser.closed_at > refused.finished_at
                or channel is None
                or (channel.owner_operator_id, channel.channel_key_sha256)
                != (binding.owner_operator_id, refused.channel_sha256)
            ):
                raise KakaoArchiveError(REAUTH_UNVERIFIED)
            lease_id = require_fresh_collection_reauthentication(
                session,
                actor,
                profile,
                browser,
                proof,
                paused_at=refused.finished_at,
                channel_sha256=refused.channel_sha256,
                now=now,
            )
            prior_confirmation = session.scalar(
                select(Admission).where(
                    Admission.owner_operator_id == binding.owner_operator_id,
                    Admission.source_binding_id == binding_id,
                    Admission.idempotency_key == command.confirmation_idempotency_key,
                )
            )
            pointer = proof.evidence
            if prior_confirmation is None or (
                prior_confirmation.evidence_artifact_id,
                prior_confirmation.evidence_artifact_revision_id,
                prior_confirmation.evidence_sha256,
            ) != (pointer.artifact_id, pointer.artifact_revision_id, pointer.sha256):
                raise KakaoArchiveError(REAUTH_UNVERIFIED)
            receipt = Resume(
                failed_run_id=run_id,
                source_binding_id=binding_id,
                owner_operator_id=binding.owner_operator_id,
                manual_lease_id=lease_id,
                confirmation_command_id=prior_confirmation.command_id,
                request_sha256=digest,
                accepted_at=now,
            )
            session.add(receipt)
            session.flush()
            return _receipt(receipt)
