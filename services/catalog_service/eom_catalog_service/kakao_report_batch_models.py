"""Catalog-owned sequence and state pins; Workflow still owns all execution."""

from datetime import date, datetime

from eom_orchestrator.models import Base
from sqlalchemy import (
    CheckConstraint,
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
        CheckConstraint(
            "batch_id ~ '^kakaoreportbatch_[0-9a-f]{32}$' "
            "AND identity_session_id ~ '^apisession_[0-9a-f]{32}$' "
            "AND idempotency_key ~ '^[!-~]{16,128}$' "
            "AND request_sha256 ~ '^sha256:[0-9a-f]{64}$'",
            name="ck_kakao_report_batch_ids",
        ),
        CheckConstraint(
            "end_date-start_date BETWEEN 0 AND 91", name="ck_kakao_report_batch_period"
        ),
        CheckConstraint(
            "student_count BETWEEN 1 AND 20 AND next_ordinal BETWEEN 1 AND student_count+1 "
            "AND (due_at IS NULL) = (next_ordinal = student_count+1)",
            name="ck_kakao_report_batch_cursor",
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
        CheckConstraint(
            "ordinal BETWEEN 1 AND 20 AND child_id ~ '^kakaoreportchild_[0-9a-f]{32}$' "
            "AND selection_sha256 ~ '^sha256:[0-9a-f]{64}$' "
            "AND jsonb_typeof(source_selection) = 'object' "
            "AND pg_column_size(source_selection) <= 16384 "
            "AND source_selection ? 'student_id' AND source_selection->>'student_id' = student_id",
            name="ck_kakao_report_child_scope",
        ),
        CheckConstraint(
            "num_nonnulls(input_artifact_id,input_artifact_revision_id,input_sha256) IN (0,3) "
            "AND num_nonnulls(result_artifact_id,result_artifact_revision_id,result_sha256) "
            "IN (0,3) "
            "AND (input_sha256 IS NULL OR input_sha256 ~ '^sha256:[0-9a-f]{64}$') "
            "AND (result_sha256 IS NULL OR result_sha256 ~ '^sha256:[0-9a-f]{64}$') "
            "AND (workflow_id IS NULL) = (start_command_id IS NULL) "
            "AND (workflow_id IS NULL OR input_artifact_id IS NOT NULL)",
            name="ck_kakao_report_child_pins",
        ),
        CheckConstraint(
            "((state='WAITING' AND input_artifact_id IS NULL AND workflow_id IS NULL) "
            "OR (state='PREPARED' AND input_artifact_id IS NOT NULL AND workflow_id IS NULL) "
            "OR (state IN ('SUBMITTED','DRAFT_READY') AND workflow_id IS NOT NULL) "
            "OR state='FAILED') "
            "AND (result_artifact_id IS NOT NULL) = (state='DRAFT_READY') "
            "AND (completed_at IS NOT NULL) = (state IN ('DRAFT_READY','FAILED')) "
            "AND (error_code IS NOT NULL) = (state='FAILED') "
            "AND (error_code IS NULL OR error_code ~ '^KAKAO_REPORT_[A-Z0-9_]{2,80}$')",
            name="ck_kakao_report_child_state",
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
    # Mirror the existing DB constraints in composed metadata. Catalog's own flush
    # order does not depend on importing Workflow's ORM or traversing a relationship.
    workflow_id: Mapped[str | None] = mapped_column(
        String(41),
        ForeignKey(
            "workflow_instances.workflow_id",
            name="kakao_report_children_workflow_id_fkey",
            ondelete="RESTRICT",
            use_alter=True,
        ),
    )
    start_command_id: Mapped[str | None] = mapped_column(
        String(38),
        ForeignKey(
            "workflow_commands.command_id",
            name="kakao_report_children_start_command_id_fkey",
            ondelete="RESTRICT",
            use_alter=True,
        ),
    )
    result_artifact_id: Mapped[str | None] = mapped_column(String(41))
    result_artifact_revision_id: Mapped[str | None] = mapped_column(String(36))
    result_sha256: Mapped[str | None] = mapped_column(String(71))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(96))
