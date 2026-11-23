"""Named, ordered authoring inputs; the labels are presentation only."""

import json
from importlib.resources import files
from typing import Annotated, Literal, Self

from jsonschema import Draft202012Validator
from pydantic import Field, StringConstraints, model_validator

from eom_api_contracts.common import ApiModel, UtcDatetime

_TEXT_PATTERN = r"^[^\x00-\x1f\x7f]+$"
VariationListId = Annotated[str, Field(pattern=r"^variationlist_[0-9a-f]{32}$")]
VariationLevel = Literal["LEVEL_1", "LEVEL_2"]
_VALIDATOR = Draft202012Validator(
    json.loads(
        files("eom_api_contracts")
        .joinpath("schemas", "item-variation-list-input-v1.schema.json")
        .read_text(encoding="utf-8")
    )
)


class ItemVariationTarget(ApiModel):
    item_id: str = Field(pattern=r"^item_[0-9a-f]{32}$")
    item_revision_id: str = Field(pattern=r"^itemrev_[0-9a-f]{32}$")
    item_manifest_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    label: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=512, pattern=_TEXT_PATTERN
        ),
    ]


class ItemVariationListInput(ApiModel):
    schema_version: Literal["item-variation-list-input/1.0"]
    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=120, pattern=_TEXT_PATTERN
        ),
    ]
    variation_level: VariationLevel
    targets: tuple[ItemVariationTarget, ...] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_ordered_targets(self) -> Self:
        if not _VALIDATOR.is_valid(self.model_dump(mode="json")):
            raise ValueError("invalid item variation list input")
        if len({target.item_id for target in self.targets}) != len(self.targets):
            raise ValueError("a source Item can appear only once in a variation list")
        return self


class ItemVariationListSummary(ApiModel):
    list_id: VariationListId
    title: str
    variation_level: VariationLevel
    target_count: int = Field(ge=1, le=50)
    version: int = Field(ge=1)
    updated_at: UtcDatetime


class ItemVariationListView(ApiModel):
    list_id: VariationListId
    version: int = Field(ge=1)
    updated_at: UtcDatetime
    input: ItemVariationListInput
