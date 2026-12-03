"""The blank metadata form and its exact, value-only interpretation."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from xml.etree import ElementTree as ET

from eom_api_contracts.external_ai_item import (
    MAX_ROWS,
    WORKBOOK_BYTES,
    ExternalAiItemMetadata,
    ExternalAiItemWorkbook,
    ExternalAiItemWorkbookIssue,
    ExternalAiItemWorkbookRow,
    IssueCode,
)
from eom_catalog_contracts.content_workbook_template import (
    cell,
    finish,
    node,
    render_workbook,
    sheet,
)
from eom_catalog_contracts.native_exam_intake import NativeExamCell
from eom_catalog_contracts.workbook_cells import NativeExamWorkbookError, read_workbook_cells
from pydantic import ValidationError

_DATA_SHEET = "문항 정보"
_GUIDE_SHEET = "작성 안내"
_HEADERS = ("한글 파일명", "문항 번호", "문항 제목", "소속 단원", "출처", "분류")
_COLUMNS = "ABCDEF"
_REF = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
_NUMBER = re.compile(r"^[1-9][0-9]{0,3}$")
_GUIDE = (
    ("필수 입력", "한글 파일명, 문항 번호, 문항 제목은 반드시 입력하세요."),
    ("한글 파일명", "확장자까지 적으세요. 예: 45번.hwpx. 한 줄에 서로 다른 파일을 적으세요."),
    ("문항 번호", "한글 본문에 적힌 번호입니다. 고유번호는 문항이 등록될 때 자동으로 붙습니다."),
    (
        "선택 입력",
        "소속 단원, 출처, 분류는 알 때만 입력하세요. 배점과 정답은 한글 파일을 따릅니다.",
    ),
    ("작성 방식", "한 줄에 한 문항씩, 최대 100개입니다. 시트 이름과 열 이름을 그대로 두세요."),
    ("엑셀 업로드", "수식이나 병합 셀 대신 값만 입력하세요. 작성한 엑셀을 ZIP과 함께 선택하세요."),
    (
        "ZIP 구성",
        "문항별 폴더 안에 한글 파일 한 개와 PNG 그림만 넣고, 폴더들을 ZIP 하나로 압축하세요.",
    ),
    ("그림 이름", "한 장이면 45번.png, 여러 장이면 45번_가.png, 45번_나.png처럼 저장하세요."),
)


def _data_sheet(row: ExternalAiItemMetadata | None) -> ET.Element:
    root, body = sheet((30, 14, 42, 28, 28, 22), freeze=True)
    header = node(body, "row", r="1")
    for column, label in zip(_COLUMNS, _HEADERS, strict=True):
        cell(header, column + "1", label, 1)
    rows = range(2, MAX_ROWS + 2) if row is None else (2,)
    values = (
        (None,) * len(_COLUMNS)
        if row is None
        else (
            row.filename,
            str(row.item_number),
            row.title,
            row.unit,
            row.source,
            row.classification,
        )
    )
    for number in rows:
        element = node(body, "row", r=str(number))
        for column, value in zip(_COLUMNS, values, strict=True):
            cell(element, column + str(number), value, 2)
    finish(root, landscape=True)
    return root


def external_ai_workbook_template() -> bytes:
    guide, body = sheet((20, 90))
    for number, (label, instruction) in enumerate(_GUIDE, 1):
        element = node(body, "row", r=str(number))
        cell(element, "A" + str(number), label, 1)
        cell(element, "B" + str(number), instruction, 2)
    finish(guide)
    return render_workbook(((_DATA_SHEET, _data_sheet(None)), (_GUIDE_SHEET, guide)))


def material_workbook_for_row(metadata: ExternalAiItemMetadata) -> bytes:
    """Keep exactly this operator-confirmed row in Catalog's native workbook Artifact."""
    return render_workbook(((_DATA_SHEET, _data_sheet(metadata)),))


def _value(row: dict[str, NativeExamCell], column: str) -> str:
    cell_value = row.get(column)
    return (cell_value.value or "").strip() if cell_value is not None else ""


def _read_rows(
    cells: tuple[NativeExamCell, ...],
) -> tuple[tuple[ExternalAiItemWorkbookRow, ...], tuple[ExternalAiItemWorkbookIssue, ...]]:
    by_row: dict[int, dict[str, NativeExamCell]] = defaultdict(dict)
    for observation in cells:
        match = _REF.fullmatch(observation.reference)
        assert match is not None  # the native cell codec has already validated cell references
        if observation.value not in {None, ""} or observation.formula is not None:
            by_row[int(match[2])][match[1]] = observation
    header = by_row.pop(1, {})
    if (
        set(header) != set(_COLUMNS)
        or tuple(_value(header, col) for col in _COLUMNS) != _HEADERS
        or any(cell_value.formula is not None for cell_value in header.values())
    ):
        return (), (ExternalAiItemWorkbookIssue(row_number=None, code="TEMPLATE"),)
    if not by_row or len(by_row) > MAX_ROWS:
        return (), (
            ExternalAiItemWorkbookIssue(row_number=None, code="LIMIT" if by_row else "EMPTY"),
        )

    accepted = []
    errors = []
    filenames: set[str] = set()
    for number, row in by_row.items():
        code: IssueCode | None = None
        filename, printed, title, unit, source, classification = (
            _value(row, col) for col in _COLUMNS
        )
        if any(c.formula is not None for c in row.values()):
            code = "FORMULA"
        elif set(row).difference(_COLUMNS):
            code = "EXTRA_COLUMN"
        elif not filename or not printed or not title:
            code = "REQUIRED"
        elif not _NUMBER.fullmatch(printed) or any(
            c.storage_type not in {"s", "inlineStr", "str", "n"} for c in row.values()
        ):
            code = "FORMAT"
        else:
            try:
                metadata = ExternalAiItemMetadata(
                    filename=filename,
                    item_number=int(printed),
                    title=title,
                    unit=unit or None,
                    source=source or None,
                    classification=classification or None,
                )
            except ValidationError:
                code = "FORMAT"
            else:
                if metadata.filename in filenames:
                    code = "DUPLICATE_FILENAME"
                else:
                    filenames.add(metadata.filename)
                    accepted.append(ExternalAiItemWorkbookRow(row_number=number, metadata=metadata))
        if code is not None:
            errors.append(ExternalAiItemWorkbookIssue(row_number=number, code=code))
    return ((), tuple(errors)) if errors else (tuple(accepted), ())


def inspect_external_ai_workbook(raw: bytes) -> ExternalAiItemWorkbook:
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    try:
        decoded = (
            read_workbook_cells(raw, reject_merged_cells=True)
            if 8 <= len(raw) <= WORKBOOK_BYTES
            else ()
        )
    except NativeExamWorkbookError:
        decoded = ()
    names = tuple(name for name, _, _ in decoded)
    if names not in {(_DATA_SHEET,), (_DATA_SHEET, _GUIDE_SHEET)}:
        return ExternalAiItemWorkbook(
            workbook_sha256=digest,
            rows=(),
            issues=(ExternalAiItemWorkbookIssue(row_number=None, code="TEMPLATE"),),
        )
    rows, issues = _read_rows(decoded[0][2])
    return ExternalAiItemWorkbook(workbook_sha256=digest, rows=rows, issues=issues)
