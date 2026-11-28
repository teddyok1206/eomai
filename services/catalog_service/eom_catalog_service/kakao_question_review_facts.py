"""Scoped interpretation of original rows, derived only after owner validation."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from eom_catalog_contracts.kakao_archive import KakaoNormalizedMessage
from eom_catalog_contracts.kakao_report_evidence import ReportPhotoReference
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_protocol.artifact_members import ArtifactMemberPointer

type QuestionRole = Literal["student", "staff"]
type RowKey = tuple[str, int]
type PhotoKey = tuple[str, str]


@dataclass(frozen=True, slots=True)
class KakaoReviewedSourceRow:
    source: KakaoNormalizedMessage = field(repr=False)
    occurrence_id: str
    role: QuestionRole
    confirmed_photos: tuple[ReportPhotoReference, ...]


@dataclass(frozen=True, slots=True)
class ConfirmedQuestionPhoto:
    normalization_revision_id: str
    row_ordinal: int
    attachment_id: str
    attachment_revision_id: str
    pointer: ArtifactMemberPointer


@dataclass(frozen=True, slots=True)
class KakaoQuestionReviewFacts:
    roles: Mapping[RowKey, QuestionRole] = field(default_factory=lambda: MappingProxyType({}))
    photos: Mapping[PhotoKey, ConfirmedQuestionPhoto] = field(
        default_factory=lambda: MappingProxyType({})
    )

    @classmethod
    def from_rows(
        cls, normalization_id: str, rows: tuple[KakaoReviewedSourceRow, ...]
    ) -> "KakaoQuestionReviewFacts":
        roles = {(normalization_id, row.source.row_ordinal): row.role for row in rows}
        photos: dict[PhotoKey, ConfirmedQuestionPhoto] = {}
        for row in rows:
            for photo in row.confirmed_photos:
                # The accepted capture occurrence is the identity, not a filename,
                # a per-report alias, or this reviewer's chosen target message.
                if photo.review_evidence is None or photo.review_ordinal is None:
                    raise ValueError("KAKAO_ARCHIVE_REVIEW_EVIDENCE_CONFLICT")
                identity = canonical_json_bytes(
                    {
                        "source_revision_id": photo.source_revision_id,
                        "evidence": photo.review_evidence.model_dump(mode="json"),
                        "ordinal": photo.review_ordinal,
                    }
                )
                attachment_id = "kakaoattachment_" + sha256_bytes(identity)[7:39]
                revision_hash = sha256_bytes(
                    canonical_json_bytes(
                        {
                            "attachment_id": attachment_id,
                            "original": photo.original.model_dump(mode="json"),
                        }
                    )
                )
                observation = ConfirmedQuestionPhoto(
                    normalization_id,
                    row.source.row_ordinal,
                    attachment_id,
                    "kakaoattachmentrev_" + revision_hash[7:39],
                    photo.original,
                )
                if photos.setdefault((normalization_id, attachment_id), observation) != observation:
                    raise ValueError("KAKAO_ARCHIVE_REVIEW_EVIDENCE_CONFLICT")
        return cls(MappingProxyType(roles), MappingProxyType(photos))

    @classmethod
    def combine(cls, views: Iterable["KakaoQuestionReviewFacts"]) -> "KakaoQuestionReviewFacts":
        """Only use for an explicit composition of already authorized questions."""
        roles: dict[RowKey, QuestionRole] = {}
        photos: dict[PhotoKey, ConfirmedQuestionPhoto] = {}
        # One capture occurrence cannot be assigned to two different source rows.
        by_attachment: dict[str, ConfirmedQuestionPhoto] = {}
        for view in views:
            for key, role in view.roles.items():
                if roles.setdefault(key, role) != role:
                    raise ValueError("KAKAO_ARCHIVE_REVIEW_EVIDENCE_CONFLICT")
            for photo_key, photo in view.photos.items():
                if by_attachment.setdefault(photo.attachment_id, photo) != photo:
                    raise ValueError("KAKAO_ARCHIVE_REVIEW_EVIDENCE_CONFLICT")
                photos[photo_key] = photo
        return cls(MappingProxyType(roles), MappingProxyType(photos))


NO_QUESTION_REVIEW = KakaoQuestionReviewFacts()
