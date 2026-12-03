"""Prepare editable native sources and submit to the existing Catalog application."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

from eom_api_contracts.external_ai_item import HWPX_MEDIA, MANIFEST_BYTES, ExternalAiItemUpload
from eom_catalog_contracts.material_learning import MaterialLearningUpload, SourceRole
from eom_catalog_contracts.material_learning_intake import (
    MaterialLearningAcceptance,
    MaterialLearningSourceSelection,
    MaterialSourceUploadCommand,
)
from eom_catalog_contracts.material_native_files import EXTERNAL_AI_ITEM_NAMESPACE
from eom_catalog_contracts.material_native_prepare import PrepareNativeMaterialExamCommand
from eom_hwpx_contracts.validation import parse_json_object
from eom_identifiers import sha256_bytes

from eom_api.services.catalog_application_client import CatalogApplicationClient
from eom_api.services.external_ai_hwpx import prepare_external_ai_native_pair
from eom_api.services.external_ai_workbook import material_workbook_for_row


class ExternalAiUploadError(ValueError):
    """Input rejected before any canonical upload."""


def _read_upload(body: bytes) -> tuple[ExternalAiItemUpload, bytes, tuple[bytes, ...]]:
    end = body.find(b"\n", 0, MANIFEST_BYTES + 1)
    if end <= 0:
        raise ExternalAiUploadError("EXTERNAL_AI_ITEM_UPLOAD_INVALID")
    try:
        header = ExternalAiItemUpload.model_validate(parse_json_object(body[:end]))
    except (ValueError, RecursionError) as exc:
        raise ExternalAiUploadError("EXTERNAL_AI_ITEM_UPLOAD_INVALID") from exc
    if end + 1 + header.source_bytes + sum(header.image_bytes) != len(body):
        raise ExternalAiUploadError("EXTERNAL_AI_ITEM_UPLOAD_INVALID")

    def fields() -> Iterator[bytes]:
        start = end + 1
        for size in (header.source_bytes, *header.image_bytes):
            yield body[start : start + size]
            start += size

    chunks = fields()
    source = next(chunks)
    if sha256_bytes(source) != header.source_sha256:
        raise ExternalAiUploadError("EXTERNAL_AI_ITEM_SOURCE_CHANGED")
    return header, source, tuple(chunks)


def submit_external_ai_item(
    body: bytes, *, catalog: CatalogApplicationClient, actor_id: str, idempotency_key: str
) -> MaterialLearningAcceptance:
    header, source, pictures = _read_upload(body)
    row = header.metadata
    workbook = material_workbook_for_row(row)
    with TemporaryDirectory(prefix="eom-external-ai-item.") as work:
        question, solution = (Path(work) / name for name in ("question.hwpx", "solution.hwpx"))
        number = prepare_external_ai_native_pair(
            source, pictures, question=question, solution=solution
        )
        if row.item_number != number:
            raise ExternalAiUploadError("EXTERNAL_AI_ITEM_NUMBER_MISMATCH")
        scoped_key = hashlib.sha256(idempotency_key.encode("ascii")).hexdigest()
        selections = []
        documents: tuple[tuple[SourceRole, Path, str], ...] = (
            ("MAIN", question, row.filename),
            ("SOLUTIONS", solution, "solution.hwpx"),
        )
        for role, path, filename in documents:
            with path.open("rb") as stream:
                digest = "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()
            receipt = catalog.ingest_material_learning_source(
                path,
                MaterialSourceUploadCommand(
                    actor_id=actor_id,
                    original_filename=filename,
                    source_format="HWPX",
                    media_type=HWPX_MEDIA,
                    content_length=path.stat().st_size,
                    sha256=digest,
                    rights_confirmed=True,
                    idempotency_key=f"ext-ai:{role}:{scoped_key}",
                ),
            )
            selections.append(
                MaterialLearningSourceSelection(source_role=role, source_upload=receipt)
            )
        return catalog.prepare_native_material_exam(
            PrepareNativeMaterialExamCommand(
                actor_id=actor_id,
                idempotency_key=f"ext-ai:prepare:{scoped_key}",
                upload=MaterialLearningUpload(
                    title=row.title,
                    material_kind="OTHER",
                    source_description="외부 AI 문항 원본",
                    additional_instructions="제공된 원본 해설과 정답을 사용한다.",
                    curriculum_unit_hints=(row.unit,) if row.unit else (),
                    rights_confirmed=True,
                ),
                sources=tuple(selections),
                source_namespace=EXTERNAL_AI_ITEM_NAMESPACE,
                exam_key=header.source_sha256.removeprefix("sha256:"),
                workbook_filename="external-ai-item-metadata.xlsx",
                workbook_sha256=sha256_bytes(workbook),
                workbook_bytes=len(workbook),
            ),
            content=workbook,
        )
