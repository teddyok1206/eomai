"""Exact Registry-origin material; this is not a Graph evidence or access grant."""

from typing import Literal, Self

from pydantic import Field, model_validator

from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_contracts.models import FrozenModel, Sha256
from eom_catalog_contracts.validation import validate_contract

VARIATION_SELECTION = "RESOLVE_REGISTERED_VARIATION_SOURCE"
VariationSourceError = Literal[
    "VARIATION_REQUEST_INVALID",
    "VARIATION_OPERATOR_INELIGIBLE",
    "VARIATION_SOURCE_INVALID",
    "VARIATION_SOURCE_UNAVAILABLE",
]


class RegisteredVariationContentPointer(FrozenModel):
    """Registry stores canonical content at the artifact root, not under Graph source/."""

    artifact_id: str = Field(pattern=r"^artifact_[0-9a-f]{32}$")
    artifact_revision_id: str = Field(pattern=r"^rev_[0-9a-f]{32}$")
    sha256: Sha256
    schema_ref: str = Field(min_length=1, max_length=256)
    media_type: Literal["application/json"] = "application/json"
    member_path: Literal["assessment-item-content.json"] = "assessment-item-content.json"


class RegisteredItemVariationSource(FrozenModel):
    schema_version: Literal["registered-item-variation-source/1.0"] = (
        "registered-item-variation-source/1.0"
    )
    target: OriginItemRevisionPointer
    content: RegisteredVariationContentPointer

    @model_validator(mode="after")
    def validate_wire(self) -> Self:
        validate_contract("registered-item-variation-source-v1", self.model_dump(mode="json"))
        return self


class RegisteredVariationSelectionQuery(FrozenModel):
    """Only the trusted application transport may provide the operator ID."""

    operation: Literal["RESOLVE_REGISTERED_VARIATION_SOURCE"] = VARIATION_SELECTION
    actor_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    target: OriginItemRevisionPointer

    @model_validator(mode="after")
    def validate_wire(self) -> Self:
        validate_contract("registered-item-variation-selection-v1", self.model_dump(mode="json"))
        return self


class RegisteredVariationSelectionReply(FrozenModel):
    operation: Literal["RESOLVE_REGISTERED_VARIATION_SOURCE"] = VARIATION_SELECTION
    source: RegisteredItemVariationSource | None = None
    curriculum_unit_key: str | None = None
    error_code: VariationSourceError | None = None

    @model_validator(mode="after")
    def validate_wire(self) -> Self:
        validate_contract("registered-item-variation-selection-v1", self.model_dump(mode="json"))
        return self
