"""Read exact Notion unit observations for occurrence-backed Integrated Science Items."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from eom_catalog_contracts import load_integrated_science_editorial_outline
from eom_catalog_contracts.past_exam_unit_review import load_past_exam_notion_unit_review
from eom_identifiers import content_sha256
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from .external_item_models import (
    ExternalItemImportRecord,
    ExternalItemSourceRecord,
    ExternalItemSourceRevisionRecord,
)
from .knowledge_graph_models import AssessmentItemOccurrenceReferenceRecord

_NAMESPACE = "notion-integrated-science"
# The observation is the known Notion A:AF layout, not just a matching label.
_IDENTITY_HEADERS = {
    0: "No.",
    14: "Grade",
    15: "Month",
    16: "Tag - 대단원",
    17: "Tag - 중단원",
    18: "Year",
    24: "분류",
}


@dataclass(frozen=True, slots=True)
class NotionPastExamUnit:
    source_revision_id: str
    observation_sha256: str
    major_unit: str
    middle_unit: str
    curriculum_keys: frozenset[str]
    reviewed: bool = False


@dataclass(frozen=True, slots=True)
class PastExamOriginalUnits:
    snapshot_id: str
    by_analysis: Mapping[str, NotionPastExamUnit]

    def __post_init__(self) -> None:
        object.__setattr__(self, "by_analysis", MappingProxyType(dict(self.by_analysis)))

    def cursor_sha256(self) -> str:
        return content_sha256(
            {
                run_id: (
                    unit.source_revision_id,
                    unit.observation_sha256,
                    tuple(sorted(unit.curriculum_keys)),
                    unit.reviewed,
                )
                for run_id, unit in self.by_analysis.items()
            }
        )

    def matching_analyses(self, unit_key: str) -> tuple[str, ...]:
        return tuple(
            run_id for run_id, unit in self.by_analysis.items() if unit_key in unit.curriculum_keys
        )


# Callers supply only the grade-one Integrated Science scope from the two owners.
type ExamPosition = tuple[int, int, int]
type OccurrencePlacement = tuple[int, int, int, str, str]


@dataclass(frozen=True, slots=True)
class NotionWorkbookRowPin:
    workbook_sha256: str
    mapping_sha256: str
    row_number: int
    external_number: str


@dataclass(frozen=True, slots=True)
class NotionObservation:
    year: str
    month: str
    number: str
    revision_id: str
    digest: str
    major_unit: str | None
    middle_unit: str | None
    workbook_row: NotionWorkbookRowPin | None = None


def resolve_notion_past_exam_units(
    placements: Iterable[OccurrencePlacement], observations: Iterable[NotionObservation]
) -> dict[str, NotionPastExamUnit]:
    """Join once on calendar year, month and printed number; reject either ambiguity."""
    occurrences_by_date: dict[tuple[int, int], set[str]] = defaultdict(set)
    positions: dict[ExamPosition, list[str]] = defaultdict(list)
    for year, month, number, occurrence_revision_id, analysis_id in placements:
        occurrences_by_date[year, month].add(occurrence_revision_id)
        positions[year, month, number].append(analysis_id)

    outline = load_integrated_science_editorial_outline()
    by_key = {unit.key: unit for unit in outline.units}
    paths = {
        unit.key: (parent.label, unit.label, frozenset({parent.parent_key, parent.key, unit.key}))
        for unit in outline.units
        if unit.level == "MIDDLE"
        for parent in (by_key[unit.parent_key],)
    }
    by_labels = {(path[0], path[1]): path for path in paths.values()}
    review = load_past_exam_notion_unit_review()
    decisions = {item.row_number: item for item in review.decisions}
    counts: Counter[ExamPosition] = Counter()
    originals: dict[ExamPosition, NotionPastExamUnit] = {}
    for observation in observations:
        calendar = (observation.year.strip(), observation.month.strip())
        if any(not value.isascii() or not value.isdigit() or len(value) > 4 for value in calendar):
            continue
        year, month = (int(value) for value in calendar)
        raw_number = observation.number.strip()
        pin = observation.workbook_row
        decision = (
            decisions.get(pin.row_number)
            if pin is not None
            and pin.workbook_sha256 == review.workbook_sha256
            and pin.mapping_sha256 == review.mapping_sha256
            else None
        )
        major, middle = observation.major_unit, observation.middle_unit
        if decision is not None and (
            pin is None
            or decision.external_number != pin.external_number
            or (decision.administration_year, decision.administration_month) != (year, month)
            or decision.observed_item_number != raw_number
            or (decision.observed_major_unit, decision.observed_middle_unit) != (major, middle)
        ):
            decision = None
        if raw_number.isascii() and raw_number.isdigit() and len(raw_number) <= 4:
            number = int(raw_number)
        elif decision is not None:
            number = decision.item_number
        else:
            continue
        key = (year, month, number)
        counts[key] += 1
        if counts[key] != 1:
            continue
        chosen = by_labels.get((major, middle)) if major and middle else None
        if decision is not None:
            chosen = paths[decision.selected_unit_key]
        if chosen is not None:
            originals[key] = NotionPastExamUnit(
                observation.revision_id,
                observation.digest,
                *chosen,
                reviewed=decision is not None,
            )

    return {
        run_ids[0]: unit
        for key, unit in originals.items()
        if counts[key] == 1
        and len(occurrences_by_date.get((key[0], key[1]), ())) == 1
        and len(run_ids := positions.get(key, [])) == 1
    }


def read_past_exam_original_units(
    session: Session, snapshot_id: str, *, source_read_permitted: bool
) -> PastExamOriginalUnits:
    if not source_read_permitted:
        return PastExamOriginalUnits(snapshot_id, {})
    source = ExternalItemSourceRecord
    revision = ExternalItemSourceRevisionRecord
    intake = ExternalItemImportRecord
    cells = revision.cells
    headers = intake.mapping_document["column_headers"]
    observations = (
        select(
            cells[18]["raw_text"].as_string(),
            cells[15]["raw_text"].as_string(),
            cells[0]["raw_text"].as_string(),
            revision.revision_id,
            revision.observation_sha256,
            revision.unit_major,
            revision.unit_minor,
            intake.workbook_sha256,
            intake.mapping_sha256,
            revision.row_number,
            revision.external_number,
        )
        .select_from(intake)
        .join(revision, revision.import_id == intake.import_id)
        .join(
            source,
            and_(
                source.source_id == revision.source_id,
                source.current_revision_id == revision.revision_id,
            ),
        )
        .where(
            source.source_namespace == _NAMESPACE,
            intake.source_namespace == _NAMESPACE,
            intake.state == "COMPLETED",
            intake.mapping_document["mapping_sha256"].as_string() == intake.mapping_sha256,
            *(
                headers[index]["label"].as_string() == label
                for index, label in _IDENTITY_HEADERS.items()
            ),
            revision.grade_label == "1",
            cells[24]["raw_text"].as_string() == "기출변형",
        )
    )
    placement = AssessmentItemOccurrenceReferenceRecord
    placements = select(
        placement.administration_year,
        placement.administration_month,
        placement.item_number,
        placement.assessment_occurrence_revision_id,
        placement.analysis_run_id,
    ).where(
        placement.graph_snapshot_revision_id == snapshot_id,
        placement.target_school_level == "HIGH_SCHOOL",
        placement.target_grade == 1,
        placement.subject_key == "integrated-science",
    )
    placement_rows = session.execute(placements).tuples()
    rows = session.execute(observations).tuples()
    original = resolve_notion_past_exam_units(
        placement_rows,
        (
            NotionObservation(
                year or "",
                mo or "",
                no or "",
                rev,
                sha,
                major,
                middle,
                NotionWorkbookRowPin(book, mapping, row, ext),
            )
            for year, mo, no, rev, sha, major, middle, book, mapping, row, ext in rows
        ),
    )
    return PastExamOriginalUnits(snapshot_id, original)
