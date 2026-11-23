"""Pointer-only command and observation values for multi-variation orchestration."""

import json
from importlib.resources import files
from typing import Annotated, Literal, Self

from jsonschema import Draft202012Validator
from pydantic import Field, model_validator
from referencing import Registry, Resource

from eom_api_contracts.common import ApiModel
from eom_api_contracts.item_variation_lists import ItemVariationTarget, VariationLevel

VariationRunId = Annotated[str, Field(pattern=r"^variationrun_[0-9a-f]{32}$")]
VariationAdmissionKey = Annotated[str, Field(pattern=r"^variation:[0-9a-f]{32}:[0-9]{1,2}:start$")]
VariationWorkflowId = Annotated[str, Field(pattern=r"^workflow_[0-9a-f]{32}$")]
VariationItemRevisionId = Annotated[str, Field(pattern=r"^itemrev_[0-9a-f]{32}$")]
VariationBuildId = Annotated[str, Field(pattern=r"^hwpxbuild_[0-9a-f]{32}$")]

_SCHEMA_ROOT = files("eom_api_contracts").joinpath("schemas")
_TARGET_SCHEMA = json.loads(
    _SCHEMA_ROOT.joinpath("item-variation-list-input-v1.schema.json").read_text(encoding="utf-8")
)
_ADMISSION_VALIDATOR = Draft202012Validator(
    json.loads(
        _SCHEMA_ROOT.joinpath("item-variation-admission-v1.schema.json").read_text(encoding="utf-8")
    ),
    registry=Registry().with_resource(
        _TARGET_SCHEMA["$id"], Resource.from_contents(_TARGET_SCHEMA)
    ),
)


class ItemVariationAdmission(ApiModel):
    """Start one exact-source child. An expired claim does not change admission identity."""

    schema_version: Literal["item-variation-admission/1.0"] = "item-variation-admission/1.0"
    run_id: VariationRunId
    ordinal: int = Field(strict=True, ge=1, le=50)
    target: ItemVariationTarget
    variation_level: VariationLevel
    admission_key: VariationAdmissionKey

    @model_validator(mode="after")
    def validate_admission_identity(self) -> Self:
        if self.admission_key != variation_admission_key(self.run_id, self.ordinal):
            raise ValueError("admission key differs from the run and ordinal")
        if not _ADMISSION_VALIDATOR.is_valid(self.model_dump(mode="json")):
            raise ValueError("invalid item variation admission")
        return self


def variation_admission_key(run_id: str, ordinal: int) -> str:
    return f"variation:{run_id.removeprefix('variationrun_')}:{ordinal}:start"


class ItemVariationRegistration(ApiModel):
    workflow_id: VariationWorkflowId
    item_id: str = Field(pattern=r"^item_[0-9a-f]{32}$")
    item_revision_id: VariationItemRevisionId
    item_manifest_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class ItemVariationIndividualOutput(ApiModel):
    registration: ItemVariationRegistration
    build_id: VariationBuildId
    output_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
