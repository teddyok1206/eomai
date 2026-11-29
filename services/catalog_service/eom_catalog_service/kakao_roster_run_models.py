"""One approved roster operation; browser lifetime remains in the shared owner."""

from datetime import datetime

from eom_orchestrator.models import Base
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

_HASH = r"^sha256:[0-9a-f]{64}$"


class KakaoRosterRunRecord(Base):
    __tablename__ = "kakao_roster_runs"
    __table_args__ = (
        UniqueConstraint(
            "owner_operator_id", "source_binding_id", "run_id", name="uq_kakao_roster_run_owner"
        ),
        UniqueConstraint("source_binding_id", "request_key", name="uq_kakao_roster_run_request"),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_roster_run_binding",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_binding_id", "policy_revision_id"],
            [
                "kakao_collection_policy_revisions.source_binding_id",
                "kakao_collection_policy_revisions.policy_revision_id",
            ],
            name="fk_kakao_roster_run_policy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["approval_artifact_id", "approval_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_roster_run_approval",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["result_artifact_id", "result_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_roster_run_result",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "run_id ~ '^kakaorun_[0-9a-f]{32}$' AND request_key ~ '^[!-~]{16,128}$' "
            "AND binding_version BETWEEN 1 AND 2147483647 "
            f"AND policy_sha256 ~ '{_HASH}' AND approval_sha256 ~ '{_HASH}' "
            f"AND adapter_release_sha256 ~ '{_HASH}' AND channel_sha256 ~ '{_HASH}' "
            f"AND (result_sha256 IS NULL OR result_sha256 ~ '{_HASH}')",
            name="ck_kakao_roster_run_pins",
        ),
        CheckConstraint(
            "state IN ('QUEUED','COMPLETED','AUTH_REQUIRED','FAILED') AND "
            "((state = 'QUEUED') = (finished_at IS NULL)) AND "
            "(finished_at IS NULL OR finished_at >= created_at) AND "
            "((state = 'COMPLETED' AND result_artifact_id IS NOT NULL "
            "AND result_artifact_revision_id IS NOT NULL AND result_sha256 IS NOT NULL) OR "
            "(state <> 'COMPLETED' AND result_artifact_id IS NULL AND "
            "result_artifact_revision_id IS NULL AND result_sha256 IS NULL))",
            name="ck_kakao_roster_run_state",
        ),
        CheckConstraint(
            "(due_window_started_at IS NULL AND request_key NOT LIKE 'kakao:roster-due:%') OR "
            "(due_window_started_at IS NOT NULL AND due_window_started_at <= created_at AND "
            "request_key ~ '^kakao:roster-due:[0-9a-f]{64}$')",
            name="ck_kakao_roster_due_key",
        ),
        Index(
            "uq_kakao_roster_run_active",
            "source_binding_id",
            unique=True,
            postgresql_where=text("state = 'QUEUED'"),
        ),
        Index(
            "ix_kakao_roster_due_auth",
            "source_binding_id",
            "finished_at",
            postgresql_where=text("state = 'AUTH_REQUIRED' AND due_window_started_at IS NOT NULL"),
        ),
    )
    run_id: Mapped[str] = mapped_column(String(41), primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    source_binding_id: Mapped[str] = mapped_column(String(45), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    binding_version: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_revision_id: Mapped[str] = mapped_column(String(47), nullable=False)
    policy_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    adapter_release_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    channel_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    approval_artifact_id: Mapped[str] = mapped_column(String(41), nullable=False)
    approval_artifact_revision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    approval_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_window_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result_artifact_id: Mapped[str | None] = mapped_column(String(41))
    result_artifact_revision_id: Mapped[str | None] = mapped_column(String(36))
    result_sha256: Mapped[str | None] = mapped_column(String(71))


class KakaoRosterScheduleResumeRecord(Base):
    __tablename__ = "kakao_roster_schedule_resumes"
    __table_args__ = (
        UniqueConstraint("manual_lease_id", name="uq_kakao_roster_resume_lease"),
        UniqueConstraint("confirmation_command_id", name="uq_kakao_roster_resume_confirmation"),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "failed_run_id"],
            [
                "kakao_roster_runs.owner_operator_id",
                "kakao_roster_runs.source_binding_id",
                "kakao_roster_runs.run_id",
            ],
            name="fk_kakao_roster_resume_run",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["owner_operator_id", "manual_lease_id"],
            ["kakao_manual_sessions.owner_operator_id", "kakao_manual_sessions.lease_id"],
            name="fk_kakao_roster_resume_manual",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["confirmation_command_id"],
            ["kakao_room_admissions.command_id"],
            name="fk_kakao_roster_resume_confirmation",
            ondelete="RESTRICT",
        ),
        CheckConstraint(f"request_sha256 ~ '{_HASH}'", name="ck_kakao_roster_resume_hash"),
    )
    failed_run_id: Mapped[str] = mapped_column(String(41), primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    source_binding_id: Mapped[str] = mapped_column(String(45), nullable=False)
    manual_lease_id: Mapped[str] = mapped_column(String(49), nullable=False)
    confirmation_command_id: Mapped[str] = mapped_column(String(45), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
