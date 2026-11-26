"""Private report pins and the deliberately separate, redacted worker request."""

from __future__ import annotations

import copy
import json
from functools import cache
from importlib.resources import files
from typing import TYPE_CHECKING, Annotated, Final, Literal, Self

from eom_catalog_contracts.models import FrozenModel, Sha256
from eom_identifiers import sha256_bytes
from eom_protocol.artifact_members import ArtifactMemberPointer
from jsonschema import Draft202012Validator
from pydantic import Field, model_validator

if TYPE_CHECKING:
    from eom_kakao_archive_contracts.report_coupling import KakaoReportCouplingInput

REPORT_WORK_SCHEMA_ID = "eom://schemas/workflow/kakao-report-work/1.0"
_SCHEMA_SHA256 = "sha256:d406006bc2be99fdbc8484f1c6e4c883153ebe89f5b836ccfdbf0df43cef8856"
REPORT_DEFINITION_KEY: Final = "kakao-student-report"
REPORT_ROLE_PROTOCOL: Final = "workflow-role/1.43.0"
REPORT_ROLE_RESULT_SCHEMA = "kakao-report-coupling-result@1.0"
REPORT_RESULT_REF = "eom://schemas/kakao-archive/report-coupling-result-v1/1.0"
REPORT_RESULT_MEMBER = "report-result.json"
_EVIDENCE_REF = "eom://schemas/kakao-archive/report-evidence-index-v1/1.0"
_INPUT_REF = "eom://schemas/kakao-archive/report-coupling-input-v1/1.0"
_PHOTO_REF = "eom://formats/kakao-archive/source-image/1.0"
_PHOTO_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
REPORT_WORKER_INPUT_PATH = "source/report/request.json"
type _PhotoKey = Annotated[str, Field(pattern=r"^P[0-9]{4}$")]


@cache
def _work_schema() -> dict[str, object]:
    payload = (
        files("eom_workflow")
        .joinpath("resources/control-plane/kakao-report-work-v1.schema.json")
        .read_bytes()
    )
    if sha256_bytes(payload) != _SCHEMA_SHA256:
        raise ValueError("KAKAO_REPORT_WORK_SCHEMA_INVALID")
    doc = json.loads(payload)
    if not isinstance(doc, dict) or doc.get("$id") != REPORT_WORK_SCHEMA_ID:
        raise ValueError("KAKAO_REPORT_WORK_SCHEMA_INVALID")
    Draft202012Validator.check_schema(doc)
    return doc


def load_kakao_report_work_schema() -> dict[str, object]:
    return copy.deepcopy(_work_schema())


@cache
def _work_validator() -> Draft202012Validator:
    doc = load_kakao_report_work_schema()
    doc.pop("oneOf")
    doc["$ref"] = "#/$defs/work"
    return Draft202012Validator(doc)


def _ordered_keys(keys: tuple[str, ...]) -> bool:
    return keys == tuple(f"P{ordinal:04d}" for ordinal in range(1, len(keys) + 1))


class KakaoReportWorkPhoto(FrozenModel):
    key: _PhotoKey
    source: ArtifactMemberPointer
    byte_count: int = Field(strict=True, ge=1, le=32 * 1024 * 1024)

    @model_validator(mode="after")
    def original_image_only(self) -> Self:
        if self.source.schema_ref != _PHOTO_REF or self.source.media_type not in _PHOTO_EXTENSIONS:
            raise ValueError("KAKAO_REPORT_WORK_PHOTO_INVALID")
        return self

    @property
    def local_path(self) -> str:
        return f"source/report/photos/{self.key}.{_PHOTO_EXTENSIONS[self.source.media_type]}"


class KakaoReportWorkerRequest(FrozenModel):
    request_name: Literal["KAKAO_REPORT_REQUEST"] = "KAKAO_REPORT_REQUEST"
    input_sha256: Sha256
    photo_keys: tuple[_PhotoKey, ...] = Field(max_length=32)

    @model_validator(mode="after")
    def photo_order(self) -> Self:
        if not _ordered_keys(self.photo_keys):
            raise ValueError("KAKAO_REPORT_WORK_PHOTO_KEYS_INVALID")
        return self


class KakaoReportWork(FrozenModel):
    schema_version: Literal["kakao-report-work/1.0"] = "kakao-report-work/1.0"
    child_id: str = Field(pattern=r"^kakaoreportchild_[0-9a-f]{32}$")
    evidence_member: ArtifactMemberPointer
    input_member: ArtifactMemberPointer
    input_bytes: int = Field(strict=True, ge=1, le=512 * 1024)
    photos: tuple[KakaoReportWorkPhoto, ...] = Field(max_length=32)

    @model_validator(mode="after")
    def one_student_input_closure(self) -> Self:
        evidence, body = self.evidence_member, self.input_member
        if (
            (evidence.schema_ref, evidence.member_path, evidence.media_type)
            != (_EVIDENCE_REF, "report-index.json", "application/json")
            or (body.schema_ref, body.member_path, body.media_type)
            != (_INPUT_REF, "report-input.json", "application/json")
            or (evidence.artifact_id, evidence.artifact_revision_id)
            != (body.artifact_id, body.artifact_revision_id)
            or not _ordered_keys(tuple(photo.key for photo in self.photos))
            or len({photo.source.sha256 for photo in self.photos}) != len(self.photos)
            or sum(photo.byte_count for photo in self.photos) > 128 * 1024 * 1024
        ):
            raise ValueError("KAKAO_REPORT_WORK_POINTER_INVALID")
        _work_validator().validate(self.model_dump(mode="json"))
        return self

    def worker_request(self) -> KakaoReportWorkerRequest:
        return KakaoReportWorkerRequest(
            input_sha256=self.input_member.sha256,
            photo_keys=tuple(photo.key for photo in self.photos),
        )


class KakaoReportWorkflowRequest(FrozenModel):
    request_name: Literal["KAKAO_REPORT_REQUEST"] = "KAKAO_REPORT_REQUEST"
    execution_preset_key: Literal["kakao-student-report"] = REPORT_DEFINITION_KEY
    work_input: KakaoReportWork

    def worker_request(self) -> KakaoReportWorkerRequest:
        return self.work_input.worker_request()


def validate_report_worker_bytes(
    request: KakaoReportWorkerRequest, payload: bytes
) -> KakaoReportCouplingInput:
    """Validate exact staged bytes without importing the optional package at core startup."""
    from eom_kakao_archive_contracts.report_coupling import (
        MAX_REPORT_INPUT_BYTES,
        KakaoReportCouplingInput,
    )

    if (
        not 0 < len(payload) <= MAX_REPORT_INPUT_BYTES
        or sha256_bytes(payload) != request.input_sha256
    ):
        raise ValueError("KAKAO_REPORT_WORK_INPUT_HASH_MISMATCH")
    body = KakaoReportCouplingInput.model_validate_json(payload)
    if body.encoded() != payload or tuple(photo.key for photo in body.photos) != request.photo_keys:
        raise ValueError("KAKAO_REPORT_WORK_INPUT_CLOSURE_MISMATCH")
    return body
