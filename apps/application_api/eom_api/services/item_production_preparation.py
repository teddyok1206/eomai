"""Freeze and observe the settings-only Workflow for one saved list version."""

from dataclasses import dataclass
from typing import TypedDict

from eom_api_contracts.item_variation_execution import (
    ItemProductionPreparationRef,
    ItemProductionPreparationView,
)
from eom_api_contracts.item_variation_lists import ItemProductionListInput, ItemVariationListView
from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_contracts.registered_item_variation_source import RegisteredVariationSelectionQuery
from eom_identifiers import content_sha256
from eom_operator_identity import ActorContext, ActorType
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.database import build_session_factory
from eom_orchestrator.execution_resolver import resolve_item_production_settings_plan
from eom_orchestrator.models import ArtifactRevisionRecord, JobRecord
from eom_workflow.item_production_settings import (
    SETTINGS_DEFINITION_KEY,
    SETTINGS_RESULT_SCHEMA,
    SETTINGS_ROLE_PROTOCOL,
    ItemProductionSettingsSource,
    ItemProductionSettingsWork,
)
from eom_workflow.models import (
    ArtifactPointer,
    ExpectedWorkflowResolution,
    ItemProductionSettingsRoleResult,
    WorkflowRequest,
)
from eom_workflow.schemas import WorkflowSchemaError, validate_role_result
from eom_workflow_runner.models import WorkflowInstanceRecord, WorkflowStepRunRecord
from eom_workflow_runner.repository import (
    CommandType,
    admitted_workflow_definition,
    create_workflow_instance,
    enqueue_command,
)
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from eom_api.errors import ApiError
from eom_api.services.catalog_application_client import CatalogApplicationClient
from eom_api.services.command_adapter import CommandAdapter
from eom_api.services.item_variation_generation_request import item_production_release_probe
from eom_api.services.item_variation_lists import ItemVariationLists


@dataclass(frozen=True, slots=True)
class SettingsObservation:
    view: ItemProductionPreparationView
    reference: ItemProductionPreparationRef | None = None


class _PreparationIdentity(TypedDict):
    list_id: str
    list_version: int


class ItemProductionPreparation:
    def __init__(
        self,
        engine: Engine,
        *,
        lists: ItemVariationLists,
        catalog: CatalogApplicationClient,
        commands: CommandAdapter,
        enabled: bool,
    ) -> None:
        self.sessions = build_session_factory(engine)
        self.lists, self.catalog, self.commands = lists, catalog, commands
        self.enabled = enabled

    @staticmethod
    def _key(owner: str, saved: ItemVariationListView) -> str:
        return (
            "item-settings:"
            + content_sha256(
                {
                    "owner": owner,
                    "list": saved.list_id,
                    "version": saved.version,
                }
            )[7:]
        )

    @staticmethod
    def _find(session: Session, key: str) -> WorkflowInstanceRecord | None:
        return session.scalar(
            select(WorkflowInstanceRecord).where(
                WorkflowInstanceRecord.idempotency_key == key,
            )
        )

    def prepare(
        self, actor: ActorContext, *, list_id: str, list_version: int
    ) -> ItemProductionPreparationView:
        if not self.enabled:
            raise ApiError(503, "ITEM_VARIATION_RUN_DISABLED", "Unavailable", "Not activated.")
        if actor.actor_type is not ActorType.OPERATOR or actor.session_id is None:
            raise ApiError(403, "VARIATION_OPERATOR_INELIGIBLE", "Not eligible", "Login required.")
        saved = self.lists.get(actor.actor_id, list_id)
        if saved.version != list_version:
            raise ApiError(412, "ITEM_VARIATION_LIST_VERSION_STALE", "List changed", "Reopen list.")
        if not isinstance(saved.input, ItemProductionListInput):
            raise ApiError(
                422, "ITEM_PRODUCTION_SAVE_REQUIRED", "Save list", "Save the list again."
            )
        if saved.input.mode == "NEW" and saved.input.guidance is None:
            raise ApiError(
                422,
                "ITEM_PRODUCTION_GUIDANCE_REQUIRED",
                "Guidance required",
                "Enter a request for these items.",
            )
        observation = self.observe(actor.actor_id, saved)
        if observation.view.state != "NOT_STARTED":
            return observation.view
        work = self._work(actor.actor_id, saved, saved.input)
        release = self.commands.pin_item_production_release(
            item_production_release_probe(work.mode)
        )
        request = WorkflowRequest(
            request_name="ITEM_PRODUCTION_SETTINGS_REQUEST",
            image_mode="skip",
            item_production_settings=work,
        )
        with self.sessions.begin() as session:
            self.lists.require_same_version(session, actor.actor_id, saved)
            key = self._key(actor.actor_id, saved)
            current = self._find(session, key)
            if current is None:
                definition = admitted_workflow_definition(
                    session, definition_key=SETTINGS_DEFINITION_KEY, definition_version="1.0.0"
                )
                if definition is None:
                    raise ApiError(
                        503,
                        "ITEM_PRODUCTION_SETTINGS_UNAVAILABLE",
                        "Settings unavailable",
                        "The settings workflow is not installed.",
                    )
                workflow, created = create_workflow_instance(
                    session,
                    definition=definition,
                    request=request,
                    idempotency_key=key,
                    actor_type="human",
                    actor_id=actor.actor_id,
                )
                if created:
                    try:
                        plan = resolve_item_production_settings_plan(
                            session,
                            workflow_id=workflow.workflow_id,
                            definition_sha256=definition.definition_hash,
                            authoring=ExpectedWorkflowResolution.model_validate(
                                release.model_dump(mode="json")
                            ),
                        )
                    except ControlPlaneError as error:
                        raise ApiError(
                            503,
                            error.code,
                            "Settings unavailable",
                            "The authoring preset is not ready.",
                        ) from error
                    workflow.runtime_context = dict(workflow.runtime_context) | {
                        "execution_plan": {
                            "plan_id": plan.plan_id,
                            "plan_sha256": plan.plan_sha256,
                            "preset_id": plan.preset_id,
                            "preset_revision_id": plan.preset_revision_id,
                        }
                    }
                    enqueue_command(
                        session,
                        workflow_id=workflow.workflow_id,
                        command_type=CommandType.START_WORKFLOW,
                        payload={},
                        actor_type="human",
                        actor_id=actor.actor_id,
                        source="application_api",
                        idempotency_key=f"start:{workflow.workflow_id}",
                    )
        return self.observe(actor.actor_id, saved).view

    def _work(
        self, owner: str, saved: ItemVariationListView, value: ItemProductionListInput
    ) -> ItemProductionSettingsWork:
        sources: list[ItemProductionSettingsSource | None] = []
        for entry in value.entries:
            if entry.source is None:
                sources.append(None)
                continue
            target = OriginItemRevisionPointer(
                item_id=entry.source.item_id,
                item_revision_id=entry.source.item_revision_id,
                item_manifest_sha256=entry.source.item_manifest_sha256,
            )
            selected = self.catalog.select_registered_variation_source(
                RegisteredVariationSelectionQuery(actor_id=owner, target=target)
            )
            if selected.source is None or selected.source.target != target:
                raise ApiError(
                    409,
                    selected.error_code or "VARIATION_SOURCE_INVALID",
                    "Original unavailable",
                    "A pinned original could not be read.",
                )
            sources.append(
                ItemProductionSettingsSource(
                    original=selected.source,
                    curriculum_unit_key=selected.curriculum_unit_key,
                )
            )
        return ItemProductionSettingsWork(
            operator_id=owner,
            list_id=saved.list_id,
            list_version=saved.version,
            input_sha256=content_sha256(value),
            mode=value.mode,
            guidance=value.guidance,
            sources=tuple(sources),
        )

    def read(self, owner: str, list_id: str) -> ItemProductionPreparationView:
        return self.observe(owner, self.lists.get(owner, list_id)).view

    def observe(self, owner: str, saved: ItemVariationListView) -> SettingsObservation:
        base: _PreparationIdentity = {"list_id": saved.list_id, "list_version": saved.version}
        if not isinstance(saved.input, ItemProductionListInput):
            return SettingsObservation(ItemProductionPreparationView(**base, state="NOT_STARTED"))
        with self.sessions() as session:
            workflow = self._find(session, self._key(owner, saved))
            if workflow is None:
                return SettingsObservation(
                    ItemProductionPreparationView(**base, state="NOT_STARTED")
                )
            try:
                work = ItemProductionSettingsWork.model_validate(
                    workflow.initial_request.get("item_production_settings")
                )
                if (
                    workflow.definition_key != SETTINGS_DEFINITION_KEY
                    or workflow.role_schema_version != SETTINGS_ROLE_PROTOCOL
                    or workflow.created_actor_id != owner
                    or workflow.created_actor_type != "human"
                    or (work.operator_id, work.list_id, work.list_version, work.input_sha256)
                    != (owner, saved.list_id, saved.version, content_sha256(saved.input))
                ):
                    raise ValueError("settings Workflow binding differs")
                if workflow.state in {"FAILED", "CANCELLED"}:
                    step = session.scalar(
                        select(WorkflowStepRunRecord)
                        .where(
                            WorkflowStepRunRecord.workflow_id == workflow.workflow_id,
                            WorkflowStepRunRecord.step_key == "prepare",
                        )
                        .order_by(WorkflowStepRunRecord.attempt.desc())
                        .limit(1)
                    )
                    error = step.error_code if step is not None else None
                    return SettingsObservation(
                        ItemProductionPreparationView(
                            **base,
                            state="FAILED",
                            error_code=error or "ITEM_PRODUCTION_SETTINGS_FAILED",
                        )
                    )
                if workflow.state != "COMPLETED":
                    return SettingsObservation(
                        ItemProductionPreparationView(**base, state="PREPARING")
                    )
                result, receipt = self._result(session, workflow, work)
                return SettingsObservation(
                    ItemProductionPreparationView(
                        **base,
                        state="READY",
                        settings=result.output.settings,
                    ),
                    receipt,
                )
            except (ValueError, WorkflowSchemaError, TypeError):
                raise ApiError(
                    409,
                    "ITEM_PRODUCTION_SETTINGS_INVALID",
                    "Settings invalid",
                    "The completed result does not match this list.",
                ) from None

    @staticmethod
    def _result(
        session: Session,
        workflow: WorkflowInstanceRecord,
        work: ItemProductionSettingsWork,
    ) -> tuple[ItemProductionSettingsRoleResult, ItemProductionPreparationRef]:
        step = session.scalar(
            select(WorkflowStepRunRecord).where(
                WorkflowStepRunRecord.workflow_id == workflow.workflow_id,
                WorkflowStepRunRecord.step_key == "prepare",
                WorkflowStepRunRecord.state == "SUCCEEDED",
            )
        )
        if step is None or step.output_pointer_manifest is None:
            raise ValueError("settings output is absent")
        pointer = ArtifactPointer.model_validate(step.output_pointer_manifest)
        artifact = session.get(ArtifactRevisionRecord, pointer.revision_id)
        job = session.get(JobRecord, pointer.job_id)
        if (
            artifact is None
            or not artifact.approved
            or artifact.job_id != step.platform_job_id
            or artifact.job_id != pointer.job_id
            or artifact.logical_artifact_id != pointer.logical_artifact_id
            or artifact.content_hash != pointer.content_hash
            or pointer.result_schema != SETTINGS_RESULT_SCHEMA
            or content_sha256(artifact.result) != pointer.content_hash
            or job is None
            or job.status != "SUCCEEDED"
            or job.protocol_version != SETTINGS_ROLE_PROTOCOL
        ):
            raise ValueError("settings output pointer is stale")
        result = validate_role_result(artifact.result, "authoring", SETTINGS_RESULT_SCHEMA)
        if not isinstance(result, ItemProductionSettingsRoleResult) or (
            result.workflow_id,
            result.step_run_id,
            result.job_id,
        ) != (workflow.workflow_id, step.step_run_id, pointer.job_id):
            raise ValueError("settings output does not belong to its step")
        result.output.require_work(work)
        return result, ItemProductionPreparationRef(
            workflow_id=workflow.workflow_id,
            artifact_revision_id=pointer.revision_id,
            artifact_sha256=pointer.content_hash,
        )
