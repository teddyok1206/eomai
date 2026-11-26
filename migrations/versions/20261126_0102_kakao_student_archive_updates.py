"""Persist exact derived archive obligations without storing any conversation content."""

import sqlalchemy as sa
from alembic import op

revision = "20261126_0102"
down_revision = "20261126_0101"
branch_labels = None
depends_on = None

_TABLE = "kakao_student_archive_updates"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("source_revision_id", sa.String(47), primary_key=True),
        sa.Column("room_id", sa.String(42), nullable=False),
        sa.Column("mapping_revision_id", sa.String(48), nullable=False),
        sa.Column("student_id", sa.String(45), nullable=False),
        sa.Column("label_revision_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(96)),
        sa.ForeignKeyConstraint(
            ["room_id", "source_revision_id"],
            ["kakao_source_revisions.room_id", "kakao_source_revisions.source_revision_id"],
            name="fk_kakao_archive_update_source",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["room_id", "mapping_revision_id"],
            [
                "kakao_room_mapping_revisions.room_id",
                "kakao_room_mapping_revisions.mapping_revision_id",
            ],
            name="fk_kakao_archive_update_mapping",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["student_id", "label_revision_id"],
            [
                "kakao_student_display_revisions.student_id",
                "kakao_student_display_revisions.display_revision_id",
            ],
            name="fk_kakao_archive_update_student",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "attempt_count BETWEEN 0 AND 32767 AND "
            "(last_error IS NULL OR last_error ~ '^[A-Z][A-Z0-9_]{2,95}$')",
            name="ck_kakao_archive_update_attempt",
        ),
        sa.CheckConstraint(
            "(state = 'PENDING' AND next_attempt_at IS NOT NULL AND completed_at IS NULL) OR "
            "(state = 'PUBLISHED' AND next_attempt_at IS NULL AND completed_at IS NOT NULL "
            "AND last_error IS NULL) OR "
            "(state = 'WITHHELD' AND next_attempt_at IS NULL AND completed_at IS NOT NULL "
            "AND last_error IS NOT NULL)",
            name="ck_kakao_archive_update_state",
        ),
    )
    op.create_index(
        "ix_kakao_archive_update_due",
        _TABLE,
        ["next_attempt_at", "source_revision_id"],
        postgresql_where=sa.text("state = 'PENDING'"),
    )
    op.create_index(
        "ix_kakao_archive_update_student_pending",
        _TABLE,
        ["student_id", "created_at", "source_revision_id"],
        postgresql_where=sa.text("state = 'PENDING'"),
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT EXISTS(SELECT 1 FROM kakao_student_archive_updates)"))
        .scalar_one()
    ):
        raise RuntimeError("KAKAO_STUDENT_ARCHIVE_DOWNGRADE_REQUIRES_EMPTY_UPDATES")
    op.drop_table(_TABLE)
