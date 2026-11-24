"""Closed reference-image edits and exact immutable study revision members."""

from collections import Counter
from typing import Annotated, Literal, Self

from eom_identifiers import canonical_json_bytes
from eom_protocol.artifact_members import ArtifactMemberPointer
from jsonschema.exceptions import ValidationError as JsonSchemaError
from pydantic import ConfigDict, Field, model_validator

from .kakao_question import QuestionRevisionId
from .kakao_study_store import (
    MAX_STUDY_BYTES,
    KakaoStudyCreate,
    KakaoStudyRevise,
    StudyId,
    StudyRevisionId,
)
from .models import FrozenModel
from .validation import validate_contract

REFERENCE_CONTRACT = "kakao-study-reference-images-v1"
REFERENCE_INDEX_REF = "eom://schemas/kakao-archive/study-reference-images-v1/1.0"
REFERENCE_IMAGE_REF = "eom://schemas/kakao-archive/study-reference-image/1.0"
REFERENCE_INDEX_NAME = "reference-images.json"
REFERENCE_IMAGE_NAME = "reference.png"
MAX_REFERENCE_B64 = 1_572_864
MAX_REFERENCE_BYTES = 1_179_648
MAX_REFERENCE_COUNT = 8
MAX_REFERENCES_PER_QUESTION = 4
ReferenceImageId = Annotated[str, Field(pattern=r"^kakaostudyimage_[0-9a-f]{32}$")]
_Base64 = Annotated[
    str,
    Field(
        min_length=4, max_length=MAX_REFERENCE_B64, pattern=r"^[A-Za-z0-9+/]+={0,2}$", repr=False
    ),
]


class _ReferenceValue(FrozenModel):
    model_config = ConfigDict(hide_input_in_errors=True, revalidate_instances="always")


class _ReferenceCaption(_ReferenceValue):
    question_revision_id: QuestionRevisionId
    caption: str = Field(max_length=500)


class KakaoReferencePreview(_ReferenceCaption):
    reference_image_id: ReferenceImageId


class KakaoReferenceKeep(KakaoReferencePreview):
    kind: Literal["KEEP"]


class KakaoReferencePaste(_ReferenceCaption):
    kind: Literal["PASTE"]
    media_type: Literal["image/png", "image/jpeg"]
    content_b64: _Base64


type KakaoReferenceChoice = Annotated[
    KakaoReferenceKeep | KakaoReferencePaste, Field(discriminator="kind")
]


def _closed(value: _ReferenceValue) -> None:
    try:
        validate_contract(REFERENCE_CONTRACT, value.model_dump(mode="json"))
    except JsonSchemaError:
        raise ValueError("KAKAO_STUDY_REFERENCE_INVALID") from None


class KakaoStudyReferenceEdit(_ReferenceValue):
    schema_version: Literal["kakao-study-reference-edit/1.0"] = "kakao-study-reference-edit/1.0"
    command: Annotated[KakaoStudyCreate | KakaoStudyRevise, Field(discriminator="schema_version")]
    reference_images: tuple[KakaoReferenceChoice, ...] = Field(max_length=MAX_REFERENCE_COUNT)

    @model_validator(mode="after")
    def choices_in_scope(self) -> Self:
        selection = {q.question_revision_id for q in self.command.questions}
        counts = Counter(ref.question_revision_id for ref in self.reference_images)
        retained = [
            ref.reference_image_id
            for ref in self.reference_images
            if isinstance(ref, KakaoReferenceKeep)
        ]
        if (
            not counts.keys() <= selection
            or any(count > MAX_REFERENCES_PER_QUESTION for count in counts.values())
            or len(retained) != len(set(retained))
            or (retained and not isinstance(self.command, KakaoStudyRevise))
            or sum(
                len(ref.content_b64)
                for ref in self.reference_images
                if isinstance(ref, KakaoReferencePaste)
            )
            > MAX_REFERENCE_B64
            or len(canonical_json_bytes(self)) > MAX_STUDY_BYTES - 65536
        ):
            raise ValueError("KAKAO_STUDY_REFERENCE_INVALID")
        _closed(self)
        return self


class KakaoStoredReference(KakaoReferencePreview):
    pointer: ArtifactMemberPointer
    size_bytes: int = Field(strict=True, ge=1, le=MAX_REFERENCE_BYTES)

    @model_validator(mode="after")
    def pinned_png(self) -> Self:
        if (self.pointer.member_path, self.pointer.schema_ref, self.pointer.media_type) != (
            REFERENCE_IMAGE_NAME,
            REFERENCE_IMAGE_REF,
            "image/png",
        ):
            raise ValueError("KAKAO_STUDY_REFERENCE_INVALID")
        return self


class KakaoStudyReferenceIndex(_ReferenceValue):
    schema_version: Literal["kakao-study-reference-index/1.0"] = "kakao-study-reference-index/1.0"
    study_id: StudyId
    study_revision_id: StudyRevisionId
    reference_images: tuple[KakaoStoredReference, ...] = Field(max_length=MAX_REFERENCE_COUNT)

    @model_validator(mode="after")
    def exact_index(self) -> Self:
        ids = {ref.reference_image_id for ref in self.reference_images}
        counts = Counter(ref.question_revision_id for ref in self.reference_images)
        if len(ids) != len(self.reference_images) or any(
            count > MAX_REFERENCES_PER_QUESTION for count in counts.values()
        ):
            raise ValueError("KAKAO_STUDY_REFERENCE_INVALID")
        _closed(self)
        return self


class KakaoStudyReferenceList(_ReferenceValue):
    schema_version: Literal["kakao-study-reference-list/1.0"] = "kakao-study-reference-list/1.0"
    study_id: StudyId
    study_revision_id: StudyRevisionId
    reference_images: tuple[KakaoReferencePreview, ...] = Field(max_length=MAX_REFERENCE_COUNT)


class KakaoStudyReferenceImage(_ReferenceValue):
    schema_version: Literal["kakao-study-reference-image/1.0"] = "kakao-study-reference-image/1.0"
    study_id: StudyId
    study_revision_id: StudyRevisionId
    reference_image_id: ReferenceImageId
    content_b64: _Base64
