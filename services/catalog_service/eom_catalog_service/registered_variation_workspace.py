"""Read exact Registry inputs for an authorized authoring/review workspace."""

import json
from collections.abc import Iterator

from eom_catalog_contracts.registered_item_variation_source import RegisteredItemVariationSource
from eom_item_registry import RegistryError
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.registered_variation_materials import (
    RegisteredVariationImage,
    RegisteredVariationWorkspaceInputs,
)
from eom_workflow.control_plane import ResolvedExecutionPlanV43
from eom_workflow.item_production_settings import (
    SETTINGS_DEFINITION_KEY,
    ItemProductionSettingsWork,
)
from eom_workflow_runner.models import WorkflowInstanceRecord
from jsonschema.exceptions import ValidationError as SchemaError
from sqlalchemy.orm import Session

from eom_catalog_service.item_content_contract import read_item_content
from eom_catalog_service.pinned_artifact_resolution import resolve_pinned_artifact_member
from eom_catalog_service.registered_variation_selection import (
    VariationOperatorIneligible,
    require_registered_variation_operator,
)
from eom_catalog_service.registry_service import RegistryService


class CatalogRegisteredVariationWorkspaceReader:
    def __init__(self, registry: RegistryService) -> None:
        self.registry = registry

    def _content(
        self, session: Session, original: RegisteredItemVariationSource, maximum_bytes: int
    ) -> bytes:
        self.registry.require_registered_variation_pointers(session, original)
        content = original.content
        member = resolve_pinned_artifact_member(
            session,
            self.registry.settings,
            artifact_id=content.artifact_id,
            artifact_revision_id=content.artifact_revision_id,
            member_path=content.member_path,
            expected_primary_file=content.member_path,
            sha256=content.sha256,
            schema_ref=content.schema_ref,
            media_type=content.media_type,
            expected_artifact_types=("assessment-item-content",),
            max_bytes=min(maximum_bytes, 2 * 1024 * 1024),
        )
        return member.payload

    def authorize_settings(
        self, session: Session, *, workflow_id: str, work: ItemProductionSettingsWork
    ) -> None:
        workflow = session.get(WorkflowInstanceRecord, workflow_id)
        if (
            workflow is None
            or workflow.definition_key != SETTINGS_DEFINITION_KEY
            or workflow.created_actor_type != "human"
            or workflow.created_actor_id != work.operator_id
            or workflow.initial_request.get("item_production_settings")
            != work.model_dump(mode="json")
        ):
            raise ControlPlaneError(
                "CONTROL_ITEM_SETTINGS_OWNER_MISMATCH", "settings work binding differs"
            )
        try:
            require_registered_variation_operator(session, work.operator_id)
        except VariationOperatorIneligible:
            raise ControlPlaneError(
                "CONTROL_VARIATION_OPERATOR_INELIGIBLE", "variation operator access changed"
            ) from None

    def iter_settings_originals(
        self,
        session: Session,
        *,
        work: ItemProductionSettingsWork,
        maximum_bytes: int,
    ) -> Iterator[tuple[int, bytes]]:
        for ordinal, source in enumerate(work.sources, 1):
            if source is not None:
                try:
                    payload = self._content(session, source.original, maximum_bytes)
                    read_item_content(source.original.content.schema_ref, json.loads(payload))
                except (OSError, RegistryError, TypeError, ValueError, SchemaError):
                    raise ControlPlaneError(
                        "CONTROL_VARIATION_SOURCE_INVALID", "settings original does not resolve"
                    ) from None
                maximum_bytes -= len(payload)
                yield ordinal, payload

    def read(
        self, session: Session, *, plan: ResolvedExecutionPlanV43, maximum_bytes: int
    ) -> RegisteredVariationWorkspaceInputs:
        workflow = session.get(WorkflowInstanceRecord, plan.workflow_id)
        original = plan.registered_variation
        if (
            workflow is None
            or workflow.created_actor_type != "human"
            or workflow.created_actor_id != original.actor_id
            or workflow.runtime_context.get("execution_plan")
            != {
                "plan_id": plan.plan_id,
                "plan_sha256": plan.plan_sha256,
                "preset_id": plan.preset_id,
                "preset_revision_id": plan.preset_revision_id,
            }
        ):
            raise ControlPlaneError(
                "CONTROL_VARIATION_WORKFLOW_MISMATCH", "variation workflow ownership differs"
            )
        try:
            require_registered_variation_operator(session, original.actor_id)
            content = original.source.content
            primary = self._content(session, original.source, maximum_bytes)
            item = read_item_content(content.schema_ref, json.loads(primary))
            remaining = maximum_bytes - len(primary)
            images = []
            for index, pointer in self.registry.registered_variation_stimuli(
                session, original.source, item
            ):
                payload = self.registry.read_registered_variation_stimulus(
                    session, pointer, maximum_bytes=remaining
                )
                remaining -= len(payload)
                images.append(RegisteredVariationImage(index, pointer.media_type, payload))
            require_registered_variation_operator(session, original.actor_id)
            return RegisteredVariationWorkspaceInputs(primary, tuple(images))
        except VariationOperatorIneligible:
            raise ControlPlaneError(
                "CONTROL_VARIATION_OPERATOR_INELIGIBLE", "variation operator access changed"
            ) from None
        except (OSError, RegistryError, TypeError, ValueError, SchemaError):
            raise ControlPlaneError(
                "CONTROL_VARIATION_SOURCE_INVALID", "registered original does not resolve"
            ) from None
