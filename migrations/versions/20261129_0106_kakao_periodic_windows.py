"""Persist one Kakao periodic cursor and exact links to existing collection runs."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0106"
down_revision = "20261126_0105"
branch_labels = None
depends_on = None

_WINDOWS = "kakao_periodic_windows"
_ROOMS = "kakao_periodic_room_runs"


def upgrade() -> None:
    op.create_table(
        _WINDOWS,
        sa.Column("window_key", sa.String(71), primary_key=True),
        sa.Column("owner_operator_id", sa.String(41), nullable=False),
        sa.Column("source_binding_id", sa.String(45), nullable=False),
        sa.Column("policy_revision_id", sa.String(47), nullable=False),
        sa.Column("policy_sha256", sa.String(71), nullable=False),
        sa.Column("adapter_release_sha256", sa.String(71), nullable=False),
        sa.Column("plan_artifact_id", sa.String(41), nullable=False),
        sa.Column("plan_artifact_revision_id", sa.String(36), nullable=False),
        sa.Column("plan_sha256", sa.String(71), nullable=False),
        sa.Column("room_count", sa.Integer(), nullable=False),
        sa.Column("next_ordinal", sa.Integer(), nullable=False),
        sa.Column("recovery_number", sa.Integer(), nullable=False),
        sa.Column("unresolved_rooms", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("resource_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "owner_operator_id", "source_binding_id", "window_key", name="uq_kakao_periodic_owner"
        ),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_periodic_binding",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_binding_id", "policy_revision_id"],
            [
                "kakao_collection_policy_revisions.source_binding_id",
                "kakao_collection_policy_revisions.policy_revision_id",
            ],
            name="fk_kakao_periodic_policy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plan_artifact_id", "plan_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_periodic_plan",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "window_key ~ '^sha256:[0-9a-f]{64}$' AND "
            "plan_sha256 ~ '^sha256:[0-9a-f]{64}$' AND "
            "policy_sha256 ~ '^sha256:[0-9a-f]{64}$' AND "
            "adapter_release_sha256 ~ '^sha256:[0-9a-f]{64}$'",
            name="ck_kakao_periodic_hashes",
        ),
        sa.CheckConstraint(
            "0 <= unresolved_rooms AND unresolved_rooms <= next_ordinal AND "
            "next_ordinal <= room_count AND room_count <= 10000 AND "
            "recovery_number BETWEEN 0 AND 2147483646 AND "
            "resource_version BETWEEN 1 AND 2147483647 AND updated_at >= created_at",
            name="ck_kakao_periodic_cursor",
        ),
        sa.CheckConstraint(
            "(state IN ('OPEN','AUTH_REQUIRED') AND next_ordinal < room_count) OR "
            "(state = 'COMPLETED' AND next_ordinal = room_count AND unresolved_rooms = 0) OR "
            "(state = 'PARTIAL' AND next_ordinal = room_count AND unresolved_rooms > 0)",
            name="ck_kakao_periodic_state",
        ),
    )
    op.create_index(
        "uq_kakao_periodic_active_binding",
        _WINDOWS,
        ["source_binding_id"],
        unique=True,
        postgresql_where=sa.text("state IN ('OPEN','AUTH_REQUIRED')"),
    )
    op.create_table(
        _ROOMS,
        sa.Column("window_key", sa.String(71), primary_key=True),
        sa.Column("ordinal", sa.Integer(), primary_key=True),
        sa.Column("recovery_number", sa.Integer(), primary_key=True),
        sa.Column("owner_operator_id", sa.String(41), nullable=False),
        sa.Column("source_binding_id", sa.String(45), nullable=False),
        sa.Column("run_id", sa.String(41), nullable=False),
        sa.UniqueConstraint("run_id", name="uq_kakao_periodic_room_run"),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "window_key"],
            [
                "kakao_periodic_windows.owner_operator_id",
                "kakao_periodic_windows.source_binding_id",
                "kakao_periodic_windows.window_key",
            ],
            name="fk_kakao_periodic_room_window",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "run_id"],
            [
                "kakao_collection_runs.owner_operator_id",
                "kakao_collection_runs.source_binding_id",
                "kakao_collection_runs.run_id",
            ],
            name="fk_kakao_periodic_room_run",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "ordinal BETWEEN 0 AND 9999 AND recovery_number BETWEEN 0 AND 2147483646",
            name="ck_kakao_periodic_room_ordinal",
        ),
    )
    op.execute("""
        CREATE FUNCTION protect_kakao_periodic_window() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE child_state text;
        BEGIN
          IF TG_OP = 'INSERT' THEN
            IF NEW.next_ordinal = 0 AND NEW.unresolved_rooms = 0 AND NEW.recovery_number = 0 AND
               NEW.resource_version = 1 AND NEW.created_at = NEW.updated_at AND
               NEW.state IN ('OPEN','COMPLETED') THEN RETURN NEW; END IF;
          ELSIF TG_OP = 'UPDATE' THEN
            SELECT r.state INTO child_state FROM kakao_periodic_room_runs l
              JOIN kakao_collection_runs r ON r.run_id = l.run_id
              WHERE l.window_key = OLD.window_key AND l.ordinal = OLD.next_ordinal AND
                    l.recovery_number = OLD.recovery_number AND r.current_browser_run_id IS NULL;
            IF OLD.state = 'OPEN' AND NEW.resource_version = OLD.resource_version + 1 AND
               NEW.updated_at >= OLD.updated_at AND
               (to_jsonb(NEW) - ARRAY['next_ordinal','unresolved_rooms','state',
                                      'resource_version','updated_at']) =
               (to_jsonb(OLD) - ARRAY['next_ordinal','unresolved_rooms','state',
                                      'resource_version','updated_at']) AND
               ((NEW.state = 'AUTH_REQUIRED' AND child_state = 'FAILED' AND
                 NEW.next_ordinal = OLD.next_ordinal AND
                 NEW.unresolved_rooms = OLD.unresolved_rooms) OR
                (NEW.state <> 'AUTH_REQUIRED' AND NEW.next_ordinal = OLD.next_ordinal + 1 AND
                 child_state IN ('COMPLETED','PARTIAL','FAILED','CANCELLED') AND
                 NEW.unresolved_rooms = OLD.unresolved_rooms +
                   CASE WHEN child_state = 'COMPLETED' THEN 0 ELSE 1 END))
            THEN RETURN NEW; END IF;
          END IF;
          RAISE EXCEPTION 'KAKAO_PERIODIC_WINDOW_TRANSITION_INVALID';
        END $$;
        CREATE TRIGGER protect_kakao_periodic_window BEFORE INSERT OR UPDATE OR DELETE
          ON kakao_periodic_windows FOR EACH ROW EXECUTE FUNCTION protect_kakao_periodic_window();

        CREATE FUNCTION protect_kakao_periodic_room_run() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'INSERT' THEN
            PERFORM 1 FROM kakao_periodic_windows w JOIN kakao_collection_runs r
              ON r.run_id = NEW.run_id AND w.source_binding_id = r.source_binding_id AND
                 w.owner_operator_id = r.owner_operator_id
              WHERE w.window_key = NEW.window_key AND w.state = 'OPEN' AND
                    w.next_ordinal = NEW.ordinal AND w.recovery_number = NEW.recovery_number AND
                    r.state = 'QUEUED' AND r.idempotency_key LIKE 'kakao:periodic-room:%';
            IF FOUND THEN RETURN NEW; END IF;
          END IF;
          RAISE EXCEPTION 'KAKAO_PERIODIC_ROOM_LINK_INVALID';
        END $$;
        CREATE TRIGGER protect_kakao_periodic_room_run BEFORE INSERT OR UPDATE OR DELETE
          ON kakao_periodic_room_runs
          FOR EACH ROW EXECUTE FUNCTION protect_kakao_periodic_room_run();
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM kakao_periodic_windows)")):
        raise RuntimeError("KAKAO_PERIODIC_DOWNGRADE_HAS_HISTORY")
    op.drop_table(_ROOMS)
    op.drop_table(_WINDOWS)
    op.execute("DROP FUNCTION protect_kakao_periodic_room_run()")
    op.execute("DROP FUNCTION protect_kakao_periodic_window()")
