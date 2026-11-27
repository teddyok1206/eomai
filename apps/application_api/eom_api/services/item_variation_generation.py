"""Admit variation orders and feed the existing Workflow owner from a fenced queue."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from eom_api_contracts.item_variation_execution import (
    DirectItemProductionRunInput,
    ItemProductionAdmission,
    ItemProductionPreparationRef,
    ItemProductionRunInput,
    ItemVariationRegistration,
    ItemVariationRunControls,
    ItemVariationRunInput,
    ItemVariationRunView,
    SupportedItemProductionRun,
)
from eom_api_contracts.item_variation_lists import ItemProductionListInput
from eom_api_contracts.workflows import WorkflowStartRequest
from eom_catalog_contracts import (
    IntegratedScienceCurriculumContractError,
)
from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_contracts.registered_item_variation_source import RegisteredVariationSelectionQuery
from eom_content_pack import ContentPackError
from eom_identity_service.service import OperatorService
from eom_operator_identity import (
    ActorContext,
    ActorSource,
    ActorType,
    OperatorStatus,
    PermissionKey,
)
from eom_operator_identity.errors import IdentityError
from eom_orchestrator.database import recoverable_database_error_code
from eom_workflow.control_plane import RegisteredVariationPlanInput
from eom_workflow_runner.errors import WorkflowError
from sqlalchemy.exc import SQLAlchemyError

from eom_api.errors import ApiError
from eom_api.services.catalog_application_client import (
    CatalogApplicationClient,
    CatalogApplicationClientError,
)
from eom_api.services.command_adapter import CommandAdapter
from eom_api.services.item_production_preparation import ItemProductionPreparation
from eom_api.services.item_variation_documents import ItemVariationDocuments
from eom_api.services.item_variation_generation_request import (
    configured_item_production_request,
    registered_variation_request,
    variation_occurrence,
)
from eom_api.services.item_variation_lists import ItemVariationLists
from eom_api.services.item_variation_runs import ItemVariationRuns, VariationClaim
from eom_api.services.query_adapter import QueryAdapter

_LOG = logging.getLogger(__name__)
_RETRYABLE_CATALOG_ERRORS = frozenset(
    {
        "CATALOG_APPLICATION_UNAVAILABLE",
        "KNOWLEDGE_RETRIEVAL_ARTIFACT_COMMIT_FAILED",
        "VARIATION_SOURCE_UNAVAILABLE",
    }
)


class ItemVariationGeneration:
    def __init__(
        self,
        *,
        runs: ItemVariationRuns,
        lists: ItemVariationLists,
        operators: OperatorService,
        catalog: CatalogApplicationClient,
        commands: CommandAdapter,
        queries: QueryAdapter,
        documents: ItemVariationDocuments,
        preparation: ItemProductionPreparation,
        enabled: bool,
    ) -> None:
        self.runs, self.lists, self.operators = runs, lists, operators
        self.catalog, self.commands, self.queries = catalog, commands, queries
        self.documents = documents
        self.preparation = preparation
        self.enabled = enabled

    def start(
        self, actor: ActorContext, *, key: str, list_id: str, value: SupportedItemProductionRun
    ) -> ItemVariationRunView:
        existing = self.runs.replay(actor.actor_id, key, list_id, value)
        if existing is not None:
            return self.read(actor.actor_id, existing)
        if not self.enabled:
            raise ApiError(
                503,
                "ITEM_VARIATION_RUN_DISABLED",
                "Variation run unavailable",
                "The installed runtime has not enabled multi-item generation.",
            )
        if actor.actor_type is not ActorType.OPERATOR or actor.session_id is None:
            raise ApiError(
                403,
                "VARIATION_OPERATOR_INELIGIBLE",
                "Variation operator not eligible",
                "A Studio operator is required to start this run.",
            )
        saved = self.lists.get(actor.actor_id, list_id)
        if saved.version != value.list_version:
            raise ApiError(
                412,
                "ITEM_VARIATION_LIST_VERSION_STALE",
                "List has changed",
                "Open the saved list again before starting.",
            )
        if not isinstance(
            value, (ItemProductionRunInput, DirectItemProductionRunInput)
        ) or not isinstance(saved.input, ItemProductionListInput):
            raise ApiError(
                422,
                "ITEM_PRODUCTION_SETTINGS_REQUIRED",
                "Settings required",
                "Set every Item's authoring options and save the list before starting.",
            )
        preparation: ItemProductionPreparationRef | None = None
        if isinstance(value, DirectItemProductionRunInput):
            settings = saved.input.direct_new_settings()
        else:
            prepared = self.preparation.observe(actor.actor_id, saved)
            preparation = prepared.reference
            settings = (
                prepared.view.settings
                if preparation is not None and prepared.view.state == "READY"
                else None
            )
        if settings is None or len(settings) != len(saved.input.entries):
            raise ApiError(
                409,
                "ITEM_PRODUCTION_SETTINGS_REQUIRED",
                "Settings required",
                "Save every new Item setting, or use the completed preparation for this list.",
            )
        graph = self.queries.integrated_science_graph_capability()
        if not graph.graph_grounding_available:
            raise ApiError(
                409,
                "CURRICULUM_GRAPH_UNAVAILABLE",
                "Curriculum unavailable",
                "The reviewed textbook Graph is not available.",
            )
        # Validate the entire order before reserving a single task. Release dependencies are
        # common to the mode; each child's actual editorial options remain in its own row.
        try:
            requests = tuple(
                configured_item_production_request(
                    mode=saved.input.mode, settings=setting, corpus_key=graph.corpus_key
                )
                for setting in settings
            )
        except IntegratedScienceCurriculumContractError as exc:
            raise ApiError(
                422,
                "VARIATION_CURRICULUM_REQUIRED",
                "Invalid curriculum unit",
                "Choose a unit from the curriculum outline.",
            ) from exc
        expected = self.commands.pin_item_production_release(requests[0])
        run_id = self.runs.enqueue(
            actor.actor_id,
            key,
            list_id,
            controls=ItemVariationRunControls(
                expected_resolution=expected,
                input=value,
                session_id=actor.session_id,
                request_id=actor.request_id,
                authenticated_at=actor.authentication_time,
                corpus_key=graph.corpus_key,
                preparation=preparation,
            ),
            prepared_settings=settings if isinstance(value, ItemProductionRunInput) else (),
        )
        return self.read(actor.actor_id, run_id)

    def read(self, owner: str, run_id: str) -> ItemVariationRunView:
        return self.documents.observe(owner, self.runs.get(owner, run_id))

    def latest(self, owner: str, list_id: str) -> ItemVariationRunView:
        return self.documents.observe(owner, self.runs.latest(owner, list_id))

    def _dispatch(self, claim: VariationClaim) -> None:
        try:
            self._start_workflow(claim)
        except IdentityError:
            self.runs.record_admission_refusal(claim, error_code="VARIATION_OPERATOR_INELIGIBLE")
        except (ApiError, CatalogApplicationClientError) as error:
            code = str(error.error_code if isinstance(error, ApiError) else error.code)
            if code in _RETRYABLE_CATALOG_ERRORS or (
                isinstance(error, ApiError) and error.status >= 500
            ):
                self.runs.record_admission_retry(claim, error_code=code)
            else:
                self.runs.record_admission_refusal(claim, error_code=code)
        except (ContentPackError, WorkflowError) as error:
            self.runs.record_admission_refusal(claim, error_code=str(error.code))
        except SQLAlchemyError as error:
            if (database_code := recoverable_database_error_code(error)) is not None:
                self.runs.record_admission_retry(claim, error_code=database_code)
            else:
                self.runs.record_admission_refusal(
                    claim, error_code="ITEM_PRODUCTION_ADMISSION_FAILED"
                )

    def _start_workflow(self, claim: VariationClaim) -> None:
        spec, controls = claim.admission, claim.controls
        occurrence = variation_occurrence(spec.run_id, spec.ordinal)
        request: WorkflowStartRequest | None = None
        if isinstance(spec, ItemProductionAdmission):
            if controls.corpus_key is None:
                raise ValueError("configured production has no pinned corpus")
            request = configured_item_production_request(
                mode=spec.mode,
                settings=spec.settings,
                corpus_key=controls.corpus_key,
                expected=controls.expected_resolution,
                occurrence=occurrence,
            )
            if spec.mode == "NEW":
                actor = self._actor(claim)
                _, workflow_id, _ = self.commands.start_workflow(
                    request, actor, idempotency_key=spec.admission_key
                )
                self.runs.record_admission(claim, workflow_id=workflow_id)
                return
            source, level = spec.source, spec.mode
            if source is None:
                raise ValueError("configured variation has no pinned original")
        else:
            source, level = spec.target, spec.variation_level
        target = OriginItemRevisionPointer(
            item_id=source.item_id,
            item_revision_id=source.item_revision_id,
            item_manifest_sha256=source.item_manifest_sha256,
        )
        accepted = self.commands.observe_accepted_registered_variation(
            idempotency_key=spec.admission_key,
            operator_id=claim.operator_id,
            level=level,
            target=target,
            expected=controls.expected_resolution,
        )
        if accepted is not None:
            self.runs.record_admission(claim, workflow_id=accepted)
            return
        actor = self._actor(claim)
        original = self.catalog.select_registered_variation_source(
            RegisteredVariationSelectionQuery(
                actor_id=claim.operator_id,
                target=target,
            )
        )
        if original.source is None:
            code = original.error_code or "VARIATION_SOURCE_INVALID"
            if code in _RETRYABLE_CATALOG_ERRORS:
                self.runs.record_admission_retry(claim, error_code=code)
            else:
                self.runs.record_admission_refusal(claim, error_code=code)
            return
        if request is None:
            if not isinstance(controls.input, ItemVariationRunInput):
                raise ValueError("legacy admission has configured run controls")
            unit = original.curriculum_unit_key or controls.input.curriculum_fallback_key
            if unit is None:
                self.runs.record_admission_refusal(
                    claim, error_code="VARIATION_CURRICULUM_REQUIRED"
                )
                return
            request = registered_variation_request(
                level=level,
                unit_key=unit,
                expected=controls.expected_resolution,
                occurrence=occurrence,
            )
        _, workflow_id, _ = self.commands.start_registered_item_variation(
            request,
            actor,
            idempotency_key=spec.admission_key,
            variation=RegisteredVariationPlanInput(
                actor_id=claim.operator_id,
                level=level,
                source=original.source,
            ),
        )
        self.runs.record_admission(claim, workflow_id=workflow_id)

    def _actor(self, claim: VariationClaim) -> ActorContext:
        operator = self.operators.inspect_operator(claim.operator_id)
        permissions = frozenset(operator.effective_permissions)
        if (
            operator.status is not OperatorStatus.ACTIVE
            or operator.must_change_password
            or not {
                PermissionKey.WORKFLOW_START,
                PermissionKey.ITEM_READ,
                PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE,
                PermissionKey.HWPX_BUILD_CREATE,
            }.issubset(permissions)
        ):
            raise ApiError(
                403,
                "VARIATION_OPERATOR_INELIGIBLE",
                "Operator not eligible",
                "The original operator no longer has access.",
            )
        return ActorContext(
            actor_type=ActorType.OPERATOR,
            operator_id=claim.operator_id,
            session_id=claim.controls.session_id,
            request_id=claim.controls.request_id,
            authentication_time=claim.controls.authenticated_at,
            permissions=permissions,
            source=ActorSource.APPLICATION_API,
        )

    def _observe(self) -> None:
        for workflow_id in self.runs.generating():
            view = self.queries.workflow(workflow_id)
            if view.item_registration is not None:
                item = view.item_registration
                self.runs.record_registration(
                    ItemVariationRegistration(
                        workflow_id=workflow_id,
                        item_id=item.item_id,
                        item_revision_id=item.item_revision_id,
                        item_manifest_sha256=item.manifest_sha256,
                    )
                )
            elif view.state in {"COMPLETED", "FAILED", "CANCELLED"}:
                self.runs.record_workflow_failure(
                    workflow_id, view.failure_code or "VARIATION_REGISTRATION_UNAVAILABLE"
                )

    async def tick(self) -> None:
        await asyncio.to_thread(self._observe)
        claims = await asyncio.to_thread(
            self.runs.reserve, datetime.now(UTC), lease=timedelta(minutes=10)
        )
        results = await asyncio.gather(
            *(asyncio.to_thread(self._dispatch, claim) for claim in claims),
            asyncio.to_thread(self.documents.request_available),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, Exception):
                _LOG.warning("variation dispatch did not settle (%s)", type(result).__name__)

    async def run_until(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.tick()
            except Exception as exc:
                _LOG.warning("variation coordinator tick unavailable (%s)", type(exc).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=3)
            except TimeoutError:
                continue
