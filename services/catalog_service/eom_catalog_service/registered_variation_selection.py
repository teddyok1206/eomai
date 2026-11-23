"""Resolve registered variation originals at the existing Registry boundary."""

import json

from eom_catalog_contracts import (
    IntegratedScienceCurriculumScope,
    validate_contract,
    validate_integrated_science_curriculum_scope,
)
from eom_catalog_contracts.registered_item_variation_source import (
    RegisteredVariationSelectionQuery,
    RegisteredVariationSelectionReply,
    VariationSourceError,
)
from eom_identifiers import canonical_json_bytes
from eom_identity_service.models import OperatorRecord
from eom_identity_service.repository import effective_permissions
from eom_item_registry import RegistryError
from eom_operator_identity import OperatorStatus, PermissionKey
from jsonschema.exceptions import ValidationError as SchemaError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from eom_catalog_service.models import ItemRevisionRecord
from eom_catalog_service.registry_service import RegistryService


class VariationOperatorIneligible(PermissionError):
    """The requesting operator no longer has access to this application use case."""


def require_registered_variation_operator(session: Session, operator_id: str) -> None:
    operator = session.get(OperatorRecord, operator_id, populate_existing=True)
    if (
        operator is None
        or operator.status != OperatorStatus.ACTIVE.value
        or operator.deleted_at is not None
        or operator.must_change_password
        or not {
            PermissionKey.ITEM_READ,
            PermissionKey.WORKFLOW_START,
            PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE,
        }.issubset(effective_permissions(session, operator_id))
    ):
        raise VariationOperatorIneligible("VARIATION_OPERATOR_INELIGIBLE")


def select_registered_variation_source(
    registry: RegistryService, query: RegisteredVariationSelectionQuery
) -> RegisteredVariationSelectionReply:
    with registry.sessions() as session:
        require_registered_variation_operator(session, query.actor_id)
        source = registry.resolve_registered_variation_source_in_session(session, query.target)
        revision = session.get(ItemRevisionRecord, source.target.item_revision_id)
        key = None
        if revision is not None and revision.metadata_json.get("curriculum_scope") is not None:
            try:
                scope = validate_integrated_science_curriculum_scope(
                    IntegratedScienceCurriculumScope.model_validate(
                        revision.metadata_json["curriculum_scope"]
                    )
                )
                key = scope.selected_unit_key
            except ValueError:
                # Unknown legacy units must be explicitly selected by the operator.
                pass
        require_registered_variation_operator(session, query.actor_id)
    return RegisteredVariationSelectionReply(source=source, curriculum_unit_key=key)


def _failure(code: VariationSourceError) -> RegisteredVariationSelectionReply:
    return RegisteredVariationSelectionReply(error_code=code)


def dispatch_registered_variation_selection(registry: RegistryService, raw: bytes) -> bytes:
    try:
        if not raw.endswith(b"\n") or len(raw) > 4096:
            raise ValueError("invalid source request frame")
        value = json.loads(raw)
        validate_contract("registered-item-variation-selection-v1", value)
        query = RegisteredVariationSelectionQuery.model_validate(value)
    except (ValueError, SchemaError):
        reply = _failure("VARIATION_REQUEST_INVALID")
    else:
        try:
            reply = select_registered_variation_source(registry, query)
        except VariationOperatorIneligible:
            reply = _failure("VARIATION_OPERATOR_INELIGIBLE")
        except (RegistryError, ValueError, SchemaError):
            reply = _failure("VARIATION_SOURCE_INVALID")
        except (OSError, SQLAlchemyError):
            reply = _failure("VARIATION_SOURCE_UNAVAILABLE")
    return canonical_json_bytes(reply.model_dump(mode="json")) + b"\n"
