"""Small durable window cursor and immutable links to the existing collection runs."""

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


class KakaoPeriodicWindowRecord(Base):
    __tablename__ = "kakao_periodic_windows"
    __table_args__ = (
        UniqueConstraint(
            "owner_operator_id", "source_binding_id", "window_key", name="uq_kakao_periodic_owner"
        ),
        UniqueConstraint("roster_run_id", name="uq_kakao_periodic_roster"),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "roster_run_id"],
            [
                "kakao_roster_runs.owner_operator_id",
                "kakao_roster_runs.source_binding_id",
                "kakao_roster_runs.run_id",
            ],
            name="fk_kakao_periodic_roster",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_periodic_binding",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_binding_id", "policy_revision_id"],
            [
                "kakao_collection_policy_revisions.source_binding_id",
                "kakao_collection_policy_revisions.policy_revision_id",
            ],
            name="fk_kakao_periodic_policy",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["plan_artifact_id", "plan_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_periodic_plan",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "window_key ~ '^sha256:[0-9a-f]{64}$' AND "
            "plan_sha256 ~ '^sha256:[0-9a-f]{64}$' AND "
            "policy_sha256 ~ '^sha256:[0-9a-f]{64}$' AND "
            "adapter_release_sha256 ~ '^sha256:[0-9a-f]{64}$'",
            name="ck_kakao_periodic_hashes",
        ),
        CheckConstraint(
            "0 <= unresolved_rooms AND unresolved_rooms <= next_ordinal AND "
            "next_ordinal <= room_count AND room_count <= 10000 AND "
            "recovery_number BETWEEN 0 AND 2147483646 AND "
            "resource_version BETWEEN 1 AND 2147483647 AND updated_at >= created_at",
            name="ck_kakao_periodic_cursor",
        ),
        CheckConstraint(
            "(state IN ('OPEN','AUTH_REQUIRED') AND next_ordinal < room_count) OR "
            "(state = 'COMPLETED' AND next_ordinal = room_count AND unresolved_rooms = 0) OR "
            "(state = 'PARTIAL' AND next_ordinal = room_count AND unresolved_rooms > 0)",
            name="ck_kakao_periodic_state",
        ),
        Index(
            "uq_kakao_periodic_active_binding",
            "source_binding_id",
            unique=True,
            postgresql_where=text("state IN ('OPEN','AUTH_REQUIRED')"),
        ),
    )

    window_key: Mapped[str] = mapped_column(String(71), primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    source_binding_id: Mapped[str] = mapped_column(String(45), nullable=False)
    roster_run_id: Mapped[str | None] = mapped_column(String(41))
    policy_revision_id: Mapped[str] = mapped_column(String(47), nullable=False)
    policy_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    adapter_release_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    plan_artifact_id: Mapped[str] = mapped_column(String(41), nullable=False)
    plan_artifact_revision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    plan_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    room_count: Mapped[int] = mapped_column(Integer, nullable=False)
    next_ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    recovery_number: Mapped[int] = mapped_column(Integer, nullable=False)
    unresolved_rooms: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    resource_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KakaoPeriodicRoomRunRecord(Base):
    __tablename__ = "kakao_periodic_room_runs"
    __table_args__ = (
        UniqueConstraint("run_id", name="uq_kakao_periodic_room_run"),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "window_key"],
            [
                "kakao_periodic_windows.owner_operator_id",
                "kakao_periodic_windows.source_binding_id",
                "kakao_periodic_windows.window_key",
            ],
            name="fk_kakao_periodic_room_window",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "run_id"],
            [
                "kakao_collection_runs.owner_operator_id",
                "kakao_collection_runs.source_binding_id",
                "kakao_collection_runs.run_id",
            ],
            name="fk_kakao_periodic_room_run",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "ordinal BETWEEN 0 AND 9999 AND recovery_number BETWEEN 0 AND 2147483646",
            name="ck_kakao_periodic_room_ordinal",
        ),
    )

    window_key: Mapped[str] = mapped_column(String(71), primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    recovery_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    source_binding_id: Mapped[str] = mapped_column(String(45), nullable=False)
    run_id: Mapped[str] = mapped_column(String(41), nullable=False)


class KakaoPeriodicResumeRecord(Base):
    """Exact recovery receipt; the plan, original failure and manual source stay elsewhere."""

    __tablename__ = "kakao_periodic_resumes"
    __table_args__ = (
        UniqueConstraint("manual_lease_id", name="uq_kakao_periodic_resume_manual"),
        UniqueConstraint("failed_run_id", name="uq_kakao_periodic_resume_failed_run"),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "window_key"],
            [
                "kakao_periodic_windows.owner_operator_id",
                "kakao_periodic_windows.source_binding_id",
                "kakao_periodic_windows.window_key",
            ],
            name="fk_kakao_periodic_resume_window",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "failed_run_id"],
            [
                "kakao_collection_runs.owner_operator_id",
                "kakao_collection_runs.source_binding_id",
                "kakao_collection_runs.run_id",
            ],
            name="fk_kakao_periodic_resume_failed",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["owner_operator_id", "manual_lease_id"],
            ["kakao_manual_sessions.owner_operator_id", "kakao_manual_sessions.lease_id"],
            name="fk_kakao_periodic_resume_manual",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["observation_artifact_id", "observation_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_periodic_resume_proof",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "expected_window_version BETWEEN 1 AND 2147483646 AND "
            "recovery_number BETWEEN 1 AND 2147483646 AND "
            "0 <= unresolved_rooms AND unresolved_rooms <= ordinal AND ordinal <= 9999 AND "
            "observation_sha256 ~ '^sha256:[0-9a-f]{64}$' AND "
            "request_sha256 ~ '^sha256:[0-9a-f]{64}$'",
            name="ck_kakao_periodic_resume_values",
        ),
    )
    window_key: Mapped[str] = mapped_column(String(71), primary_key=True)
    expected_window_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    source_binding_id: Mapped[str] = mapped_column(String(45), nullable=False)
    failed_run_id: Mapped[str] = mapped_column(String(41), nullable=False)
    manual_lease_id: Mapped[str] = mapped_column(String(49), nullable=False)
    observation_artifact_id: Mapped[str] = mapped_column(String(41), nullable=False)
    observation_artifact_revision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    observation_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    recovery_number: Mapped[int] = mapped_column(Integer, nullable=False)
    unresolved_rooms: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
