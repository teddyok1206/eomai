"""Add owner-scoped lists of exact source Item references."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261123_0098"
down_revision = "20261117_0097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "item_variation_lists",
        sa.Column("list_id", sa.String(46), primary_key=True),
        sa.Column(
            "operator_id",
            sa.String(41),
            sa.ForeignKey("operators.operator_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("creation_sha256", sa.String(71), nullable=False),
        sa.Column("last_change_key_sha256", sa.String(71), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("input_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "version >= 1 AND jsonb_typeof(input_json)='object' "
            "AND input_json->>'schema_version'='item-variation-list-input/1.0' "
            "AND jsonb_array_length(input_json->'targets') BETWEEN 1 AND 50 "
            "AND octet_length(input_json::text) <= 131072",
            name="ck_item_variation_list_input",
        ),
    )
    op.create_index(
        "ix_item_variation_lists_owner",
        "item_variation_lists",
        ["operator_id", sa.text("updated_at DESC"), sa.text("list_id DESC")],
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT EXISTS(SELECT 1 FROM item_variation_lists)"))
        .scalar_one()
    ):
        raise RuntimeError("user variation lists must be preserved before downgrade")
    op.drop_table("item_variation_lists")
