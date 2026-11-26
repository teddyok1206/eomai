"""Private school choices, scoped roster staff, and encrypted current contacts."""

import sqlalchemy as sa
from alembic import op

revision = "20261126_0100"
down_revision = "20261123_0099"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kakao_roster_schools",
        sa.Column("school_id", sa.String(44), primary_key=True),
        sa.Column(
            "owner_operator_id",
            sa.String(41),
            sa.ForeignKey("operators.operator_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(128), nullable=False),
        sa.Column("area", sa.String(96)),
        sa.Column("normalized_name", sa.String(256), nullable=False),
        sa.Column("normalized_area", sa.String(256), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by",
            sa.String(41),
            sa.ForeignKey("operators.operator_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "school_id ~ '^kakaoschool_[0-9a-f]{32}$'", name="ck_kakao_roster_school_id"
        ),
        sa.CheckConstraint(
            "length(btrim(display_name)) > 0 AND display_name !~ '[[:cntrl:]]' AND "
            "(area IS NULL OR (length(btrim(area)) > 0 AND area !~ '[[:cntrl:]]'))",
            name="ck_kakao_roster_school_label",
        ),
        sa.CheckConstraint(
            "length(normalized_name) > 0 AND ((area IS NULL) = (normalized_area = ''))",
            name="ck_kakao_roster_school_key",
        ),
        sa.UniqueConstraint("owner_operator_id", "school_id", name="uq_kakao_roster_school_owner"),
        sa.UniqueConstraint(
            "owner_operator_id",
            "normalized_name",
            "normalized_area",
            name="uq_kakao_roster_school_key",
        ),
    )
    op.create_table(
        "kakao_roster_staff_grants",
        sa.Column("source_binding_id", sa.String(45), primary_key=True),
        sa.Column(
            "staff_operator_id",
            sa.String(41),
            sa.ForeignKey("operators.operator_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("owner_operator_id", sa.String(41), nullable=False),
        sa.Column("resource_version", sa.Integer(), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_roster_grant_binding",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "owner_operator_id <> staff_operator_id AND resource_version >= 1 AND "
            "(revoked_at IS NULL OR revoked_at >= granted_at)",
            name="ck_kakao_roster_grant_state",
        ),
    )
    op.create_index(
        "ix_kakao_roster_grants_active_staff",
        "kakao_roster_staff_grants",
        ["staff_operator_id", "source_binding_id"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_table(
        "kakao_student_roster_profiles",
        sa.Column("student_id", sa.String(45), primary_key=True),
        sa.Column("owner_operator_id", sa.String(41), nullable=False),
        sa.Column("source_binding_id", sa.String(45), nullable=False),
        sa.Column("school_id", sa.String(44), nullable=False),
        sa.Column("sealed_phone", sa.LargeBinary(), nullable=False),
        sa.Column("seal_key_id", sa.String(32), nullable=False),
        sa.Column("phone_last4", sa.String(4), nullable=False),
        sa.Column("resource_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by",
            sa.String(41),
            sa.ForeignKey("operators.operator_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "updated_by",
            sa.String(41),
            sa.ForeignKey("operators.operator_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "student_id"],
            ["kakao_students.owner_operator_id", "kakao_students.student_id"],
            name="fk_kakao_roster_profile_student",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_roster_profile_binding",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "school_id"],
            ["kakao_roster_schools.owner_operator_id", "kakao_roster_schools.school_id"],
            name="fk_kakao_roster_profile_school",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "resource_version >= 1 AND updated_at >= created_at",
            name="ck_kakao_roster_profile_revision",
        ),
        sa.CheckConstraint(
            "phone_last4 ~ '^[0-9]{4}$' AND seal_key_id ~ '^[A-Za-z0-9_-]{1,32}$' AND "
            "octet_length(sealed_phone) BETWEEN 32 AND 128",
            name="ck_kakao_roster_phone_envelope",
        ),
    )
    op.create_index(
        "ix_kakao_roster_profiles_binding_student",
        "kakao_student_roster_profiles",
        ["source_binding_id", "student_id"],
    )


def downgrade() -> None:
    # A reversal is for empty, unactivated installs only. Never erase this directory as a rollback.
    tables = ("kakao_student_roster_profiles", "kakao_roster_staff_grants", "kakao_roster_schools")
    connection = op.get_bind()
    for table in tables:
        if connection.execute(sa.text(f"SELECT EXISTS(SELECT 1 FROM {table})")).scalar_one():
            raise RuntimeError("KAKAO_ROSTER_DOWNGRADE_REQUIRES_EMPTY_TABLES")
    op.drop_index("ix_kakao_roster_profiles_binding_student", "kakao_student_roster_profiles")
    op.drop_index("ix_kakao_roster_grants_active_staff", "kakao_roster_staff_grants")
    for table in tables:
        op.drop_table(table)
