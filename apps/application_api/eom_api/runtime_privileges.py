"""Reviewed PostgreSQL table privileges required by the Application API runtime."""

from __future__ import annotations

import json
from typing import Final, Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection

TablePrivilege = Literal["SELECT", "INSERT", "UPDATE"]
ColumnPrivilege = tuple[str, tuple[str, ...]]
UpdateColumnPrivilege = ColumnPrivilege

READ_TABLES: Final[tuple[str, ...]] = (
    "content_editions",
    "content_edition_revisions",
    "content_form_revision_compositions",
    "content_edition_revision_forms",
    "content_print_records",
    "content_print_scopes",
    "content_print_events",
    "curated_document_assembly_slots_v2",
    "alembic_version",
    "api_audit_events",
    "api_idempotency_records",
    "api_sessions",
    "api_tokens",
    "approval_requests",
    "assessment_assemblies",
    "assessment_assembly_revisions",
    "assessment_forms",
    "assessment_form_revisions",
    "assessment_item_placements",
    "assessment_layout_observations",
    "assessment_item_occurrence_references",
    "assessment_occurrence_revisions",
    "assessment_source_bundle_members",
    "assessment_source_bundle_revisions",
    "artifact_revisions",
    "artifacts",
    "content_intake_batches",
    "content_intake_events",
    "content_intake_source_files",
    "content_pack_activations",
    "content_pack_events",
    "content_pack_files",
    "content_pack_profiles",
    "content_pack_releases",
    "content_packs",
    "codex_auth_bindings",
    "codex_auth_assignment_revisions",
    "codex_auth_enrollments",
    "codex_auth_health_events",
    "codex_capability_entries",
    "codex_capability_snapshots",
    "codex_control_commands",
    "deliverable_events",
    "deliverable_revisions",
    "deliverables",
    "education_retrieval_access_policy_revisions",
    "education_retrieval_requests",
    "educational_document_revisions",
    "educational_documents",
    "educational_quality_review_observations",
    "educational_quality_review_plan_items",
    "educational_quality_review_plans",
    "educational_quality_review_resolutions",
    "educational_quality_review_sessions",
    "evidence_bundle_entries",
    "evidence_bundle_revisions",
    "evidence_bundles",
    "execution_bundle_revisions",
    "execution_bundles",
    "execution_preset_evaluations",
    "execution_preset_revisions",
    "execution_preset_role_policies",
    "execution_preset_validations",
    "execution_presets",
    "general_chat_model_settings",
    "general_chat_model_setting_revisions",
    # The Studio Item DB reads source-only rows through the API runtime; original
    # Office bytes and publication remain owned by the protected Catalog boundary.
    "external_item_edition_documents",
    "external_item_imports",
    "external_item_source_revisions",
    "external_item_sources",
    "hwpx_application_builds",
    "hwpx_assessment_assembly_builds",
    "hwpx_curated_builds",
    "item_components",
    "item_db_similarity_searches",
    "item_variation_lists",
    "item_variation_runs",
    "item_variation_run_children",
    "item_events",
    # Native material DB/source projections read Catalog-owned immutable metadata.
    # Publication, task transitions and all material writes stay with Catalog.
    "item_metadata_snapshots",
    "item_relationships",
    "item_revisions",
    "items",
    "job_events",
    "jobs",
    "knowledge_analysis_events",
    "knowledge_analysis_batch_events",
    "knowledge_analysis_batch_ranges",
    "knowledge_analysis_batches",
    "knowledge_analysis_reviews",
    "knowledge_analysis_risk_policy_revisions",
    "knowledge_analysis_runs",
    "knowledge_corpora",
    "knowledge_corpus_revisions",
    "knowledge_edge_source_pointers",
    "knowledge_edges",
    "knowledge_graph_publications",
    "knowledge_graph_snapshots",
    "knowledge_node_source_pointers",
    "knowledge_nodes",
    "knowledge_snapshot_analyses",
    "learning_material_revisions",
    "learning_materials",
    "legacy_item_extraction_batch_work_units",
    "legacy_item_extraction_batches",
    "legacy_item_extraction_decisions",
    "curriculum_unit_closure",
    "curriculum_units",
    "item_element_refs",
    "operator_credentials",
    "operator_events",
    "operator_role_assignments",
    "operators",
    "permissions",
    "pdf_document_review_upload_intents",
    "document_review_hwpx_corrections",
    "document_review_sets",
    "document_review_set_members",
    "document_review_pdf_annotations",
    "document_review_pdf_annotation_outputs",
    "protocol_versions",
    "resolved_execution_plan_steps",
    "resolved_execution_plans",
    "role_permissions",
    "roles",
    "usage_plans",
    "usage_records",
    "worker_capacity_policies",
    "worker_capacity_policy_revisions",
    "worker_capacity_pool_roles",
    "worker_capacity_pool_slots",
    "worker_capacity_pools",
    "worker_lease_events",
    "worker_leases",
    "worker_slots",
    "workflow_commands",
    "workflow_definitions",
    "workflow_events",
    "workflow_instances",
    "workflow_step_runs",
)

INSERT_TABLES: Final[tuple[str, ...]] = (
    "general_chat_model_setting_revisions",
    "hwpx_curated_builds",
    "item_db_similarity_searches",
    "item_variation_lists",
    "item_variation_runs",
    "item_variation_run_children",
    "api_audit_events",
    "api_idempotency_records",
    "api_sessions",
    "api_tokens",
    "assessment_assemblies",
    "assessment_assembly_revisions",
    "assessment_forms",
    "assessment_form_revisions",
    "assessment_item_placements",
    "codex_auth_enrollments",
    "content_pack_activations",
    "content_pack_events",
    "deliverable_events",
    "deliverable_revisions",
    "deliverables",
    "educational_quality_review_observations",
    "educational_quality_review_plan_items",
    "educational_quality_review_plans",
    "educational_quality_review_resolutions",
    "educational_quality_review_sessions",
    "execution_preset_revisions",
    "execution_preset_role_policies",
    "execution_preset_validations",
    "execution_presets",
    "hwpx_application_builds",
    "hwpx_assessment_assembly_builds",
    "item_events",
    "job_events",
    "operator_credentials",
    "operator_events",
    "operator_role_assignments",
    "operators",
    "pdf_document_review_upload_intents",
    "document_review_hwpx_corrections",
    "document_review_sets",
    "document_review_set_members",
    "document_review_pdf_annotations",
    "document_review_pdf_annotation_outputs",
    "resolved_execution_plan_steps",
    "resolved_execution_plans",
    "usage_plans",
    "usage_records",
    "worker_lease_events",
    "workflow_commands",
    "workflow_events",
    "workflow_instances",
    "codex_control_commands",
)

UPDATE_TABLES: Final[tuple[str, ...]] = (
    "general_chat_model_settings",
    "api_idempotency_records",
    "api_sessions",
    "api_tokens",
    "assessment_assemblies",
    "assessment_forms",
    # Auth enrollment creation locks the binding before pinning its resource
    # version and slot identity into the immutable enrollment request.
    "codex_auth_bindings",
    "codex_auth_enrollments",
    "content_pack_activations",
    "content_pack_releases",
    "deliverables",
    "educational_quality_review_observations",
    "educational_quality_review_sessions",
    "execution_presets",
    "hwpx_application_builds",
    "hwpx_assessment_assembly_builds",
    "items",
    "operator_credentials",
    "operator_role_assignments",
    "operators",
    "pdf_document_review_upload_intents",
    "document_review_sets",
    "document_review_set_members",
    "usage_plans",
    # PostgreSQL requires UPDATE privilege for SELECT ... FOR UPDATE. Workflow
    # actions lock this row before checking the ETag and enqueueing a command.
    "workflow_instances",
)

# The exceptional authenticated local retirement command needs row locks and narrowly scoped state
# transitions in orchestrator/Workflow-runner tables otherwise owned by their service processes.
# Keep these column grants separate from table-wide UPDATE so the API role cannot rewrite identity,
# provenance, lease ownership, command payload, or append-only event history.
UPDATE_COLUMN_PRIVILEGES: Final[tuple[UpdateColumnPrivilege, ...]] = (
    # PostgreSQL requires UPDATE privilege for FOR UPDATE. The singleton key is
    # CHECK-constrained to 'chat': this permits locking, not changing ownership,
    # heartbeat, reservation, claim or conversation state.
    ("general_chat_capacity", ("slot_key",)),
    (
        "item_db_similarity_searches",
        ("pinned_query", "children_json", "state", "device", "error_code", "updated_at"),
    ),
    ("item_variation_lists", ("version", "last_change_key_sha256", "input_json", "updated_at")),
    ("item_variation_runs", ("merge_job_id", "merge_error_code")),
    (
        "item_variation_run_children",
        (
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
    ),
    ("jobs", ("completed_at", "status", "updated_at")),
    ("worker_leases", ("release_reason", "released_at", "state")),
    ("workflow_commands", ("processed_at", "state")),
)

# Discovery reads identity/source classification and lexical keys only. In
# particular, do not give this adapter origin author/rights metadata or DML.
SELECT_COLUMN_PRIVILEGES: Final[tuple[ColumnPrivilege, ...]] = (
    # Public slot occupancy is shared control metadata, not private conversation
    # content. Keep the claim token and all chat DML/transcript tables inaccessible.
    (
        "general_chat_capacity",
        (
            "slot_key",
            "worker_slot_id",
            "runtime_id",
            "heartbeat_at",
            "active_turn_id",
            "expires_at",
        ),
    ),
    (
        "item_origin_profiles",
        ("item_id", "item_revision_id", "item_manifest_sha256", "source_domain"),
    ),
    ("knowledge_node_terms", ("graph_snapshot_revision_id", "node_id", "term")),
)

COLUMN_PRIVILEGES: Final[
    tuple[tuple[Literal["SELECT", "UPDATE"], tuple[ColumnPrivilege, ...]], ...]
] = (("SELECT", SELECT_COLUMN_PRIVILEGES), ("UPDATE", UPDATE_COLUMN_PRIVILEGES))

TABLE_PRIVILEGES: Final[tuple[tuple[TablePrivilege, tuple[str, ...]], ...]] = (
    ("SELECT", READ_TABLES),
    ("INSERT", INSERT_TABLES),
    ("UPDATE", UPDATE_TABLES),
)

_REQUIRED_PRIVILEGES_JSON: Final[str] = json.dumps(
    [
        {"table_name": table_name, "privilege": privilege}
        for privilege, table_names in TABLE_PRIVILEGES
        for table_name in table_names
    ],
    separators=(",", ":"),
    sort_keys=True,
)

_REQUIRED_COLUMNS_JSON: Final[str] = json.dumps(
    [
        {"table_name": table_name, "column_name": column_name, "privilege": privilege}
        for privilege, tables in COLUMN_PRIVILEGES
        for table_name, column_names in tables
        for column_name in column_names
    ],
    separators=(",", ":"),
    sort_keys=True,
)


def runtime_table_privileges_ready(connection: Connection) -> bool:
    """Return whether the connected role has every required runtime grant.

    Column-scoped reads/retirement updates are checked positively and exactly
    across each scoped table, and must remain narrower than table-wide grants. Other
    prohibited grants remain enforced by the reconciliation script.
    """

    value = connection.scalar(
        text(
            "WITH required_columns AS ("
            "SELECT * FROM jsonb_to_recordset(CAST(:columns AS jsonb)) "
            "AS required(table_name text, column_name text, privilege text)), "
            "scoped_tables AS (SELECT DISTINCT table_name, privilege FROM required_columns) "
            "SELECT "
            "COALESCE((SELECT bool_and(has_table_privilege("
            "current_user, format('app.%I', required.table_name), required.privilege"
            ")) FROM jsonb_to_recordset(CAST(:requirements AS jsonb)) "
            "AS required(table_name text, privilege text)), false) "
            "AND COALESCE((SELECT bool_and(has_column_privilege("
            "current_user, format('app.%I', required.table_name), "
            "required.column_name, required.privilege"
            ")) FROM required_columns AS required), false) "
            "AND COALESCE((SELECT bool_and(has_column_privilege("
            "current_user, relation.oid, attribute.attname, scoped.privilege) = EXISTS ("
            "SELECT 1 FROM required_columns AS required "
            "WHERE required.table_name = scoped.table_name "
            "AND required.column_name = attribute.attname "
            "AND required.privilege = scoped.privilege"
            ")) FROM scoped_tables AS scoped "
            "JOIN pg_catalog.pg_namespace AS namespace ON namespace.nspname = 'app' "
            "JOIN pg_catalog.pg_class AS relation ON relation.relnamespace = namespace.oid "
            "AND relation.relname = scoped.table_name "
            "JOIN pg_catalog.pg_attribute AS attribute ON attribute.attrelid = relation.oid "
            "AND attribute.attnum > 0 AND NOT attribute.attisdropped), false) "
            "AND NOT COALESCE((SELECT bool_or(has_table_privilege("
            "current_user, format('app.%I', scoped.table_name), scoped.privilege"
            ")) FROM scoped_tables AS scoped), false)"
        ),
        {
            "requirements": _REQUIRED_PRIVILEGES_JSON,
            "columns": _REQUIRED_COLUMNS_JSON,
        },
    )
    return value is True
