"""Production composition root for the workflow runtime."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from eom_catalog_service.inference_transfer_catalog_adapter import (
    CatalogInferenceTransferSourceAdapter,
)
from eom_catalog_service.item_origin_models import AssessmentOccurrenceRevisionRecord
from eom_catalog_service.registered_variation_workspace import (
    CatalogRegisteredVariationWorkspaceReader,
)
from eom_catalog_service.settings import CatalogSettings
from eom_catalog_service.workflow_catalog import WorkflowCatalogService
from eom_orchestrator.auth_enrollment_processor import CodexAuthEnrollmentProcessor
from eom_orchestrator.control_command_processor import CodexControlCommandProcessor
from eom_orchestrator.database import build_engine, build_session_factory
from eom_orchestrator.orchestrator import Orchestrator
from eom_orchestrator.preset_model_validation_processor import PresetModelValidationProcessor
from eom_orchestrator.runtime_configuration import resolve_worker_configuration
from eom_orchestrator.settings import Settings
from sqlalchemy import Engine

from eom_workflow_runner.actor_authorization import CompositeWorkflowActorAuthorizer
from eom_workflow_runner.actor_authorization_adapters import (
    OperatorIdentityWorkflowActorAuthorizer,
    SqlAlchemyOperatorActorSource,
    StaticWorkflowActorAuthorizer,
)
from eom_workflow_runner.engine import PlatformRoleJobExecutor, WorkflowRunner
from eom_workflow_runner.inference_transfer_executor import PlatformInferenceTransferExecutor
from eom_workflow_runner.local_embedding_admission import LocalEmbeddingOwnerAdmission
from eom_workflow_runner.local_embedding_execution_port import LocalEmbeddingNativeExecutor
from eom_workflow_runner.private_chat_query_admission import PrivateChatQueryOwnerAdmission
from eom_workflow_runner.private_chat_query_execution_port import PrivateChatQueryNativeExecutor
from eom_workflow_runner.readiness import WorkflowRuntimeReadiness
from eom_workflow_runner.reference_query_admission import ReferenceQueryOwnerAdmission
from eom_workflow_runner.reference_query_execution_port import ReferenceQueryNativeExecutor
from eom_workflow_runner.settings import WorkflowSettings
from eom_workflow_runner.similarity_role_catalog_client import (
    CatalogSocketSimilarityRoleContextProvider,
)
from eom_workflow_runner.similarity_role_context import SimilarityRoleContextProvider

# The narrow runner must resolve the legacy bundle/Graph occurrence FK without
# depending on an API process having imported Catalog's origin application first.
_RUNTIME_MODEL_TABLES = (AssessmentOccurrenceRevisionRecord.__table__,)


@dataclass(frozen=True)
class WorkflowRuntime:
    engine: Engine
    runner: WorkflowRunner
    catalog: WorkflowCatalogService
    readiness: WorkflowRuntimeReadiness
    workflow_settings: WorkflowSettings
    platform_settings: Settings


def build_workflow_runtime(
    *,
    engine: Engine | None = None,
    workflow_settings: WorkflowSettings | None = None,
    platform_settings: Settings | None = None,
    catalog_settings: CatalogSettings | None = None,
    local_embedding_owner: LocalEmbeddingOwnerAdmission | None = None,
    local_embedding_executor: LocalEmbeddingNativeExecutor | None = None,
    reference_query_owner: ReferenceQueryOwnerAdmission | None = None,
    reference_query_executor: ReferenceQueryNativeExecutor | None = None,
    private_chat_query_owner: PrivateChatQueryOwnerAdmission | None = None,
    private_chat_query_executor: PrivateChatQueryNativeExecutor | None = None,
    similarity_context_provider: SimilarityRoleContextProvider | None = None,
) -> WorkflowRuntime:
    """Build the complete production runner graph without presentation-layer wiring."""
    if (local_embedding_owner is None) != (local_embedding_executor is None):
        raise ValueError("native owner and executor must be supplied together")
    if (reference_query_owner is None) != (reference_query_executor is None):
        raise ValueError("QUERY owner and executor must be supplied together")
    if (private_chat_query_owner is None) != (private_chat_query_executor is None):
        raise ValueError("private QUERY owner and executor must be supplied together")
    actual_engine = engine or build_engine()
    actual_workflow_settings = workflow_settings or WorkflowSettings.from_environment()
    actual_similarity_provider = similarity_context_provider
    if (
        actual_similarity_provider is None
        and actual_workflow_settings.similarity_read_mode == "ENABLED"
    ):
        actual_similarity_provider = CatalogSocketSimilarityRoleContextProvider()
    actual_platform_settings = platform_settings or Settings.from_environment()
    registry = resolve_worker_configuration(actual_platform_settings).registry
    available_roles = frozenset(slot.role for slot in registry.config.slots if slot.enabled)
    actual_catalog_settings = catalog_settings or CatalogSettings.from_environment()
    catalog = WorkflowCatalogService(actual_engine, actual_catalog_settings)
    orchestrator = Orchestrator(
        actual_engine,
        actual_platform_settings,
        registered_variation_reader=CatalogRegisteredVariationWorkspaceReader(catalog.registry),
    )
    executor = PlatformRoleJobExecutor(
        actual_engine,
        actual_workflow_settings,
        orchestrator,
        similarity_context_provider=actual_similarity_provider,
    )
    actor_authorizer = CompositeWorkflowActorAuthorizer(
        operator=OperatorIdentityWorkflowActorAuthorizer(
            SqlAlchemyOperatorActorSource(actual_engine)
        ),
        static=StaticWorkflowActorAuthorizer(actual_workflow_settings.load_actors()),
    )
    readiness = WorkflowRuntimeReadiness(
        workflow_settings=actual_workflow_settings,
        platform_settings=actual_platform_settings,
        catalog_settings=actual_catalog_settings,
        catalog_configured=True,
        actor_authorizer=actor_authorizer,
        runner_user="eom-workflow-runner",
    )
    runner_id = f"runner-{uuid4().hex}"
    control_sessions = build_session_factory(actual_engine)
    enrollment_processor = CodexAuthEnrollmentProcessor(
        control_sessions,
        capability_policy_path=actual_platform_settings.codex_capability_policy,
        runner_id=runner_id,
        settings=actual_platform_settings,
    )
    control_processor = CodexControlCommandProcessor(
        control_sessions,
        capability_policy_path=actual_platform_settings.codex_capability_policy,
        runner_id=runner_id,
        enrollment_processor=enrollment_processor,
    )
    runner = WorkflowRunner(
        actual_engine,
        actual_workflow_settings,
        executor,
        catalog=catalog,
        actor_authorizer=actor_authorizer,
        readiness=readiness,
        available_roles=available_roles,
        control_processor=control_processor,
        preset_validator=PresetModelValidationProcessor(actual_engine, actual_platform_settings),
        capacity_reconciler=orchestrator.capacity,
        inference_transfer_executor=PlatformInferenceTransferExecutor(
            orchestrator=orchestrator,
            source=CatalogInferenceTransferSourceAdapter(actual_engine, actual_catalog_settings),
            actor_authorizer=actor_authorizer,
        ),
        runner_id=runner_id,
        local_embedding_owner=local_embedding_owner,
        local_embedding_executor=local_embedding_executor,
        reference_query_owner=reference_query_owner,
        reference_query_executor=reference_query_executor,
        private_chat_query_owner=private_chat_query_owner,
        private_chat_query_executor=private_chat_query_executor,
    )
    return WorkflowRuntime(
        engine=actual_engine,
        runner=runner,
        catalog=catalog,
        readiness=readiness,
        workflow_settings=actual_workflow_settings,
        platform_settings=actual_platform_settings,
    )
