#!/usr/bin/env bash
set -euo pipefail
umask 077

REPOSITORY_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
PYTHON="/srv/eom/conda/envs/eom-api/bin/python"

fail() {
  printf 'ERROR: %s\n' "$1" >&2
  exit 1
}

# Guarded purposes use the same current source dependency closure, never old installed leaves.
SOURCE_PATHS=(
  packages/protocol packages/identifiers packages/workflow services/orchestrator
  services/workflow_runner packages/hwpx_contracts services/hwpx_manager
  packages/content_intake packages/content_pack packages/item_registry
  packages/operator_identity services/identity_service packages/api_contracts packages/image_contracts
  apps/application_api packages/catalog_contracts services/catalog_service apps/eomctl
  tools/dev_reporter
  tools/textbook_analysis
)
python_path=""
for relative in "${SOURCE_PATHS[@]}"; do
  python_path+="${python_path:+:}${REPOSITORY_ROOT}/${relative}"
done
export PYTHONPATH="${REPOSITORY_ROOT}:${python_path}"

# The new owner-only purpose parses private env files as data, before legacy shell sourcing.
if (($# == 3)) && [[ "$1" == "operator-fence-prepare" || "$1" == "operator-fence-tests" ]]; then
  [[ "$(id -un)" == "eom" ]] || fail "test database execution must run as eom"
  [[ -x "${PYTHON}" ]] || fail "isolated eom-api Python is unavailable"
  exec "${PYTHON}" "${REPOSITORY_ROOT}/scripts/api/testdb_operator_fence.py" "$1" "$2" "$3"
fi

if (($# != 2)) || \
  [[ "$1" != "verify" && "$1" != "inspect" && "$1" != "migrate" && "$1" != "hwpx-tests" && \
    "$1" != "catalog-artifact-tests" && \
    "$1" != "embedding-tests" && "$1" != "embedding-registry-tests" && "$1" != "embedding-encoding-tests" && \
    "$1" != "embedding-stage-tests" && "$1" != "private-chat-context-tests" && \
    "$1" != "private-chat-artifact-tests" && \
    "$1" != "authenticated-session-tests" && \
    "$1" != "local-indexing-service-tests" && "$1" != "registered-solution-tests" && \
    "$1" != "registered-solution-application-tests" && \
    "$1" != "pdf-review-tests" && "$1" != "external-item-tests" && \
    "$1" != "item-db-search-tests" && \
    "$1" != "creative-registration-tests" && "$1" != "creative-graph-tests" && \
    "$1" != "material-learning-tests" && "$1" != "content-planning-tests" && \
    "$1" != "kakao-tests" && "$1" != "kakao-manual-tests" && \
    "$1" != "quality-review-tests" && "$1" != "chat-tests" && "$1" != "shared-slot-tests" && "$1" != "preset-model-tests" && \
    "$1" != "chat-role-tests" && "$1" != "chat-knowledge-tests" && "$1" != "tests" ]]; then
  printf '%s\n' \
    "usage: $0 {verify|inspect|migrate|hwpx-tests|catalog-artifact-tests|embedding-tests|embedding-registry-tests|embedding-encoding-tests|embedding-stage-tests|private-chat-context-tests|private-chat-artifact-tests|authenticated-session-tests|local-indexing-service-tests|registered-solution-tests|registered-solution-application-tests|pdf-review-tests|external-item-tests|item-db-search-tests|creative-registration-tests|creative-graph-tests|material-learning-tests|content-planning-tests|kakao-tests|kakao-manual-tests|quality-review-tests|chat-tests|shared-slot-tests|preset-model-tests|chat-role-tests|chat-knowledge-tests|tests} /tmp/eom-api-testdb-<ID>" >&2
  exit 2
fi
[[ "$(id -un)" == "eom" ]] || fail "test database execution must run as eom"
[[ -x "${PYTHON}" ]] || fail "isolated eom-api Python is unavailable"

action="$1"
state_directory="$2"
[[ "${state_directory}" == /tmp/eom-api-testdb-* ]] || fail "unsafe test state path"
[[ ! -L "${state_directory}" && -d "${state_directory}" ]] || fail "test state is unavailable"
[[ "$(stat -Lc '%U:%G:%a' "${state_directory}")" == "eom:eom:700" ]] || \
  fail "test state directory metadata mismatch"
for path in "${state_directory}/manifest.json" "${state_directory}/owner.env"; do
  [[ ! -L "${path}" && -f "${path}" ]] || fail "test state file is unavailable"
  [[ "$(stat -Lc '%U:%G:%a' "${path}")" == "eom:eom:600" ]] || \
    fail "test state file metadata mismatch"
done

set -a
source "${state_directory}/owner.env"
set +a
EOM_API_TEST_STATE="${state_directory}" PYTHONPATH="${REPOSITORY_ROOT}" "${PYTHON}" <<'PY'
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

import psycopg

from scripts.api.testdb_guard import (
    TestDatabaseManifest,
    TestDatabaseGuardError,
    validate_application_schema_metadata,
    validate_state_directory,
)

state = validate_state_directory(Path(os.environ["EOM_API_TEST_STATE"]))
manifest = TestDatabaseManifest.load(state / "manifest.json")
parsed = urlsplit(os.environ.get("EOM_DATABASE_URL", ""))
if (
    parsed.scheme != "postgresql+psycopg"
    or parsed.username != manifest.owner_role
    or unquote(parsed.path.removeprefix("/")) != manifest.database
):
    raise SystemExit("owner URL is not for the guarded disposable database")
connection = psycopg.connect(os.environ["EOM_DATABASE_URL"].replace("+psycopg", ""))
with connection.cursor() as cursor:
    cursor.execute(
        "SELECT owner.rolname, description.description "
        "FROM pg_namespace namespace "
        "JOIN pg_roles owner ON owner.oid = namespace.nspowner "
        "LEFT JOIN pg_description description ON description.objoid = namespace.oid "
        "AND description.classoid = 'pg_namespace'::regclass "
        "WHERE namespace.nspname = 'app'"
    )
    schema_row = cursor.fetchone()
    if schema_row is None:
        search_path, has_usage, has_create = [], False, False
    else:
        cursor.execute(
            "SELECT current_schemas(false), "
            "has_schema_privilege(current_user, 'app', 'USAGE'), "
            "has_schema_privilege(current_user, 'app', 'CREATE')"
        )
        search_path, has_usage, has_create = cursor.fetchone() or ([], False, False)
connection.close()
try:
    validate_application_schema_metadata(
        manifest,
        schema_owner=None if schema_row is None else str(schema_row[0]),
        schema_comment=None if schema_row is None else schema_row[1],
        effective_search_path=tuple(str(value) for value in search_path),
        has_usage=bool(has_usage),
        has_create=bool(has_create),
    )
except TestDatabaseGuardError as exc:
    raise SystemExit(str(exc)) from exc
PY

cd "${REPOSITORY_ROOT}"
if [[ "${action}" == "kakao-tests" || "${action}" == "kakao-manual-tests" ]]; then
  export PYTHONPATH="${PYTHONPATH}:${REPOSITORY_ROOT}/packages/kakao_archive_contracts:${REPOSITORY_ROOT}/apps/web_gui"
  export PYTHONPATH="${PYTHONPATH}:${REPOSITORY_ROOT}/services/kakao_archive_collector:${REPOSITORY_ROOT}/services/kakao_archive_worker"
  export EOM_RUN_INTEGRATION=1 EOM_API_TEST_STATE="${state_directory}"
  export EOM_RUN_API_INTEGRATION=1 EOM_EXTERNAL_ITEM_TEST_STATE="${state_directory}"
  "${PYTHON}" -m alembic upgrade head
  if [[ "${action}" == "kakao-manual-tests" ]]; then
    exec "${PYTHON}" -m pytest -q tests/integration/test_kakao_manual_storage.py \
      tests/integration/test_kakao_collection_browser_storage.py
  fi
  "${PYTHON}" -m pytest -q tests/integration/test_kakao_archive_storage.py \
    tests/integration/test_kakao_room_storage.py \
    tests/integration/test_kakao_room_intake.py \
    tests/integration/test_kakao_capture_intake.py \
    tests/integration/test_kakao_capability_storage.py \
    tests/integration/test_kakao_collection_storage.py \
    tests/integration/test_kakao_periodic_publication.py \
    tests/integration/test_kakao_roster_inventory_publication.py \
    tests/integration/test_kakao_roster_run_storage.py \
    tests/integration/test_kakao_periodic_window_storage.py \
    tests/integration/test_kakao_collection_browser_storage.py \
    tests/integration/test_kakao_collection_attempt_storage.py \
    tests/integration/test_kakao_collection_source_access.py \
    tests/integration/test_kakao_collection_question_composition.py \
    tests/integration/test_kakao_staged_source_admission.py \
    tests/integration/test_kakao_manual_storage.py \
    tests/integration/test_kakao_source_storage.py \
    tests/integration/test_kakao_question_storage.py \
    tests/integration/test_kakao_candidate_autosave.py \
    tests/integration/test_kakao_question_refresh_storage.py \
    tests/integration/test_kakao_question_refresh_http.py \
    tests/integration/test_kakao_question_composition_storage.py \
    tests/integration/test_kakao_question_http.py \
    tests/integration/test_kakao_question_edit_context.py \
    tests/integration/test_kakao_candidate_http.py \
    tests/integration/test_kakao_delivery_http.py \
    tests/integration/test_kakao_packet_storage.py \
    tests/integration/test_kakao_stored_student_pdf.py \
    tests/integration/test_kakao_export_storage.py \
    tests/integration/test_kakao_pdf_publication.py \
    tests/integration/test_kakao_concept_workflow_storage.py \
    tests/integration/test_kakao_concept_task_storage.py \
    tests/integration/test_kakao_concept_http.py \
    tests/integration/test_kakao_concept_bootstrap.py \
    tests/integration/test_kakao_study_storage.py \
    tests/integration/test_kakao_study_export_storage.py \
    tests/integration/test_kakao_study_delivery_http.py \
    tests/integration/test_kakao_report_adoption_http.py \
    tests/integration/test_control_plane_persistence.py::test_alembic_head_matches_composed_sqlalchemy_metadata
  exit 0
fi
if [[ "${action}" == "shared-slot-tests" ]]; then
  export EOM_RUN_INTEGRATION=1 EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q \
    tests/integration/test_shared_worker_capacity.py \
    tests/integration/test_chat_model_settings.py \
    tests/integration/test_creative_report_capacity.py
  exit 0
fi
if [[ "${action}" == "preset-model-tests" ]]; then
  export EOM_RUN_INTEGRATION=1 EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_preset_model_validation_persistence.py \
    tests/integration/test_feature_preset_retirement.py
  exit 0
fi
if [[ "${action}" == "catalog-artifact-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  "${PYTHON}" -m pytest -q \
    tests/integration/test_catalog_artifact_created_recovery.py \
    tests/integration/test_catalog_artifact_committing_recovery.py
  printf 'Disposable Catalog Artifact interruption, replay and concurrency tests passed.\n'
  exit 0
fi
if [[ "${action}" == "verify" ]]; then
  printf 'Disposable application schema prerequisite passed.\n'
  exit 0
fi
if [[ "${action}" == "inspect" ]]; then
  # Content-free read-only inventory for an already guarded disposable owner DB.
  # This is not authority to migrate/reuse a busy DB or to bypass any test gate.
  EOM_API_TEST_STATE="${state_directory}" "${PYTHON}" <<'PY'
import json
import os
from pathlib import Path

import psycopg

from scripts.api.testdb_guard import TestDatabaseManifest, validate_catalog_metadata

manifest = TestDatabaseManifest.load(Path(os.environ["EOM_API_TEST_STATE"]) / "manifest.json")
with psycopg.connect(os.environ["EOM_DATABASE_URL"].replace("+psycopg", "")) as connection:
    connection.read_only = True
    with connection.cursor() as cursor:
        cursor.execute("SHOW transaction_read_only")
        read_only = cursor.fetchone()[0] == "on"
        if not read_only:
            raise SystemExit("disposable inspection requires a read-only transaction")
        cursor.execute(
            "SELECT current_database(),current_user,owner.rolname,"
            "shobj_description(db.oid,'pg_database'),shobj_description(owner.oid,'pg_authid') "
            "FROM pg_database db JOIN pg_roles owner ON db.datdba=owner.oid "
            "WHERE db.datname=current_database()"
        )
        database, user, owner, marker, owner_marker = cursor.fetchone()
        if database != manifest.database or user != manifest.owner_role:
            raise SystemExit("disposable inspection identity mismatch")
        validate_catalog_metadata(
            manifest,
            database_owner=owner,
            database_comment=marker,
            owner_comment=owner_marker,
            require_runtime=False,
        )
        cursor.execute("SELECT to_regclass('app.alembic_version')")
        if cursor.fetchone()[0] is None:
            head = None
        else:
            cursor.execute("SELECT version_num FROM app.alembic_version")
            heads = cursor.fetchall()
            if len(heads) != 1:
                raise SystemExit("disposable inspection migration head is ambiguous")
            head = heads[0][0]
        cursor.execute(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE datname=current_database() AND pid<>pg_backend_pid()"
        )
        other_connections = cursor.fetchone()[0]
print(json.dumps({
    "disposable_identity": "PASS",
    "read_only": read_only,
    "migration_head": head,
    "other_connections": other_connections,
}, sort_keys=True))
PY
  exit 0
fi
if [[ "${action}" == "migrate" ]]; then
  "${PYTHON}" -m alembic upgrade head
  "${PYTHON}" -m alembic downgrade -1
  "${PYTHON}" -m alembic upgrade head
  "${PYTHON}" - <<'PY'
from eom_orchestrator.database import build_engine
from eom_orchestrator.migration import CURRENT_MIGRATION_REVISION

engine = build_engine()
with engine.connect() as connection:
    assert connection.exec_driver_sql(
        "SELECT version_num FROM app.alembic_version"
    ).scalar_one() == CURRENT_MIGRATION_REVISION
    functions = connection.exec_driver_sql(
        "SELECT to_regprocedure('app.reject_identity_key_change()'), "
        "to_regprocedure('app.reject_api_audit_mutation()'), "
        "to_regprocedure('app.reject_control_plane_immutable_mutation()'), "
        "to_regprocedure('app.validate_control_plane_current_revision()'), "
        "to_regprocedure('app.protect_worker_lease_identity()')"
    ).one()
    assert all(value is not None for value in functions)
    triggers = set(
        connection.exec_driver_sql(
            "SELECT trigger_name FROM information_schema.triggers "
            "WHERE trigger_schema = 'app' AND trigger_name IN ("
            "'roles_key_immutable','permissions_key_immutable',"
            "'api_audit_events_append_only','worker_leases_identity_immutable')"
        ).scalars()
    )
    assert triggers == {
        "roles_key_immutable",
        "permissions_key_immutable",
        "api_audit_events_append_only",
        "worker_leases_identity_immutable",
    }
engine.dispose()
print(f"migration_head={CURRENT_MIGRATION_REVISION} control_plane=PASS")
PY
  printf 'Disposable API test database migration cycle passed.\n'
  printf 'Next privileged phase: scripts/api/testdb_prepare.sh --reconcile %s\n' \
    "${state_directory}"
  exit 0
fi

if [[ "${action}" == "item-db-search-tests" ]]; then
  export EOM_RUN_API_INTEGRATION=1
  export EOM_ITEM_DB_SEARCH_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_item_db_similarity_search_storage.py
  printf 'Disposable owned search history, concurrent replay and completion tests passed.\n'
  exit 0
fi

if [[ "${action}" == "registered-solution-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_registered_item_solution_uniqueness.py
  printf 'Disposable registered-Item solution uniqueness and interruption tests passed.\n'
  exit 0
fi

if [[ "${action}" == "registered-solution-application-tests" ]]; then
  # A fresh guarded database is required: unrelated relational-only fixtures
  # deliberately use synthetic worker-binding identities, not bootstrap IDs.
  export EOM_RUN_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_registered_item_solution_application.py \
    tests/integration/test_post_registration_item_approval.py
  printf 'Disposable registered-Item solution application and control tests passed.\n'
  exit 0
fi

if [[ "${action}" == "authenticated-session-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_RUN_API_INTEGRATION=1
  export EOM_RUN_AUTHENTICATED_SESSION_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_authenticated_session_fence.py
  printf 'Disposable authenticated-session fencing and writer-concurrency tests passed.\n'
  exit 0
fi

if [[ "${action}" == "local-indexing-service-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_RUN_API_INTEGRATION=1
  export EOM_RUN_LOCAL_INDEXING_SERVICE_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_local_indexing_service_registry.py \
    tests/integration/test_local_indexing_fence_sql.py \
    tests/integration/test_native_definition_read.py \
    tests/integration/test_local_indexing_preallocation_retirement.py \
    tests/integration/test_local_indexing_unstarted_cancellation.py \
    tests/integration/test_local_indexing_source_policy.py
  "${PYTHON}" -m pytest -q tests/integration/test_local_indexing_policy_publication.py
  printf 'Disposable Identity indexing-service registry tests passed.\n'
  exit 0
fi

if [[ "${action}" == "private-chat-context-tests" ]]; then
  # Migration round-trip guards intentionally require no private history. Keep
  # them separate from purpose suites that commit real synthetic Workflow rows;
  # never erase history or weaken their fixture to make a reused DB pass.
  export EOM_RUN_INTEGRATION=1
  export EOM_RUN_API_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  export EOM_CHAT_KNOWLEDGE_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_private_chat_query_context_persistence.py \
    tests/integration/test_private_chat_public_query_persistence.py
  printf 'Disposable fresh private-context migration guards passed.\n'
  exit 0
fi

if [[ "${action}" == "private-chat-artifact-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_private_chat_query_artifact_persistence.py \
    tests/integration/test_private_chat_query_completion_persistence.py \
    tests/integration/test_private_query_checkpoint_persistence.py \
    tests/integration/test_private_chat_query_policy_persistence.py \
    tests/integration/test_private_chat_public_query_owner_admission.py \
    tests/integration/test_private_chat_query_batch_source.py \
    tests/integration/test_embedding_batch_plan_store.py \
    tests/integration/test_embedding_batch_plan_admission.py \
    tests/integration/test_private_chat_batch_plan_store.py \
    tests/integration/test_private_chat_batch_plan_admission.py \
    tests/integration/test_private_chat_batch_execution_receipt.py \
    tests/integration/test_document_embedding_recovery.py \
    tests/integration/test_reference_query_batch_execution_read.py \
    tests/integration/test_private_query_batch_execution_read.py \
    tests/integration/test_private_gpu_query_completion.py \
    tests/integration/test_private_chat_query_batch_executor.py \
    tests/integration/test_private_chat_query_batch_selection.py \
    tests/integration/test_private_chat_query_native_persistence.py \
    tests/integration/test_private_chat_public_query_native_persistence.py \
    tests/integration/test_private_chat_similarity_read.py \
    tests/integration/test_private_chat_public_similarity_read.py \
    tests/integration/test_private_chat_query_submission.py \
    tests/integration/test_private_chat_public_query_submission.py \
    tests/integration/test_private_chat_public_query_dispatch.py \
    tests/integration/test_private_chat_public_query_preparation.py
  printf 'Disposable private-query canonical Artifact and receipt tests passed.\n'
  exit 0
fi

if [[ "${action}" == "embedding-stage-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_RUN_API_INTEGRATION=1
  export EOM_RUN_OPERATOR_FENCE_INSTALLATION_TESTS=1
  export EOM_API_TEST_STATE="${state_directory}"
  # Reuse the existing official stage-owner fixture and its exact disposable guards.
  export EOM_CHAT_KNOWLEDGE_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_native_cpu_scheduling_read.py \
    tests/integration/test_local_embedding_stage_migration.py \
    tests/integration/test_reference_query_step_migration.py \
    tests/integration/test_public_reference_query_release_migration.py \
    tests/integration/test_public_reference_query_step_migration.py \
    tests/integration/test_public_solution_reference_query_persistence.py \
    tests/integration/test_private_chat_query_step_migration.py \
    tests/integration/test_reference_query_native_persistence.py \
    tests/integration/test_private_chat_query_job_allocation.py \
    tests/integration/test_private_query_checkpoint_persistence.py \
    tests/integration/test_private_chat_query_native_persistence.py \
    tests/integration/test_reference_query_submission.py \
    tests/integration/test_reference_query_prepare_application.py \
    tests/integration/test_local_embedding_runner.py \
    tests/integration/test_local_embedding_service_reconciliation.py \
    tests/integration/test_similarity_item_start_persistence.py \
    tests/integration/test_public_item_start_persistence.py \
    tests/integration/test_authoring_evidence_persistence.py \
    tests/integration/test_reference_start_idempotency.py \
    tests/integration/test_operator_fence_installation.py
  printf 'Disposable model-free native embedding stage and runner tests passed.\n'
  exit 0
fi

if [[ "${action}" == "embedding-encoding-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_RUN_API_INTEGRATION=1
  export EOM_RUN_AUTHENTICATED_SESSION_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_embedding_encoding_reservations.py \
    tests/integration/test_mixed_embedding_encoding_reservations.py \
    tests/integration/test_embedding_benchmark_jobs.py \
    tests/integration/test_embedding_benchmark_prelaunch_failure.py \
    tests/integration/test_embedding_benchmark_poststart_failure.py
  printf 'Disposable model-free embedding encoding reservation tests passed.\n'
  exit 0
fi

if [[ "${action}" == "embedding-registry-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_embedding_registry_persistence.py \
    tests/integration/test_embedding_registry_application.py \
    tests/integration/test_public_solution_embedding_registry.py \
    tests/integration/test_registered_public_solution_registry.py \
    tests/integration/test_local_embedding_completed_read.py \
    tests/integration/test_local_embedding_native_executor.py
  printf 'Disposable embedding registry and native transaction tests passed.\n'
  exit 0
fi

if [[ "${action}" == "embedding-tests" ]]; then
  runtime_environment="${state_directory}/runtime.env"
  [[ ! -L "${runtime_environment}" && -f "${runtime_environment}" ]] || \
    fail "full embedding tests require disposable runtime-role reconciliation first"
  [[ "$(stat -Lc '%U:%G:%a' "${runtime_environment}")" == "eom:eom:600" ]] || \
    fail "test runtime environment metadata mismatch"
  export EOM_RUN_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_embedding_artifact_persistence.py \
    tests/integration/test_public_similarity_plan_persistence.py \
    tests/integration/test_private_chat_query_artifact_persistence.py \
    tests/integration/test_embedding_index_artifact_persistence.py \
    tests/integration/test_embedding_runtime_bundle_persistence.py \
    tests/integration/test_embedding_registry_persistence.py \
    tests/integration/test_embedding_registry_application.py \
    tests/integration/test_public_solution_embedding_registry.py \
    tests/integration/test_registered_public_solution_registry.py \
    tests/integration/test_registered_review_restricted_role.py \
    tests/integration/test_private_chat_document_read.py \
    tests/integration/test_private_chat_query_source_owner.py \
    tests/integration/test_owned_operator_authorization_fence.py \
    tests/integration/test_private_chat_query_owner_admission.py \
    tests/integration/test_private_chat_query_command_lineage.py \
    tests/integration/test_private_chat_query_submission.py \
    tests/integration/test_private_chat_similarity_read.py \
    tests/integration/test_local_embedding_completion_persistence.py \
    tests/integration/test_private_chat_query_completion_persistence.py \
    tests/integration/test_local_embedding_native_executor.py
  printf 'Disposable model-free embedding artifact, registry and application tests passed.\n'
  exit 0
fi

if [[ "${action}" == "chat-knowledge-tests" ]]; then
  runtime_environment="${state_directory}/runtime.env"
  [[ ! -L "${runtime_environment}" && -f "${runtime_environment}" ]] || \
    fail "reconciled runtime environment is unavailable"
  [[ "$(stat -Lc '%U:%G:%a' "${runtime_environment}")" == "eom:eom:600" ]] || \
    fail "runtime environment metadata mismatch"
  export EOM_RUN_API_INTEGRATION=1
  export EOM_CHAT_KNOWLEDGE_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q \
    tests/integration/test_chat_knowledge_search.py \
    tests/integration/test_chat_knowledge_runtime_privileges.py \
    tests/integration/test_inference_transfer_candidate_admission.py \
    tests/integration/test_public_solution_historical_source_capture.py \
    tests/integration/test_item_source_extraction_relations.py \
    tests/integration/test_inference_transfer_stage_migration.py \
    tests/integration/test_inference_transfer_workflow_admission.py \
    tests/integration/test_inference_transfer_plan_persistence.py \
    tests/integration/test_inference_transfer_api_submission_persistence.py
  printf 'Disposable model-free chat knowledge query/plan tests passed.\n'
  exit 0
fi

if [[ "${action}" == "chat-tests" ]]; then
  export EOM_RUN_API_INTEGRATION=1
  export EOM_GENERAL_CHAT_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q \
    tests/integration/test_general_chat_persistence.py \
    tests/integration/test_chat_slot_reservation.py \
    tests/integration/test_chat_support_routing.py \
    tests/integration/test_private_chat_query_basis.py \
    tests/integration/test_private_chat_query_source.py
  printf 'Disposable general-chat persistence integration tests passed.\n'
  exit 0
fi

if [[ "${action}" == "chat-role-tests" ]]; then
  export EOM_RUN_API_INTEGRATION=1
  export EOM_GENERAL_CHAT_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_general_chat_runtime_privileges.py
  printf 'Disposable dedicated chat runtime privilege tests passed.\n'
  exit 0
fi

if [[ "${action}" == "hwpx-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_RUN_API_INTEGRATION=1
  export EOM_EXTERNAL_ITEM_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q --tb=short tests/integration/test_hwpx_persistence.py \
    tests/integration/test_hwpx_item_recovery.py \
    tests/integration/test_curated_hwpx_delivery.py \
    tests/integration/test_curated_hwpx_publication.py
  printf 'Disposable HWPX persistence integration tests passed.\n'
  exit 0
fi

if [[ "${action}" == "creative-graph-tests" ]]; then
  export EOM_RUN_INTEGRATION=1
  export EOM_API_TEST_STATE="${state_directory}"
  # This cohort uses the admitted base V2 analysis path. Historical document
  # creation fixtures pin intentionally retired Workflow versions and are a
  # separate compatibility audit, not a reason to reopen those admissions.
  "${PYTHON}" -m pytest -q \
    tests/integration/test_knowledge_analysis_service.py::test_knowledge_analysis_history_access_patterns_have_dedicated_indexes \
    tests/integration/test_knowledge_analysis_service.py::test_education_graph_access_patterns_have_dedicated_indexes \
    tests/integration/test_knowledge_analysis_service.py::test_concurrent_analysis_create_is_single_and_retry_replays \
    tests/integration/test_knowledge_analysis_service.py::test_creative_retry_read_follows_concurrent_link_and_preserves_failed_history \
    tests/integration/test_knowledge_analysis_service.py::test_incompatible_proposal_ontology_fails_before_acceptance \
    tests/integration/test_knowledge_analysis_service.py::test_knowledge_analysis_acceptance_review_and_retry_are_pointer_only \
    tests/integration/test_knowledge_analysis_service.py::test_accepted_analysis_publishes_immutable_graph_and_replays_idempotently \
    tests/integration/test_graph_publication_interruption.py \
    tests/integration/test_background_database_resource_recovery.py
  exit 0
fi

if [[ "${action}" == "creative-registration-tests" ]]; then
  export EOM_RUN_API_INTEGRATION=1
  export EOM_EXTERNAL_ITEM_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_creative_registration_storage.py \
    tests/integration/test_creative_visual_publication_storage.py \
    tests/integration/test_creative_visual_presentation_storage.py
  exit 0
fi

if [[ "${action}" == "content-planning-tests" ]]; then
  export EOM_API_TEST_STATE="${state_directory}"
  export EOM_RUN_API_INTEGRATION=1
  export EOM_EXTERNAL_ITEM_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q tests/integration/test_content_planning_storage.py \
    tests/integration/test_content_planning_application.py \
    tests/integration/test_content_workbook_import.py \
    tests/integration/test_content_planning_selected_copy.py \
    tests/integration/test_content_lifecycle.py \
    tests/integration/test_content_print_application.py \
    tests/integration/test_content_delivery_application.py \
    tests/integration/test_content_usage_read.py \
    tests/integration/test_content_planning_runtime_role.py
  printf 'Disposable content planning persistence tests passed.\n'
  exit 0
fi

if [[ "${action}" == "material-learning-tests" ]]; then
  export EOM_API_TEST_STATE="${state_directory}"
  export EOM_RUN_API_INTEGRATION=1
  export EOM_EXTERNAL_ITEM_TEST_STATE="${state_directory}"
  export EOM_RUN_INTEGRATION=1
  "${PYTHON}" -m pytest -q \
    tests/integration/test_material_learning_storage.py \
    tests/integration/test_material_learning_workflow_storage.py \
    tests/integration/test_material_learning_intake_storage.py \
    tests/integration/test_material_learning_page_preparation.py \
    tests/integration/test_material_learning_controls_storage.py \
    tests/integration/test_material_learning_coordinator_storage.py \
    tests/integration/test_material_claim_renewal_storage.py \
    tests/integration/test_material_knowledge_creation_storage.py \
    tests/integration/test_material_learning_graph_pipeline.py \
    tests/integration/test_material_learning_recovery_storage.py \
    tests/integration/test_material_discovery_reanalysis_storage.py \
    tests/integration/test_material_registered_base_recovery_storage.py \
    tests/integration/test_material_native_reference_recovery_storage.py \
    tests/integration/test_material_item_registration_storage.py \
    tests/integration/test_material_coverage_registration_storage.py \
    tests/integration/test_material_exact_score_registration_storage.py \
    tests/integration/test_material_native_score_reanalysis_storage.py \
    tests/integration/test_material_native_registration_storage.py \
    tests/integration/test_material_native_graph_batch_storage.py \
    tests/integration/test_control_plane_persistence.py::test_alembic_head_matches_composed_sqlalchemy_metadata
  # Explicit same-logical upgrades leave Material at ROLE1.40. Run them last;
  # old bootstrap fixtures must never reset the published current policy.
  EOM_RUN_MATERIAL_COVERAGE_UPGRADE_TESTS=1 "${PYTHON}" -m pytest -q \
    tests/integration/test_material_learning_coverage_controls_storage.py
  "${PYTHON}" -m pytest -q \
    tests/integration/test_material_learning_exact_score_workflow_storage.py
  printf 'Disposable mixed-material learning persistence tests passed.\n'
  exit 0
fi

if [[ "${action}" == "external-item-tests" ]]; then
  export EOM_RUN_API_INTEGRATION=1
  export EOM_EXTERNAL_ITEM_TEST_STATE="${state_directory}"
  "${PYTHON}" -m pytest -q \
    tests/integration/test_external_item_db_search.py \
    tests/integration/test_external_item_import_publication.py \
    tests/integration/test_external_item_learning_workflow_storage.py \
    tests/integration/test_external_item_learning_control_storage.py \
    tests/integration/test_curated_document_assembly_storage.py \
    tests/integration/test_office_preview_generation_storage.py
  printf 'Disposable external Item DB search and publication tests passed.\n'
  exit 0
fi

if [[ "${action}" == "pdf-review-tests" ]]; then
  runtime_environment="${state_directory}/runtime.env"
  [[ ! -L "${runtime_environment}" && -f "${runtime_environment}" ]] || \
    fail "reconciled runtime environment is unavailable"
  [[ "$(stat -Lc '%U:%G:%a' "${runtime_environment}")" == "eom:eom:600" ]] || \
    fail "runtime environment metadata mismatch"
  export EOM_API_TEST_RUNTIME_ENV="${runtime_environment}"
  export EOM_RUN_API_INTEGRATION=1
  export EOM_RUN_INTEGRATION=1
  "${PYTHON}" -m pytest -q \
    tests/api/test_runtime_role_live.py \
    tests/api/test_pdf_document_review_upload_service.py::test_pdf_review_upload_claim_is_serialized_by_postgresql \
    tests/api/test_pdf_document_review_upload_intent_persistence.py::test_pdf_review_migration_matches_authoritative_models \
    tests/api/test_paired_document_review_service.py::test_paired_review_set_persists_parent_before_members_on_postgresql
  printf 'Disposable PDF document-review persistence tests passed.\n'
  exit 0
fi

if [[ "${action}" == "quality-review-tests" ]]; then
  export EOM_RUN_API_INTEGRATION=1
  "${PYTHON}" -m pytest -q \
    tests/api/test_educational_quality_review_contract.py \
    tests/api/test_educational_quality_review_persistence.py
  printf 'Disposable educational-quality review persistence tests passed.\n'
  exit 0
fi

runtime_environment="${state_directory}/runtime.env"
[[ ! -L "${runtime_environment}" && -f "${runtime_environment}" ]] || \
  fail "reconciled runtime environment is unavailable"
[[ "$(stat -Lc '%U:%G:%a' "${runtime_environment}")" == "eom:eom:600" ]] || \
  fail "runtime environment metadata mismatch"
export EOM_API_TEST_RUNTIME_ENV="${runtime_environment}"
export EOM_RUN_API_INTEGRATION=1
export EOM_RUN_INTEGRATION=1
# The approval test writes immutable workflow history and append-only API audit
# rows. It must remain last; guarded database cleanup owns those records.
"${PYTHON}" -m pytest -q \
  tests/integration/test_persistence.py \
  tests/api/test_runtime_role_live.py \
  tests/api/test_identity_integration.py \
  tests/api/test_api_integration.py \
  tests/api/test_api_concurrency.py \
  tests/api/test_workflow_start_integration.py \
  tests/integration/test_workflow_engine.py \
  tests/integration/test_workflow_submission_idempotency.py \
  tests/integration/test_control_plane_persistence.py \
  tests/integration/test_catalog_artifact_created_recovery.py \
  tests/integration/test_knowledge_analysis_service.py \
  tests/integration/test_knowledge_analysis_batch_service.py \
  tests/integration/test_knowledge_analysis_protocol_lineage.py \
  tests/integration/test_v13_knowledge_analysis.py \
  tests/api/test_workflow_approval_runtime_role.py
printf 'Disposable Application API and workflow integration tests passed.\n'
