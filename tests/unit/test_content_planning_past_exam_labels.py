"""Excel projects past-exam labels from the saved Graph and Item pair."""

from eom_catalog_contracts.curated_document_slots import ResolvedCuratedSlot
from eom_catalog_service.content_planning_read import _slot_labels
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from tests.unit.content_planning_fixtures import identifier, item_target, slot


def test_saved_exam_slots_use_pinned_source_label_without_changing_other_slots():
    old_graph, new_graph, other_graph = (identifier("graphrev", n) for n in (1, 2, 3))
    exam_item, created_item, ambiguous_item, unlinked_item = (
        identifier("itemrev", n) for n in (1, 2, 3, 4)
    )
    long_exam = "기" * 512

    def exam_target(item: int, graph: str) -> dict:
        return {
            **item_target(item),
            "placement_kind": "PAST_EXAM_ITEM_REVISION",
            "graph_snapshot_revision_id": graph,
        }

    slots = tuple(
        ResolvedCuratedSlot.model_validate(slot(position, target=target))
        for position, target in enumerate(
            (
                exam_target(1, old_graph),
                exam_target(1, old_graph),
                exam_target(1, new_graph),
                item_target(2),
                exam_target(3, old_graph),
                exam_target(4, old_graph),
                {"placement_kind": "EMPTY"},
            ),
            start=1,
        )
    )
    before = tuple(row.model_dump() for row in slots)
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        # Exercise the actual relational query using a synthetic, minimal projection schema.
        conn.exec_driver_sql(
            "CREATE TABLE item_revisions (item_revision_id TEXT, metadata_json JSON)"
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE assessment_item_occurrence_references (
                graph_snapshot_revision_id TEXT, item_revision_id TEXT,
                occurrence_display_label TEXT, item_number INTEGER
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO item_revisions VALUES (?, ?)",
            [
                (exam_item, '{"title":"다른 표시 이름","external_number":"12345"}'),
                (created_item, '{"title":"창작 문항 제목","external_number":"12567"}'),
                (ambiguous_item, '{"title":"저장된 제목"}'),
                (unlinked_item, "{}"),
            ],
        )
        conn.exec_driver_sql(
            "INSERT INTO assessment_item_occurrence_references VALUES (?, ?, ?, ?)",
            [
                (old_graph, exam_item, "2021학년도 9월 고1 전국연합학력평가 통합과학", 6),
                (old_graph, exam_item, "2021학년도 9월 고1 전국연합학력평가 통합과학", 6),
                (new_graph, exam_item, long_exam, 15),
                (old_graph, created_item, "비기출 슬롯에 표시하면 안 되는 시험", 7),
                (old_graph, ambiguous_item, "시험 A", 3),
                (old_graph, ambiguous_item, "시험 B", 4),
                (other_graph, unlinked_item, "다른 Graph의 시험", 2),
            ],
        )
    statements = []
    event.listen(engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
    with Session(engine) as session:
        labels = _slot_labels(session, slots)
        assert len(statements) == 2
        assert [label.placement_id for label in labels] == [row.placement_id for row in slots]
        assert [label.title for label in labels] == [
            "2021학년도 9월 고1 전국연합학력평가 통합과학 · 6번",
            "2021학년도 9월 고1 전국연합학력평가 통합과학 · 6번",
            long_exam[:506] + " · 15번",
            "창작 문항 제목",
            "저장된 제목",
            "기출 문항",
            "빈 자리",
        ]
        assert labels[0].external_number == "12345"
        assert labels[3].external_number == "12567"
        assert tuple(row.model_dump() for row in slots) == before
        statements.clear()
        assert _slot_labels(session, (slots[3], slots[-1])) == (labels[3], labels[-1])
        assert len(statements) == 1
    engine.dispose()
