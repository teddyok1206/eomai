"""Add Q&A as a built-in role without seeding any operator or channel assignment."""

from hashlib import sha256

import sqlalchemy as sa
from alembic import op

revision = "20261126_0101"
down_revision = "20261126_0100"
branch_labels = None
depends_on = None


def _stable_id(prefix: str, key: str) -> str:
    return prefix + sha256(f"eom-api-v1:{prefix}:{key}".encode()).hexdigest()[:32]


_ROLE = _stable_id("role_", "QNA")
_ADMIN = _stable_id("role_", "ADMIN")
_PERMISSION = _stable_id("permission_", "kakao_archive:qa")
_SYSTEM_READ = _stable_id("permission_", "system:read")


def upgrade() -> None:
    op.bulk_insert(
        sa.table(
            "roles",
            sa.column("role_id", sa.String),
            sa.column("role_key", sa.String),
            sa.column("display_name", sa.String),
            sa.column("description", sa.String),
            sa.column("built_in", sa.Boolean),
        ),
        [
            {
                "role_id": _ROLE,
                "role_key": "QNA",
                "display_name": "Q&A",
                "description": "Assigned-channel KakaoTalk student roster and Q&A work",
                "built_in": True,
            }
        ],
    )
    op.bulk_insert(
        sa.table(
            "permissions",
            sa.column("permission_id", sa.String),
            sa.column("permission_key", sa.String),
            sa.column("description", sa.String),
        ),
        [
            {
                "permission_id": _PERMISSION,
                "permission_key": "kakao_archive:qa",
                "description": "Perform assigned-channel KakaoTalk Q&A and roster intake",
            }
        ],
    )
    op.bulk_insert(
        sa.table(
            "role_permissions",
            sa.column("role_id", sa.String),
            sa.column("permission_id", sa.String),
        ),
        [
            {"role_id": _ROLE, "permission_id": _SYSTEM_READ},
            {"role_id": _ROLE, "permission_id": _PERMISSION},
            {"role_id": _ADMIN, "permission_id": _PERMISSION},
        ],
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.execute(
        sa.text("SELECT EXISTS(SELECT 1 FROM operator_role_assignments WHERE role_id=:role)"),
        {"role": _ROLE},
    ).scalar_one():
        raise RuntimeError("KAKAO_QNA_ROLE_DOWNGRADE_REQUIRES_NO_ASSIGNMENT_HISTORY")
    connection.execute(
        sa.text("DELETE FROM role_permissions WHERE role_id=:role OR permission_id=:permission"),
        {"role": _ROLE, "permission": _PERMISSION},
    )
    connection.execute(
        sa.text("DELETE FROM permissions WHERE permission_id=:permission"),
        {"permission": _PERMISSION},
    )
    connection.execute(sa.text("DELETE FROM roles WHERE role_id=:role"), {"role": _ROLE})
