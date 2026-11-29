"""Pin a UTC slot and release a never-started expired scheduled roster reservation."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0109"
down_revision = "20261129_0108"
branch_labels = None
depends_on = None

_RUNS = "kakao_roster_runs"


def _protect(*, scheduled: bool) -> None:
    # Scheduled admission can end without inventing a browser closure only if
    # the same locked run never acquired a browser. The old path is unchanged.
    never_started = (
        """OR (NEW.state = 'FAILED' AND OLD.due_window_started_at IS NOT NULL
                      AND NOT EXISTS (SELECT 1 FROM kakao_collection_browsers b
                                      WHERE b.roster_run_id = OLD.run_id))"""
        if scheduled
        else ""
    )
    op.execute(f"""
        CREATE OR REPLACE FUNCTION protect_kakao_roster_run() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'INSERT' THEN
            IF NEW.state = 'QUEUED' THEN RETURN NEW; END IF;
          ELSIF TG_OP = 'UPDATE' THEN
            IF OLD.state = 'QUEUED' AND NEW.state <> 'QUEUED' AND
               (to_jsonb(OLD) - ARRAY['state','finished_at','result_artifact_id',
                                      'result_artifact_revision_id','result_sha256'])
               IS NOT DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['state','finished_at','result_artifact_id',
                                      'result_artifact_revision_id','result_sha256']) AND
               (EXISTS (SELECT 1 FROM kakao_collection_browsers b
                       WHERE b.roster_run_id = OLD.run_id AND b.phase = 'CLOSED'
                         AND b.closed_at <= NEW.finished_at
                         AND (NEW.state = 'FAILED' OR b.close_kind = 'STOPPED'))
                {never_started})
            THEN RETURN NEW; END IF;
          END IF;
          RAISE EXCEPTION 'KAKAO_ROSTER_RUN_IMMUTABLE';
        END $$;
    """)


def upgrade() -> None:
    op.add_column(_RUNS, sa.Column("due_window_started_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_kakao_roster_due_key",
        _RUNS,
        "(due_window_started_at IS NULL AND request_key NOT LIKE 'kakao:roster-due:%') OR "
        "(due_window_started_at IS NOT NULL AND due_window_started_at <= created_at AND "
        "request_key ~ '^kakao:roster-due:[0-9a-f]{64}$')",
    )
    op.create_index(
        "ix_kakao_roster_due_auth",
        _RUNS,
        ["source_binding_id", "finished_at"],
        postgresql_where=sa.text("state = 'AUTH_REQUIRED' AND due_window_started_at IS NOT NULL"),
    )
    _protect(scheduled=True)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM kakao_roster_runs WHERE due_window_started_at IS NOT NULL) THEN
            RAISE EXCEPTION 'KAKAO_ROSTER_DUE_HISTORY_PRESENT';
          END IF;
        END $$;
    """)
    _protect(scheduled=False)
    op.drop_index("ix_kakao_roster_due_auth", table_name=_RUNS)
    op.drop_constraint("ck_kakao_roster_due_key", _RUNS, type_="check")
    op.drop_column(_RUNS, "due_window_started_at")
