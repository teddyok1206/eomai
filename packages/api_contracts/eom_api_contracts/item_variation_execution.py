"""Pointer-only command and observation values for multi-variation orchestration."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Annotated, Literal, Self

from jsonschema import Draft202012Validator
from pydantic import Field, model_validator
from referencing import Registry, Resource

from eom_api_contracts.common import ApiModel, UtcDatetime
from eom_api_contracts.item_variation_lists import (
    ItemAuthoringSettings,
    ItemProductionMode,
    ItemVariationTarget,
    VariationLevel,
)
from eom_api_contracts.workflows import WorkflowExpectedResolutionV1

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
_RUN_VALIDATOR = Draft202012Validator(
    json.loads(
        _SCHEMA_ROOT.joinpath("item-variation-run-input-v1.schema.json").read_text(encoding="utf-8")
    )
)
VariationRunChildState = Literal["QUEUED", "ADMITTING", "GENERATING", "REGISTERED", "FAILED"]
VariationHwpxState = Literal["REQUESTED", "RUNNING", "VALIDATING", "SUCCEEDED", "FAILED"]


class ItemVariationRunInput(ApiModel):
    schema_version: Literal["item-variation-run-input/1.0"] = "item-variation-run-input/1.0"
    list_version: int = Field(strict=True, ge=1)
    curriculum_fallback_key: str | None

    @model_validator(mode="after")
    def validate_run_wire(self) -> Self:
        if not _RUN_VALIDATOR.is_valid(self.model_dump(mode="json")):
            raise ValueError("invalid item variation run")
        return self


_PRODUCTION_RUN_VALIDATOR = Draft202012Validator(
    json.loads(
        _SCHEMA_ROOT.joinpath("item-production-run-input-v2.schema.json").read_text(
            encoding="utf-8"
        )
    )
)


class ItemProductionRunInput(ApiModel):
    schema_version: Literal["item-production-run-input/2.0"]
    list_version: int = Field(strict=True, ge=1)

    @model_validator(mode="after")
    def validate_run_wire(self) -> Self:
        if not _PRODUCTION_RUN_VALIDATOR.is_valid(self.model_dump(mode="json")):
            raise ValueError("invalid configured Item production run")
        return self


_DIRECT_RUN_VALIDATOR = Draft202012Validator(
    json.loads(
        _SCHEMA_ROOT.joinpath("item-production-run-input-v3.schema.json").read_text(
            encoding="utf-8"
        )
    )
)


class DirectItemProductionRunInput(ApiModel):
    """Only the owner and the saved list version select the editable settings."""

    schema_version: Literal["item-production-run-input/3.0"]
    list_version: int = Field(strict=True, ge=1)

    @model_validator(mode="after")
    def validate_run_wire(self) -> Self:
        if not _DIRECT_RUN_VALIDATOR.is_valid(self.model_dump(mode="json")):
            raise ValueError("invalid direct Item production run")
        return self


SupportedItemProductionRun = Annotated[
    ItemVariationRunInput | ItemProductionRunInput | DirectItemProductionRunInput,
    Field(discriminator="schema_version"),
]
CONFIGURED_ITEM_PRODUCTION_RUN_SCHEMAS = frozenset(
    {"item-production-run-input/2.0", "item-production-run-input/3.0"}
)


class ItemProductionPreparationView(ApiModel):
    list_id: str = Field(pattern=r"^variationlist_[0-9a-f]{32}$")
    list_version: int = Field(ge=1)
    state: Literal["NOT_STARTED", "PREPARING", "READY", "FAILED"]
    settings: tuple[ItemAuthoringSettings, ...] = Field(default=(), max_length=50)
    error_code: str | None = None


class ItemProductionPreparationRef(ApiModel):
    workflow_id: VariationWorkflowId
    artifact_revision_id: str = Field(pattern=r"^rev_[0-9a-f]{32}$")
    artifact_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class ItemVariationRunControls(ApiModel):
    """Server-selected release and accepted authentication references, never credentials."""

    expected_resolution: WorkflowExpectedResolutionV1
    input: SupportedItemProductionRun
    session_id: str = Field(pattern=r"^apisession_[0-9a-f]{32}$")
    request_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,127}$")
    authenticated_at: UtcDatetime
    corpus_key: Literal["integrated-science-textbooks"] | None = None
    preparation: ItemProductionPreparationRef | None = None

    @model_validator(mode="after")
    def require_configured_corpus(self) -> Self:
        configured = not isinstance(self.input, ItemVariationRunInput)
        if configured != (self.corpus_key is not None):
            raise ValueError("configured orders must pin the verified textbook corpus")
        if isinstance(self.input, ItemProductionRunInput) != (self.preparation is not None):
            raise ValueError("prepared orders must pin their successful settings artifact")
        return self


class ItemVariationRunChildView(ApiModel):
    ordinal: int = Field(ge=1, le=50)
    source_label: str = Field(min_length=1, max_length=512)
    state: VariationRunChildState
    registration: ItemVariationRegistration | None
    error_code: str | None
    hwpx_build_id: VariationBuildId | None = None
    hwpx_state: VariationHwpxState | None = None
    hwpx_error_code: str | None = None
    settings: ItemAuthoringSettings | None = None
    preparation_error_code: str | None = None


class ItemVariationRunView(ApiModel):
    run_id: VariationRunId
    list_id: str = Field(pattern=r"^variationlist_[0-9a-f]{32}$")
    list_version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=120)
    variation_level: ItemProductionMode
    created_at: UtcDatetime
    children: tuple[ItemVariationRunChildView, ...] = Field(min_length=1, max_length=50)
    merged_hwpx_state: Literal["REQUESTED", "SUCCEEDED", "FAILED"] | None = None
    merged_hwpx_error_code: str | None = None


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


class ItemProductionAdmission(ApiModel):
    run_id: VariationRunId
    ordinal: int = Field(strict=True, ge=1, le=50)
    mode: ItemProductionMode
    source: ItemVariationTarget | None
    settings: ItemAuthoringSettings
    admission_key: VariationAdmissionKey

    @model_validator(mode="after")
    def validate_admission_identity(self) -> Self:
        if self.admission_key != variation_admission_key(self.run_id, self.ordinal):
            raise ValueError("admission key differs from the run and ordinal")
        if (self.mode == "NEW") != (self.source is None):
            raise ValueError("only a variation may have an original Item")
        return self


def variation_admission_key(run_id: str, ordinal: int) -> str:
    return f"variation:{run_id.removeprefix('variationrun_')}:{ordinal}:start"


class ItemVariationRegistration(ApiModel):
    workflow_id: VariationWorkflowId
    item_id: str = Field(pattern=r"^item_[0-9a-f]{32}$")
    item_revision_id: VariationItemRevisionId
    item_manifest_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
