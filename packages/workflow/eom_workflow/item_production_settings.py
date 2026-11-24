"""Settings-only work; registered originals remain immutable Registry pointers."""

from typing import Annotated, Literal, Self

from eom_catalog_contracts import (
    ContentTeamMaterialRequirementV2,
    normalize_reviewed_authoring_guidance,
    resolve_integrated_science_curriculum_scope,
)
from eom_catalog_contracts.models import FrozenModel, Sha256
from eom_catalog_contracts.registered_item_variation_source import RegisteredItemVariationSource
from pydantic import Field, StringConstraints, field_validator, model_validator

SETTINGS_DEFINITION_KEY = "item-production-settings"
SETTINGS_ROLE_PROTOCOL = "workflow-role/1.42.0"
SETTINGS_RESULT_SCHEMA = "item-production-settings-result@1.0"
ItemProductionMode = Literal["NEW", "SHALLOW", "DEEP"]


class ItemAuthoringSettings(FrozenModel):
    """The same options accepted by ordinary single-Item authoring."""

    curriculum_unit_key: str = Field(pattern=r"^eom\.is\.(large\.[1-6]|middle\.[1-6]-[1-7])$")
    topic: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
        | None
    )
    task_type: Literal["calculation", "conceptual", "data_interpretation"]
    difficulty: Literal["easy", "medium", "hard"]
    material_requirement: ContentTeamMaterialRequirementV2
    authoring_guidance: str = Field(min_length=10, max_length=2000)

    @field_validator("authoring_guidance", mode="before")
    @classmethod
    def normalize_guidance(cls, value: object) -> object:
        return normalize_reviewed_authoring_guidance(value) if isinstance(value, str) else value


class ItemProductionSettingsSource(FrozenModel):
    original: RegisteredItemVariationSource
    curriculum_unit_key: str | None

    @field_validator("curriculum_unit_key")
    @classmethod
    def valid_unit(cls, key: str | None) -> str | None:
        if key is not None:
            resolve_integrated_science_curriculum_scope(key)
        return key


class ItemProductionSettingsWork(FrozenModel):
    operator_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    list_id: str = Field(pattern=r"^variationlist_[0-9a-f]{32}$")
    list_version: int = Field(strict=True, ge=1)
    input_sha256: Sha256
    mode: ItemProductionMode
    guidance: str | None = Field(min_length=10, max_length=2000)
    sources: tuple[ItemProductionSettingsSource | None, ...] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def match_request_mode(self) -> Self:
        if self.mode == "NEW":
            if self.guidance is None or any(source is not None for source in self.sources):
                raise ValueError("new Items require user guidance and no original")
        elif any(source is None for source in self.sources):
            raise ValueError("variations require one pinned original per position")
        targets = {source.original.target.item_id for source in self.sources if source is not None}
        if self.mode != "NEW" and len(targets) != len(self.sources):
            raise ValueError("variation originals cannot be repeated")
        return self


class ItemProductionSettingsWorkerRequest(FrozenModel):
    request_name: Literal["ITEM_PRODUCTION_SETTINGS_REQUEST"] = "ITEM_PRODUCTION_SETTINGS_REQUEST"
    work: ItemProductionSettingsWork


class ItemProductionSettingsOutput(FrozenModel):
    input_sha256: Sha256
    settings: tuple[ItemAuthoringSettings, ...] = Field(min_length=1, max_length=50)

    def require_work(self, work: ItemProductionSettingsWork) -> None:
        if self.input_sha256 != work.input_sha256 or len(self.settings) != len(work.sources):
            raise ValueError("settings do not belong to the requested list revision")
        for selected, source in zip(self.settings, work.sources, strict=True):
            resolve_integrated_science_curriculum_scope(selected.curriculum_unit_key)
            if (
                source is not None
                and source.curriculum_unit_key is not None
                and source.curriculum_unit_key != selected.curriculum_unit_key
            ):
                raise ValueError("variation settings changed the verified original curriculum unit")
