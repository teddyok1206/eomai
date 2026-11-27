"""Named, ordered authoring inputs; the labels are presentation only."""

import json
from importlib.resources import files
from typing import Annotated, Literal, Self

from eom_catalog_contracts import normalize_reviewed_authoring_guidance
from eom_workflow.item_production_settings import (
    ItemAuthoringSettings as ItemAuthoringSettings,
)
from eom_workflow.item_production_settings import (
    ItemProductionMode as ItemProductionMode,
)
from jsonschema import Draft202012Validator
from pydantic import Field, StringConstraints, TypeAdapter, field_validator, model_validator
from referencing import Registry, Resource

from eom_api_contracts.common import ApiModel, UtcDatetime

_TEXT_PATTERN = r"^[^\x00-\x1f\x7f]+$"
VariationListId = Annotated[str, Field(pattern=r"^variationlist_[0-9a-f]{32}$")]
VariationLevel = Literal["SHALLOW", "DEEP"]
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


class ItemProductionEntry(ApiModel):
    source: ItemVariationTarget | None
    settings: ItemAuthoringSettings | None

    @property
    def label(self) -> str:
        if self.source is not None:
            return self.source.label
        return (self.settings.topic if self.settings else None) or "신규 문항"


_PRODUCTION_LIST_VALIDATOR = Draft202012Validator(
    json.loads(
        files("eom_api_contracts")
        .joinpath("schemas", "item-production-list-input-v2.schema.json")
        .read_text(encoding="utf-8")
    ),
    registry=Registry().with_resources(
        (document["$id"], Resource.from_contents(document))
        for document in (
            _VALIDATOR.schema,
            *(
                json.loads(
                    files("eom_workflow")
                    .joinpath("resources", filename)
                    .read_text(encoding="utf-8")
                )
                for filename in (
                    "content-team-material-requirement-v2.schema.json",
                    "item-authoring-settings-v1.schema.json",
                )
            ),
        )
    ),
)


class ItemProductionListInput(ApiModel):
    schema_version: Literal["item-production-list-input/2.0"]
    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=120, pattern=_TEXT_PATTERN
        ),
    ]
    mode: ItemProductionMode
    guidance: str | None = Field(default=None, min_length=10, max_length=2000)
    entries: tuple[ItemProductionEntry, ...] = Field(min_length=1, max_length=50)

    @field_validator("guidance", mode="before")
    @classmethod
    def normalize_guidance(cls, value: object) -> object:
        return normalize_reviewed_authoring_guidance(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_wire(self) -> Self:
        if not _PRODUCTION_LIST_VALIDATOR.is_valid(self.model_dump(mode="json")):
            raise ValueError("invalid configured Item production list")
        sources = self.targets
        if len({target.item_id for target in sources}) != len(sources):
            raise ValueError("a source Item can appear only once in a production list")
        return self

    @property
    def targets(self) -> tuple[ItemVariationTarget, ...]:
        return tuple(entry.source for entry in self.entries if entry.source is not None)

    def direct_new_settings(self) -> tuple[ItemAuthoringSettings, ...] | None:
        """Manual start is explicit and cannot change the requirements of a variation."""
        if self.mode != "NEW":
            return None
        settings = tuple(entry.settings for entry in self.entries if entry.settings is not None)
        return settings if len(settings) == len(self.entries) else None


SupportedItemProductionList = Annotated[
    ItemVariationListInput | ItemProductionListInput, Field(discriminator="schema_version")
]
_LIST_READER: TypeAdapter[SupportedItemProductionList] = TypeAdapter(SupportedItemProductionList)


def parse_item_production_list(value: object) -> SupportedItemProductionList:
    return _LIST_READER.validate_python(value)


class ItemVariationListSummary(ApiModel):
    list_id: VariationListId
    title: str
    variation_level: ItemProductionMode
    target_count: int = Field(ge=1, le=50)
    version: int = Field(ge=1)
    updated_at: UtcDatetime


class ItemVariationListView(ApiModel):
    list_id: VariationListId
    version: int = Field(ge=1)
    updated_at: UtcDatetime
    input: SupportedItemProductionList
