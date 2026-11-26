"""Support keyset pagination over one owner's report history."""

from alembic import op

revision = "20261126_0104"
down_revision = "20261126_0103"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_kakao_report_history",
        "kakao_report_batches",
        ["owner_operator_id", "source_binding_id", "created_at", "batch_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_kakao_report_history", table_name="kakao_report_batches")
