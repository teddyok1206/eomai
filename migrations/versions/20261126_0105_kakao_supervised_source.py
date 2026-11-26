"""Permit exact supervised capture identities and retain each source's wire version."""

import sqlalchemy as sa
from alembic import op

revision = "20261126_0105"
down_revision = "20261126_0104"
branch_labels = None
depends_on = None

_COMMANDS = "kakao_source_commands"
_REVISIONS = "kakao_source_revisions"
_ATTEMPT = "ck_kakao_source_command_attempt"
_MANIFEST = "ck_kakao_source_manifest_schema"
_V1 = "eom://schemas/kakao-archive/source-resolution-v1/1.0"
_V2 = "eom://schemas/kakao-archive/source-resolution-v2/2.0"


def upgrade() -> None:
    op.drop_constraint(_ATTEMPT, _COMMANDS, type_="check")
    op.alter_column(
        _COMMANDS, "capture_attempt_id", existing_type=sa.String(45), type_=sa.String(48)
    )
    op.create_check_constraint(
        _ATTEMPT, _COMMANDS, "capture_attempt_id ~ '^(kakaoattempt|kakaosupervised)_[0-9a-f]{32}$'"
    )
    op.add_column(
        _REVISIONS,
        sa.Column("manifest_schema_ref", sa.String(96), nullable=False, server_default=_V1),
    )
    op.create_check_constraint(_MANIFEST, _REVISIONS, f"manifest_schema_ref IN ('{_V1}', '{_V2}')")


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(
        sa.text(f"""
        SELECT EXISTS (SELECT 1 FROM {_COMMANDS} WHERE capture_attempt_id LIKE 'kakaosupervised_%'
          UNION ALL SELECT 1 FROM {_REVISIONS} WHERE manifest_schema_ref = :v2)
        """),
        {"v2": _V2},
    ):
        raise RuntimeError("KAKAO_SUPERVISED_SOURCE_DOWNGRADE_HAS_HISTORY")
    op.drop_constraint(_MANIFEST, _REVISIONS, type_="check")
    op.drop_column(_REVISIONS, "manifest_schema_ref")
    op.drop_constraint(_ATTEMPT, _COMMANDS, type_="check")
    op.alter_column(
        _COMMANDS, "capture_attempt_id", existing_type=sa.String(48), type_=sa.String(45)
    )
    op.create_check_constraint(
        _ATTEMPT, _COMMANDS, "capture_attempt_id ~ '^kakaoattempt_[0-9a-f]{32}$'"
    )
