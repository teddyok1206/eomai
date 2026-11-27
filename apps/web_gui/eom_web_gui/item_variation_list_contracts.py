"""Studio transport for the API-owned variation lists."""

from typing import Annotated, Literal

from pydantic import Field

from eom_web_gui.contracts import ContentTeamMaterialRequirementV2, WebModel

VariationListId = Annotated[str, Field(pattern=r"^variationlist_[0-9a-f]{32}$")]
ListVersion = Annotated[str, Field(pattern=r'^"v[1-9][0-9]*"$')]
Level = Literal["SHALLOW", "DEEP"]
ProductionMode = Literal["NEW", "SHALLOW", "DEEP"]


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


class ItemAuthoringSettings(WebModel):
    curriculum_unit_key: str = Field(pattern=r"^eom\.is\.(large\.[1-6]|middle\.[1-6]-[1-7])$")
    topic: str | None = Field(min_length=1, max_length=160)
    task_type: Literal["calculation", "conceptual", "data_interpretation"]
    difficulty: Literal["easy", "medium", "hard"]
    material_requirement: ContentTeamMaterialRequirementV2
    authoring_guidance: str = Field(min_length=10, max_length=2000)


class ItemProductionEntry(WebModel):
    source: VariationTarget | None
    settings: ItemAuthoringSettings | None


class ConfiguredProductionList(WebModel):
    schema_version: Literal["item-production-list-input/2.0"]
    title: str = Field(min_length=1, max_length=120)
    mode: ProductionMode
    guidance: str | None = Field(default=None, min_length=10, max_length=2000)
    entries: tuple[ItemProductionEntry, ...] = Field(min_length=1, max_length=50)


SupportedProductionList = Annotated[
    VariationListInput | ConfiguredProductionList, Field(discriminator="schema_version")
]


class VariationListView(WebModel):
    list_id: VariationListId
    version: int = Field(ge=1)
    updated_at: str
    input: SupportedProductionList


class ItemProductionPreparationView(WebModel):
    list_id: VariationListId
    list_version: int = Field(ge=1)
    state: Literal["NOT_STARTED", "PREPARING", "READY", "FAILED"]
    settings: tuple[ItemAuthoringSettings, ...] = Field(max_length=50)
    error_code: str | None = None


class VariationListSummary(WebModel):
    list_id: VariationListId
    title: str
    variation_level: ProductionMode
    target_count: int = Field(ge=1, le=50)
    version: int = Field(ge=1)
    updated_at: str


class VariationListPage(WebModel):
    values: tuple[VariationListSummary, ...] = Field(max_length=20)
    next_cursor: str | None = Field(max_length=1024)


VariationRunId = Annotated[str, Field(pattern=r"^variationrun_[0-9a-f]{32}$")]


class VariationRunInput(WebModel):
    schema_version: Literal["item-variation-run-input/1.0"]
    list_version: int = Field(strict=True, ge=1)
    curriculum_fallback_key: str | None = Field(
        pattern=r"^eom\.is\.(?:large\.[1-6]|middle\.[1-6]-[1-7])$"
    )


class ConfiguredProductionRun(WebModel):
    schema_version: Literal["item-production-run-input/2.0"]
    list_version: int = Field(strict=True, ge=1)


class DirectProductionRun(WebModel):
    schema_version: Literal["item-production-run-input/3.0"]
    list_version: int = Field(strict=True, ge=1)


SupportedProductionRun = Annotated[
    VariationRunInput | ConfiguredProductionRun | DirectProductionRun,
    Field(discriminator="schema_version"),
]


class VariationRegistration(WebModel):
    workflow_id: str = Field(pattern=r"^workflow_[0-9a-f]{32}$")
    item_id: str = Field(pattern=r"^item_[0-9a-f]{32}$")
    item_revision_id: str = Field(pattern=r"^itemrev_[0-9a-f]{32}$")
    item_manifest_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class VariationRunChild(WebModel):
    ordinal: int = Field(ge=1, le=50)
    source_label: str = Field(min_length=1, max_length=512)
    state: Literal["QUEUED", "ADMITTING", "GENERATING", "REGISTERED", "FAILED"]
    registration: VariationRegistration | None
    error_code: str | None
    hwpx_build_id: str | None = Field(default=None, pattern=r"^hwpxbuild_[0-9a-f]{32}$")
    hwpx_state: Literal["REQUESTED", "RUNNING", "VALIDATING", "SUCCEEDED", "FAILED"] | None = None
    hwpx_error_code: str | None = None
    settings: ItemAuthoringSettings | None = None
    preparation_error_code: str | None = None


class VariationRunView(WebModel):
    run_id: VariationRunId
    list_id: VariationListId
    list_version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=120)
    variation_level: ProductionMode
    created_at: str
    children: tuple[VariationRunChild, ...] = Field(min_length=1, max_length=50)
    merged_hwpx_state: Literal["REQUESTED", "SUCCEEDED", "FAILED"] | None = None
    merged_hwpx_error_code: str | None = None
