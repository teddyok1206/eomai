"""Record a fresh owned manual proof before reopening one paused periodic cursor."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0110"
down_revision = "20261129_0109"
branch_labels = None
depends_on = None

_TABLE = "kakao_periodic_resumes"


def _protect_window(*, recovery: bool) -> None:
    # A normal cursor step must continue to reject all changes to the recovery counter.
    reopen = (
        """
           IF OLD.state = 'AUTH_REQUIRED' AND NEW.state = 'OPEN' AND
              NEW.resource_version = OLD.resource_version + 1 AND
              NEW.recovery_number = OLD.recovery_number + 1 AND NEW.updated_at >= OLD.updated_at AND
              (to_jsonb(NEW) - ARRAY['recovery_number','state','resource_version','updated_at']) =
              (to_jsonb(OLD) - ARRAY['recovery_number','state','resource_version','updated_at']) AND
              EXISTS (
                  SELECT 1 FROM kakao_periodic_resumes rr
                    JOIN kakao_periodic_room_runs l ON l.window_key = rr.window_key AND
                         l.ordinal = rr.ordinal AND l.recovery_number = OLD.recovery_number
                    JOIN kakao_collection_runs r ON r.run_id = l.run_id
                    JOIN kakao_collection_tasks t ON t.run_id = r.run_id AND
                         t.ordinal = 1 AND t.room_id = r.anchor_room_id
                    JOIN kakao_collection_attempts a ON a.task_id = t.task_id AND
                         a.run_id = r.run_id AND a.room_id = t.room_id
                    JOIN kakao_collection_browsers b ON b.browser_run_id = a.browser_run_id
                    JOIN kakao_manual_sessions m ON m.lease_id = rr.manual_lease_id AND
                         m.owner_operator_id = rr.owner_operator_id AND
                         m.source_binding_id = rr.source_binding_id AND m.profile_id = b.profile_id
                    JOIN kakao_profile_runtime p ON p.profile_id = m.profile_id AND
                         p.owner_operator_id = m.owner_operator_id AND
                         p.source_binding_id = m.source_binding_id
                  WHERE rr.window_key = OLD.window_key
                    AND rr.expected_window_version = OLD.resource_version
                    AND rr.ordinal = OLD.next_ordinal
                    AND rr.recovery_number = NEW.recovery_number
                    AND rr.unresolved_rooms = OLD.unresolved_rooms
                    AND rr.accepted_at = NEW.updated_at AND rr.failed_run_id = r.run_id
                    AND r.state = 'FAILED' AND r.current_browser_run_id IS NULL
                    AND t.state = 'FAILED' AND a.state = 'RESULT_ACCEPTED'
                    AND a.result_status = 'FAILED' AND a.error_code = 'AUTH_REQUIRED'
                    AND b.phase = 'CLOSED' AND b.close_kind = 'STOPPED' AND b.run_id = r.run_id
                    AND b.fence_epoch < m.fence_epoch AND b.closed_at <= m.created_at
                    AND m.created_at >= OLD.updated_at AND m.phase = 'ENDED'
                    AND m.ended_reason = 'USER_ENDED' AND m.last_error IS NULL
                    AND m.closed_at <= NEW.updated_at AND m.browser_observed_at IS NOT NULL
                    AND m.grant_revision > 0 AND p.fence_epoch = m.fence_epoch
                    AND p.mode = 'STOPPED' AND p.current_lease_id IS NULL
                    AND p.current_collection_browser_run_id IS NULL
              )
           THEN RETURN NEW; END IF;
    """
        if recovery
        else ""
    )
    op.execute(f"""
        CREATE OR REPLACE FUNCTION protect_kakao_periodic_window()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE child_state text;
        BEGIN
          IF TG_OP = 'INSERT' THEN
            IF NEW.next_ordinal = 0 AND NEW.unresolved_rooms = 0 AND NEW.recovery_number = 0 AND
               NEW.resource_version = 1 AND NEW.created_at = NEW.updated_at AND
               NEW.state IN ('OPEN','COMPLETED') THEN RETURN NEW; END IF;
          ELSIF TG_OP = 'UPDATE' THEN
            {reopen}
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
    """)


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("window_key", sa.String(71), primary_key=True),
        sa.Column("expected_window_version", sa.Integer(), primary_key=True),
        sa.Column("owner_operator_id", sa.String(41), nullable=False),
        sa.Column("source_binding_id", sa.String(45), nullable=False),
        sa.Column("failed_run_id", sa.String(41), nullable=False),
        sa.Column("manual_lease_id", sa.String(49), nullable=False),
        sa.Column("observation_artifact_id", sa.String(41), nullable=False),
        sa.Column("observation_artifact_revision_id", sa.String(36), nullable=False),
        sa.Column("observation_sha256", sa.String(71), nullable=False),
        sa.Column("request_sha256", sa.String(71), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("recovery_number", sa.Integer(), nullable=False),
        sa.Column("unresolved_rooms", sa.Integer(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("manual_lease_id", name="uq_kakao_periodic_resume_manual"),
        sa.UniqueConstraint("failed_run_id", name="uq_kakao_periodic_resume_failed_run"),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "window_key"],
            [
                "kakao_periodic_windows.owner_operator_id",
                "kakao_periodic_windows.source_binding_id",
                "kakao_periodic_windows.window_key",
            ],
            name="fk_kakao_periodic_resume_window",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "failed_run_id"],
            [
                "kakao_collection_runs.owner_operator_id",
                "kakao_collection_runs.source_binding_id",
                "kakao_collection_runs.run_id",
            ],
            name="fk_kakao_periodic_resume_failed",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "manual_lease_id"],
            ["kakao_manual_sessions.owner_operator_id", "kakao_manual_sessions.lease_id"],
            name="fk_kakao_periodic_resume_manual",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["observation_artifact_id", "observation_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_periodic_resume_proof",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "expected_window_version BETWEEN 1 AND 2147483646 AND "
            "recovery_number BETWEEN 1 AND 2147483646 AND "
            "0 <= unresolved_rooms AND unresolved_rooms <= ordinal AND ordinal <= 9999 AND "
            "observation_sha256 ~ '^sha256:[0-9a-f]{64}$' AND "
            "request_sha256 ~ '^sha256:[0-9a-f]{64}$'",
            name="ck_kakao_periodic_resume_values",
        ),
    )
    _protect_window(recovery=True)
    op.execute("""
        CREATE FUNCTION protect_kakao_periodic_resume() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'INSERT' AND EXISTS (
            SELECT 1 FROM kakao_periodic_windows w
             WHERE w.window_key = NEW.window_key AND w.state = 'OPEN'
               AND w.recovery_number = NEW.recovery_number AND w.next_ordinal = NEW.ordinal
               AND w.unresolved_rooms = NEW.unresolved_rooms AND w.updated_at = NEW.accepted_at
               AND w.resource_version = NEW.expected_window_version + 1
          ) THEN RETURN NEW; END IF;
          RAISE EXCEPTION 'KAKAO_PERIODIC_RESUME_IMMUTABLE_OR_UNCONSUMED';
        END $$;
        CREATE CONSTRAINT TRIGGER check_kakao_periodic_resume AFTER INSERT
          ON kakao_periodic_resumes DEFERRABLE INITIALLY DEFERRED
          FOR EACH ROW EXECUTE FUNCTION protect_kakao_periodic_resume();
        CREATE TRIGGER protect_kakao_periodic_resume BEFORE UPDATE OR DELETE
          ON kakao_periodic_resumes FOR EACH ROW EXECUTE FUNCTION protect_kakao_periodic_resume();
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM kakao_periodic_resumes)")):
        raise RuntimeError("KAKAO_PERIODIC_RESUME_HISTORY_PRESENT")
    _protect_window(recovery=False)
    op.drop_table(_TABLE)
    op.execute("DROP FUNCTION protect_kakao_periodic_resume()")
