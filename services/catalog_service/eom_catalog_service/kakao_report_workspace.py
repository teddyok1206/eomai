"""Current-authorized UI projections of one student's immutable report draft."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from eom_catalog_contracts.kakao_report_evidence import ReportPhotoReference
from eom_catalog_contracts.kakao_report_requests import KakaoReportBatchCreate
from eom_catalog_contracts.kakao_report_review import KakaoReportGroupReview
from eom_kakao_archive_contracts.report_workspace import (
    ReportAdoptIntent,
    ReportAdoptOutcome,
    ReportBatchOutcome,
    ReportBatchQuery,
    ReportCreateIntent,
    ReportDraft,
    ReportDraftMessage,
    ReportDraftPhoto,
    ReportDraftQuery,
    ReportIntent,
    ReportListQuery,
    ReportOutcome,
    ReportPhotoDescriptor,
    ReportPhotoQuery,
)
from eom_operator_identity import ActorContext

from .artifacts import CatalogArtifactService, VerifiedArtifactMemberStream
from .kakao_archive_authorization import KakaoArchiveError
from .kakao_report_batch_execution import KakaoReportBatchExecution, OpenedKakaoReportDraft
from .kakao_report_batch_service import KakaoReportBatchService

if TYPE_CHECKING:
    from .kakao_question_service import KakaoQuestionService


@dataclass(frozen=True, slots=True)
class ReportPhotoStream:
    descriptor: ReportPhotoDescriptor
    member: VerifiedArtifactMemberStream


def _project_draft(
    opened: OpenedKakaoReportDraft, *, binding: str, batch: str, child: str
) -> tuple[ReportDraft, dict[str, ReportPhotoReference]]:
    prepared, evidence = opened.prepared, opened.draft
    show = set(evidence.unresolved_message_keys)
    for group in evidence.groups:
        show.update(group.student_message_keys)
        show.update(group.reply_message_keys)
    messages = tuple(
        ReportDraftMessage(
            key=entry.key,
            text=entry.text,
            local_date=entry.local_date,
            time_basis=entry.time_basis,
            known_role=entry.known_role,
            kind=entry.kind,
        )
        for entry in prepared.work.messages
        if entry.key in show
    )
    proposed = {candidate.photo_key: candidate for candidate in evidence.photo_candidates}
    photos: list[ReportDraftPhoto] = []
    references: dict[str, ReportPhotoReference] = {}
    for alias, original in zip(prepared.work.photos, prepared.index.photos, strict=True):
        candidate = proposed.get(alias.key)
        if alias.existing_message_key is not None:
            if alias.existing_message_key not in show:
                # An original attachment of an out-of-period context message is
                # not part of the displayed report, but still exists in archive.
                continue
            view = ReportDraftPhoto(
                key=alias.key,
                relationship="SOURCE",
                message_key=alias.existing_message_key,
                reason=None,
            )
        elif candidate is not None and candidate.reason != "UNCERTAIN":
            view = ReportDraftPhoto(
                key=alias.key,
                relationship="SUGGESTED",
                message_key=candidate.message_key,
                reason=candidate.reason,
            )
        else:
            view = ReportDraftPhoto(
                key=alias.key, relationship="UNLINKED", message_key=None, reason=None
            )
        photos.append(view)
        references[view.key] = original
    for ordinal, original in enumerate(prepared.index.unplaced_photos, 1):
        key = f"U{ordinal:04d}"
        photos.append(
            ReportDraftPhoto(key=key, relationship="UNLINKED", message_key=None, reason=None)
        )
        references[key] = original
    return (
        ReportDraft(
            source_binding_id=binding,
            batch_id=batch,
            child_id=child,
            student_id=prepared.index.selection.student_id,
            student_name=opened.student_name,
            period=prepared.work.period,
            groups=evidence.groups,
            messages=messages,
            photos=tuple(photos),
            unresolved_message_keys=evidence.unresolved_message_keys,
            media_incomplete=prepared.index.media_incomplete,
        ),
        references,
    )


class KakaoReportWorkspace:
    def __init__(
        self,
        batches: KakaoReportBatchService,
        execution: KakaoReportBatchExecution,
        artifacts: CatalogArtifactService,
        *,
        questions: KakaoQuestionService | None = None,
    ) -> None:
        self._batches, self._execution, self._artifacts = batches, execution, artifacts
        self._questions = questions

    def execute(
        self, actor: ActorContext, intent: ReportIntent
    ) -> ReportOutcome | ReportPhotoStream:
        if isinstance(intent, ReportCreateIntent):
            return ReportBatchOutcome(
                batch=self._batches.create(
                    actor,
                    KakaoReportBatchCreate.model_validate(intent.command.model_dump(mode="json")),
                    idempotency_key=intent.idempotency_key,
                )
            )
        if isinstance(intent, ReportListQuery):
            return self._batches.history(actor, intent.source_binding_id, intent.before_batch_id)
        if isinstance(intent, ReportBatchQuery):
            return ReportBatchOutcome(
                batch=self._batches.get(actor, intent.source_binding_id, intent.batch_id)
            )
        if isinstance(intent, ReportAdoptIntent):
            return self._adopt(actor, intent)
        opened = self._execution.reopen_draft(
            actor, intent.source_binding_id, intent.batch_id, intent.child_id
        )
        view, references = _project_draft(
            opened, binding=intent.source_binding_id, batch=intent.batch_id, child=intent.child_id
        )
        if isinstance(intent, ReportDraftQuery):
            return view
        assert isinstance(intent, ReportPhotoQuery)
        photo = references.get(intent.photo_key)
        if photo is None:
            raise KakaoArchiveError("KAKAO_REPORT_PHOTO_UNAVAILABLE")
        return self._open_photo(actor, opened, intent, photo)

    def _adopt(self, actor: ActorContext, intent: ReportAdoptIntent) -> ReportAdoptOutcome:
        if self._questions is None:
            raise KakaoArchiveError("CATALOG_APPLICATION_UNAVAILABLE")
        command = intent.command
        opened = self._execution.reopen_draft(
            actor, command.source_binding_id, command.batch_id, command.child_id
        )
        try:
            review = KakaoReportGroupReview.model_validate(
                {
                    **command.model_dump(mode="json", exclude={"schema_version"}),
                    "expected_result_sha256": opened.result.sha256,
                }
            )
        except ValueError:
            raise KakaoArchiveError("KAKAO_REPORT_REVIEW_SELECTION_INVALID") from None
        result = self._questions.create_report_question(
            actor,
            review,
            opened=opened,
            authorize_draft=lambda: self._execution.reauthorize_draft(actor, opened),
            idempotency_key=intent.idempotency_key,
        )
        question = result.question
        return ReportAdoptOutcome(
            source_binding_id=question.source_binding_id,
            batch_id=command.batch_id,
            child_id=command.child_id,
            group_ordinal=command.group_ordinal,
            room_id=question.room_id,
            question_id=question.question_id,
            question_revision_id=question.question_revision_id,
            replayed=result.replayed,
        )

    def _open_photo(
        self,
        actor: ActorContext,
        opened: OpenedKakaoReportDraft,
        intent: ReportPhotoQuery,
        photo: ReportPhotoReference,
    ) -> ReportPhotoStream:
        pointer = photo.original
        descriptor = ReportPhotoDescriptor.model_validate(
            dict(
                source_binding_id=intent.source_binding_id,
                batch_id=intent.batch_id,
                child_id=intent.child_id,
                photo_key=intent.photo_key,
                media_type=pointer.media_type,
                sha256=pointer.sha256,
                content_length=photo.byte_count,
            )
        )
        try:
            member = self._artifacts.open_verified_member(
                artifact_id=pointer.artifact_id,
                revision_id=pointer.artifact_revision_id,
                member_path=pointer.member_path,
                schema_ref=pointer.schema_ref,
                media_type=pointer.media_type,
                sha256=pointer.sha256,
                max_bytes=photo.byte_count,
            )
        except (ValueError, OSError):
            raise KakaoArchiveError("KAKAO_REPORT_PHOTO_UNAVAILABLE") from None
        try:
            if member.content_length != descriptor.content_length:
                raise KakaoArchiveError("KAKAO_REPORT_PHOTO_UNAVAILABLE")
            self._execution.reauthorize_draft(actor, opened)
        except BaseException:
            member.stream.close()
            raise
        return ReportPhotoStream(descriptor, member)
