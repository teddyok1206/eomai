"""Bounded XLSX cell codec shared by native exam and external AI intake."""

from __future__ import annotations

import posixpath
import re
import stat
import unicodedata
from io import BytesIO
from typing import Literal, cast
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from pydantic import ValidationError

from eom_catalog_contracts.native_exam_intake import NativeExamCell, NativeExamFormulaAttribute

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_CELL = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
MAX_WORKBOOK_BYTES = 8 * 1024 * 1024
MAX_XML_BYTES = 16 * 1024 * 1024
MAX_EXPANDED_BYTES = 64 * 1024 * 1024


class NativeExamWorkbookError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = "NATIVE_EXAM_WORKBOOK_" + code
        super().__init__(self.code)


def _xml(archive: ZipFile, name: str) -> ET.Element:
    if archive.getinfo(name).file_size > MAX_XML_BYTES:
        raise NativeExamWorkbookError("LIMIT")
    raw = archive.read(name)
    if b"\x00" in raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise NativeExamWorkbookError("XML_INVALID")
    return ET.fromstring(raw)


def _validate(archive: ZipFile) -> None:
    infos = archive.infolist()
    if not 1 <= len(infos) <= 512:
        raise NativeExamWorkbookError("LIMIT")
    seen: set[str] = set()
    total = 0
    for i in infos:
        name = i.filename
        key = unicodedata.normalize("NFC", name).casefold()
        if (
            key in seen
            or name.startswith("/")
            or "\\" in name
            or ":" in name
            or any(p in {"", ".", ".."} for p in name.rstrip("/").split("/"))
            or any(ord(c) < 32 for c in name)
            or i.flag_bits & 1
            or stat.S_ISLNK(i.external_attr >> 16)
            or i.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
            or not 0 <= i.file_size <= MAX_XML_BYTES
            or i.file_size > 1000 * max(1, i.compress_size)
        ):
            raise NativeExamWorkbookError("PACKAGE_INVALID")
        seen.add(key)
        total += i.file_size
        if total > MAX_EXPANDED_BYTES:
            raise NativeExamWorkbookError("LIMIT")
        if any(p in key for p in ("vba", "externallinks/", "embeddings/")) or (
            key == "xl/connections.xml"
        ):
            raise NativeExamWorkbookError("ACTIVE_CONTENT_FORBIDDEN")
        if name.endswith(".rels"):
            rels = _xml(archive, name)
            if rels.tag != f"{{{_PKG}}}Relationships":
                raise NativeExamWorkbookError("PACKAGE_INVALID")
            if any(r.get("TargetMode") == "External" for r in rels):
                raise NativeExamWorkbookError("EXTERNAL_LINK_FORBIDDEN")
    required = {"[Content_Types].xml", "xl/workbook.xml", "xl/_rels/workbook.xml.rels"}
    if not required <= set(archive.namelist()):
        raise NativeExamWorkbookError("PACKAGE_INVALID")
    types = _xml(archive, "[Content_Types].xml")
    if any("macro" in n.get("ContentType", "").lower() for n in types):
        raise NativeExamWorkbookError("ACTIVE_CONTENT_FORBIDDEN")


def _worksheets(archive: ZipFile) -> tuple[tuple[str, str], ...]:
    wb = _xml(archive, "xl/workbook.xml")
    if wb.tag != f"{{{_NS}}}workbook":
        raise NativeExamWorkbookError("PACKAGE_INVALID")
    relations: dict[str, str] = {}
    seen: set[str] = set()
    names = set(archive.namelist())
    for r in _xml(archive, "xl/_rels/workbook.xml.rels"):
        key = r.get("Id", "")
        if not key or key in seen:
            raise NativeExamWorkbookError("PACKAGE_INVALID")
        seen.add(key)
        if r.get("Type") != _REL + "/worksheet":
            continue
        target = r.get("Target", "")
        if not target or "\\" in target or ":" in target or ".." in target.split("/"):
            raise NativeExamWorkbookError("PACKAGE_INVALID")
        member = posixpath.normpath(
            target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
        )
        if not member.startswith("xl/worksheets/") or member not in names:
            raise NativeExamWorkbookError("PACKAGE_INVALID")
        relations[key] = member
    result = []
    for s in wb.findall(f"{{{_NS}}}sheets/{{{_NS}}}sheet"):
        name = s.get("name", "")
        rid = s.get(f"{{{_REL}}}id", "")
        if not name or rid not in relations:
            raise NativeExamWorkbookError("PACKAGE_INVALID")
        result.append((name, relations[rid]))
    if not 1 <= len(result) <= 32 or len({p for _, p in result}) != len(result):
        raise NativeExamWorkbookError("SHEET_INVALID")
    return tuple(result)


def _text(element: ET.Element) -> str:
    text = "".join(n.text or "" for n in element.iter(f"{{{_NS}}}t"))
    if len(text) > 32767:
        raise NativeExamWorkbookError("CELL_LIMIT")
    return text


def workbook_column_number(name: str) -> int:
    result = 0
    for c in name:
        result = result * 26 + ord(c) - ord("A") + 1
    return result


def _decode_cells(root: ET.Element, shared: tuple[str, ...]) -> tuple[NativeExamCell, ...]:
    if root.tag != f"{{{_NS}}}worksheet":
        raise NativeExamWorkbookError("PACKAGE_INVALID")
    result: list[NativeExamCell] = []
    previous = 0
    seen: set[str] = set()
    rows = root.findall(f"{{{_NS}}}sheetData/{{{_NS}}}row")
    if len(rows) > 10002:
        raise NativeExamWorkbookError("LIMIT")
    for row in rows:
        number = int(row.get("r", "0"))
        if not previous < number <= 1048576:
            raise NativeExamWorkbookError("ROW_ORDER_INVALID")
        previous = number
        for c in row.findall(f"{{{_NS}}}c"):
            ref = c.get("r", "")
            match = _CELL.fullmatch(ref)
            if (
                match is None
                or int(match[2]) != number
                or ref in seen
                or workbook_column_number(match[1]) > 256
            ):
                raise NativeExamWorkbookError("CELL_INVALID")
            seen.add(ref)
            kind = c.get("t", "n")
            if kind not in {"n", "s", "inlineStr", "str", "b", "e", "d"}:
                raise NativeExamWorkbookError("CELL_INVALID")
            v = c.find(f"{{{_NS}}}v")
            raw = v.text if v is not None else None
            value = raw
            if kind == "s":
                if raw is None or not raw.isdigit() or not 0 <= int(raw) < len(shared):
                    raise NativeExamWorkbookError("CELL_INVALID")
                value = shared[int(raw)]
            elif kind == "inlineStr":
                inline = c.find(f"{{{_NS}}}is")
                value = _text(inline) if inline is not None else ""
            f = c.find(f"{{{_NS}}}f")
            result.append(
                NativeExamCell(
                    reference=ref,
                    value=value,
                    raw_value=raw,
                    storage_type=cast(Literal["n", "s", "inlineStr", "str", "b", "e", "d"], kind),
                    formula=(f.text or "") if f is not None else None,
                    formula_attributes=tuple(
                        NativeExamFormulaAttribute(name=k, value=v)
                        for k, v in sorted(f.attrib.items())
                    )
                    if f is not None
                    else (),
                )
            )
            if len(result) > 100000:
                raise NativeExamWorkbookError("LIMIT")
    return tuple(result)


def read_workbook_cells(
    raw: bytes, *, reject_merged_cells: bool = False
) -> tuple[tuple[str, str, tuple[NativeExamCell, ...]], ...]:
    """Read bounded OOXML cell observations without selecting or interpreting a data schema."""
    if not 8 <= len(raw) <= MAX_WORKBOOK_BYTES:
        raise NativeExamWorkbookError("FILE_INVALID")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            _validate(archive)
            shared: tuple[str, ...] = ()
            if "xl/sharedStrings.xml" in archive.namelist():
                strings = _xml(archive, "xl/sharedStrings.xml").findall(f"{{{_NS}}}si")
                if len(strings) > 100000:
                    raise NativeExamWorkbookError("LIMIT")
                shared = tuple(_text(s) for s in strings)
            sheets = []
            for name, member in _worksheets(archive):
                root = _xml(archive, member)
                if reject_merged_cells and root.find(f"{{{_NS}}}mergeCells") is not None:
                    raise NativeExamWorkbookError("MERGED_CELLS_UNSUPPORTED")
                sheets.append((name, member, _decode_cells(root, shared)))
            return tuple(sheets)
    except NativeExamWorkbookError:
        raise
    except (BadZipFile, KeyError, ValueError, ET.ParseError, RuntimeError, ValidationError) as exc:
        raise NativeExamWorkbookError("PACKAGE_INVALID") from exc
