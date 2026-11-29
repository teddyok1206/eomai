"""Keep a stopped scheduled-roster refusal and its explicit owned reauthentication."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0111"
down_revision = "20261129_0110"
branch_labels = None
depends_on = None

_TABLE = "kakao_roster_schedule_resumes"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("failed_run_id", sa.String(41), primary_key=True),
        sa.Column("owner_operator_id", sa.String(41), nullable=False),
        sa.Column("source_binding_id", sa.String(45), nullable=False),
        sa.Column("manual_lease_id", sa.String(49), nullable=False),
        sa.Column("confirmation_command_id", sa.String(45), nullable=False),
        sa.Column("request_sha256", sa.String(71), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("manual_lease_id", name="uq_kakao_roster_resume_lease"),
        sa.UniqueConstraint("confirmation_command_id", name="uq_kakao_roster_resume_confirmation"),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id", "failed_run_id"],
            [
                "kakao_roster_runs.owner_operator_id",
                "kakao_roster_runs.source_binding_id",
                "kakao_roster_runs.run_id",
            ],
            name="fk_kakao_roster_resume_run",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "manual_lease_id"],
            ["kakao_manual_sessions.owner_operator_id", "kakao_manual_sessions.lease_id"],
            name="fk_kakao_roster_resume_manual",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["confirmation_command_id"],
            ["kakao_room_admissions.command_id"],
            name="fk_kakao_roster_resume_confirmation",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "request_sha256 ~ '^sha256:[0-9a-f]{64}$'", name="ck_kakao_roster_resume_hash"
        ),
    )
    op.execute("""
        CREATE FUNCTION protect_kakao_roster_schedule_resume() RETURNS trigger LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'INSERT' AND EXISTS (
                SELECT 1 FROM kakao_roster_runs r
                JOIN kakao_collection_browsers b ON b.roster_run_id = r.run_id
                JOIN kakao_manual_sessions m ON m.lease_id = NEW.manual_lease_id
                  AND m.profile_id = b.profile_id AND m.owner_operator_id = r.owner_operator_id
                  AND m.source_binding_id = r.source_binding_id
                JOIN kakao_profile_runtime p ON p.profile_id = m.profile_id
                  AND p.owner_operator_id = m.owner_operator_id
                  AND p.source_binding_id = m.source_binding_id
                JOIN kakao_room_admissions a ON a.command_id = NEW.confirmation_command_id
                  AND a.owner_operator_id = m.owner_operator_id
                  AND a.source_binding_id = m.source_binding_id
                WHERE r.run_id = NEW.failed_run_id AND r.state = 'AUTH_REQUIRED'
                  AND r.source_binding_id = NEW.source_binding_id
                  AND r.owner_operator_id = NEW.owner_operator_id
                  AND r.due_window_started_at IS NOT NULL
                  AND b.phase = 'CLOSED' AND b.close_kind = 'STOPPED'
                  AND b.browser_invocation_id IS NOT NULL
                  AND b.closed_at <= r.finished_at AND r.finished_at <= m.created_at
                  AND b.fence_epoch < m.fence_epoch
                  AND m.phase = 'ENDED' AND m.ended_reason = 'USER_ENDED' AND m.last_error IS NULL
                  AND m.browser_observed_at IS NOT NULL AND m.grant_revision > 0
                  AND m.created_at <= a.completed_at AND a.completed_at <= NEW.accepted_at
                  AND m.closed_at <= NEW.accepted_at
                  AND p.mode = 'STOPPED' AND p.fence_epoch = m.fence_epoch
                  AND p.current_lease_id IS NULL AND p.current_collection_browser_run_id IS NULL
            ) THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'KAKAO_ROSTER_SCHEDULE_RESUME_INVALID_OR_IMMUTABLE';
        END $$;
        CREATE TRIGGER protect_kakao_roster_schedule_resume
          BEFORE INSERT OR UPDATE OR DELETE ON kakao_roster_schedule_resumes
          FOR EACH ROW EXECUTE FUNCTION protect_kakao_roster_schedule_resume();
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM kakao_roster_schedule_resumes)")):
        raise RuntimeError("KAKAO_ROSTER_SCHEDULE_RESUME_HISTORY_PRESENT")
    op.drop_table(_TABLE)
    op.execute("DROP FUNCTION protect_kakao_roster_schedule_resume()")
