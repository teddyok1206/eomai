"""Restore only a printed Item score; keep the historic approved evidence pinned."""

from collections.abc import Iterable
from decimal import Decimal

from eom_catalog_contracts import AssessmentItemContent, AssessmentItemContentV1_1, ParagraphBlock
from eom_catalog_contracts.models import FrozenModel, Sha256
from eom_catalog_contracts.source_score import HalfSourcePoints, IntegerSourcePoints
from eom_hwpx_contracts.native_item_format import printed_score_suffix
from eom_identifiers import content_sha256
from pydantic import Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql.elements import ColumnElement

from .knowledge_graph_models import KnowledgeSnapshotAnalysisRecord
from .models import ItemComponentRecord, ItemRecord, ItemRevisionRecord

SCORE_RESTORATION = "printed_score_restoration"


class PrintedScoreRestoration(FrozenModel):
    base_revision_id: str = Field(pattern=r"^itemrev_[0-9a-f]{32}$")
    base_manifest_sha256: Sha256
    prior_content_sha256: Sha256
    old_points: IntegerSourcePoints | HalfSourcePoints
    printed_points: IntegerSourcePoints | HalfSourcePoints
    corrected_content_sha256: Sha256

    @property
    def registration_key(self) -> str:
        proof_sha = content_sha256(self.model_dump(mode="json"))
        return f"reviewed-item-score:{self.base_revision_id}:{proof_sha}"


def restored_printed_score_content(
    content: AssessmentItemContent | AssessmentItemContentV1_1, proof: PrintedScoreRestoration
) -> AssessmentItemContent | AssessmentItemContentV1_1:
    value = content.model_dump(mode="json")
    text = next(
        (block.text for block in reversed(content.body) if isinstance(block, ParagraphBlock)), ""
    )
    printed = printed_score_suffix(text)
    if (
        printed is None
        or Decimal(printed) != Decimal(str(proof.printed_points))
        or Decimal(str(content.score.points)) != Decimal(str(proof.old_points))
        or Decimal(str(proof.printed_points)) == Decimal(str(proof.old_points))
        or content_sha256(value) != proof.prior_content_sha256
    ):
        raise ValueError("PRINTED_ITEM_SCORE_EVIDENCE_CHANGED")
    value["score"] = {"points": proof.printed_points}
    if isinstance(proof.printed_points, str):
        value["schema_version"] = "1.1"
    model = AssessmentItemContentV1_1 if value["schema_version"] == "1.1" else AssessmentItemContent
    candidate = model.model_validate(value)
    if content_sha256(candidate.model_dump(mode="json")) != proof.corrected_content_sha256:
        raise ValueError("PRINTED_ITEM_SCORE_RESULT_CHANGED")
    return candidate


def current_printed_score_successors(session: Session, prior_ids: Iterable[str]) -> dict[str, str]:
    """A closed-world exception to a strict current-base check; no implicit revision read."""
    ids = tuple(set(prior_ids))
    if not ids:
        return {}
    return _printed_score_pairs(
        session, ItemRevisionRecord.item_revision_id.in_(ids), current_only=True
    )


def graph_printed_score_successors(session: Session, graph_snapshot_id: str) -> dict[str, str]:
    """Resolve only current score restorations of admitted members of this exact Graph."""
    graph_source = select(KnowledgeSnapshotAnalysisRecord.source_revision_id).where(
        KnowledgeSnapshotAnalysisRecord.graph_snapshot_revision_id == graph_snapshot_id,
        KnowledgeSnapshotAnalysisRecord.source_kind == "APPROVED_ITEM_REVISION",
    )
    return _printed_score_pairs(
        session, ItemRevisionRecord.item_revision_id.in_(graph_source), current_only=True
    )


def printed_score_predecessors(session: Session, corrected_ids: Iterable[str]) -> dict[str, str]:
    """Verify the exact restore lineage of selected content, even for previously saved pins."""
    ids = tuple(set(corrected_ids))
    if not ids:
        return {}
    return {
        corrected: original
        for original, corrected in _printed_score_pairs(
            session, ItemRevisionRecord.superseded_by_revision_id.in_(ids), current_only=False
        ).items()
    }


def _printed_score_pairs(
    session: Session, scope: ColumnElement[bool], *, current_only: bool
) -> dict[str, str]:
    successor = aliased(ItemRevisionRecord)
    original = aliased(ItemComponentRecord)
    corrected = aliased(ItemComponentRecord)
    statement = (
        select(
            ItemRevisionRecord.item_revision_id,
            ItemRevisionRecord.manifest_sha256,
            original.sha256,
            successor.item_revision_id,
            successor.registration_key,
            corrected.sha256,
            corrected.metadata_json,
        )
        .join(ItemRecord, ItemRecord.item_id == ItemRevisionRecord.item_id)
        .join(successor, successor.item_revision_id == ItemRevisionRecord.superseded_by_revision_id)
        .join(original, original.item_revision_id == ItemRevisionRecord.item_revision_id)
        .join(corrected, corrected.item_revision_id == successor.item_revision_id)
        .where(
            scope,
            ItemRevisionRecord.revision_state == "SUPERSEDED",
            ItemRecord.lifecycle_state == "ACTIVE",
            successor.item_id == ItemRevisionRecord.item_id,
            successor.revision_number == ItemRevisionRecord.revision_number + 1,
            successor.registration_key.like("reviewed-item-score:%"),
            original.component_type == "ITEM_CONTENT",
            original.ordinal == 0,
            corrected.component_type == "ITEM_CONTENT",
            corrected.ordinal == 0,
        )
    )
    statement = (
        statement.where(
            successor.item_revision_id == ItemRecord.current_revision_id,
            successor.revision_state == "APPROVED",
        )
        if current_only
        else statement.where(successor.revision_state.in_(("APPROVED", "SUPERSEDED")))
    )
    result = {}
    for prior, manifest, old, revision_id, key, new, metadata in session.execute(statement):
        try:
            proof = PrintedScoreRestoration.model_validate(metadata.get(SCORE_RESTORATION))
        except ValidationError:
            continue
        if (prior, manifest, old, key, new) == (
            proof.base_revision_id,
            proof.base_manifest_sha256,
            proof.prior_content_sha256,
            proof.registration_key,
            proof.corrected_content_sha256,
        ) and Decimal(str(proof.old_points)) != Decimal(str(proof.printed_points)):
            result[prior] = revision_id
    return result
