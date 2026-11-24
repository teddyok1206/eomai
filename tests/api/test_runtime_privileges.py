from __future__ import annotations

from typing import cast
from unittest.mock import Mock

from eom_api.runtime_privileges import (
    INSERT_TABLES,
    READ_TABLES,
    SELECT_COLUMN_PRIVILEGES,
    TABLE_PRIVILEGES,
    UPDATE_COLUMN_PRIVILEGES,
    UPDATE_TABLES,
    runtime_table_privileges_ready,
)
from sqlalchemy.engine import Connection


def test_external_item_db_is_read_only_for_api_runtime() -> None:
    tables = {
        "external_item_edition_documents",
        "external_item_imports",
        "external_item_source_revisions",
        "external_item_sources",
    }
    assert tables <= set(READ_TABLES)
    assert tables.isdisjoint(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)


def test_native_material_db_projection_is_read_only_for_api_runtime() -> None:
    tables = {"learning_materials", "learning_material_revisions", "item_metadata_snapshots"}
    assert tables <= set(READ_TABLES)
    assert tables.isdisjoint(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)
    assert tables.isdisjoint(dict(UPDATE_COLUMN_PRIVILEGES))
    # Registration, original-document processing and task state remain Catalog-owned.
    for table in ("material_learning_runs", "material_learning_tasks", "material_learning_events"):
        assert table not in READ_TABLES
        assert table not in INSERT_TABLES
        assert table not in UPDATE_TABLES


def test_runtime_privilege_matrix_covers_workflow_approval_lock() -> None:
    assert "pdf_document_review_upload_intents" in READ_TABLES
    assert "pdf_document_review_upload_intents" in INSERT_TABLES
    assert "pdf_document_review_upload_intents" in UPDATE_TABLES
    for table_name in ("document_review_sets", "document_review_set_members"):
        assert table_name in READ_TABLES
        assert table_name in INSERT_TABLES
        assert table_name in UPDATE_TABLES
    for table_name in (
        "document_review_pdf_annotations",
        "document_review_pdf_annotation_outputs",
    ):
        assert table_name in READ_TABLES
        assert table_name in INSERT_TABLES
        assert table_name not in UPDATE_TABLES
    assert "workflow_instances" in READ_TABLES
    assert "workflow_instances" in UPDATE_TABLES
    assert "workflow_commands" in READ_TABLES
    assert "workflow_commands" in INSERT_TABLES
    assert "approval_requests" in READ_TABLES
    assert "approval_requests" not in UPDATE_TABLES
    assert "workflow_events" in READ_TABLES
    assert "workflow_events" in INSERT_TABLES
    assert "workflow_events" not in UPDATE_TABLES
    assert "hwpx_application_builds" in READ_TABLES
    assert "hwpx_application_builds" in INSERT_TABLES
    assert "hwpx_application_builds" in UPDATE_TABLES
    assert "hwpx_assessment_assembly_builds" in READ_TABLES
    assert "hwpx_assessment_assembly_builds" in INSERT_TABLES
    assert "hwpx_assessment_assembly_builds" in UPDATE_TABLES
    # The private Catalog application process reuses the DB-only API runtime role
    # and must resolve the logical Artifact row for pinned media pointers.  This
    # remains metadata read-only; artifact registration stays outside the API.
    assert "artifacts" in READ_TABLES
    assert "artifacts" not in INSERT_TABLES
    assert "artifacts" not in UPDATE_TABLES
    assert "codex_control_commands" in READ_TABLES
    assert "codex_control_commands" in INSERT_TABLES
    assert "codex_control_commands" not in UPDATE_TABLES
    assert "codex_auth_bindings" in READ_TABLES
    assert "codex_auth_bindings" not in INSERT_TABLES
    assert "codex_auth_bindings" in UPDATE_TABLES
    assert "execution_presets" in READ_TABLES
    assert "execution_presets" in INSERT_TABLES
    assert "execution_presets" in UPDATE_TABLES
    assert "execution_preset_revisions" in INSERT_TABLES
    assert "execution_preset_role_policies" in INSERT_TABLES
    assert "resolved_execution_plans" in READ_TABLES
    assert "resolved_execution_plans" in INSERT_TABLES
    assert "resolved_execution_plans" not in UPDATE_TABLES
    for table in (
        "knowledge_analysis_events",
        "knowledge_analysis_reviews",
        "knowledge_analysis_risk_policy_revisions",
        "knowledge_analysis_runs",
    ):
        assert table in READ_TABLES
        assert table not in INSERT_TABLES
        assert table not in UPDATE_TABLES
    batch_tables = {
        "knowledge_analysis_batches",
        "knowledge_analysis_batch_ranges",
        "knowledge_analysis_batch_events",
    }
    assert batch_tables <= set(READ_TABLES)
    assert batch_tables.isdisjoint(INSERT_TABLES)
    assert batch_tables.isdisjoint(UPDATE_TABLES)
    assessment_learning_tables = {
        "assessment_layout_observations",
        "assessment_occurrence_revisions",
        "assessment_source_bundle_members",
        "assessment_source_bundle_revisions",
        "legacy_item_extraction_batch_work_units",
        "legacy_item_extraction_batches",
        "legacy_item_extraction_decisions",
    }
    assert assessment_learning_tables <= set(READ_TABLES)
    assert assessment_learning_tables.isdisjoint(INSERT_TABLES)
    assert assessment_learning_tables.isdisjoint(UPDATE_TABLES)
    educational_document_tables = {
        "educational_documents",
        "educational_document_revisions",
    }
    assert educational_document_tables <= set(READ_TABLES)
    assert educational_document_tables.isdisjoint(INSERT_TABLES)
    assert educational_document_tables.isdisjoint(UPDATE_TABLES)
    for table in (
        "knowledge_corpora",
        "knowledge_corpus_revisions",
        "knowledge_graph_snapshots",
        "knowledge_graph_publications",
        "knowledge_nodes",
        "knowledge_edges",
        "knowledge_node_source_pointers",
        "knowledge_edge_source_pointers",
        "knowledge_snapshot_analyses",
        "curriculum_units",
        "curriculum_unit_closure",
        "item_element_refs",
        "assessment_item_occurrence_references",
        "education_retrieval_access_policy_revisions",
        "education_retrieval_requests",
        "evidence_bundles",
        "evidence_bundle_revisions",
        "evidence_bundle_entries",
    ):
        assert table in READ_TABLES
        assert table not in INSERT_TABLES
        assert table not in UPDATE_TABLES
    assert {privilege for privilege, _tables in TABLE_PRIVILEGES} == {
        "SELECT",
        "INSERT",
        "UPDATE",
    }


def test_runtime_privilege_matrix_covers_exact_mock_exam_retirement_dml() -> None:
    assert "job_events" in READ_TABLES
    assert "job_events" in INSERT_TABLES
    assert "job_events" not in UPDATE_TABLES
    assert "jobs" in READ_TABLES
    assert "jobs" not in INSERT_TABLES
    assert "jobs" not in UPDATE_TABLES
    assert "worker_lease_events" in READ_TABLES
    assert "worker_lease_events" in INSERT_TABLES
    assert "worker_lease_events" not in UPDATE_TABLES
    assert "worker_leases" in READ_TABLES
    assert "worker_leases" not in INSERT_TABLES
    assert "worker_leases" not in UPDATE_TABLES
    assert "workflow_commands" in READ_TABLES
    assert "workflow_commands" in INSERT_TABLES
    assert "workflow_commands" not in UPDATE_TABLES
    assert "workflow_events" in READ_TABLES
    assert "workflow_events" in INSERT_TABLES
    assert "workflow_events" not in UPDATE_TABLES
    assert "workflow_instances" in READ_TABLES
    assert "workflow_instances" in INSERT_TABLES
    assert "workflow_instances" in UPDATE_TABLES
    assert "workflow_step_runs" in READ_TABLES
    assert "workflow_step_runs" not in INSERT_TABLES
    assert "workflow_step_runs" not in UPDATE_TABLES
    assert dict(UPDATE_COLUMN_PRIVILEGES) == {
        "general_chat_capacity": ("slot_key",),
        "item_db_similarity_searches": (
            "pinned_query",
            "children_json",
            "state",
            "device",
            "error_code",
            "updated_at",
        ),
        "item_variation_lists": ("version", "last_change_key_sha256", "input_json", "updated_at"),
        "item_variation_runs": ("merge_job_id", "merge_error_code"),
        "item_variation_run_children": (
            "state",
            "claim_token",
            "claim_until",
            "workflow_id",
            "registration_json",
            "error_code",
            "admission_attempts",
            "admission_error_code",
            "hwpx_build_id",
            "hwpx_error_code",
        ),
        "jobs": ("completed_at", "status", "updated_at"),
        "worker_leases": ("release_reason", "released_at", "state"),
        "workflow_commands": ("processed_at", "state"),
    }
    assert set(dict(UPDATE_COLUMN_PRIVILEGES)).isdisjoint(UPDATE_TABLES)


def test_preset_validation_enqueue_does_not_broaden_job_or_artifact_ownership() -> None:
    assert "execution_preset_validations" in READ_TABLES
    assert "execution_preset_validations" in INSERT_TABLES
    assert "execution_preset_validations" not in UPDATE_TABLES
    assert "execution_preset_validations" not in dict(UPDATE_COLUMN_PRIVILEGES)
    for table in (
        "jobs",
        "protocol_versions",
        "artifacts",
        "artifact_revisions",
        "execution_preset_evaluations",
    ):
        assert table in READ_TABLES
        assert table not in INSERT_TABLES
        assert table not in UPDATE_TABLES
    assert "protocol_versions" not in dict(UPDATE_COLUMN_PRIVILEGES)
    assert "execution_preset_evaluations" not in dict(UPDATE_COLUMN_PRIVILEGES)


def test_runtime_privilege_readiness_uses_one_read_only_matrix_query() -> None:
    connection = Mock(spec=Connection)
    connection.scalar.return_value = True

    assert runtime_table_privileges_ready(cast(Connection, connection))

    connection.scalar.assert_called_once()
    statement, parameters = connection.scalar.call_args.args
    sql = str(statement)
    assert "has_table_privilege" in sql
    assert "has_column_privilege" in sql
    assert "pg_catalog.pg_attribute" in sql
    assert "= EXISTS" in sql
    assert "current_user" in sql
    assert "workflow_instances" in parameters["requirements"]
    assert "UPDATE" in parameters["requirements"]
    assert "worker_leases" in parameters["columns"]
    assert "release_reason" in parameters["columns"]
    assert "item_origin_profiles" in parameters["columns"]
    assert "knowledge_node_terms" in parameters["columns"]
    assert "NOT COALESCE" in sql


def test_runtime_privilege_readiness_rejects_a_missing_grant() -> None:
    connection = Mock(spec=Connection)
    connection.scalar.return_value = False

    assert not runtime_table_privileges_ready(cast(Connection, connection))


def test_discovery_columns_exclude_origin_authors_rights_and_writes() -> None:
    assert dict(SELECT_COLUMN_PRIVILEGES) == {
        "general_chat_capacity": (
            "slot_key",
            "worker_slot_id",
            "runtime_id",
            "heartbeat_at",
            "active_turn_id",
            "expires_at",
        ),
        "item_origin_profiles": (
            "item_id",
            "item_revision_id",
            "item_manifest_sha256",
            "source_domain",
        ),
        "knowledge_node_terms": ("graph_snapshot_revision_id", "node_id", "term"),
    }
    for table, _ in SELECT_COLUMN_PRIVILEGES:
        assert table not in READ_TABLES
        assert table not in INSERT_TABLES
        assert table not in UPDATE_TABLES


def test_slot_projection_does_not_grant_private_chat_or_claim_access() -> None:
    columns = dict(SELECT_COLUMN_PRIVILEGES)["general_chat_capacity"]
    assert "claim_id" not in columns
    for table in ("general_chat_conversations", "general_chat_turns"):
        assert table not in READ_TABLES
        assert table not in INSERT_TABLES
        assert table not in UPDATE_TABLES
        assert table not in dict(SELECT_COLUMN_PRIVILEGES)
