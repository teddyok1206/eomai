"""Real JSONB lookup with synthetic rows; transaction-local tables only."""

import json
from pathlib import Path

import pytest
from eom_catalog_contracts.past_exam_unit_review import load_past_exam_notion_unit_review
from eom_catalog_service.past_exam_original_units import read_past_exam_original_units
from sqlalchemy import text
from sqlalchemy.orm import Session

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def test_past_exam_classification_reads_only_exact_completed_current_notion_rows(
    db_session: Session,
) -> None:
    execute = db_session.execute
    for definition in (
        "external_item_imports (import_id text, source_namespace text, state text,"
        " mapping_document jsonb, mapping_sha256 text, workbook_sha256 text)",
        "external_item_sources (source_id text, source_namespace text, current_revision_id text)",
        "external_item_source_revisions (revision_id text, source_id text, import_id text,"
        " cells jsonb, observation_sha256 text, grade_label text,"
        " unit_major text, unit_minor text, row_number int, external_number text)",
        "assessment_item_occurrence_references (graph_snapshot_revision_id text,"
        " administration_year int, administration_month int, target_school_level text,"
        " target_grade int, subject_key text, item_number int,"
        " assessment_occurrence_revision_id text, analysis_run_id text)",
    ):
        execute(text(f"CREATE TEMP TABLE {definition} ON COMMIT DROP"))
    document = (ROOT / "config/external-item-notion-integrated-science-mapping.v1.json").read_text()
    mapping = json.loads(document)
    review = load_past_exam_notion_unit_review()
    execute(
        text(
            "INSERT INTO external_item_imports VALUES"
            " ('import', 'notion-integrated-science', 'COMPLETED',"
            " CAST(:map AS jsonb), :sha,:book),"
            " ('pending', 'notion-integrated-science', 'IMPORTING',"
            " CAST(:map AS jsonb), :sha,:book)"
        ),
        {"map": document, "sha": mapping["mapping_sha256"], "book": review.workbook_sha256},
    )
    for source, revision, import_id, grade, number, kind, current in (
        ("one", "rev1", "import", "1", "1", "기출변형", True),
        ("one", "rev1-stale", "import", "1", "1", "기출변형", False),
        ("two", "rev2", "pending", "1", "2", "기출변형", True),
        ("three", "rev3", "import", "1", "3", "자유출제", True),
        ("four", "rev4", "import", "02_생명과학", "4", "기출변형", True),
        ("reviewed", "rev5", "import", "1", "23", "기출변형", True),
        ("reviewed-number", "rev6", "import", "1", "2`", "기출변형", True),
    ):
        if current:
            execute(
                text(
                    "INSERT INTO external_item_sources VALUES "
                    " (:source, 'notion-integrated-science', :revision)"
                ),
                {"source": source, "revision": revision},
            )
        raw = [{"raw_text": ""} for _ in range(32)]
        reviewed_unit = source == "reviewed"
        reviewed_number = source == "reviewed-number"
        for index, value in {
            0: number,
            15: "6" if reviewed_unit or reviewed_number else "9",
            18: {"reviewed": "2025", "reviewed-number": "2022"}.get(source, "2024"),
            24: kind,
        }.items():
            raw[index]["raw_text"] = value
        execute(
            text(
                "INSERT INTO external_item_source_revisions VALUES"
                " (:revision,:source,:import,CAST(:cells AS jsonb),:sha,:grade,:major,:middle,"
                " :row_number,:external_number)"
            ),
            {
                "revision": revision,
                "source": source,
                "import": import_id,
                "cells": json.dumps(raw),
                "sha": "sha256:" + "1" * 64,
                "grade": grade,
                "major": "시스템과 상호작용",
                "middle": "물과 탄소의 순환" if reviewed_unit else "중력장 내의 운동",
                "row_number": {"reviewed": 1090, "reviewed-number": 304}.get(source, 2),
                "external_number": {"reviewed": "11251", "reviewed-number": "12187"}.get(
                    source, "12345"
                ),
            },
        )
    execute(
        text(
            "INSERT INTO assessment_item_occurrence_references VALUES"
            " ('snapshot',2024,9,'HIGH_SCHOOL',1,'integrated-science',1,'exam','one'),"
            " ('snapshot',2024,9,'HIGH_SCHOOL',1,'integrated-science',2,'exam','two'),"
            " ('snapshot',2024,9,'HIGH_SCHOOL',1,'integrated-science',3,'exam','three'),"
            " ('snapshot',2024,9,'HIGH_SCHOOL',1,'integrated-science',4,'exam','four'),"
            " ('another',2024,9,'HIGH_SCHOOL',1,'integrated-science',1,'exam','other'),"
            " ('snapshot',2025,6,'HIGH_SCHOOL',1,'integrated-science',23,'exam-2025','reviewed'),"
            " ('snapshot',2022,6,'HIGH_SCHOOL',1,'integrated-science',2,'exam-2022','reviewed-number')"
        )
    )
    result = read_past_exam_original_units(db_session, "snapshot", source_read_permitted=True)
    assert set(result.by_analysis) == {"one", "reviewed", "reviewed-number"}
    assert result.by_analysis["one"].source_revision_id == "rev1"
    assert not result.by_analysis["one"].reviewed
    assert result.by_analysis["reviewed"].reviewed
    assert result.by_analysis["reviewed"].middle_unit == "지구시스템의 구성과 상호작용"
    assert result.by_analysis["reviewed-number"].reviewed
    assert result.by_analysis["reviewed-number"].middle_unit == "중력장 내의 운동"
