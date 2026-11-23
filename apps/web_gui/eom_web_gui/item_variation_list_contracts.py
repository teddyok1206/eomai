"""Studio transport for the API-owned variation lists."""

from typing import Annotated, Literal

from pydantic import Field

from eom_web_gui.contracts import WebModel

VariationListId = Annotated[str, Field(pattern=r"^variationlist_[0-9a-f]{32}$")]
ListVersion = Annotated[str, Field(pattern=r'^"v[1-9][0-9]*"$')]
Level = Literal["LEVEL_1", "LEVEL_2"]


class VariationTarget(WebModel):
    item_id: str = Field(pattern=r"^item_[0-9a-f]{32}$")
    item_revision_id: str = Field(pattern=r"^itemrev_[0-9a-f]{32}$")
    item_manifest_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    label: str = Field(min_length=1, max_length=512)


class VariationListInput(WebModel):
    schema_version: Literal["item-variation-list-input/1.0"]
    title: str = Field(min_length=1, max_length=120)
    variation_level: Level
    targets: tuple[VariationTarget, ...] = Field(min_length=1, max_length=50)


class VariationListView(WebModel):
    list_id: VariationListId
    version: int = Field(ge=1)
    updated_at: str
    input: VariationListInput


class VariationListSummary(WebModel):
    list_id: VariationListId
    title: str
    variation_level: Level
    target_count: int = Field(ge=1, le=50)
    version: int = Field(ge=1)
    updated_at: str


class VariationListPage(WebModel):
    values: tuple[VariationListSummary, ...] = Field(max_length=20)
    next_cursor: str | None = Field(max_length=1024)
