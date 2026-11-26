"""Catalog-owned sequence and state pins; Workflow still owns all execution."""

from datetime import date, datetime

from eom_orchestrator.models import Base
from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class KakaoReportBatchRecord(Base):
    __tablename__ = "kakao_report_batches"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_report_batch_binding",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "owner_operator_id",
            "source_binding_id",
            "idempotency_key",
            name="uq_kakao_report_batch_request",
        ),
        Index(
            "ix_kakao_report_due", "due_at", "batch_id", postgresql_where=text("due_at IS NOT NULL")
        ),
        Index(
            "ix_kakao_report_history",
            "owner_operator_id",
            "source_binding_id",
            "created_at",
            "batch_id",
        ),
    )
    batch_id: Mapped[str] = mapped_column(String(49), primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    source_binding_id: Mapped[str] = mapped_column(String(45), nullable=False)
    identity_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    student_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    next_ordinal: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KakaoReportChildRecord(Base):
    __tablename__ = "kakao_report_children"
    __table_args__ = (
        UniqueConstraint("batch_id", "ordinal", name="uq_kakao_report_position"),
        UniqueConstraint("batch_id", "student_id", name="uq_kakao_report_student"),
        UniqueConstraint("workflow_id", name="uq_kakao_report_workflow"),
        UniqueConstraint("start_command_id", name="uq_kakao_report_start"),
        ForeignKeyConstraint(
            ["input_artifact_id", "input_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_report_input",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["result_artifact_id", "result_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_report_result",
            ondelete="RESTRICT",
        ),
    )
    child_id: Mapped[str] = mapped_column(String(49), primary_key=True)
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("kakao_report_batches.batch_id", ondelete="RESTRICT"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(
        ForeignKey("kakao_students.student_id", ondelete="RESTRICT"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    source_selection: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    selection_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    state: Mapped[str] = mapped_column(String(12), nullable=False)
    input_artifact_id: Mapped[str | None] = mapped_column(String(41))
    input_artifact_revision_id: Mapped[str | None] = mapped_column(String(36))
    input_sha256: Mapped[str | None] = mapped_column(String(71))
    # Migration 0103 enforces the cross-owner FKs. Catalog-only reads must not
    # import the Workflow runner just to resolve an ORM metadata relationship.
    workflow_id: Mapped[str | None] = mapped_column(String(41))
    start_command_id: Mapped[str | None] = mapped_column(String(38))
    result_artifact_id: Mapped[str | None] = mapped_column(String(41))
    result_artifact_revision_id: Mapped[str | None] = mapped_column(String(36))
    result_sha256: Mapped[str | None] = mapped_column(String(71))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(96))
