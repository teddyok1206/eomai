"""Studio's bounded transport to the Application API, without file parsing."""

from typing import Literal, NamedTuple

from pydantic import Field

from eom_web_gui.contracts import WebModel

EXTERNAL_AI_ITEM_PATH = "/external-ai-items"
EXTERNAL_AI_ITEM_MEDIA = "application/vnd.eom.external-ai-item"
MAX_EXTERNAL_AI_ITEM_BYTES = 24 * 1024 * 1024
EXTERNAL_AI_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ExternalAiInspectionKind = Literal["metadata", "inspect"]


class ExternalAiFileProfile(NamedTuple):
    media_type: str
    maximum_bytes: int


EXTERNAL_AI_INSPECTIONS: dict[ExternalAiInspectionKind, ExternalAiFileProfile] = {
    "metadata": ExternalAiFileProfile(EXTERNAL_AI_XLSX, 1024 * 1024),
    "inspect": ExternalAiFileProfile("application/vnd.hancom.hwpx", 8 * 1024 * 1024),
}


class ExternalAiMetadata(WebModel):
    filename: str = Field(min_length=6, max_length=200)
    item_number: int = Field(strict=True, ge=1, le=9999)
    title: str = Field(min_length=1, max_length=200)
    unit: str | None = Field(max_length=160)
    source: str | None = Field(max_length=200)
    classification: str | None = Field(max_length=120)


class ExternalAiWorkbookRow(WebModel):
    row_number: int = Field(strict=True, ge=2, le=1048576)
    metadata: ExternalAiMetadata


class ExternalAiWorkbookIssue(WebModel):
    row_number: int | None = Field(ge=2, le=1048576)
    code: Literal[
        "TEMPLATE",
        "EMPTY",
        "LIMIT",
        "REQUIRED",
        "FORMAT",
        "FORMULA",
        "DUPLICATE_FILENAME",
        "EXTRA_COLUMN",
    ]


class ExternalAiWorkbook(WebModel):
    schema_version: Literal["external-ai-item-metadata-workbook/1.0"]
    workbook_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    rows: tuple[ExternalAiWorkbookRow, ...] = Field(max_length=100)
    issues: tuple[ExternalAiWorkbookIssue, ...] = Field(max_length=100)


class ExternalAiPictureSlot(WebModel):
    ordinal: int = Field(strict=True, ge=1, le=8)
    label: str | None = Field(max_length=24)


class ExternalAiSource(WebModel):
    schema_version: Literal["external-ai-item-inspection/1.0"]
    source_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    item_number: int = Field(strict=True, ge=1, le=9999)
    slots: tuple[ExternalAiPictureSlot, ...] = Field(max_length=8)
