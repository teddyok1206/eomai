"""Read exact Registry inputs for an authorized authoring/review workspace."""

import json

from eom_item_registry import RegistryError
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.registered_variation_materials import (
    RegisteredVariationImage,
    RegisteredVariationWorkspaceInputs,
)
from eom_workflow.control_plane import ResolvedExecutionPlanV43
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
            self.registry.require_registered_variation_pointers(session, original.source)
            content = original.source.content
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
            item = read_item_content(content.schema_ref, json.loads(member.payload))
            remaining = maximum_bytes - len(member.payload)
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
            return RegisteredVariationWorkspaceInputs(member.payload, tuple(images))
        except VariationOperatorIneligible:
            raise ControlPlaneError(
                "CONTROL_VARIATION_OPERATOR_INELIGIBLE", "variation operator access changed"
            ) from None
        except (OSError, RegistryError, TypeError, ValueError, SchemaError):
            raise ControlPlaneError(
                "CONTROL_VARIATION_SOURCE_INVALID", "registered original does not resolve"
            ) from None
