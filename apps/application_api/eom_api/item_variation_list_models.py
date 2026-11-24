"""Storage mapping for user-owned, pointer-only variation drafts."""

from datetime import datetime
from typing import Any

from eom_orchestrator.models import Base
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class ItemVariationListRecord(Base):
    __tablename__ = "item_variation_lists"
    __table_args__ = (
        CheckConstraint(
            "version >= 1 AND jsonb_typeof(input_json)='object' "
            "AND COALESCE(((input_json->>'schema_version'='item-variation-list-input/1.0' "
            "AND jsonb_typeof(input_json->'targets')='array' "
            "AND jsonb_array_length(input_json->'targets') BETWEEN 1 AND 50) "
            "OR (input_json->>'schema_version'='item-production-list-input/2.0' "
            "AND jsonb_typeof(input_json->'entries')='array' "
            "AND jsonb_array_length(input_json->'entries') BETWEEN 1 AND 50)), false) "
            "AND octet_length(input_json::text) <= 655360",
            name="ck_item_variation_list_input",
        ),
        Index(
            "ix_item_variation_lists_owner",
            "operator_id",
            text("updated_at DESC"),
            text("list_id DESC"),
        ),
    )

    list_id: Mapped[str] = mapped_column(String(46), primary_key=True)
    operator_id: Mapped[str] = mapped_column(
        ForeignKey("operators.operator_id", ondelete="RESTRICT"), nullable=False
    )
    creation_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    last_change_key_sha256: Mapped[str | None] = mapped_column(String(71), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    input_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
