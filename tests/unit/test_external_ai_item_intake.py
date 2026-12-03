"""Native pictures remain source bytes; worksheet title and source provenance remain values."""

import io
import struct
import zlib
from unicodedata import normalize
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from eom_api.services.external_ai_hwpx import (
    ExternalAiHwpxError,
    inspect_external_ai_template,
    prepare_external_ai_native_pair,
)
from eom_api.services.external_ai_workbook import (
    external_ai_workbook_template,
    inspect_external_ai_workbook,
    material_workbook_for_row,
)
from eom_catalog_contracts.content_workbook_template import cell, node, render_workbook, sheet
from eom_catalog_service.native_exam_workbook import read_native_exam_workbook
from eom_hwpx_contracts.native_item_score import observe_native_printed_score

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HS = "http://www.hancom.co.kr/hwpml/2011/section"
OPF = "http://www.idpf.org/2007/opf/"


def sample_png(value=7):
    def chunk(name, data):
        return (
            struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
        )

    return b"".join(
        (
            b"\x89PNG\r\n\x1a\n",
            chunk(b"IHDR", struct.pack(">2I5B", 2, 2, 8, 0, 0, 0, 0)),
            chunk(b"IDAT", zlib.compress(bytes((0, value, value, 0, value, value)))),
            chunk(b"IEND", b""),
        )
    )


def sample_hwpx(number=45, picture_labels=("(가)", "(나)")):
    def plain(text):
        return f"<hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p>"

    def picture_cell(row, col, text):
        return (
            f'<hp:tc><hp:cellAddr rowAddr="{row}" colAddr="{col}"/>'
            '<hp:cellSz width="14553" height="1432"/>'
            '<hp:cellMargin left="510" right="510" top="141" bottom="141"/>'
            f"<hp:subList>{plain(text)}</hp:subList></hp:tc>"
        )

    def editorial_row(name, contents):
        return (
            f"<hp:tr><hp:tc><hp:subList>{plain(name)}</hp:subList></hp:tc>"
            f"<hp:tc><hp:subList>{contents}</hp:subList></hp:tc></hp:tr>"
        )

    figure_table = ""
    if picture_labels:
        figures = "".join(picture_cell(0, i, "그림 삽입") for i, _ in enumerate(picture_labels))
        captions = "".join(picture_cell(1, i, s) for i, s in enumerate(picture_labels))
        figure_table = (
            '<hp:p><hp:run><hp:tbl><hp:sz height="2864" width="29106"/>'
            f"<hp:tr>{figures}</hp:tr><hp:tr>{captions}</hp:tr>"
            "</hp:tbl></hp:run></hp:p>"
        )
    section = (
        f'<hs:sec xmlns:hs="{HS}" xmlns:hp="{HP}">'
        "<hp:p><hp:run><hp:secPr/><hp:ctrl/></hp:run><hp:run>"
        "<hp:tbl><hp:tr><hp:tc><hp:subList>"
        "<hp:p><hp:run><hp:t>1. </hp:t></hp:run>"
        f"<hp:run><hp:t>{number}. 문항의 본문</hp:t></hp:run></hp:p>"
        f"{figure_table}{plain('옳은 것은? [2.5점]')}{plain('① 선지 ② 선지')}"
        "</hp:subList></hp:tc></hp:tr></hp:tbl>"
        f"<hp:tbl>{editorial_row('해설', plain('답: ②') + plain('이것은 원본 해설이다.'))}"
        f"{editorial_row('원본 기출 첨부', plain('그림 삽입') + plain('참고 기출 제외'))}"
        "</hp:tbl></hp:run></hp:p></hs:sec>"
    )
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("mimetype", "application/hwp+zip")
        archive.writestr("Contents/header.xml", "<header/>", compress_type=ZIP_DEFLATED)
        archive.writestr("META-INF/container.xml", "<container/>")
        archive.writestr("Contents/section0.xml", section, compress_type=ZIP_DEFLATED)
        archive.writestr(
            "Contents/content.hpf", f'<opf:package xmlns:opf="{OPF}"><opf:manifest/></opf:package>'
        )
        archive.writestr("Preview/PrvText.txt", "stale-preview")
    return output.getvalue()


def workbook_bytes(rows, *, extra_column=None, formula_at=None):
    document, data = sheet((25, 10, 35, 25, 25, 25))
    header = node(data, "row", r="1")
    for column, name in zip(
        "ABCDEF",
        ("한글 파일명", "문항 번호", "문항 제목", "소속 단원", "출처", "분류"),
        strict=True,
    ):
        cell(header, column + "1", name)
    for at, values in enumerate(rows, 2):
        line = node(data, "row", r=str(at))
        for column, value in zip("ABCDEF", values, strict=True):
            cell(line, column + str(at), value)
        if extra_column == at:
            cell(line, "G" + str(at), "원본에는 없는 열")
        if formula_at == at:
            node(line[2], "f").text = "1+1"
    return render_workbook((("문항 정보", document),))


def test_excel_template_blank_then_workbook_matches_original_fields():
    empty = inspect_external_ai_workbook(external_ai_workbook_template())
    assert not empty.rows and empty.issues[0].code == "EMPTY"
    a = (normalize("NFD", "45번.hwpx"), "45", "첫째 문항", "중력장 내의 운동", "교재 A", "창작")
    b = ("다른 시험지.hwpx", "45", "둘째 문항", None, None, None)
    result = inspect_external_ai_workbook(workbook_bytes((a, b)))
    assert not result.issues
    first, second = result.rows
    assert (first.row_number, second.row_number) == (2, 3)
    assert first.metadata.filename == "45번.hwpx" and second.metadata.item_number == 45
    single = read_native_exam_workbook(material_workbook_for_row(first.metadata))
    native = single.worksheets[0].rows[0]
    assert (
        native.question_number,
        native.external_number,
        native.unit_raw,
        native.source_label,
    ) == (45, None, "중력장 내의 운동", "교재 A")
    assert {cell.reference: cell.value for cell in single.worksheets[0].cells}["C2"] == "첫째 문항"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"extra_column": 2}, "EXTRA_COLUMN"),
        ({"formula_at": 2}, "FORMULA"),
    ],
)
def test_excel_reports_exact_rejected_row(change, code):
    values = ("45번.hwpx", "45", "제목", None, None, None)
    result = inspect_external_ai_workbook(workbook_bytes((values,), **change))
    assert not result.rows
    assert [(item.row_number, item.code) for item in result.issues] == [(2, code)]


def test_excel_nfc_duplicate_filename_is_not_two_physical_items():
    values = ("45번.hwpx", "45", "제목", None, None, None)
    other = (normalize("NFD", values[0]), *values[1:])
    result = inspect_external_ai_workbook(workbook_bytes((values, other)))
    assert not result.rows
    assert [(item.row_number, item.code) for item in result.issues] == [(3, "DUPLICATE_FILENAME")]


def test_native_question_retains_two_picture_positions_and_original_half_point(tmp_path):
    payload = sample_hwpx()
    assert inspect_external_ai_template(payload) == (45, ("(가)", "(나)"))
    question, solution = tmp_path / "q.hwpx", tmp_path / "s.hwpx"
    photos = (sample_png(1), sample_png(2))
    assert (
        prepare_external_ai_native_pair(payload, photos, question=question, solution=solution) == 45
    )
    assert question.stat().st_mode & 0o777 == solution.stat().st_mode & 0o777 == 0o600
    with ZipFile(question) as package:
        assert (
            tuple(package.read(n) for n in package.namelist() if n.startswith("BinData/")) == photos
        )
        assert not any(n.startswith("Preview/") for n in package.namelist())
        content = package.read("Contents/section0.xml")
        assert len(content.split(b"<hp:pic ")) == 3
        assert "참고 기출 제외".encode() not in content and "답: ②".encode() not in content
        score = observe_native_printed_score(content)
        assert score.state == "MATCHED" and score.candidates[0].printed_literal == "2.5"
    with ZipFile(solution) as package:
        assert not any(n.startswith("BinData/") for n in package.namelist())
        assert "답: ②".encode() in package.read("Contents/section0.xml")


@pytest.mark.parametrize(
    ("photos", "error"),
    [((sample_png(),), "PICTURE_COUNT_MISMATCH"), ((sample_png(), b"x" * 52), "PNG_INVALID")],
)
def test_incomplete_images_are_rejected_before_any_output(tmp_path, photos, error):
    question, solution = tmp_path / "q.hwpx", tmp_path / "s.hwpx"
    with pytest.raises(ExternalAiHwpxError, match=error):
        prepare_external_ai_native_pair(sample_hwpx(), photos, question=question, solution=solution)
    assert not question.exists() and not solution.exists()
