"""Validate and publish supplemental photos without giving them chat-source authority."""

import base64
import binascii
import io
from pathlib import Path

from eom_catalog_contracts.kakao_study_reference_images import (
    MAX_REFERENCE_BYTES,
    REFERENCE_IMAGE_NAME,
    REFERENCE_IMAGE_REF,
    REFERENCE_INDEX_NAME,
    REFERENCE_INDEX_REF,
    KakaoReferenceChoice,
    KakaoReferenceKeep,
    KakaoReferencePaste,
    KakaoStoredReference,
    KakaoStudyReferenceIndex,
)
from eom_catalog_contracts.kakao_study_store import KakaoStoredStudy
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_orchestrator.models import ArtifactRevisionRecord
from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .artifacts import CatalogArtifactService
from .kakao_archive_authorization import KakaoArchiveError
from .kakao_source_pointers import validate_source_pointer_metadata_batch

_ARTIFACT_TYPE = "kakao-study-reference-image"
_INVALID = "KAKAO_STUDY_REFERENCE_INVALID"
_MAX_INDEX_BYTES = 32_768
_MAX_PIXELS = 4_194_304


def _normalized_png(image: KakaoReferencePaste) -> bytes:
    # Pillow is already installed for private source-media and concept capture validation.
    from PIL import Image, ImageOps

    try:
        raw = base64.b64decode(image.content_b64, validate=True)
        if not 0 < len(raw) <= MAX_REFERENCE_BYTES:
            raise ValueError
        format_name = "PNG" if image.media_type == "image/png" else "JPEG"
        with Image.open(io.BytesIO(raw), formats=(format_name,)) as source:
            width, height = source.size
            if width * height > _MAX_PIXELS or getattr(source, "is_animated", False):
                raise ValueError
            source.verify()
        with Image.open(io.BytesIO(raw), formats=(format_name,)) as source:
            source.load()
            oriented = ImageOps.exif_transpose(source)
            pixels = oriented.convert("RGBA" if oriented.has_transparency_data else "RGB")
            pixels.info.clear()
            buffer = io.BytesIO()
            pixels.save(buffer, format="PNG")
            result = buffer.getvalue()
        if not 0 < len(result) <= MAX_REFERENCE_BYTES:
            raise ValueError
        return result
    except (binascii.Error, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise KakaoArchiveError(_INVALID) from None


def reference_index_member(
    pointer: ArtifactMemberPointer, revision: ArtifactRevisionRecord
) -> ArtifactMemberPointer | None:
    members = revision.manifest.get("files")
    if not isinstance(members, list) or any(not isinstance(row, dict) for row in members):
        raise KakaoArchiveError(_INVALID)
    rows = [row for row in members if row.get("file_name") == REFERENCE_INDEX_NAME]
    if not rows:
        return None
    if len(rows) != 1 or (rows[0].get("schema_ref"), rows[0].get("media_type")) != (
        REFERENCE_INDEX_REF,
        "application/json",
    ):
        raise KakaoArchiveError(_INVALID)
    try:
        return ArtifactMemberPointer.model_validate(
            dict(
                artifact_id=pointer.artifact_id,
                artifact_revision_id=pointer.artifact_revision_id,
                member_path=REFERENCE_INDEX_NAME,
                schema_ref=REFERENCE_INDEX_REF,
                media_type="application/json",
                sha256=rows[0].get("sha256"),
            )
        )
    except ValidationError:
        raise KakaoArchiveError(_INVALID) from None


def read_reference_index(
    artifacts: CatalogArtifactService, study: KakaoStoredStudy, member: ArtifactMemberPointer | None
) -> tuple[KakaoStoredReference, ...]:
    if member is None:
        return ()
    raw = _read(artifacts, member, _MAX_INDEX_BYTES)
    try:
        index = KakaoStudyReferenceIndex.model_validate_json(raw)
    except ValidationError:
        raise KakaoArchiveError(_INVALID) from None
    if (index.study_id, index.study_revision_id) != (study.study_id, study.study_revision_id) or (
        canonical_json_bytes(index) != raw
    ):
        raise KakaoArchiveError(_INVALID)
    return index.reference_images


def _read(artifacts: CatalogArtifactService, pointer: ArtifactMemberPointer, limit: int) -> bytes:
    try:
        return artifacts.read_member(
            artifact_id=pointer.artifact_id,
            revision_id=pointer.artifact_revision_id,
            member_path=pointer.member_path,
            schema_ref=pointer.schema_ref,
            media_type=pointer.media_type,
            sha256=pointer.sha256,
            max_bytes=limit,
        )
    except (ValueError, OSError):
        raise KakaoArchiveError(_INVALID) from None


def read_reference_png(artifacts: CatalogArtifactService, image: KakaoStoredReference) -> bytes:
    raw = _read(artifacts, image.pointer, image.size_bytes)
    if len(raw) != image.size_bytes:
        raise KakaoArchiveError(_INVALID)
    return raw


def verify_reference_metadata(session: Session, images: tuple[KakaoStoredReference, ...]) -> None:
    members = validate_source_pointer_metadata_batch(session, tuple(img.pointer for img in images))
    for image in images:
        pointer = image.pointer
        logical, revision = members[pointer.artifact_id, pointer.artifact_revision_id]
        if (logical.artifact_type, revision.content_bytes, revision.content_hash) != (
            _ARTIFACT_TYPE,
            image.size_bytes,
            pointer.sha256,
        ):
            raise KakaoArchiveError(_INVALID)


def prepare_reference_changes(
    parent: tuple[KakaoStoredReference, ...], choices: tuple[KakaoReferenceChoice, ...]
) -> tuple[KakaoStoredReference | tuple[KakaoReferencePaste, bytes], ...]:
    kept = {value.reference_image_id: value for value in parent}
    result: list[KakaoStoredReference | tuple[KakaoReferencePaste, bytes]] = []
    for choice in choices:
        if isinstance(choice, KakaoReferenceKeep):
            old = kept.get(choice.reference_image_id)
            if old is None or old.question_revision_id != choice.question_revision_id:
                raise KakaoArchiveError(_INVALID)
            result.append(old.model_copy(update={"caption": choice.caption}))
        else:
            result.append((choice, _normalized_png(choice)))
    return tuple(result)


def publish_reference_changes(
    artifacts: CatalogArtifactService,
    folder: Path,
    *,
    study_id: str,
    revision_id: str,
    images: tuple[KakaoStoredReference | tuple[KakaoReferencePaste, bytes], ...],
) -> tuple[KakaoStoredReference, ...]:
    result = []
    by_hash: dict[str, ArtifactMemberPointer] = {}
    for index, change in enumerate(images):
        if isinstance(change, KakaoStoredReference):
            result.append(change)
            continue
        choice, raw = change
        digest = sha256_bytes(raw)
        pointer = by_hash.get(digest)
        if pointer is None:
            path = folder / REFERENCE_IMAGE_NAME
            path.write_bytes(raw)
            artifact = artifacts.commit_file_set(
                files={REFERENCE_IMAGE_NAME: path},
                primary_file=REFERENCE_IMAGE_NAME,
                artifact_type=_ARTIFACT_TYPE,
                idempotency_key=f"kakao:study-image:{study_id}:{digest[7:]}",
                request={"study_id": study_id, "sha256": digest},
                result={"sha256": digest},
                file_metadata={
                    REFERENCE_IMAGE_NAME: {
                        "schema_ref": REFERENCE_IMAGE_REF,
                        "media_type": "image/png",
                    }
                },
                expected_file_sha256={REFERENCE_IMAGE_NAME: digest},
            )
            if (artifact.content_hash, artifact.content_bytes) != (digest, len(raw)):
                raise KakaoArchiveError(_INVALID)
            pointer = by_hash[digest] = ArtifactMemberPointer(
                artifact_id=artifact.artifact_id,
                artifact_revision_id=artifact.revision_id,
                member_path=REFERENCE_IMAGE_NAME,
                schema_ref=REFERENCE_IMAGE_REF,
                media_type="image/png",
                sha256=digest,
            )
        result.append(
            KakaoStoredReference(
                question_revision_id=choice.question_revision_id,
                caption=choice.caption,
                reference_image_id="kakaostudyimage_"
                + sha256_bytes(canonical_json_bytes([revision_id, index]))[7:39],
                pointer=pointer,
                size_bytes=len(raw),
            )
        )
    return tuple(result)
