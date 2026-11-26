"""One bounded ordered set of report photo aliases for the existing Codex launcher."""

from typing import Literal, Self

from eom_catalog_contracts.models import FrozenModel, Sha256
from eom_identifiers import content_sha256
from pydantic import Field, model_validator

from .control_schemas import validate_control_contract
from .kakao_report_request import KakaoReportWorkPhoto

_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


class ReportCodexImageInput(FrozenModel):
    input_index: int = Field(strict=True, ge=1, le=32)
    relative_path: str
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    sha256: Sha256
    bytes: int = Field(strict=True, ge=1, le=32 * 1024 * 1024)
    width_pixels: int = Field(strict=True, ge=1, le=30_000)
    height_pixels: int = Field(strict=True, ge=1, le=30_000)

    @model_validator(mode="after")
    def exact_photo_alias(self) -> Self:
        extension = _EXTENSIONS[self.media_type]
        if (
            self.relative_path != f"source/report/photos/P{self.input_index:04d}.{extension}"
            or self.width_pixels * self.height_pixels > 50_000_000
        ):
            raise ValueError("KAKAO_REPORT_IMAGE_INVALID")
        return self


class ReportCodexImageManifest(FrozenModel):
    schema_version: Literal["codex-image-input-manifest/7.0"] = "codex-image-input-manifest/7.0"
    plan_id: str = Field(pattern=r"^execplan_[0-9a-f]{32}$")
    images: tuple[ReportCodexImageInput, ...] = Field(min_length=1, max_length=32)
    manifest_sha256: Sha256

    @model_validator(mode="after")
    def exact_order_and_bounds(self) -> Self:
        validate_control_contract("codex-image-input-manifest-v7", self.model_dump(mode="json"))
        if (
            tuple(image.input_index for image in self.images)
            != tuple(range(1, len(self.images) + 1))
            or sum(image.bytes for image in self.images) > 128 * 1024 * 1024
            or sum(image.width_pixels * image.height_pixels for image in self.images) > 256_000_000
            or self.manifest_sha256
            != content_sha256(self.model_dump(mode="json", exclude={"manifest_sha256"}))
        ):
            raise ValueError("KAKAO_REPORT_IMAGE_MANIFEST_INVALID")
        return self


def report_photo_image(
    photo: KakaoReportWorkPhoto, *, index: int, width: int, height: int
) -> ReportCodexImageInput:
    return ReportCodexImageInput.model_validate(
        {
            "input_index": index,
            "relative_path": photo.local_path,
            "media_type": photo.source.media_type,
            "sha256": photo.source.sha256,
            "bytes": photo.byte_count,
            "width_pixels": width,
            "height_pixels": height,
        }
    )


def report_photo_manifest(
    plan_id: str, images: tuple[ReportCodexImageInput, ...]
) -> ReportCodexImageManifest:
    body = {
        "schema_version": "codex-image-input-manifest/7.0",
        "plan_id": plan_id,
        "images": [image.model_dump(mode="json") for image in images],
    }
    return ReportCodexImageManifest.model_validate(
        {**body, "manifest_sha256": content_sha256(body)}
    )
