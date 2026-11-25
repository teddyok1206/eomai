from dataclasses import replace
from unittest.mock import Mock

import pytest
from eom_catalog_contracts.past_exam_unit_review import load_past_exam_notion_unit_review
from eom_catalog_service.past_exam_original_units import (
    NotionObservation,
    NotionWorkbookRowPin,
    PastExamOriginalUnits,
    read_past_exam_original_units,
    resolve_notion_past_exam_units,
)


def observation(number, *, major="시스템과 상호작용", middle="중력장 내의 운동"):
    return NotionObservation(
        "2024", "9", str(number), "extitemrev_" + "1" * 32, "sha256:" + "2" * 64, major, middle
    )


def test_original_is_assigned_to_the_same_calendar_year_month_and_number():
    placements = [
        (2024, 9, 1, "exam-one", "matched"),
        (2025, 9, 1, "exam-two", "year-different"),
        (2024, 11, 1, "exam-three", "month-different"),
        (2024, 9, 2, "exam-one", "number-different"),
    ]
    units = resolve_notion_past_exam_units(placements, [observation(1)])
    assert set(units) == {"matched"}
    chosen = PastExamOriginalUnits("snapshot", units)
    assert chosen.matching_analyses("eom.is.middle.3-3") == ("matched",)
    assert chosen.matching_analyses("eom.is.large.3") == ("matched",)
    assert chosen.matching_analyses("eom.is.middle.3-4") == ()
    assert units["matched"].source_revision_id == "extitemrev_" + "1" * 32
    assert units["matched"].observation_sha256 == "sha256:" + "2" * 64


def test_ambiguous_or_unreviewed_labels_never_relabel_an_exam():
    placements = [
        (2024, 9, 1, "exam", "wrong-parent"),
        (2024, 9, 2, "exam", "unknown"),
        (2024, 9, 3, "exam", "incomplete"),
        (2024, 9, 4, "exam", "duplicate"),
    ]
    assert not resolve_notion_past_exam_units(
        placements,
        [
            observation(1, major="물질과 규칙성"),
            observation(2, middle="물과 탄소의 순환"),
            observation(3, major=None),
            observation(4),
            observation(4, middle=None),
        ],
    )
    assert not resolve_notion_past_exam_units(
        [*placements, (2024, 9, 5, "another-exam", "different-issuer-or-form")],
        [observation(4)],
    )


def test_source_permission_never_dereferences_notions_import_or_graph_rows():
    session = Mock()
    result = read_past_exam_original_units(session, "snapshot", source_read_permitted=False)
    assert not result.by_analysis
    session.execute.assert_not_called()


def test_editorial_decisions_resolve_current_outline_and_keep_their_source_pins():
    review = load_past_exam_notion_unit_review()
    positions = []
    observed = []
    for decision in review.decisions:
        year, month, number = decision.exam_position
        positions.append((year, month, number, f"exam-{year}-{month}", decision.external_number))
        observed.append(
            NotionObservation(
                str(year),
                str(month),
                decision.observed_item_number,
                f"source-{decision.row_number}",
                "sha256:" + "1" * 64,
                decision.observed_major_unit,
                decision.observed_middle_unit,
                NotionWorkbookRowPin(
                    review.workbook_sha256,
                    review.mapping_sha256,
                    decision.row_number,
                    decision.external_number,
                ),
            )
        )
    resolved = resolve_notion_past_exam_units(positions, observed)
    assert {key: (unit.major_unit, unit.middle_unit) for key, unit in resolved.items()} == {
        "11980": ("시스템과 상호작용", "충격량과 운동량"),
        "11727": ("시스템과 상호작용", "생명 시스템의 기본 단위"),
        "12187": ("시스템과 상호작용", "중력장 내의 운동"),
        "10328": ("물질과 규칙성", "지각과 생명체 구성 물질의 규칙성"),
        "11251": ("시스템과 상호작용", "지구시스템의 구성과 상호작용"),
    }
    for decision, source in zip(review.decisions, observed, strict=True):
        assigned = resolved[decision.external_number]
        assert assigned.reviewed
        assert assigned.source_revision_id == source.revision_id
        assert assigned.observation_sha256 == source.digest
        assert decision.selected_unit_key in assigned.curriculum_keys
    units = PastExamOriginalUnits("snapshot", resolved)
    assert units.matching_analyses("eom.is.middle.3-1") == ("11251",)
    assert "10328" not in units.matching_analyses("eom.is.large.3")


def test_reviewed_number_correction_requires_exact_input_and_is_still_unique():
    review = load_past_exam_notion_unit_review()
    pin = NotionWorkbookRowPin(review.workbook_sha256, review.mapping_sha256, 304, "12187")
    raw = replace(observation("2`"), year="2022", month="6", workbook_row=pin)
    placement = [(2022, 6, 2, "exam-2022", "reviewed")]
    assert resolve_notion_past_exam_units(placement, [raw])["reviewed"].reviewed
    assert not resolve_notion_past_exam_units(placement, [replace(raw, workbook_row=None)])
    assert not resolve_notion_past_exam_units(placement, [replace(raw, number="2'")])
    assert not resolve_notion_past_exam_units(placement, [replace(raw, month="9")])
    assert not resolve_notion_past_exam_units(placement, [replace(raw, middle_unit=None)])
    assert not resolve_notion_past_exam_units(placement, [raw, replace(raw, number="2")])
    assert not resolve_notion_past_exam_units(
        [*placement, (2022, 6, 3, "second-exam", "different")], [raw]
    )


@pytest.mark.parametrize(
    "change", ["workbook", "mapping", "row", "external_number", "old_tag", "item"]
)
def test_review_is_not_a_global_alias_or_a_movable_override(change):
    review = load_past_exam_notion_unit_review()
    pin = NotionWorkbookRowPin(review.workbook_sha256, review.mapping_sha256, 1090, "11251")
    pin = {
        "workbook": replace(pin, workbook_sha256="sha256:" + "2" * 64),
        "mapping": replace(pin, mapping_sha256="sha256:" + "3" * 64),
        "row": replace(pin, row_number=1091),
        "external_number": replace(pin, external_number="11252"),
    }.get(change, pin)
    observed = NotionObservation(
        "2025",
        "6",
        "24" if change == "item" else "23",
        "source",
        "sha256:" + "4" * 64,
        "시스템과 상호작용",
        "물과 탄소의 순환 수정" if change == "old_tag" else "물과 탄소의 순환",
        pin,
    )
    positions = [(2025, 6, int(observed.number), "exam", "analysis")]
    assert not resolve_notion_past_exam_units(positions, [observed])
