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
    op.create_table(
        "item_variation_runs",
        sa.Column("run_id", sa.String(45), primary_key=True),
        sa.Column(
            "operator_id",
            sa.String(41),
            sa.ForeignKey("operators.operator_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "list_id",
            sa.String(46),
            sa.ForeignKey("item_variation_lists.list_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("list_version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("variation_level", sa.String(7), nullable=False),
        sa.Column("target_count", sa.Integer(), nullable=False),
        sa.Column("controls_json", postgresql.JSONB(), nullable=False),
        sa.Column("intent_sha256", sa.String(71), nullable=False),
        sa.Column("merge_job_id", sa.String(36), nullable=True),
        sa.Column("merge_error_code", sa.String(128), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "list_version >= 1 AND target_count BETWEEN 1 AND 50 "
            "AND variation_level IN ('SHALLOW', 'DEEP') "
            "AND jsonb_typeof(controls_json) = 'object' "
            "AND octet_length(controls_json::text) <= 4096 "
            "AND (merge_job_id IS NULL OR merge_error_code IS NULL)",
            name="ck_item_variation_run_order",
        ),
    )
    op.create_index(
        "ix_item_variation_runs_owner_list",
        "item_variation_runs",
        ["operator_id", "list_id", sa.text("created_at DESC"), sa.text("run_id DESC")],
    )
    op.create_table(
        "item_variation_run_children",
        sa.Column(
            "run_id",
            sa.String(45),
            sa.ForeignKey("item_variation_runs.run_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("ordinal", sa.Integer(), primary_key=True),
        sa.Column("target_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "queued_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("claim_token", sa.String(32), nullable=True),
        sa.Column("claim_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("workflow_id", sa.String(41), nullable=True),
        sa.Column("registration_json", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("error_code", sa.String(128), nullable=True),
        sa.Column("hwpx_build_id", sa.String(42), nullable=True),
        sa.Column("hwpx_error_code", sa.String(128), nullable=True),
        sa.UniqueConstraint("workflow_id", name="uq_item_variation_child_workflow"),
        sa.CheckConstraint(
            "ordinal BETWEEN 1 AND 50 AND octet_length(target_json::text) <= 4096 "
            "AND (registration_json IS NULL OR octet_length(registration_json::text) <= 4096)",
            name="ck_item_variation_child_metadata",
        ),
        sa.CheckConstraint(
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
    )
    op.create_index(
        "ix_item_variation_child_queue",
        "item_variation_run_children",
        ["queued_at", "run_id", "ordinal"],
        postgresql_where=sa.text("state = 'QUEUED'"),
    )
    op.create_index(
        "ix_item_variation_child_output",
        "item_variation_run_children",
        ["queued_at", "run_id", "ordinal"],
        postgresql_where=sa.text(
            "state = 'REGISTERED' AND hwpx_build_id IS NULL AND hwpx_error_code IS NULL"
        ),
    )
    op.create_index(
        "ix_item_variation_child_active",
        "item_variation_run_children",
        ["state", "claim_until"],
        postgresql_where=sa.text("state IN ('ADMITTING','GENERATING')"),
    )
    op.create_index(
        "ix_jobs_variation_hwpx_ready",
        "jobs",
        ["created_at", "job_id"],
        postgresql_where=sa.text(
            "task_type = 'variation-hwpx-assembly' AND status IN ('CREATED','COMMITTING')"
        ),
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT EXISTS(SELECT 1 FROM item_variation_lists)"))
        .scalar_one()
    ):
        raise RuntimeError("user variation lists must be preserved before downgrade")
    op.drop_table("item_variation_run_children")
    op.drop_table("item_variation_runs")
    op.drop_table("item_variation_lists")
    op.drop_index("ix_jobs_variation_hwpx_ready", table_name="jobs")
