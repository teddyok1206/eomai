"""Add roster runs to the existing, exclusive Kakao browser lifetime."""

import sqlalchemy as sa
from alembic import op

revision = "20261129_0107"
down_revision = "20261129_0106"
branch_labels = None
depends_on = None

_RUNS = "kakao_roster_runs"
_BROWSERS = "kakao_collection_browsers"
_HASH = r"^sha256:[0-9a-f]{64}$"


def upgrade() -> None:
    op.create_table(
        _RUNS,
        sa.Column("run_id", sa.String(41), primary_key=True),
        sa.Column("owner_operator_id", sa.String(41), nullable=False),
        sa.Column("source_binding_id", sa.String(45), nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("binding_version", sa.Integer(), nullable=False),
        sa.Column("policy_revision_id", sa.String(47), nullable=False),
        sa.Column("policy_sha256", sa.String(71), nullable=False),
        sa.Column("adapter_release_sha256", sa.String(71), nullable=False),
        sa.Column("channel_sha256", sa.String(71), nullable=False),
        sa.Column("approval_artifact_id", sa.String(41), nullable=False),
        sa.Column("approval_artifact_revision_id", sa.String(36), nullable=False),
        sa.Column("approval_sha256", sa.String(71), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("result_artifact_id", sa.String(41)),
        sa.Column("result_artifact_revision_id", sa.String(36)),
        sa.Column("result_sha256", sa.String(71)),
        sa.UniqueConstraint(
            "owner_operator_id", "source_binding_id", "run_id", name="uq_kakao_roster_run_owner"
        ),
        sa.UniqueConstraint("source_binding_id", "request_key", name="uq_kakao_roster_run_request"),
        sa.ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_roster_run_binding",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_binding_id", "policy_revision_id"],
            [
                "kakao_collection_policy_revisions.source_binding_id",
                "kakao_collection_policy_revisions.policy_revision_id",
            ],
            name="fk_kakao_roster_run_policy",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approval_artifact_id", "approval_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_roster_run_approval",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["result_artifact_id", "result_artifact_revision_id"],
            ["artifact_revisions.logical_artifact_id", "artifact_revisions.revision_id"],
            name="fk_kakao_roster_run_result",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "run_id ~ '^kakaorun_[0-9a-f]{32}$' AND request_key ~ '^[!-~]{16,128}$' "
            "AND binding_version BETWEEN 1 AND 2147483647 "
            f"AND policy_sha256 ~ '{_HASH}' AND approval_sha256 ~ '{_HASH}' "
            f"AND adapter_release_sha256 ~ '{_HASH}' AND channel_sha256 ~ '{_HASH}' "
            f"AND (result_sha256 IS NULL OR result_sha256 ~ '{_HASH}')",
            name="ck_kakao_roster_run_pins",
        ),
        sa.CheckConstraint(
            "state IN ('QUEUED','COMPLETED','AUTH_REQUIRED','FAILED') AND "
            "((state = 'QUEUED') = (finished_at IS NULL)) AND "
            "(finished_at IS NULL OR finished_at >= created_at) AND "
            "((state = 'COMPLETED' AND result_artifact_id IS NOT NULL "
            "AND result_artifact_revision_id IS NOT NULL AND result_sha256 IS NOT NULL) OR "
            "(state <> 'COMPLETED' AND result_artifact_id IS NULL AND "
            "result_artifact_revision_id IS NULL AND result_sha256 IS NULL))",
            name="ck_kakao_roster_run_state",
        ),
    )
    op.create_index(
        "uq_kakao_roster_run_active",
        _RUNS,
        ["source_binding_id"],
        unique=True,
        postgresql_where=sa.text("state = 'QUEUED'"),
    )
    op.add_column(_BROWSERS, sa.Column("roster_run_id", sa.String(41)))
    op.alter_column(_BROWSERS, "run_id", existing_type=sa.String(41), nullable=True)
    op.create_check_constraint(
        "ck_kakao_collection_browser_owner_kind",
        _BROWSERS,
        "(run_id IS NULL) <> (roster_run_id IS NULL)",
    )
    op.create_unique_constraint("uq_kakao_collection_browser_roster", _BROWSERS, ["roster_run_id"])
    op.create_foreign_key(
        "fk_kakao_collection_browser_roster",
        _BROWSERS,
        _RUNS,
        ["owner_operator_id", "source_binding_id", "roster_run_id"],
        ["owner_operator_id", "source_binding_id", "run_id"],
        ondelete="RESTRICT",
    )
    op.execute("""
        CREATE FUNCTION protect_kakao_roster_run() RETURNS trigger LANGUAGE plpgsql AS $$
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
               EXISTS (SELECT 1 FROM kakao_collection_browsers b
                       WHERE b.roster_run_id = OLD.run_id AND b.phase = 'CLOSED'
                         AND b.closed_at <= NEW.finished_at
                         AND (NEW.state = 'FAILED' OR b.close_kind = 'STOPPED'))
            THEN RETURN NEW; END IF;
          END IF;
          RAISE EXCEPTION 'KAKAO_ROSTER_RUN_IMMUTABLE';
        END $$;
        CREATE TRIGGER protect_kakao_roster_run
          BEFORE INSERT OR UPDATE OR DELETE ON kakao_roster_runs
          FOR EACH ROW EXECUTE FUNCTION protect_kakao_roster_run();
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM kakao_roster_runs) THEN
            RAISE EXCEPTION 'KAKAO_ROSTER_RUN_HISTORY_PRESENT';
          END IF;
        END $$;
    """)
    op.execute("DROP TRIGGER protect_kakao_roster_run ON kakao_roster_runs")
    op.execute("DROP FUNCTION protect_kakao_roster_run()")
    op.drop_constraint("fk_kakao_collection_browser_roster", _BROWSERS, type_="foreignkey")
    op.drop_constraint("uq_kakao_collection_browser_roster", _BROWSERS, type_="unique")
    op.drop_constraint("ck_kakao_collection_browser_owner_kind", _BROWSERS, type_="check")
    op.drop_column(_BROWSERS, "roster_run_id")
    op.alter_column(_BROWSERS, "run_id", existing_type=sa.String(41), nullable=False)
    op.drop_table(_RUNS)
