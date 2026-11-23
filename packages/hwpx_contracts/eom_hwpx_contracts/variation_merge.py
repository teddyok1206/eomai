"""Exact, ordered single-Item HWPX outputs. Never a Catalog or Graph assembly."""

import json
from importlib.resources import files
from typing import Final, Literal, Self

from eom_identifiers import sha256_bytes
from jsonschema import Draft202012Validator
from pydantic import Field, model_validator

from eom_hwpx_contracts.models import StrictModel

MERGE_PROTOCOL: Final = "variation-hwpx-merge-order/1.0"
MERGE_RECEIPT_PROTOCOL: Final = "variation-hwpx-merge-receipt/1.0"
_SCHEMA = (
    files("eom_hwpx_contracts")
    .joinpath("schemas", "variation-hwpx-merge-order-v1.schema.json")
    .read_bytes()
)
MERGE_PROTOCOL_SHA256 = sha256_bytes(_SCHEMA)
_VALIDATOR = Draft202012Validator(json.loads(_SCHEMA))
_RECEIPT_VALIDATOR = Draft202012Validator(
    json.loads(
        files("eom_hwpx_contracts")
        .joinpath("schemas", "variation-hwpx-merge-receipt-v1.schema.json")
        .read_bytes()
    )
)
_DOWNLOAD_VALIDATOR = Draft202012Validator(
    json.loads(
        files("eom_hwpx_contracts")
        .joinpath("schemas", "variation-hwpx-download-v1.schema.json")
        .read_bytes()
    )
)


class VariationHwpxDocument(StrictModel):
    build_id: str = Field(pattern=r"^hwpxbuild_[0-9a-f]{32}$")
    item_revision_id: str = Field(pattern=r"^itemrev_[0-9a-f]{32}$")
    artifact_id: str = Field(pattern=r"^artifact_[0-9a-f]{32}$")
    artifact_revision_id: str = Field(pattern=r"^rev_[0-9a-f]{32}$")
    sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class VariationHwpxMergeOrder(StrictModel):
    schema_version: Literal["variation-hwpx-merge-order/1.0"] = MERGE_PROTOCOL
    run_id: str = Field(pattern=r"^variationrun_[0-9a-f]{32}$")
    operator_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    sources: tuple[VariationHwpxDocument, ...] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def valid_order(self) -> Self:
        if (
            not _VALIDATOR.is_valid(self.model_dump(mode="json"))
            or len({source.build_id for source in self.sources}) != len(self.sources)
            or len({source.item_revision_id for source in self.sources}) != len(self.sources)
        ):
            raise ValueError("invalid variation merge order")
        return self


class VariationHwpxMergeReceipt(StrictModel):
    schema_version: Literal["variation-hwpx-merge-receipt/1.0"] = MERGE_RECEIPT_PROTOCOL
    status: Literal["ACCEPTED", "ERROR"]
    job_id: str | None = None
    error_code: str | None = None

    @model_validator(mode="after")
    def valid_receipt(self) -> Self:
        if not _RECEIPT_VALIDATOR.is_valid(self.model_dump(mode="json", exclude_none=True)):
            raise ValueError("invalid variation merge receipt")
        return self


def parse_variation_merge_receipt(raw: bytes) -> VariationHwpxMergeReceipt:
    value = json.loads(raw)
    _RECEIPT_VALIDATOR.validate(value)
    return VariationHwpxMergeReceipt.model_validate(value)


class VariationHwpxDownloadRequest(StrictModel):
    schema_version: Literal["3.0"] = "3.0"
    operation: Literal["download-variation"] = "download-variation"
    build_id: str = Field(pattern=r"^hwpxbuild_[0-9a-f]{32}$")
    run_id: str = Field(pattern=r"^variationrun_[0-9a-f]{32}$")
    operator_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")

    @model_validator(mode="after")
    def valid_download(self) -> Self:
        if not _DOWNLOAD_VALIDATOR.is_valid(self.model_dump(mode="json")):
            raise ValueError("invalid variation HWPX download")
        return self
