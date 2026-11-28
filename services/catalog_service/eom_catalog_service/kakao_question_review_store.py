"""Resolve question-scoped Artifact receipts, not a second question database."""

from collections.abc import Mapping
from dataclasses import dataclass

from eom_catalog_contracts.kakao_question import KakaoQuestionManifest
from eom_catalog_contracts.kakao_report_review_receipt import (
    REPORT_REVIEW_LINKS_MEMBER,
    REPORT_REVIEW_LINKS_REF,
    REPORT_REVIEW_RECEIPT_MEMBER,
    REPORT_REVIEW_RECEIPT_REF,
    KakaoReportReviewLinks,
    KakaoReportReviewReceipt,
)
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_orchestrator.models import ArtifactRevisionRecord
from eom_protocol.artifact_members import ArtifactMemberPointer
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from .artifacts import CatalogArtifactService
from .kakao_archive_authorization import KakaoArchiveError
from .kakao_question_models import KakaoQuestionRecord, KakaoQuestionRevisionRecord
from .kakao_question_publication import MAX_REVIEW_MEMBER_BYTES
from .kakao_question_review_facts import KakaoQuestionReviewFacts
from .kakao_report_review_evidence import resolve_review_receipt_rows
from .kakao_source_pointers import (
    kakao_json_sibling_pointer,
    validate_source_pointer_metadata_batch,
)
from .kakao_source_service import AcceptedKakaoQuestionSource

_INVALID = "KAKAO_ARCHIVE_STORED_QUESTION_INVALID"


@dataclass(frozen=True, slots=True)
class StoredQuestionReview:
    receipts: tuple[ArtifactMemberPointer, ...] = ()
    dependencies: tuple[ArtifactMemberPointer, ...] = ()

    def successor(self) -> KakaoReportReviewLinks | None:
        return KakaoReportReviewLinks(receipts=self.receipts) if self.receipts else None


def question_review_member(
    primary: ArtifactMemberPointer, revision: ArtifactRevisionRecord
) -> ArtifactMemberPointer | None:
    receipt = kakao_json_sibling_pointer(
        primary,
        revision,
        member_path=REPORT_REVIEW_RECEIPT_MEMBER,
        schema_ref=REPORT_REVIEW_RECEIPT_REF,
    )
    links = kakao_json_sibling_pointer(
        primary,
        revision,
        member_path=REPORT_REVIEW_LINKS_MEMBER,
        schema_ref=REPORT_REVIEW_LINKS_REF,
    )
    if receipt is not None and links is not None:
        raise KakaoArchiveError(_INVALID)
    return receipt or links


def _read(artifacts: CatalogArtifactService, pointer: ArtifactMemberPointer) -> bytes:
    return artifacts.read_member(
        artifact_id=pointer.artifact_id,
        revision_id=pointer.artifact_revision_id,
        member_path=pointer.member_path,
        schema_ref=pointer.schema_ref,
        media_type=pointer.media_type,
        sha256=pointer.sha256,
        max_bytes=MAX_REVIEW_MEMBER_BYTES,
    )


def read_question_review_pins(
    artifacts: CatalogArtifactService, member: ArtifactMemberPointer | None
) -> tuple[ArtifactMemberPointer, ...]:
    if member is None:
        return ()
    if member.schema_ref == REPORT_REVIEW_RECEIPT_REF:
        return (member,)
    try:
        raw = _read(artifacts, member)
        links = KakaoReportReviewLinks.model_validate_json(raw)
        if (
            raw != canonical_json_bytes(links.model_dump(mode="json"))
            or sha256_bytes(raw) != member.sha256
        ):
            raise ValueError(_INVALID)
        return links.receipts
    except (ValueError, OSError):
        raise KakaoArchiveError(_INVALID) from None


def authorize_question_review_pins(
    session: Session, *, owner: str, binding: str, pointers: tuple[ArtifactMemberPointer, ...]
) -> None:
    """All original receipts must belong to exact registered question revisions in this scope."""
    if not pointers:
        return
    revision = KakaoQuestionRevisionRecord
    head = KakaoQuestionRecord
    ids = {(pointer.artifact_id, pointer.artifact_revision_id) for pointer in pointers}
    rows = session.execute(
        select(revision.manifest_artifact_id, revision.manifest_artifact_revision_id)
        .join(head, head.question_id == revision.question_id)
        .where(
            head.owner_operator_id == owner,
            head.source_binding_id == binding,
            revision.previous_revision_id.is_(None),
            tuple_(revision.manifest_artifact_id, revision.manifest_artifact_revision_id).in_(ids),
        )
    ).all()
    metadata = validate_source_pointer_metadata_batch(session, pointers)
    if set(rows) != ids or any(
        logical.artifact_type != "kakao-question-manifest" for logical, _ in metadata.values()
    ):
        raise KakaoArchiveError(_INVALID)


def read_question_review_receipt(
    artifacts: CatalogArtifactService, pointer: ArtifactMemberPointer
) -> KakaoReportReviewReceipt:
    try:
        raw = _read(artifacts, pointer)
        receipt = KakaoReportReviewReceipt.model_validate_json(raw)
        if (
            raw != canonical_json_bytes(receipt.model_dump(mode="json"))
            or sha256_bytes(raw) != pointer.sha256
        ):
            raise ValueError(_INVALID)
        return receipt
    except (ValueError, OSError):
        raise KakaoArchiveError(_INVALID) from None


def resolve_question_review(
    question: KakaoQuestionManifest,
    *,
    member: ArtifactMemberPointer | None,
    pointers: tuple[ArtifactMemberPointer, ...],
    receipts: Mapping[ArtifactMemberPointer, KakaoReportReviewReceipt],
    sources: Mapping[str, AcceptedKakaoQuestionSource],
) -> tuple[StoredQuestionReview, KakaoQuestionReviewFacts]:
    references = {pin.normalization_revision_id: pin for pin in question.sources}
    views = []
    dependencies = [] if member is None else [member]
    for pointer in pointers:
        receipt = receipts[pointer]
        source = sources.get(receipt.source.source_revision_id)
        student = question.student
        if (
            source is None
            or student is None
            or (receipt.reviewed_by, receipt.review.source_binding_id, receipt.source.room_id)
            != (question.created_by, question.source_binding_id, question.room_id)
            or (
                receipt.student_id,
                receipt.student_display_revision_id,
                receipt.source.mapping_revision_id,
            )
            != (
                student.student_id,
                student.student_display_revision_id,
                student.room_mapping_revision_id,
            )
            or receipt.reviewed_at > question.created_at
            or (
                pointer == member
                and (
                    receipt.reviewed_at != question.created_at
                    or question.previous_revision_id is not None
                )
            )
            or references.get(source.normalization.normalization_revision_id)
            != source.resolved.reference
        ):
            raise KakaoArchiveError(_INVALID)
        rows = resolve_review_receipt_rows(receipt, material=source)
        views.append(
            KakaoQuestionReviewFacts.from_rows(source.normalization.normalization_revision_id, rows)
        )
        dependencies.extend((pointer, *receipt.references()))
    return StoredQuestionReview(
        pointers, tuple(dict.fromkeys(dependencies))
    ), KakaoQuestionReviewFacts.combine(views)
