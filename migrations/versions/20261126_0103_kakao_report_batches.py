"""Private report intent and exact Workflow handoff, not another worker queue."""

from alembic import op

revision = "20261126_0103"
down_revision = "20261126_0102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE kakao_report_batches (
      batch_id varchar(49) PRIMARY KEY,
      owner_operator_id varchar(41) NOT NULL,
      source_binding_id varchar(45) NOT NULL,
      identity_session_id varchar(64) NOT NULL,
      idempotency_key varchar(128) NOT NULL,
      request_sha256 varchar(71) NOT NULL,
      created_at timestamptz NOT NULL,
      start_date date NOT NULL,
      end_date date NOT NULL,
      student_count smallint NOT NULL,
      next_ordinal smallint NOT NULL,
      due_at timestamptz,
      CONSTRAINT fk_kakao_report_batch_binding FOREIGN KEY(owner_operator_id,source_binding_id)
        REFERENCES kakao_channel_bindings(owner_operator_id,source_binding_id) ON DELETE RESTRICT,
      CONSTRAINT uq_kakao_report_batch_request
        UNIQUE(owner_operator_id,source_binding_id,idempotency_key),
      CONSTRAINT ck_kakao_report_batch_ids CHECK (
        batch_id ~ '^kakaoreportbatch_[0-9a-f]{32}$'
        AND identity_session_id ~ '^apisession_[0-9a-f]{32}$'
        AND idempotency_key ~ '^[!-~]{16,128}$'
        AND request_sha256 ~ '^sha256:[0-9a-f]{64}$'),
      CONSTRAINT ck_kakao_report_batch_period CHECK (end_date-start_date BETWEEN 0 AND 91),
      CONSTRAINT ck_kakao_report_batch_cursor CHECK (
        student_count BETWEEN 1 AND 20 AND next_ordinal BETWEEN 1 AND student_count+1
        AND (due_at IS NULL) = (next_ordinal = student_count+1))
    );
    CREATE INDEX ix_kakao_report_due ON kakao_report_batches(due_at,batch_id)
      WHERE due_at IS NOT NULL;

    CREATE TABLE kakao_report_children (
      child_id varchar(49) PRIMARY KEY,
      batch_id varchar(49) NOT NULL REFERENCES kakao_report_batches(batch_id) ON DELETE RESTRICT,
      student_id varchar(45) NOT NULL REFERENCES kakao_students(student_id) ON DELETE RESTRICT,
      ordinal smallint NOT NULL,
      source_selection jsonb NOT NULL,
      selection_sha256 varchar(71) NOT NULL,
      state varchar(12) NOT NULL,
      input_artifact_id varchar(41), input_artifact_revision_id varchar(36),
      input_sha256 varchar(71),
      workflow_id varchar(41) REFERENCES workflow_instances(workflow_id) ON DELETE RESTRICT,
      start_command_id varchar(38) REFERENCES workflow_commands(command_id) ON DELETE RESTRICT,
      result_artifact_id varchar(41), result_artifact_revision_id varchar(36),
      result_sha256 varchar(71),
      completed_at timestamptz,
      error_code varchar(96),
      CONSTRAINT uq_kakao_report_position UNIQUE(batch_id,ordinal),
      CONSTRAINT uq_kakao_report_student UNIQUE(batch_id,student_id),
      CONSTRAINT uq_kakao_report_workflow UNIQUE(workflow_id),
      CONSTRAINT uq_kakao_report_start UNIQUE(start_command_id),
      CONSTRAINT fk_kakao_report_input FOREIGN KEY(input_artifact_id,input_artifact_revision_id)
        REFERENCES artifact_revisions(logical_artifact_id,revision_id) ON DELETE RESTRICT,
      CONSTRAINT fk_kakao_report_result FOREIGN KEY(result_artifact_id,result_artifact_revision_id)
        REFERENCES artifact_revisions(logical_artifact_id,revision_id) ON DELETE RESTRICT,
      CONSTRAINT ck_kakao_report_child_scope CHECK (
        ordinal BETWEEN 1 AND 20 AND child_id ~ '^kakaoreportchild_[0-9a-f]{32}$'
        AND selection_sha256 ~ '^sha256:[0-9a-f]{64}$'
        AND jsonb_typeof(source_selection) = 'object' AND pg_column_size(source_selection) <= 16384
        AND source_selection ? 'student_id' AND source_selection->>'student_id' = student_id),
      CONSTRAINT ck_kakao_report_child_pins CHECK (
        num_nonnulls(input_artifact_id,input_artifact_revision_id,input_sha256) IN (0,3)
        AND num_nonnulls(result_artifact_id,result_artifact_revision_id,result_sha256) IN (0,3)
        AND (input_sha256 IS NULL OR input_sha256 ~ '^sha256:[0-9a-f]{64}$')
        AND (result_sha256 IS NULL OR result_sha256 ~ '^sha256:[0-9a-f]{64}$')
        AND (workflow_id IS NULL) = (start_command_id IS NULL)
        AND (workflow_id IS NULL OR input_artifact_id IS NOT NULL)),
      CONSTRAINT ck_kakao_report_child_state CHECK (
        ((state='WAITING' AND input_artifact_id IS NULL AND workflow_id IS NULL)
          OR (state='PREPARED' AND input_artifact_id IS NOT NULL AND workflow_id IS NULL)
          OR (state IN ('SUBMITTED','DRAFT_READY') AND workflow_id IS NOT NULL)
          OR state='FAILED')
        AND (result_artifact_id IS NOT NULL) = (state='DRAFT_READY')
        AND (completed_at IS NOT NULL) = (state IN ('DRAFT_READY','FAILED'))
        AND (error_code IS NOT NULL) = (state='FAILED')
        AND (error_code IS NULL OR error_code ~ '^KAKAO_REPORT_[A-Z0-9_]{2,80}$'))
    );
    CREATE FUNCTION protect_kakao_report_child() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE parent kakao_report_batches%ROWTYPE;
    BEGIN
      IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'KAKAO_REPORT_HISTORY_IMMUTABLE'; END IF;
      SELECT * INTO parent FROM kakao_report_batches b WHERE b.batch_id=NEW.batch_id;
      IF NOT FOUND THEN RAISE EXCEPTION 'KAKAO_REPORT_BATCH_MISSING'; END IF;
      IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'WAITING' OR NEW.ordinal > parent.student_count OR NOT EXISTS (
          SELECT 1 FROM kakao_students s WHERE s.student_id=NEW.student_id
            AND s.owner_operator_id=parent.owner_operator_id
            AND NEW.source_selection->>'source_binding_id'=parent.source_binding_id
        ) THEN RAISE EXCEPTION 'KAKAO_REPORT_CHILD_INITIAL_INVALID'; END IF;
        RETURN NEW;
      END IF;
      IF NEW.ordinal <> parent.next_ordinal
        OR NOT ((OLD.state='WAITING' AND NEW.state IN ('PREPARED','FAILED'))
          OR (OLD.state='PREPARED' AND NEW.state IN ('SUBMITTED','FAILED'))
          OR (OLD.state='SUBMITTED' AND NEW.state IN ('DRAFT_READY','FAILED')))
        OR (OLD.child_id,OLD.batch_id,OLD.student_id,OLD.ordinal,
            OLD.source_selection,OLD.selection_sha256)
          IS DISTINCT FROM (NEW.child_id,NEW.batch_id,NEW.student_id,NEW.ordinal,
                            NEW.source_selection,NEW.selection_sha256)
        OR (OLD.input_artifact_id IS NOT NULL AND
            (OLD.input_artifact_id,OLD.input_artifact_revision_id,OLD.input_sha256)
            IS DISTINCT FROM
              (NEW.input_artifact_id,NEW.input_artifact_revision_id,NEW.input_sha256))
        OR (OLD.input_artifact_id IS NULL AND NEW.input_artifact_id IS NOT NULL
            AND NEW.state <> 'PREPARED')
        OR (OLD.workflow_id IS NOT NULL AND (OLD.workflow_id,OLD.start_command_id)
            IS DISTINCT FROM (NEW.workflow_id,NEW.start_command_id))
        OR (OLD.workflow_id IS NULL AND NEW.workflow_id IS NOT NULL AND NEW.state <> 'SUBMITTED')
        THEN RAISE EXCEPTION 'KAKAO_REPORT_CHILD_TRANSITION_INVALID'; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER protect_kakao_report_child BEFORE INSERT OR UPDATE OR DELETE
      ON kakao_report_children FOR EACH ROW EXECUTE FUNCTION protect_kakao_report_child();

    CREATE FUNCTION protect_kakao_report_batch() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'KAKAO_REPORT_HISTORY_IMMUTABLE'; END IF;
      IF TG_OP = 'INSERT' THEN
        IF NEW.next_ordinal <> 1 THEN RAISE EXCEPTION 'KAKAO_REPORT_CURSOR_INVALID'; END IF;
        RETURN NEW;
      END IF;
      IF OLD.due_at IS NULL
        OR (to_jsonb(OLD)-ARRAY['next_ordinal','due_at']) IS DISTINCT FROM
           (to_jsonb(NEW)-ARRAY['next_ordinal','due_at'])
        OR NEW.next_ordinal NOT IN (OLD.next_ordinal,OLD.next_ordinal+1)
        OR (NEW.next_ordinal<>OLD.next_ordinal AND NOT EXISTS (
          SELECT 1 FROM kakao_report_children c WHERE c.batch_id=OLD.batch_id
            AND c.ordinal=OLD.next_ordinal AND c.state IN ('DRAFT_READY','FAILED')
        )) THEN RAISE EXCEPTION 'KAKAO_REPORT_CURSOR_INVALID'; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER protect_kakao_report_batch BEFORE INSERT OR UPDATE OR DELETE
      ON kakao_report_batches FOR EACH ROW EXECUTE FUNCTION protect_kakao_report_batch();
    """)


def downgrade() -> None:
    op.execute("""
      DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM kakao_report_batches) THEN
          RAISE EXCEPTION 'KAKAO_REPORT_DOWNGRADE_REQUIRES_EMPTY_HISTORY';
        END IF;
      END $$;
      DROP TABLE kakao_report_children;
      DROP TABLE kakao_report_batches;
      DROP FUNCTION protect_kakao_report_child();
      DROP FUNCTION protect_kakao_report_batch();
    """)
