from __future__ import annotations

from logging.config import fileConfig

import eom_api.educational_quality_models
import eom_api.item_db_similarity_models
import eom_api.pdf_document_review_models  # noqa: F401
import eom_catalog_service.content_delivery_models
import eom_catalog_service.content_planning_models
import eom_catalog_service.content_print_models
import eom_catalog_service.curated_document_assembly_models
import eom_catalog_service.curated_document_slot_models
import eom_catalog_service.embedding_registry_models
import eom_catalog_service.external_item_models
import eom_catalog_service.item_origin_models
import eom_catalog_service.kakao_archive_models
import eom_catalog_service.kakao_capability_models
import eom_catalog_service.kakao_collection_attempt_models
import eom_catalog_service.kakao_collection_browser_models
import eom_catalog_service.kakao_collection_models
import eom_catalog_service.kakao_concept_models
import eom_catalog_service.kakao_export_models
import eom_catalog_service.kakao_manual_models
import eom_catalog_service.kakao_packet_models
import eom_catalog_service.kakao_periodic_models
import eom_catalog_service.kakao_question_composition_models
import eom_catalog_service.kakao_question_models
import eom_catalog_service.kakao_report_batch_models
import eom_catalog_service.kakao_room_intake_models
import eom_catalog_service.kakao_room_models
import eom_catalog_service.kakao_roster_run_models
import eom_catalog_service.kakao_source_models
import eom_catalog_service.kakao_student_models
import eom_catalog_service.kakao_study_models
import eom_catalog_service.knowledge_analysis_batch_models
import eom_catalog_service.knowledge_graph_models
import eom_catalog_service.legacy_assessment_models
import eom_catalog_service.legacy_item_extraction_batch_models
import eom_catalog_service.legacy_item_learning_models
import eom_catalog_service.legacy_usage_models
import eom_catalog_service.material_learning_models
import eom_catalog_service.models
import eom_catalog_service.pdf_learning_completion_models  # noqa: F401
import eom_hwpx_manager.curated_build_models
import eom_hwpx_manager.models  # noqa: F401
import eom_identity_service.local_indexing_service_models
import eom_identity_service.models  # noqa: F401
import eom_orchestrator.control_models
import eom_orchestrator.general_chat_model_settings_store
import eom_orchestrator.general_chat_models
import eom_orchestrator.knowledge_analysis_models  # noqa: F401
import eom_workflow_runner.models  # noqa: F401
from alembic import context
from eom_orchestrator.models import Base
from eom_orchestrator.settings import database_url
from sqlalchemy import engine_from_config, pool

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", database_url().replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
