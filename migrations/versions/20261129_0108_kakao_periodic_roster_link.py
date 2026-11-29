"""Pin a roster-origin window to its exact completed, currently authorized run."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0108"
down_revision = "20261129_0107"
branch_labels = None
depends_on = None

_WINDOWS = "kakao_periodic_windows"
_ROSTERS = "kakao_roster_runs"


def upgrade() -> None:
    op.add_column(_WINDOWS, sa.Column("roster_run_id", sa.String(41)))
    op.create_unique_constraint("uq_kakao_periodic_roster", _WINDOWS, ["roster_run_id"])
    op.create_foreign_key(
        "fk_kakao_periodic_roster",
        _WINDOWS,
        _ROSTERS,
        ["owner_operator_id", "source_binding_id", "roster_run_id"],
        ["owner_operator_id", "source_binding_id", "run_id"],
        ondelete="RESTRICT",
    )
    op.execute("""
        CREATE FUNCTION check_kakao_periodic_roster_link() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.roster_run_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM kakao_roster_runs r
             WHERE r.run_id = NEW.roster_run_id AND r.state = 'COMPLETED'
               AND r.owner_operator_id = NEW.owner_operator_id
               AND r.source_binding_id = NEW.source_binding_id
               AND r.policy_revision_id = NEW.policy_revision_id
               AND r.policy_sha256 = NEW.policy_sha256
               AND r.adapter_release_sha256 = NEW.adapter_release_sha256
          ) THEN RAISE EXCEPTION 'KAKAO_PERIODIC_ROSTER_PIN_INVALID'; END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER check_kakao_periodic_roster_link BEFORE INSERT ON kakao_periodic_windows
          FOR EACH ROW EXECUTE FUNCTION check_kakao_periodic_roster_link();
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM kakao_periodic_windows WHERE roster_run_id IS NOT NULL) THEN
            RAISE EXCEPTION 'KAKAO_PERIODIC_ROSTER_HISTORY_PRESENT';
          END IF;
        END $$;
    """)
    op.execute("DROP TRIGGER check_kakao_periodic_roster_link ON kakao_periodic_windows")
    op.execute("DROP FUNCTION check_kakao_periodic_roster_link()")
    op.drop_constraint("fk_kakao_periodic_roster", _WINDOWS, type_="foreignkey")
    op.drop_constraint("uq_kakao_periodic_roster", _WINDOWS, type_="unique")
    op.drop_column(_WINDOWS, "roster_run_id")
