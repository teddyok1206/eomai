"""Pin the origin of external AI Items and issue a logical five-digit reference."""

import sqlalchemy as sa
from alembic import op

revision = "20261203_0113"
down_revision = "20261130_0112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("items", sa.Column("intake_channel", sa.String(16), nullable=True))
    op.create_check_constraint(
        "ck_item_intake_channel",
        "items",
        "intake_channel IS NULL OR (intake_channel = 'EXTERNAL_AI' "
        "AND human_reference_code IS NOT NULL AND human_reference_code ~ '^[0-9]{5}$')",
    )
    op.create_index(
        "ix_item_external_ai_channel",
        "items",
        ["intake_channel", "current_revision_id"],
        postgresql_where=sa.text("intake_channel IS NOT NULL"),
    )
    op.create_index(
        "ix_external_item_source_external_number", "external_item_sources", ["external_number"]
    )
    op.create_index(
        "ix_native_material_original_number",
        "item_revisions",
        [sa.text("(metadata_json ->> 'external_number')")],
        postgresql_where=sa.text("item_type_key = 'uploaded-material-item'"),
    )
    op.execute(
        "CREATE SEQUENCE item_human_reference_number_seq START WITH 99999 "
        "INCREMENT BY -1 MINVALUE 10000 MAXVALUE 99999 NO CYCLE"
    )


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM items WHERE intake_channel IS NOT NULL) THEN
                RAISE EXCEPTION 'External AI item provenance must be preserved';
            END IF;
        END
        $$;
    """)
    op.execute("DROP SEQUENCE item_human_reference_number_seq")
    op.drop_index("ix_native_material_original_number", table_name="item_revisions")
    op.drop_index("ix_external_item_source_external_number", table_name="external_item_sources")
    op.drop_index("ix_item_external_ai_channel", table_name="items")
    op.drop_constraint("ck_item_intake_channel", "items", type_="check")
    op.drop_column("items", "intake_channel")
