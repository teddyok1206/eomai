"""Map lossless native exam workbook cells to source numbers, labels and units."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict
from typing import Literal, cast

from eom_catalog_contracts.native_exam_intake import (
    NativeExamCell,
    NativeExamColumn,
    NativeExamSemantic,
    NativeExamWorkbookDocument,
    NativeExamWorkbookRow,
    NativeExamWorksheet,
)
from eom_catalog_contracts.workbook_cells import (
    MAX_WORKBOOK_BYTES,
    read_workbook_cells,
    workbook_column_number,
)
from eom_catalog_contracts.workbook_cells import (
    NativeExamWorkbookError as NativeExamWorkbookError,
)
from pydantic import ValidationError

_CELL = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
_HEADERS: dict[str, NativeExamSemantic] = {
    "문항번호": "QUESTION_NUMBER",
    "문항 번호": "QUESTION_NUMBER",
    "Tag(단원)": "UNIT",
    "단원": "UNIT",
    "소속 단원": "UNIT",
    "출처(파일명)": "SOURCE_LABEL",
    "출처": "SOURCE_LABEL",
    "콘텐츠(출제자명)": "AUTHOR",
    "출제자": "AUTHOR",
    "실제 배점": "POINTS",
    "배점": "POINTS",
    "난이도": "DIFFICULTY",
    "탐구 여부": "INQUIRY",
    "분류": "CLASSIFICATION",
    "학년": "GRADE",
    "과목": "SUBJECT",
    "고유번호": "EXTERNAL_NUMBER",
    "고유 번호": "EXTERNAL_NUMBER",
    "인덱스": "EXTERNAL_NUMBER",
}


def _mapping(name: str, member: str, cells: tuple[NativeExamCell, ...]) -> NativeExamWorksheet:
    by_row: dict[int, dict[str, NativeExamCell]] = defaultdict(dict)
    for cell in cells:
        match = _CELL.fullmatch(cell.reference)
        assert match is not None
        by_row[int(match[2])][match[1]] = cell
    headers = [
        (n, row)
        for n, row in by_row.items()
        if n <= 100
        and any(_HEADERS.get((c.value or "").strip()) == "QUESTION_NUMBER" for c in row.values())
    ]
    if len(headers) > 1:
        raise NativeExamWorkbookError("HEADER_AMBIGUOUS")
    if not headers:
        return NativeExamWorksheet(
            name=name,
            member_path=member,
            header_row=None,
            external_number_basis="ABSENT",
            columns=(),
            cells=cells,
            rows=(),
        )
    header_number, header = headers[0]
    columns: dict[str, NativeExamColumn] = {
        col: NativeExamColumn(
            column=col,
            header=c.value or "",
            semantic=_HEADERS.get((c.value or "").strip(), "UNMAPPED"),
        )
        for col, c in header.items()
    }
    mapped: dict[NativeExamSemantic, list[str]] = defaultdict(list)
    for col, descriptor in columns.items():
        mapped[descriptor.semantic].append(col)
    if len(mapped["QUESTION_NUMBER"]) != 1:
        raise NativeExamWorkbookError("QUESTION_COLUMN_AMBIGUOUS")
    qcol = mapped["QUESTION_NUMBER"][0]
    data = [
        (n, row)
        for n, row in by_row.items()
        if n > header_number
        and (
            (row.get(qcol) is not None and row[qcol].value not in {None, ""})
            or any(
                (row.get(col) is not None and row[col].value not in {None, ""})
                for key in cast(tuple[NativeExamSemantic, ...], ("SOURCE_LABEL", "UNIT"))
                for col in mapped[key]
            )
        )
    ]
    if not data:
        raise NativeExamWorkbookError("QUESTIONS_MISSING")
    basis: Literal["EXPLICIT_HEADER", "RIGHTMOST_UNTITLED_FIVE_DIGIT", "ABSENT"] = "ABSENT"
    if mapped["EXTERNAL_NUMBER"]:
        if len(mapped["EXTERNAL_NUMBER"]) != 1:
            raise NativeExamWorkbookError("EXTERNAL_NUMBER_AMBIGUOUS")
        basis = "EXPLICIT_HEADER"
    else:
        occupied = {c for _, row in data for c, cell in row.items() if cell.value not in {None, ""}}
        rightmost = max(occupied, key=workbook_column_number)
        last_header = max(
            (workbook_column_number(c) for c, d in columns.items() if d.header.strip()), default=0
        )
        candidate_values = [
            row[rightmost].value
            for _, row in data
            if rightmost in row and row[rightmost].value not in {None, ""}
        ]
        if (
            workbook_column_number(rightmost) > last_header
            and candidate_values
            and all(v is not None and re.fullmatch(r"[0-9]{5}", v) for v in candidate_values)
        ):
            columns[rightmost] = NativeExamColumn(
                column=rightmost, header="", semantic="EXTERNAL_NUMBER"
            )
            mapped["EXTERNAL_NUMBER"] = [rightmost]
            basis = "RIGHTMOST_UNTITLED_FIVE_DIGIT"
        elif workbook_column_number(rightmost) > last_header:
            raise NativeExamWorkbookError("UNTITLED_COLUMN_AMBIGUOUS")
    decoded = []
    for n, row in data:
        values: dict[str, str] = {}
        for semantic, cols in mapped.items():
            if semantic == "UNMAPPED" or not cols:
                continue
            observations = [row.get(c) for c in cols]
            if any(c is not None and c.formula is not None for c in observations):
                raise NativeExamWorkbookError("MAPPED_FORMULA_UNSUPPORTED")
            actual = [(c.value or "") if c is not None else "" for c in observations]
            if len(set(actual)) > 1:
                raise NativeExamWorkbookError("DUPLICATE_HEADER_CONFLICT")
            values[semantic] = actual[0]
        question = values.get("QUESTION_NUMBER", "")
        if not re.fullmatch(r"[1-9][0-9]{0,3}", question):
            raise NativeExamWorkbookError("QUESTION_NUMBER_INVALID")
        external = values.get("EXTERNAL_NUMBER", "") or None
        if external is not None and not re.fullmatch(r"[0-9]{5}", external):
            raise NativeExamWorkbookError("EXTERNAL_NUMBER_INVALID")
        unit = values.get("UNIT", "")
        decoded.append(
            NativeExamWorkbookRow(
                row_number=n,
                question_number=int(question),
                external_number=external,
                unit_raw=unit,
                unit_normalized=unicodedata.normalize("NFC", unit).strip(),
                source_label=values.get("SOURCE_LABEL", ""),
            )
        )
    return NativeExamWorksheet(
        name=name,
        member_path=member,
        header_row=header_number,
        external_number_basis=basis,
        columns=tuple(sorted(columns.values(), key=lambda c: workbook_column_number(c.column))),
        cells=cells,
        rows=tuple(decoded),
    )


def read_native_exam_workbook(
    raw: bytes, *, source_sha256: str | None = None
) -> NativeExamWorkbookDocument:
    """Decode exact Artifact bytes while keeping raw cells separate from semantic mappings."""
    if not 8 <= len(raw) <= MAX_WORKBOOK_BYTES:
        raise NativeExamWorkbookError("FILE_INVALID")
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    if source_sha256 is not None and source_sha256 != digest:
        raise NativeExamWorkbookError("HASH_MISMATCH")
    try:
        sheets = tuple(
            _mapping(name, member, cells) for name, member, cells in read_workbook_cells(raw)
        )
        return NativeExamWorkbookDocument(sha256=digest, bytes=len(raw), worksheets=sheets)
    except NativeExamWorkbookError:
        raise
    except (ValueError, ValidationError) as exc:
        raise NativeExamWorkbookError("PACKAGE_INVALID") from exc
