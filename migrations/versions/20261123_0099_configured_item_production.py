"""Allow configured production orders and replayable Catalog evidence preparation."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261123_0099"
down_revision = "20261123_0098"
branch_labels = None
depends_on = None

_OLD_LIST = (
    "version >= 1 AND jsonb_typeof(input_json)='object' "
    "AND input_json->>'schema_version'='item-variation-list-input/1.0' "
    "AND jsonb_array_length(input_json->'targets') BETWEEN 1 AND 50 "
    "AND octet_length(input_json::text) <= 131072"
)
_NEW_LIST = (
    "version >= 1 AND jsonb_typeof(input_json)='object' "
    "AND COALESCE(((input_json->>'schema_version'='item-variation-list-input/1.0' "
    "AND jsonb_typeof(input_json->'targets')='array' "
    "AND jsonb_array_length(input_json->'targets') BETWEEN 1 AND 50) "
    "OR (input_json->>'schema_version'='item-production-list-input/2.0' "
    "AND jsonb_typeof(input_json->'entries')='array' "
    "AND jsonb_array_length(input_json->'entries') BETWEEN 1 AND 50)), false) "
    "AND octet_length(input_json::text) <= 655360"
)
_RUN = (
    "list_version >= 1 AND target_count BETWEEN 1 AND 50 "
    "AND variation_level IN ({modes}) "
    "AND jsonb_typeof(controls_json) = 'object' "
    "AND octet_length(controls_json::text) <= 4096 "
    "AND (merge_job_id IS NULL OR merge_error_code IS NULL)"
)
_CHILD = (
    "ordinal BETWEEN 1 AND 50 AND octet_length(target_json::text) <= {limit} "
    "{additional}AND (registration_json IS NULL OR octet_length(registration_json::text) <= 4096)"
)


def _replace_checks(*, configured: bool) -> None:
    for table, name, expression in (
        (
            "item_variation_lists",
            "ck_item_variation_list_input",
            _NEW_LIST if configured else _OLD_LIST,
        ),
        (
            "item_variation_runs",
            "ck_item_variation_run_order",
            _RUN.format(modes="'NEW', 'SHALLOW', 'DEEP'" if configured else "'SHALLOW', 'DEEP'"),
        ),
        (
            "item_variation_run_children",
            "ck_item_variation_child_metadata",
            _CHILD.format(
                limit=16384 if configured else 4096,
                additional="AND admission_attempts >= 0 " if configured else "",
            ),
        ),
    ):
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, expression)


def upgrade() -> None:
    child = "item_variation_run_children"
    op.add_column(
        child, sa.Column("admission_attempts", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(child, sa.Column("admission_error_code", sa.String(128), nullable=True))
    _replace_checks(configured=True)
    op.create_table(
        "item_production_evidence_preparations",
        sa.Column("idempotency_key", sa.String(128), primary_key=True),
        sa.Column("outer_request_sha256", sa.String(71), nullable=False),
        sa.Column("command_json", postgresql.JSONB(), nullable=False),
        sa.Column("prepared_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outer_request_sha256 ~ '^sha256:[0-9a-f]{64}$' "
            "AND jsonb_typeof(command_json) = 'object' "
            "AND octet_length(command_json::text) <= 16384",
            name="ck_item_production_evidence_preparation",
        ),
    )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM item_production_evidence_preparations) "
            "OR EXISTS (SELECT 1 FROM item_variation_lists WHERE input_json->>'schema_version' "
            "= 'item-production-list-input/2.0') "
            "OR EXISTS (SELECT 1 FROM item_variation_runs WHERE controls_json #>> "
            "'{input,schema_version}' = 'item-production-run-input/2.0') "
            "OR EXISTS (SELECT 1 FROM item_variation_run_children WHERE admission_attempts > 0)"
        )
    ):
        raise RuntimeError("configured production history cannot be removed by downgrade")
    _replace_checks(configured=False)
    op.drop_column("item_variation_run_children", "admission_error_code")
    op.drop_column("item_variation_run_children", "admission_attempts")
    op.drop_table("item_production_evidence_preparations")
