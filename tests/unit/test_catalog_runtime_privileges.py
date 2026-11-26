from __future__ import annotations

from typing import cast
from unittest.mock import Mock

from eom_catalog_service.runtime_privileges import (
    COLUMN_PRIVILEGES,
    INSERT_TABLES,
    READ_TABLES,
    TABLE_PRIVILEGES,
    UPDATE_TABLES,
    catalog_runtime_privileges_ready,
)
from sqlalchemy.engine import Connection


def test_kakao_binding_grants_are_append_only_and_session_read_is_column_bounded() -> None:
    immutable = {
        "kakao_collection_policy_revisions",
        "kakao_binding_commands",
        "kakao_student_display_revisions",
        "kakao_student_commands",
        "kakao_room_mapping_revisions",
        "kakao_room_admissions",
    }
    assert immutable | {"kakao_channel_bindings"} <= set(READ_TABLES)
    assert immutable | {"kakao_channel_bindings"} <= set(INSERT_TABLES)
    assert immutable.isdisjoint(UPDATE_TABLES)
    assert "kakao_channel_bindings" in UPDATE_TABLES
    assert "kakao_students" in READ_TABLES
    assert "kakao_students" in INSERT_TABLES
    assert "kakao_students" in UPDATE_TABLES
    assert "kakao_rooms" in READ_TABLES and "kakao_rooms" in INSERT_TABLES
    assert "kakao_rooms" not in UPDATE_TABLES
    assert "api_sessions" not in READ_TABLES
    assert "api_sessions" not in INSERT_TABLES
    assert "api_sessions" not in UPDATE_TABLES
    assert tuple(row for row in COLUMN_PRIVILEGES if row[1] in {"kakao_rooms", "api_sessions"}) == (
        ("UPDATE", "kakao_rooms", ("current_mapping_revision_id", "resource_version")),
        (
            "SELECT",
            "api_sessions",
            (
                "api_session_id",
                "operator_id",
                "revoked_at",
                "absolute_expires_at",
                "idle_expires_at",
            ),
        ),
    )


def test_kakao_source_grants_only_update_current_head_and_command_state() -> None:
    tables = {"kakao_source_heads", "kakao_source_commands", "kakao_source_revisions"}
    assert tables <= set(READ_TABLES) and tables <= set(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    assert grants["UPDATE", "kakao_source_heads"] == {
        "current_source_revision_id",
        "resource_version",
    }
    assert grants["UPDATE", "kakao_source_commands"] == {"state", "completed_at"}
    assert ("UPDATE", "kakao_source_revisions") not in grants


def test_kakao_roster_archive_and_report_runtime_grants_are_bounded() -> None:
    profile = "kakao_student_roster_profiles"
    changed = {
        "kakao_report_batches",
        "kakao_report_children",
        "kakao_student_archive_updates",
        "kakao_roster_staff_grants",
    }
    assert changed | {"kakao_roster_schools"} <= set(READ_TABLES) & set(INSERT_TABLES)
    assert profile in INSERT_TABLES and profile not in READ_TABLES
    assert (changed | {profile, "kakao_roster_schools"}).isdisjoint(UPDATE_TABLES)
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    assert grants["SELECT", profile] == {
        "student_id",
        "owner_operator_id",
        "source_binding_id",
        "school_id",
        "phone_last4",
    }
    assert ("UPDATE", profile) not in grants
    assert grants["UPDATE", "kakao_report_batches"] == {"next_ordinal", "due_at"}
    assert "source_selection" not in grants["UPDATE", "kakao_report_children"]
    assert "mapping_revision_id" not in grants["UPDATE", "kakao_student_archive_updates"]


def test_concept_task_input_and_phase_links_have_column_bounded_grants() -> None:
    tables = {"kakao_concept_tasks", "kakao_concept_phases"}
    assert tables <= set(READ_TABLES) & set(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    assert grants["UPDATE", "kakao_concept_tasks"] == {
        "prepared_at",
        "intent_artifact_id",
        "intent_artifact_revision_id",
        "intent_sha256",
    }
    assert grants["UPDATE", "kakao_concept_phases"] == {"workflow_id"}


def test_saved_study_revisions_are_append_only_with_small_head_and_command_grants() -> None:
    tables = {"kakao_studies", "kakao_study_commands", "kakao_study_revisions"}
    assert tables <= set(READ_TABLES) & set(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    assert grants["UPDATE", "kakao_studies"] == {"current_revision_id", "resource_version"}
    assert grants["UPDATE", "kakao_study_commands"] == {"state", "completed_at"}
    assert ("UPDATE", "kakao_study_revisions") not in grants
    assert "kakao_export_studies" in READ_TABLES and "kakao_export_studies" in INSERT_TABLES
    assert "kakao_export_studies" not in UPDATE_TABLES
    assert not any(
        verb == "UPDATE" and table == "kakao_export_studies" for verb, table, _ in COLUMN_PRIVILEGES
    )


def test_kakao_manual_grants_preserve_profile_assignment_and_dispatch_identity() -> None:
    tables = {"kakao_profile_runtime", "kakao_manual_sessions", "kakao_remote_commands"}
    assert tables <= set(READ_TABLES) & set(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    assert grants["UPDATE", "kakao_profile_runtime"] == {
        "current_collection_browser_run_id",
        "source_binding_id",
        "mode",
        "fence_epoch",
        "gateway_epoch",
        "resource_version",
        "current_lease_id",
    }
    assert grants["UPDATE", "kakao_manual_sessions"] == {
        "phase",
        "resource_version",
        "grant_revision",
        "authorized_at",
        "expires_at",
        "last_error",
        "ended_reason",
        "closed_at",
        "browser_invocation_id",
        "browser_pid",
        "browser_monotonic_us",
        "browser_observed_at",
        "browser_first_observed_at",
        "gateway_invocation_id",
    }
    assert ("UPDATE", "kakao_remote_commands") not in grants


def test_collection_browser_grants_do_not_allow_rewriting_owner_or_command_pins() -> None:
    tables = {"kakao_collection_runs", "kakao_collection_browsers"}
    assert tables <= set(READ_TABLES) & set(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    assert grants["UPDATE", "kakao_collection_runs"] == {
        "current_browser_run_id",
        "resource_version",
        "updated_at",
        "state",
    }
    assert grants["UPDATE", "kakao_collection_browsers"] == {
        "phase",
        "resource_version",
        "closed_at",
        "close_kind",
        "browser_invocation_id",
        "browser_pid",
        "browser_monotonic_us",
        "browser_observed_at",
        "last_error",
    }


def test_collection_attempt_grants_cannot_rewrite_claim_or_erase_failed_history() -> None:
    assert "kakao_collection_attempts" in READ_TABLES
    assert "kakao_collection_attempts" in INSERT_TABLES
    assert "kakao_collection_attempts" not in UPDATE_TABLES
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    columns = grants["UPDATE", "kakao_collection_attempts"]
    assert {"state", "result_sha256", "command_sha256"} <= columns
    assert {"attempt_id", "command_id", "task_id", "run_id", "fence", "created_at"}.isdisjoint(
        columns
    )
    assert grants["UPDATE", "kakao_collection_tasks"] == {"state"}


def test_kakao_question_grants_cannot_rewrite_origin_body_or_history() -> None:
    tables = {"kakao_questions", "kakao_question_commands", "kakao_question_revisions"}
    assert tables <= set(READ_TABLES) & set(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    assert grants["UPDATE", "kakao_questions"] == {"current_revision_id", "resource_version"}
    assert grants["UPDATE", "kakao_question_commands"] == {"state", "completed_at"}
    assert ("UPDATE", "kakao_question_revisions") not in grants


def test_packet_grants_only_update_current_head_and_completion_receipt() -> None:
    tables = {"kakao_packets", "kakao_packet_commands", "kakao_packet_revisions"}
    assert tables <= set(READ_TABLES) & set(INSERT_TABLES)
    assert tables.isdisjoint(UPDATE_TABLES)
    grants = {(verb, table): set(columns) for verb, table, columns in COLUMN_PRIVILEGES}
    assert grants["UPDATE", "kakao_packets"] == {"current_revision_id", "resource_version"}
    assert grants["UPDATE", "kakao_packet_commands"] == {"state", "completed_at"}
    assert ("UPDATE", "kakao_packet_revisions") not in grants


def test_native_index_owner_privileges_are_bounded_and_append_only():
    immutable = {"embedding_encodings", "embedding_source_bindings", "embedding_index_revisions"}
    assert immutable | {"embedding_indexes"} <= set(READ_TABLES)
    assert immutable | {"embedding_indexes"} <= set(INSERT_TABLES)
    assert immutable.isdisjoint(UPDATE_TABLES)
    assert {"embedding_indexes", "workflow_commands", "workflow_step_runs"} <= set(UPDATE_TABLES)
    assert "workflow_step_runs" in INSERT_TABLES
    assert {"workflow_definitions", "workflow_events", "protocol_versions"}.isdisjoint(
        UPDATE_TABLES
    )
    assert {
        "local_indexing_services",
        "local_indexing_service_revisions",
        "local_indexing_service_events",
    }.isdisjoint(INSERT_TABLES)
    assert {
        "local_indexing_services",
        "local_indexing_service_revisions",
        "local_indexing_service_events",
    }.isdisjoint(UPDATE_TABLES)
    assert "education_retrieval_access_policy_revisions" not in INSERT_TABLES
    assert "education_retrieval_access_policy_revisions" not in UPDATE_TABLES
    assert {privilege for privilege, _tables in TABLE_PRIVILEGES} == {"SELECT", "INSERT", "UPDATE"}


def test_catalog_runtime_grants_only_its_application_boundary() -> None:
    for table in (
        "artifacts",
        "artifact_revisions",
        "jobs",
        "job_events",
        "knowledge_analysis_runs",
        "knowledge_analysis_events",
        "knowledge_analysis_reviews",
    ):
        assert table in READ_TABLES
        assert table in INSERT_TABLES
    assert "knowledge_analysis_risk_policy_revisions" in READ_TABLES
    assert "knowledge_analysis_risk_policy_revisions" not in INSERT_TABLES
    assert "knowledge_analysis_runs" in UPDATE_TABLES
    assert "jobs" in UPDATE_TABLES
    assert "approval_requests" in READ_TABLES
    assert "approval_requests" not in INSERT_TABLES
    assert "item_review_records" in READ_TABLES
    assert "item_review_records" in INSERT_TABLES
    assert "item_review_records" not in UPDATE_TABLES
    content_intake_tables = {
        "content_intake_batches",
        "content_intake_events",
        "content_intake_source_files",
    }
    assert content_intake_tables <= set(READ_TABLES)
    assert content_intake_tables <= set(INSERT_TABLES)
    assert "content_intake_batches" in UPDATE_TABLES
    assert {"content_intake_events", "content_intake_source_files"}.isdisjoint(UPDATE_TABLES)
    batch_tables = {
        "knowledge_analysis_batches",
        "knowledge_analysis_batch_ranges",
        "knowledge_analysis_batch_events",
    }
    assert batch_tables <= set(READ_TABLES)
    assert batch_tables <= set(INSERT_TABLES)
    assert {"knowledge_analysis_batches", "knowledge_analysis_batch_ranges"} <= set(UPDATE_TABLES)
    assert "knowledge_analysis_batch_events" not in UPDATE_TABLES
    for table in (
        "knowledge_corpora",
        "knowledge_corpus_revisions",
        "knowledge_graph_snapshots",
        "knowledge_graph_publications",
        "knowledge_nodes",
        "knowledge_node_terms",
        "knowledge_edges",
        "knowledge_node_source_pointers",
        "knowledge_edge_source_pointers",
        "knowledge_snapshot_analyses",
        "curriculum_units",
        "curriculum_unit_closure",
        "item_element_refs",
        "assessment_item_occurrence_references",
    ):
        assert table in READ_TABLES
        assert table in INSERT_TABLES
    assert "knowledge_corpora" in UPDATE_TABLES
    for table in (
        "education_retrieval_requests",
        "evidence_bundles",
        "evidence_bundle_revisions",
        "evidence_bundle_entries",
    ):
        assert table in READ_TABLES
        assert table in INSERT_TABLES
    assert "education_retrieval_access_policy_revisions" in READ_TABLES
    assert "education_retrieval_access_policy_revisions" not in INSERT_TABLES
    assert "evidence_bundles" in UPDATE_TABLES
    assert "evidence_bundle_revisions" not in UPDATE_TABLES
    assert "knowledge_graph_snapshots" not in UPDATE_TABLES
    immutable_legacy_tables = {
        "assessment_assembly_revisions",
        "assessment_form_revisions",
        "assessment_item_placements",
        "legacy_usage_mapping_contract_revisions",
        "legacy_usage_row_proposals",
        "legacy_usage_row_reviews",
        "product_usage_projections",
        "publication_revisions",
        "usage_records_v1",
    }
    mutable_legacy_headers = {
        "assessment_assemblies",
        "assessment_forms",
        "legacy_usage_imports",
        "legacy_usage_mapping_contracts",
        "publications",
    }
    assert immutable_legacy_tables | mutable_legacy_headers <= set(READ_TABLES)
    assert immutable_legacy_tables | mutable_legacy_headers <= set(INSERT_TABLES)
    assert immutable_legacy_tables.isdisjoint(UPDATE_TABLES)
    assert mutable_legacy_headers <= set(UPDATE_TABLES)
    immutable_item_origin_tables = {
        "organization_revisions",
        "organization_aliases",
        "organization_source_evidence",
        "assessment_occurrence_revisions",
        "assessment_occurrence_source_evidence",
        "item_origin_profiles",
        "item_origin_occurrences",
        "item_origin_derivations",
        "item_origin_provenance",
    }
    mutable_item_origin_headers = {"organizations", "assessment_occurrences"}
    assert immutable_item_origin_tables | mutable_item_origin_headers <= set(READ_TABLES)
    assert immutable_item_origin_tables | mutable_item_origin_headers <= set(INSERT_TABLES)
    assert immutable_item_origin_tables.isdisjoint(UPDATE_TABLES)
    assert mutable_item_origin_headers <= set(UPDATE_TABLES)
    immutable_legacy_assessment_tables = {
        "assessment_source_bundle_revisions",
        "assessment_source_bundle_members",
        "assessment_layout_observations",
        "legacy_item_extraction_acceptances",
        "legacy_item_extraction_decisions",
        "legacy_item_corpus_coverages",
        "legacy_item_corpus_bundle_coverages",
    }
    assert immutable_legacy_assessment_tables | {"assessment_source_bundles"} <= set(READ_TABLES)
    assert immutable_legacy_assessment_tables | {"assessment_source_bundles"} <= set(INSERT_TABLES)
    assert immutable_legacy_assessment_tables.isdisjoint(UPDATE_TABLES)
    assert "assessment_source_bundles" in UPDATE_TABLES
    assert {"deliverables", "deliverable_revisions"} <= set(READ_TABLES)
    # Excel's Catalog application now owns shared Product/Edition creation.
    assert {"deliverables", "deliverable_revisions"} <= set(INSERT_TABLES)
    assert "deliverables" in UPDATE_TABLES
    assert "deliverable_revisions" not in UPDATE_TABLES
    immutable_content = {
        "content_edition_revisions",
        "content_form_memberships",
        "content_form_revision_compositions",
        "content_edition_revision_forms",
        "content_planning_events",
        "content_planning_command_receipts",
        "content_delivery_scopes",
        "content_print_records",
        "content_print_scopes",
        "content_print_events",
        "curated_document_assembly_slots_v2",
    }
    assert immutable_content | {"content_editions"} <= set(READ_TABLES)
    assert immutable_content | {"content_editions"} <= set(INSERT_TABLES)
    assert immutable_content.isdisjoint(UPDATE_TABLES)
    assert "content_editions" in UPDATE_TABLES
    assert "api_sessions" not in READ_TABLES
    assert "api_tokens" not in READ_TABLES
    assert "operator_credentials" not in READ_TABLES
    assert "content_pack_activations" not in UPDATE_TABLES
    assert "pdf_learning_completion_observations" in READ_TABLES
    assert "pdf_learning_completion_observations" in INSERT_TABLES
    assert "pdf_learning_completion_observations" not in UPDATE_TABLES
    assert "worker_leases" in READ_TABLES
    assert "worker_leases" not in INSERT_TABLES
    assert "worker_leases" not in UPDATE_TABLES
    completion_authority_tables = {
        "permissions",
        "role_permissions",
        "operator_role_assignments",
    }
    assert completion_authority_tables <= set(READ_TABLES)
    assert completion_authority_tables.isdisjoint(INSERT_TABLES)
    assert completion_authority_tables.isdisjoint(UPDATE_TABLES)
    educational_document_tables = {
        "educational_documents",
        "educational_document_revisions",
        "educational_document_registrations",
    }
    assert educational_document_tables <= set(READ_TABLES)
    assert educational_document_tables <= set(INSERT_TABLES)
    assert "educational_documents" in UPDATE_TABLES
    assert "educational_document_registrations" in UPDATE_TABLES
    assert "educational_document_revisions" not in UPDATE_TABLES
    assembly_read_tables = {
        "artifact_revisions",
        "artifacts",
        "assessment_assemblies",
        "assessment_assembly_revisions",
        "assessment_forms",
        "assessment_form_revisions",
        "assessment_item_occurrence_references",
        "assessment_item_placements",
        "curriculum_units",
        "deliverables",
        "deliverable_revisions",
        "item_components",
        "item_review_records",
        "item_revisions",
        "items",
        "knowledge_corpora",
        "knowledge_edges",
        "knowledge_graph_snapshots",
        "knowledge_node_source_pointers",
        "knowledge_nodes",
        "knowledge_snapshot_analyses",
        "usage_records",
        "usage_records_v1",
    }
    assembly_insert_tables = {
        "assessment_assemblies",
        "assessment_assembly_revisions",
        "assessment_forms",
        "assessment_form_revisions",
        "assessment_item_placements",
    }
    assert assembly_read_tables <= set(READ_TABLES)
    assert assembly_insert_tables <= set(INSERT_TABLES)
    external_item_read_tables = {
        "external_item_edition_documents",
        "external_item_imports",
        "external_item_source_revisions",
        "external_item_sources",
    }
    assert external_item_read_tables <= set(READ_TABLES)
    assert external_item_read_tables.isdisjoint(INSERT_TABLES)
    assert external_item_read_tables.isdisjoint(UPDATE_TABLES)
    assert {"assessment_assemblies", "assessment_forms"} <= set(UPDATE_TABLES)
    assert "usage_records" not in INSERT_TABLES
    assert "usage_records" not in UPDATE_TABLES
    assert {privilege for privilege, _tables in TABLE_PRIVILEGES} == {
        "SELECT",
        "INSERT",
        "UPDATE",
    }


def test_catalog_runtime_readiness_is_one_read_only_matrix_query() -> None:
    connection = Mock(spec=Connection)
    connection.scalar.return_value = True
    assert catalog_runtime_privileges_ready(cast(Connection, connection))
    statement, parameters = connection.scalar.call_args.args
    assert "has_table_privilege" in str(statement)
    assert "knowledge_analysis_runs" in parameters["requirements"]
    assert "external_item_edition_documents" in parameters["requirements"]
    assert "has_column_privilege" in str(statement)
    assert "api_sessions" in parameters["columns"]


def test_catalog_runtime_readiness_fails_on_a_missing_grant() -> None:
    connection = Mock(spec=Connection)
    connection.scalar.return_value = False
    assert not catalog_runtime_privileges_ready(cast(Connection, connection))
