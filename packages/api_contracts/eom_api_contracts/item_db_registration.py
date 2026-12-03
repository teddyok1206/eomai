"""DB-specific registration views; source category is independent of approval."""

from typing import Literal, Self

from eom_catalog_contracts.material_item_lineage import MaterialImportedItemMetadata
from eom_catalog_contracts.material_native_files import MaterialImportedNativeItemMetadata
from eom_catalog_contracts.validation import validate_contract
from pydantic import Field, model_validator

from eom_api_contracts.common import ApiModel
from eom_api_contracts.external_item_db import ExternalItemDbEntryView
from eom_api_contracts.item_bank import ProductionItemCandidateViewContract

ApprovalState = Literal[
    "UNREGISTERED", "DRAFT", "IN_REVIEW", "APPROVED", "REJECTED", "SUPERSEDED", "RETIRED"
]


class ItemDbRegistrationView(ApiModel):
    item_id: str = Field(pattern=r"^item_[0-9a-f]{32}$")
    item_revision_id: str = Field(pattern=r"^itemrev_[0-9a-f]{32}$")
    item_manifest_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    approval_state: Literal["DRAFT", "IN_REVIEW", "APPROVED", "REJECTED", "SUPERSEDED", "RETIRED"]
    difficulty_band: str | None = Field(default=None, max_length=64)
    item_type_key: str = Field(min_length=1, max_length=128)


class CreativeItemDbEntryView(ApiModel):
    source: ExternalItemDbEntryView
    registration: ItemDbRegistrationView | None


class AiItemDbEntryView(ApiModel):
    registration: ItemDbRegistrationView
    title: str = Field(min_length=1, max_length=512)


class MaterialItemDbEntryView(ApiModel):
    schema_version: Literal["material-item-db-entry/1.0"] = "material-item-db-entry/1.0"
    metadata: MaterialImportedItemMetadata
    material_title: str = Field(min_length=1, max_length=200)
    registration: ItemDbRegistrationView

    @model_validator(mode="after")
    def declared_entry(self) -> "MaterialItemDbEntryView":
        validate_contract("material-learning-db-entry-v1", self.model_dump(mode="json"))
        return self


class MaterialNativeItemDbEntryView(ApiModel):
    schema_version: Literal["material-item-db-entry/2.0"] = "material-item-db-entry/2.0"
    metadata: MaterialImportedNativeItemMetadata
    material_title: str = Field(min_length=1, max_length=200)
    registration: ItemDbRegistrationView

    @model_validator(mode="after")
    def declared_entry(self) -> "MaterialNativeItemDbEntryView":
        validate_contract("material-learning-db-entry-v2", self.model_dump(mode="json"))
        return self


class MaterialExternalAiItemDbEntryView(ApiModel):
    schema_version: Literal["material-item-db-entry/3.0"] = "material-item-db-entry/3.0"
    metadata: MaterialImportedNativeItemMetadata
    material_title: str = Field(min_length=1, max_length=200)
    registration: ItemDbRegistrationView
    assigned_number: str = Field(pattern=r"^[0-9]{5}$")

    @model_validator(mode="after")
    def declared_entry(self) -> Self:
        validate_contract("material-learning-db-entry-v3", self.model_dump(mode="json"))
        return self


type MaterialDbEntryView = (
    MaterialItemDbEntryView | MaterialNativeItemDbEntryView | MaterialExternalAiItemDbEntryView
)


class PastExamOriginalUnitView(ApiModel):
    source_revision_id: str = Field(pattern=r"^extitemrev_[0-9a-f]{32}$")
    observation_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    major_unit: str = Field(min_length=1, max_length=255)
    middle_unit: str = Field(min_length=1, max_length=255)
    reviewed: bool


class PastExamItemDbEntryView(ApiModel):
    """DB-only unit preference; the production candidate's Graph is unchanged."""

    schema_version: Literal["past-exam-item-db-entry/1.0"] = "past-exam-item-db-entry/1.0"
    candidate: ProductionItemCandidateViewContract
    original_unit: PastExamOriginalUnitView | None
    operating_revision: ItemDbRegistrationView | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def has_exam_occurrence(self) -> Self:
        if self.candidate.source_class != "PAST_EXAM":
            raise ValueError("past exam DB entry has no examination occurrence")
        operating = self.operating_revision
        if operating is not None and (
            operating.item_id != self.candidate.item_id
            or operating.item_revision_id == self.candidate.item_revision_id
            or operating.approval_state != "APPROVED"
            or self.candidate.item_revision_state != "SUPERSEDED"
        ):
            raise ValueError("operating revision and Graph evidence differ")
        return self
