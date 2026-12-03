"""Closed browser transport for external AI native item intake."""

from __future__ import annotations

import json
import unicodedata
from importlib.resources import files
from typing import Annotated, Literal, Self

from jsonschema import Draft202012Validator
from pydantic import Field, field_validator, model_validator
from referencing import Registry, Resource

from eom_api_contracts.common import ApiModel

HWPX_BYTES = 8 * 1024 * 1024
PNG_BYTES = 5 * 1024 * 1024
WORKBOOK_BYTES = 1024 * 1024
UPLOAD_BYTES = 24 * 1024 * 1024
MANIFEST_BYTES = 8 * 1024
MAX_ROWS = 100
HWPX_MEDIA = "application/vnd.hancom.hwpx"
XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
UPLOAD_MEDIA = "application/vnd.eom.external-ai-item"
ROUTE = "/external-ai-items"

Sha256 = Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]
ItemNumber = Annotated[int, Field(strict=True, ge=1, le=9999)]
RowNumber = Annotated[int, Field(strict=True, ge=2, le=1048576)]
IssueCode = Literal[
    "TEMPLATE",
    "EMPTY",
    "LIMIT",
    "REQUIRED",
    "FORMAT",
    "FORMULA",
    "DUPLICATE_FILENAME",
    "EXTRA_COLUMN",
]
_FILES = ("inspection", "metadata-row", "metadata-workbook", "upload")
_SCHEMAS = {
    name: json.loads(
        files("eom_api_contracts")
        .joinpath("schemas", f"external-ai-item-{name}-v1.schema.json")
        .read_text(encoding="utf-8")
    )
    for name in _FILES
}
_REGISTRY = Registry().with_resources(
    (value["$id"], Resource.from_contents(value)) for value in _SCHEMAS.values()
)
_VALIDATORS = {
    name: Draft202012Validator(value, registry=_REGISTRY) for name, value in _SCHEMAS.items()
}


def _require(model: ApiModel, contract: str) -> None:
    if not _VALIDATORS[contract].is_valid(model.model_dump(mode="json")):
        raise ValueError("EXTERNAL_AI_ITEM_CONTRACT_INVALID")


class ExternalAiItemMetadata(ApiModel):
    filename: str = Field(min_length=6, max_length=200)
    item_number: ItemNumber
    title: str = Field(min_length=1, max_length=200)
    unit: str | None = Field(min_length=1, max_length=160)
    source: str | None = Field(min_length=1, max_length=200)
    classification: str | None = Field(min_length=1, max_length=120)

    @field_validator("filename", "title", "unit", "source", "classification", mode="before")
    @classmethod
    def normalize_text(cls, value: object) -> object:
        if isinstance(value, str):
            if any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise ValueError("EXTERNAL_AI_ITEM_METADATA_CONTROL_CHARACTER")
            return unicodedata.normalize("NFC", value.strip())
        return value

    @model_validator(mode="after")
    def contract(self) -> Self:
        _require(self, "metadata-row")
        return self


class ExternalAiItemWorkbookRow(ApiModel):
    row_number: RowNumber
    metadata: ExternalAiItemMetadata


class ExternalAiItemWorkbookIssue(ApiModel):
    row_number: RowNumber | None
    code: IssueCode


class ExternalAiItemWorkbook(ApiModel):
    schema_version: Literal["external-ai-item-metadata-workbook/1.0"] = (
        "external-ai-item-metadata-workbook/1.0"
    )
    workbook_sha256: Sha256
    rows: tuple[ExternalAiItemWorkbookRow, ...] = Field(max_length=MAX_ROWS)
    issues: tuple[ExternalAiItemWorkbookIssue, ...] = Field(max_length=MAX_ROWS)

    @model_validator(mode="after")
    def contract(self) -> Self:
        _require(self, "metadata-workbook")
        if bool(self.rows) == bool(self.issues):
            raise ValueError("EXTERNAL_AI_ITEM_WORKBOOK_OUTCOME_INVALID")
        return self


class ExternalAiItemPictureSlot(ApiModel):
    ordinal: int = Field(strict=True, ge=1, le=8)
    label: str | None = Field(min_length=1, max_length=24)


class ExternalAiItemInspection(ApiModel):
    schema_version: Literal["external-ai-item-inspection/1.0"] = "external-ai-item-inspection/1.0"
    source_sha256: Sha256
    item_number: ItemNumber
    slots: tuple[ExternalAiItemPictureSlot, ...] = Field(max_length=8)

    @model_validator(mode="after")
    def contract(self) -> Self:
        _require(self, "inspection")
        if tuple(slot.ordinal for slot in self.slots) != tuple(range(1, len(self.slots) + 1)):
            raise ValueError("EXTERNAL_AI_ITEM_SLOT_ORDER_INVALID")
        return self


class ExternalAiItemUpload(ApiModel):
    schema_version: Literal["external-ai-item-upload/1.0"]
    source_sha256: Sha256
    source_bytes: int = Field(strict=True, ge=8, le=HWPX_BYTES)
    image_bytes: tuple[Annotated[int, Field(strict=True, ge=32, le=PNG_BYTES)], ...] = Field(
        max_length=8
    )
    metadata: ExternalAiItemMetadata
    rights_confirmed: Annotated[bool, Field(strict=True)]

    @model_validator(mode="after")
    def contract(self) -> Self:
        _require(self, "upload")
        return self
