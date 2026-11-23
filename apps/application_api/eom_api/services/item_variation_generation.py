"""Admit variation orders and feed the existing Workflow owner from a fenced queue."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from eom_api_contracts.item_variation_execution import (
    ItemVariationRegistration,
    ItemVariationRunControls,
    ItemVariationRunInput,
    ItemVariationRunView,
)
from eom_catalog_contracts import (
    IntegratedScienceCurriculumContractError,
    resolve_integrated_science_curriculum_scope,
)
from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_contracts.registered_item_variation_source import RegisteredVariationSelectionQuery
from eom_content_pack import ContentPackError
from eom_identity_service.service import OperatorService
from eom_operator_identity import ActorContext, ActorSource, ActorType, OperatorStatus
from eom_operator_identity.errors import IdentityError
from eom_workflow.control_plane import RegisteredVariationPlanInput
from eom_workflow_runner.errors import WorkflowError

from eom_api.errors import ApiError
from eom_api.services.catalog_application_client import (
    CatalogApplicationClient,
    CatalogApplicationClientError,
)
from eom_api.services.command_adapter import CommandAdapter
from eom_api.services.item_variation_documents import ItemVariationDocuments
from eom_api.services.item_variation_generation_request import (
    registered_variation_request,
    variation_occurrence,
)
from eom_api.services.item_variation_lists import ItemVariationLists
from eom_api.services.item_variation_runs import ItemVariationRuns, VariationClaim
from eom_api.services.query_adapter import QueryAdapter

_LOG = logging.getLogger(__name__)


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
        enabled: bool,
    ) -> None:
        self.runs, self.lists, self.operators = runs, lists, operators
        self.catalog, self.commands, self.queries = catalog, commands, queries
        self.documents = documents
        self.enabled = enabled

    def start(
        self, actor: ActorContext, *, key: str, list_id: str, value: ItemVariationRunInput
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
        if value.curriculum_fallback_key is not None:
            try:
                resolve_integrated_science_curriculum_scope(value.curriculum_fallback_key)
            except IntegratedScienceCurriculumContractError as exc:
                raise ApiError(
                    422,
                    "VARIATION_CURRICULUM_REQUIRED",
                    "Invalid curriculum unit",
                    "Choose a unit from the curriculum outline.",
                ) from exc
        # Pack admission is unit-independent. This provisional brief resolves no evidence and
        # is never executed, persisted, or used in lieu of an original's curriculum selection.
        provisional = registered_variation_request(
            level=saved.input.variation_level, unit_key="eom.is.large.1"
        )
        expected = self.commands.pin_registered_variation_release(provisional)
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
            ),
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
            if (isinstance(error, ApiError) and error.status < 500) or code.endswith("INVALID"):
                self.runs.record_admission_refusal(claim, error_code=code)
            # A lost answer/disconnect may have followed commit. Reclaim the same operation key.
        except (ContentPackError, WorkflowError) as error:
            self.runs.record_admission_refusal(claim, error_code=str(error.code))

    def _start_workflow(self, claim: VariationClaim) -> None:
        spec, controls = claim.admission, claim.controls
        target = OriginItemRevisionPointer(
            item_id=spec.target.item_id,
            item_revision_id=spec.target.item_revision_id,
            item_manifest_sha256=spec.target.item_manifest_sha256,
        )
        accepted = self.commands.observe_accepted_registered_variation(
            idempotency_key=spec.admission_key,
            operator_id=claim.operator_id,
            level=spec.variation_level,
            target=target,
            expected=controls.expected_resolution,
        )
        if accepted is not None:
            self.runs.record_admission(claim, workflow_id=accepted)
            return
        operator = self.operators.inspect_operator(claim.operator_id)
        if operator.status is not OperatorStatus.ACTIVE or operator.must_change_password:
            self.runs.record_admission_refusal(claim, error_code="VARIATION_OPERATOR_INELIGIBLE")
            return
        original = self.catalog.select_registered_variation_source(
            RegisteredVariationSelectionQuery(
                actor_id=claim.operator_id,
                target=target,
            )
        )
        if original.source is None:
            if original.error_code != "VARIATION_SOURCE_UNAVAILABLE":
                self.runs.record_admission_refusal(
                    claim, error_code=original.error_code or "VARIATION_SOURCE_INVALID"
                )
            return
        unit = original.curriculum_unit_key or controls.input.curriculum_fallback_key
        if unit is None:
            self.runs.record_admission_refusal(claim, error_code="VARIATION_CURRICULUM_REQUIRED")
            return
        request = registered_variation_request(
            level=spec.variation_level,
            unit_key=unit,
            expected=controls.expected_resolution,
            occurrence=variation_occurrence(spec.run_id, spec.ordinal),
        )
        actor = ActorContext(
            actor_type=ActorType.OPERATOR,
            operator_id=claim.operator_id,
            session_id=controls.session_id,
            request_id=controls.request_id,
            authentication_time=controls.authenticated_at,
            permissions=frozenset(operator.effective_permissions),
            source=ActorSource.APPLICATION_API,
        )
        _, workflow_id, _ = self.commands.start_registered_item_variation(
            request,
            actor,
            idempotency_key=spec.admission_key,
            variation=RegisteredVariationPlanInput(
                actor_id=claim.operator_id,
                level=spec.variation_level,
                source=original.source,
            ),
        )
        self.runs.record_admission(claim, workflow_id=workflow_id)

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
