"""Separate an explicitly retained browser from its bounded viewer epochs."""

import sqlalchemy as sa
from alembic import op

revision = "20261130_0112"
down_revision = "20261129_0111"
branch_labels = None
depends_on = None

_WINDOW = "kakao_manual_windows"
_LEASE = "kakao_manual_sessions"
_SCOPE = ("owner_operator_id", "source_binding_id", "profile_id", "fence_epoch")


def upgrade() -> None:
    op.create_table(
        _WINDOW,
        sa.Column("browser_run_id", sa.String(48), primary_key=True),
        sa.Column("owner_operator_id", sa.String(41), nullable=False),
        sa.Column("source_binding_id", sa.String(45), nullable=False),
        sa.Column("profile_id", sa.String(45), nullable=False),
        sa.Column("fence_epoch", sa.Integer(), nullable=False),
        sa.Column("command_sha256", sa.String(71), nullable=False),
        sa.Column("dispatch_boot_id", sa.String(36), nullable=False),
        sa.Column("phase", sa.String(16), nullable=False),
        sa.Column("resource_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True)),
        sa.Column("browser_invocation_id", sa.String(32)),
        sa.Column("browser_pid", sa.Integer()),
        sa.Column("browser_monotonic_us", sa.BigInteger()),
        sa.Column("ended_reason", sa.String(32)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("profile_id", "fence_epoch", name="uq_kakao_manual_window_fence"),
        sa.UniqueConstraint("browser_run_id", *_SCOPE, name="uq_kakao_manual_window_scope"),
        sa.ForeignKeyConstraint(
            ("owner_operator_id", "profile_id"),
            ("kakao_profile_runtime.owner_operator_id", "kakao_profile_runtime.profile_id"),
            name="fk_kakao_manual_window_profile",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ("owner_operator_id", "source_binding_id"),
            (
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ),
            name="fk_kakao_manual_window_binding",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "browser_run_id ~ '^kakaobrowserrun_[0-9a-f]{32}$' AND "
            "command_sha256 ~ '^sha256:[0-9a-f]{64}$' AND "
            "fence_epoch >= 1 AND resource_version >= 1",
            name="ck_kakao_manual_window_identity",
        ),
        sa.CheckConstraint(
            "phase IN ('STARTING','OPEN','CLOSING','CLOSED') AND "
            "((phase = 'CLOSED') = (closed_at IS NOT NULL)) AND "
            "((phase IN ('CLOSING','CLOSED')) = (ended_reason IS NOT NULL)) AND "
            "(ended_reason IS NULL OR ended_reason IN "
            "('USER_ENDED','SOURCE_REVOKED','SESSION_REVOKED','RUNTIME_FAILED','EXPIRED')) AND "
            "(closed_at IS NULL OR closed_at >= COALESCE(opened_at, created_at))",
            name="ck_kakao_manual_window_phase",
        ),
        sa.CheckConstraint(
            "(phase <> 'OPEN' OR opened_at IS NOT NULL) AND "
            "(phase <> 'STARTING' OR opened_at IS NULL) AND "
            "((opened_at IS NULL AND browser_invocation_id IS NULL AND browser_pid IS NULL AND "
            "browser_monotonic_us IS NULL) OR "
            "(opened_at IS NOT NULL AND opened_at >= created_at AND "
            "browser_invocation_id IS NOT NULL AND browser_invocation_id ~ '^[0-9a-f]{32}$' AND "
            "browser_pid IS NOT NULL AND browser_pid > 0 AND "
            "browser_monotonic_us IS NOT NULL AND browser_monotonic_us > 0))",
            name="ck_kakao_manual_window_observed",
        ),
    )
    op.add_column(_LEASE, sa.Column("window_run_id", sa.String(48)))
    op.create_check_constraint(
        "ck_kakao_manual_window_run",
        _LEASE,
        "window_run_id IS NULL OR window_run_id = browser_run_id",
    )
    op.create_foreign_key(
        "fk_kakao_manual_session_window",
        _LEASE,
        _WINDOW,
        ("window_run_id", *_SCOPE),
        ("browser_run_id", *_SCOPE),
        ondelete="RESTRICT",
    )
    op.drop_constraint("uq_kakao_manual_fence", _LEASE, type_="unique")
    op.create_index(
        "uq_kakao_manual_bounded_fence",
        _LEASE,
        ("profile_id", "fence_epoch"),
        unique=True,
        postgresql_where=sa.text("window_run_id IS NULL"),
    )
    op.create_index(
        "uq_kakao_manual_viewer_epoch",
        _LEASE,
        ("window_run_id", "gateway_epoch"),
        unique=True,
        postgresql_where=sa.text("window_run_id IS NOT NULL"),
    )
    op.execute("""
        CREATE FUNCTION protect_kakao_manual_window() RETURNS trigger LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'INSERT' AND NEW.phase = 'STARTING' AND NEW.resource_version = 1
            THEN RETURN NEW; END IF;
            IF TG_OP = 'UPDATE' AND OLD.browser_run_id = NEW.browser_run_id
              AND OLD.owner_operator_id = NEW.owner_operator_id
              AND OLD.source_binding_id = NEW.source_binding_id AND OLD.profile_id = NEW.profile_id
              AND OLD.fence_epoch = NEW.fence_epoch AND OLD.command_sha256 = NEW.command_sha256
              AND OLD.dispatch_boot_id = NEW.dispatch_boot_id AND OLD.created_at = NEW.created_at
              AND NEW.resource_version = OLD.resource_version + 1
              AND ((OLD.phase = 'STARTING' AND NEW.phase IN ('OPEN','CLOSING')) OR
                   (OLD.phase = 'OPEN' AND NEW.phase = 'CLOSING') OR
                   (OLD.phase = 'CLOSING' AND NEW.phase = 'CLOSED'))
              AND ((OLD.phase = 'STARTING' AND NEW.phase = 'OPEN') OR
                   ROW(OLD.opened_at,OLD.browser_invocation_id,OLD.browser_pid,OLD.browser_monotonic_us)
                      IS NOT DISTINCT FROM
                   ROW(NEW.opened_at,NEW.browser_invocation_id,NEW.browser_pid,NEW.browser_monotonic_us))
              AND (OLD.ended_reason IS NULL OR OLD.ended_reason = NEW.ended_reason)
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'KAKAO_MANUAL_WINDOW_INVALID_OR_IMMUTABLE';
        END $$;
        CREATE TRIGGER protect_kakao_manual_window
          BEFORE INSERT OR UPDATE OR DELETE ON kakao_manual_windows
          FOR EACH ROW EXECUTE FUNCTION protect_kakao_manual_window();
        CREATE FUNCTION protect_kakao_manual_viewer_window() RETURNS trigger LANGUAGE plpgsql
        AS $$
        BEGIN
            IF OLD.window_run_id IS DISTINCT FROM NEW.window_run_id THEN
                RAISE EXCEPTION 'KAKAO_MANUAL_VIEWER_WINDOW_IMMUTABLE';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER protect_kakao_manual_viewer_window
          BEFORE UPDATE OF window_run_id ON kakao_manual_sessions
          FOR EACH ROW EXECUTE FUNCTION protect_kakao_manual_viewer_window();
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM kakao_manual_windows)")):
        raise RuntimeError("KAKAO_MANUAL_WINDOW_HISTORY_PRESENT")
    op.create_unique_constraint("uq_kakao_manual_fence", _LEASE, ("profile_id", "fence_epoch"))
    op.drop_index("uq_kakao_manual_viewer_epoch", table_name=_LEASE)
    op.drop_index("uq_kakao_manual_bounded_fence", table_name=_LEASE)
    op.drop_constraint("fk_kakao_manual_session_window", _LEASE, type_="foreignkey")
    op.drop_constraint("ck_kakao_manual_window_run", _LEASE, type_="check")
    op.execute("DROP TRIGGER protect_kakao_manual_viewer_window ON kakao_manual_sessions")
    op.execute("DROP FUNCTION protect_kakao_manual_viewer_window()")
    op.drop_column(_LEASE, "window_run_id")
    op.drop_table(_WINDOW)
    op.execute("DROP FUNCTION protect_kakao_manual_window()")
