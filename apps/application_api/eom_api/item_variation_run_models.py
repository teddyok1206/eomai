"""Immutable execution orders and fenced child observations."""

from datetime import datetime
from typing import Any

from eom_orchestrator.models import Base
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class ItemVariationRunRecord(Base):
    __tablename__ = "item_variation_runs"
    __table_args__ = (
        CheckConstraint(
            "list_version >= 1 AND target_count BETWEEN 1 AND 50 "
            "AND variation_level IN ('NEW', 'SHALLOW', 'DEEP') "
            "AND jsonb_typeof(controls_json) = 'object' "
            "AND octet_length(controls_json::text) <= 4096 "
            "AND (merge_job_id IS NULL OR merge_error_code IS NULL)",
            name="ck_item_variation_run_order",
        ),
        Index(
            "ix_item_variation_runs_owner_list",
            "operator_id",
            "list_id",
            text("created_at DESC"),
            text("run_id DESC"),
        ),
    )

    run_id: Mapped[str] = mapped_column(String(45), primary_key=True)
    operator_id: Mapped[str] = mapped_column(
        ForeignKey("operators.operator_id", ondelete="RESTRICT"), nullable=False
    )
    list_id: Mapped[str] = mapped_column(
        ForeignKey("item_variation_lists.list_id", ondelete="RESTRICT"), nullable=False
    )
    list_version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    variation_level: Mapped[str] = mapped_column(String(7), nullable=False)
    target_count: Mapped[int] = mapped_column(Integer, nullable=False)
    controls_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    intent_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    merge_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    merge_error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ItemVariationChildRecord(Base):
    __tablename__ = "item_variation_run_children"
    __table_args__ = (
        UniqueConstraint("workflow_id", name="uq_item_variation_child_workflow"),
        CheckConstraint(
            "ordinal BETWEEN 1 AND 50 AND octet_length(target_json::text) <= 16384 "
            "AND admission_attempts >= 0 "
            "AND (registration_json IS NULL OR octet_length(registration_json::text) <= 4096)",
            name="ck_item_variation_child_metadata",
        ),
        CheckConstraint(
            "state IN ('QUEUED','ADMITTING','GENERATING','REGISTERED','FAILED') "
            "AND (claim_token IS NULL) = (claim_until IS NULL) "
            "AND (state = 'ADMITTING') = (claim_token IS NOT NULL) "
            "AND (state = 'FAILED') = (error_code IS NOT NULL) "
            "AND (state = 'REGISTERED') = (registration_json IS NOT NULL) "
            "AND (state NOT IN ('GENERATING','REGISTERED') OR workflow_id IS NOT NULL) "
            "AND (state NOT IN ('QUEUED','ADMITTING') OR workflow_id IS NULL) "
            "AND ((hwpx_build_id IS NULL AND hwpx_error_code IS NULL) OR state = 'REGISTERED') "
            "AND (hwpx_build_id IS NULL OR hwpx_error_code IS NULL)",
            name="ck_item_variation_child_state",
        ),
        Index(
            "ix_item_variation_child_queue",
            "queued_at",
            "run_id",
            "ordinal",
            postgresql_where=text("state = 'QUEUED'"),
        ),
        Index(
            "ix_item_variation_child_output",
            "queued_at",
            "run_id",
            "ordinal",
            postgresql_where=text(
                "state = 'REGISTERED' AND hwpx_build_id IS NULL AND hwpx_error_code IS NULL"
            ),
        ),
        Index(
            "ix_item_variation_child_active",
            "state",
            "claim_until",
            postgresql_where=text("state IN ('ADMITTING','GENERATING')"),
        ),
    )

    run_id: Mapped[str] = mapped_column(
        ForeignKey("item_variation_runs.run_id", ondelete="RESTRICT"), primary_key=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    state: Mapped[str] = mapped_column(String(12), nullable=False)
    claim_token: Mapped[str | None] = mapped_column(String(32), nullable=True)
    claim_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    admission_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    admission_error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    workflow_id: Mapped[str | None] = mapped_column(String(41), nullable=True)
    registration_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    hwpx_build_id: Mapped[str | None] = mapped_column(String(42), nullable=True)
    hwpx_error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
