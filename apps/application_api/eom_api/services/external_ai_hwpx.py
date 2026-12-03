"""Conservative binder for one authored Hancom template with empty picture cells."""

from __future__ import annotations

import io
import os
import re
import stat
import unicodedata
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from xml.dom import Node
from xml.dom.minidom import Attr, Document, Element, Text, parseString
from xml.parsers.expat import ExpatError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from eom_hwpx_contracts.native_picture_xml import HP_NS, native_picture_xml
from eom_identifiers import sha256_bytes

from eom_api.services.external_ai_png import read_external_ai_png_dimensions

_SECTION = "Contents/section0.xml"
_CONTENT = "Contents/content.hpf"
_MIME = b"application/hwp+zip"
_SECTION_NS = "http://www.hancom.co.kr/hwpml/2011/section"
_OPF = "http://www.idpf.org/2007/opf/"
_MARKER = "그림 삽입"
_CAPTION = re.compile(r"\([가-힣A-Za-z0-9]{1,4}\)\Z")
_PRINTED_NUMBER = re.compile(r"^\s*([1-9][0-9]{0,3})\.\s+\S")
_KNOWN_PARTS = {
    "mimetype",
    _SECTION,
    _CONTENT,
    "Contents/header.xml",
    "version.xml",
    "settings.xml",
    "META-INF/container.xml",
    "META-INF/manifest.xml",
    "META-INF/container.rdf",
    "Preview/PrvText.txt",
    "Preview/PrvImage.png",
}
_REQUIRED_PARTS = {"mimetype", _SECTION, _CONTENT, "Contents/header.xml", "META-INF/container.xml"}
_STAMP = (1980, 1, 1, 0, 0, 0)


class ExternalAiHwpxError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _invalid() -> ExternalAiHwpxError:
    return ExternalAiHwpxError("EXTERNAL_AI_ITEM_TEMPLATE_UNSUPPORTED")


def _root(document: Document) -> Element:
    element = document.documentElement
    if element is None:
        raise _invalid()
    return element


@dataclass(frozen=True, slots=True)
class _PictureSlot:
    run: Element
    table: Element
    row: Element
    cell: Element
    label: str | None


@dataclass(frozen=True, slots=True)
class _Template:
    parts: dict[str, bytes]
    section: Document
    content: Document
    manifest: Element
    slots: tuple[_PictureSlot, ...]
    layout: _ItemLayout


@dataclass(frozen=True, slots=True)
class _ItemLayout:
    number: int
    prologue: Element
    questions: tuple[Element, ...]
    solutions: tuple[Element, ...]
    drop_template_number: bool


def _children(node: Element | Document) -> tuple[Element, ...]:
    return tuple(child for child in node.childNodes if isinstance(child, Element))


def _parts(node: Element, name: str) -> tuple[Element, ...]:
    return tuple(
        child
        for child in _children(node)
        if child.namespaceURI == HP_NS and child.localName == name
    )


def _one(node: Element, name: str) -> Element:
    matches = _parts(node, name)
    if len(matches) != 1:
        raise _invalid()
    return matches[0]


def _walk(root: Element) -> tuple[Element, ...]:
    stack = [(root, 0)]
    order: list[Element] = []
    while stack:
        node, depth = stack.pop()
        if depth > 64 or len(order) >= 30_000:
            raise _invalid()
        order.append(node)
        stack.extend((child, depth + 1) for child in reversed(_children(node)))
    return tuple(order)


def _text(node: Element) -> str:
    return "".join(child.data for child in node.childNodes if isinstance(child, Text))


def _cell_text(cell: Element) -> str:
    return unicodedata.normalize(
        "NFC",
        " ".join(
            _text(node)
            for node in _walk(cell)
            if node.namespaceURI == HP_NS and node.localName == "t"
        ).strip(),
    )


def _number(node: Element, key: str) -> int:
    raw = node.getAttribute(key)
    if not 1 <= len(raw) <= 10 or not raw.isascii() or not raw.isdecimal():
        raise _invalid()
    return int(raw)


def _require_xml(payload: bytes) -> Document:
    if (
        not 0 < len(payload) <= 2 * 1024**2
        or b"\x00" in payload
        or any(value in payload.upper() for value in (b"<!DOCTYPE", b"<!ENTITY"))
    ):
        raise _invalid()
    try:
        document = parseString(payload.decode("utf-8", errors="strict"))
    except (UnicodeError, ExpatError, RecursionError) as exc:
        raise _invalid() from exc
    for node in (document, *_walk(_root(document))):
        if any(child.nodeType == Node.PROCESSING_INSTRUCTION_NODE for child in node.childNodes):
            raise _invalid()
        if not isinstance(node, Element):
            continue
        local = (node.localName or "").casefold()
        if (
            node.namespaceURI == "http://www.w3.org/2001/XInclude"
            or local in {"script", "ole"}
            or "macro" in local
            or "encrypt" in local
            or (local == "fieldbegin" and node.getAttribute("type") != "PATH")
        ):
            # Native equation scripts are mathematical text rather than active document code.
            parent = node.parentNode
            if not (
                local == "script"
                and isinstance(parent, Element)
                and parent.namespaceURI == HP_NS
                and parent.localName == "equation"
            ):
                raise _invalid()
        for index in range(node.attributes.length):
            attribute = node.attributes.item(index)
            if not isinstance(attribute, Attr):
                raise _invalid()
            if (attribute.localName or attribute.name).casefold() in {
                "href",
                "src",
                "target",
                "url",
            }:
                value = attribute.value.strip()
                if (
                    "\\" in value
                    or value.startswith("/")
                    or ":" in value
                    or ".." in value.split("/")
                ):
                    raise _invalid()
    return document


def _read_package(payload: bytes) -> dict[str, bytes]:
    if not 8 <= len(payload) <= 8 * 1024**2:
        raise _invalid()
    try:
        with ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            names = tuple(entry.filename for entry in entries)
            if (
                not entries
                or names[0] != "mimetype"
                or entries[0].compress_type != ZIP_STORED
                or not _REQUIRED_PARTS <= set(names) <= _KNOWN_PARTS
                or len(names) != len(set(names))
                or any(
                    entry.flag_bits & 1
                    or entry.file_size > 2 * 1024**2
                    or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                    or stat.S_IFMT(entry.external_attr >> 16) not in {0, stat.S_IFREG}
                    for entry in entries
                )
            ):
                raise _invalid()
            result = {entry.filename: archive.read(entry) for entry in entries}
    except (BadZipFile, OSError, EOFError, RuntimeError, zlib.error) as exc:
        raise _invalid() from exc
    if result["mimetype"] != _MIME:
        raise _invalid()
    return result


def _editorial_table(elements: tuple[Element, ...]) -> Element:
    matches = []
    for node in elements:
        if node.namespaceURI != HP_NS or node.localName != "tbl":
            continue
        # Only row headings are inspected; nested question tables are not flattened.
        headings = set()
        for row in _parts(node, "tr"):
            cells = _parts(row, "tc")
            if len(cells) > 1:
                headings.add(_cell_text(cells[0]))
        if {"해설", "원본 기출 첨부"} <= headings:
            matches.append(node)
    if len(matches) != 1:
        raise _invalid()
    return matches[0]


def _ancestors(node: Element, names: tuple[str, ...]) -> tuple[Element, ...]:
    found: list[Element] = []
    parent = node.parentNode
    for name in names:
        while isinstance(parent, Element) and (
            parent.namespaceURI != HP_NS or parent.localName != name
        ):
            parent = parent.parentNode
        if not isinstance(parent, Element):
            raise _invalid()
        found.append(parent)
        parent = parent.parentNode
    return tuple(found)


def _slots(elements: tuple[Element, ...], editorial: Element) -> tuple[_PictureSlot, ...]:
    slots = []
    used: set[int] = set()
    labels_by_table: dict[int, dict[tuple[int, int], Element]] = {}
    for node in elements:
        if node is editorial:
            break
        if node.namespaceURI != HP_NS or node.localName != "t" or _text(node).strip() != _MARKER:
            continue
        run, cell, row, table = _ancestors(node, ("run", "tc", "tr", "tbl"))
        if node.parentNode is not run or _children(run) != (node,) or id(cell) in used:
            raise _invalid()
        used.add(id(cell))
        if id(table) not in labels_by_table:
            indexed = {}
            for candidate_row in _parts(table, "tr"):
                for candidate in _parts(candidate_row, "tc"):
                    addr = _one(candidate, "cellAddr")
                    key = (_number(addr, "rowAddr"), _number(addr, "colAddr"))
                    if key in indexed:
                        raise _invalid()
                    indexed[key] = candidate
            labels_by_table[id(table)] = indexed
        addr = _one(cell, "cellAddr")
        below = labels_by_table[id(table)].get(
            (_number(addr, "rowAddr") + 1, _number(addr, "colAddr"))
        )
        label = _cell_text(below) if below is not None else None
        slots.append(
            _PictureSlot(
                run, table, row, cell, label if label and _CAPTION.fullmatch(label) else None
            )
        )
    if len(slots) > 8:
        raise _invalid()
    return tuple(slots)


def _item_layout(root: Element, editorial: Element) -> _ItemLayout:
    paragraphs = _parts(root, "p")
    if len(paragraphs) != 1:
        raise _invalid()
    outer = paragraphs[0]
    tables = tuple(table for run in _parts(outer, "run") for table in _parts(run, "tbl"))
    if len(tables) != 2 or tables[1] is not editorial:
        raise _invalid()
    question = _one(_one(_one(tables[0], "tr"), "tc"), "subList")
    questions = _parts(question, "p")
    if not questions:
        raise _invalid()
    runs = _parts(questions[0], "run")
    heading = tuple(text for run in runs for text in _parts(run, "t"))
    if not heading:
        raise _invalid()
    drop = len(heading) >= 2 and _text(heading[0]).strip() == "1."
    if drop and _children(runs[0]) != (heading[0],):
        raise _invalid()
    number = _PRINTED_NUMBER.match(_text(heading[1 if drop else 0]))
    if number is None:
        raise _invalid()
    solution_cells = []
    for row in _parts(editorial, "tr"):
        cells = _parts(row, "tc")
        if len(cells) == 2 and _cell_text(cells[0]) == "해설":
            solution_cells.append(cells[1])
    if len(solution_cells) != 1:
        raise _invalid()
    solutions = _parts(_one(solution_cells[0], "subList"), "p")
    prologues = tuple(run for run in _parts(outer, "run") if _parts(run, "secPr"))
    if not solutions or not _cell_text(solution_cells[0]) or len(prologues) != 1:
        raise _invalid()
    return _ItemLayout(int(number[1]), prologues[0], questions, solutions, drop)


def _load_template(payload: bytes) -> _Template:
    parts = _read_package(payload)
    xml = {
        name: _require_xml(data)
        for name, data in parts.items()
        if name.endswith((".xml", ".rdf", ".hpf"))
    }
    section, content = xml[_SECTION], xml[_CONTENT]
    root = _root(section)
    if root.namespaceURI != _SECTION_NS or root.localName != "sec":
        raise _invalid()
    elements = _walk(root)
    if any(node.namespaceURI == HP_NS and node.localName == "pic" for node in elements):
        raise _invalid()
    manifests = content.getElementsByTagNameNS(_OPF, "manifest")
    if len(manifests) != 1:
        raise _invalid()
    editorial = _editorial_table(elements)
    layout = _item_layout(root, editorial)
    return _Template(parts, section, content, manifests[0], _slots(elements, editorial), layout)


def inspect_external_ai_template(payload: bytes) -> tuple[int, tuple[str | None, ...]]:
    template = _load_template(payload)
    return template.layout.number, tuple(slot.label for slot in template.slots)


def _shape(slot: _PictureSlot, width: int, height: int) -> tuple[int, int]:
    size = _one(slot.cell, "cellSz")
    margins = _one(slot.cell, "cellMargin")
    available = _number(size, "width") - _number(margins, "left") - _number(margins, "right")
    if not 1000 <= available <= 60000:
        raise _invalid()
    # Keep the entire raster and fit both its width and height into the printed body.
    actual_width = min(available, width * 28, max(1, 17000 * width // height))
    return actual_width, max(1, round(actual_width * height / width))


def _expand_picture_rows(sizes: dict[int, tuple[_PictureSlot, int]]) -> None:
    for slot, target in sizes.values():
        delta = 0
        for cell in _parts(slot.row, "tc"):
            cell_size = _one(cell, "cellSz")
            current = _number(cell_size, "height")
            if current < target:
                cell_size.setAttribute("height", str(target))
                delta = max(delta, target - current)
        size = _one(slot.table, "sz")
        size.setAttribute("height", str(_number(size, "height") + delta))


def _bind_figures(
    template: _Template, pictures: tuple[bytes, ...]
) -> tuple[tuple[str, bytes], ...]:
    if len(pictures) != len(template.slots):
        raise ExternalAiHwpxError("EXTERNAL_AI_ITEM_PICTURE_COUNT_MISMATCH")
    claims = set()
    for node in _children(template.manifest):
        manifest_id = node.getAttribute("id")
        if manifest_id in claims or node.getAttribute("href").startswith("BinData/"):
            raise _invalid()
        claims.add(manifest_id)
    objects = {
        int(value)
        for node in _walk(_root(template.section))
        for attr in ("id", "instid")
        if (value := node.getAttribute(attr))
        and len(value) <= 10
        and value.isascii()
        and value.isdecimal()
    }
    object_id = 2_000_000_000
    members: dict[str, tuple[str, bytes]] = {}
    rows: dict[int, tuple[_PictureSlot, int]] = {}
    for slot, png in zip(template.slots, pictures, strict=True):
        try:
            w, h = read_external_ai_png_dimensions(png)
        except (ValueError, zlib.error) as exc:
            raise ExternalAiHwpxError("EXTERNAL_AI_ITEM_PNG_INVALID") from exc
        digest = sha256_bytes(png)
        if digest not in members:
            binary_id = f"eomExternalVisual{len(members) + 1}"
            if binary_id in claims:
                raise _invalid()
            member = f"BinData/{binary_id}.png"
            members[digest] = (member, png)
            prefix = template.manifest.prefix
            entry = template.content.createElementNS(_OPF, f"{prefix}:item" if prefix else "item")
            for key, value in (
                ("id", binary_id),
                ("href", member),
                ("media-type", "image/png"),
                ("isEmbeded", "1"),
            ):
                entry.setAttribute(key, value)
            template.manifest.appendChild(entry)
        member = members[digest][0]
        width, height = _shape(slot, w, h)
        while object_id in objects or object_id + 1 in objects:
            object_id += 2
        pic = _root(
            parseString(
                native_picture_xml(
                    binary_id=Path(member).stem,
                    object_id=object_id,
                    original_width=w * 28,
                    original_height=h * 28,
                    width=width,
                    height=height,
                )
            )
        )
        slot.run.replaceChild(template.section.importNode(pic, deep=True), _children(slot.run)[0])
        object_id += 2
        margins = _one(slot.cell, "cellMargin")
        needed = height + _number(margins, "top") + _number(margins, "bottom")
        prior = rows.get(id(slot.row))
        if prior is None or prior[1] < needed:
            rows[id(slot.row)] = (slot, needed)
    _expand_picture_rows(rows)
    return tuple(members.values())


def _native_sections(template: _Template) -> tuple[bytes, bytes]:
    layout = template.layout
    original = _root(template.section)

    def copy_element(element: Element, *, deep: bool = True) -> Element:
        return cast(Element, element.cloneNode(deep=deep))

    def serialize(elements: tuple[Element, ...]) -> bytes:
        root = copy_element(original, deep=False)
        for element in elements:
            root.appendChild(element)
        return root.toxml(encoding="utf-8")

    questions = tuple(copy_element(paragraph) for paragraph in layout.questions)
    first = questions[0]
    if layout.drop_template_number:
        runs = _parts(first, "run")
        first.removeChild(runs[0])
    first.insertBefore(copy_element(layout.prologue), first.firstChild)
    heading = copy_element(_parts(original, "p")[0], deep=False)
    heading.appendChild(copy_element(layout.prologue))
    paragraph_prefix = layout.questions[0].prefix
    prefix = f"{paragraph_prefix}:" if paragraph_prefix else ""
    run = template.section.createElementNS(HP_NS, prefix + "run")
    prior_runs = _parts(layout.solutions[0], "run")
    if prior_runs and prior_runs[0].hasAttribute("charPrIDRef"):
        run.setAttribute("charPrIDRef", prior_runs[0].getAttribute("charPrIDRef"))
    text = template.section.createElementNS(HP_NS, prefix + "t")
    text.appendChild(template.section.createTextNode(f"{layout.number}."))
    run.appendChild(text)
    heading.appendChild(run)
    questions_xml = serialize(questions)
    solutions_xml = serialize((heading, *(copy_element(p) for p in layout.solutions)))
    return questions_xml, solutions_xml


def _write_package(
    output: Path,
    parts: dict[str, bytes],
    section: bytes,
    content: bytes,
    members: tuple[tuple[str, bytes], ...] = (),
) -> None:
    parts = {**parts, _SECTION: section, _CONTENT: content}
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream, ZipFile(stream, "w", allowZip64=False) as archive:
        for name, data in (*parts.items(), *members):
            # The template thumbnail/text is stale and does not represent this question.
            if name.startswith("Preview/"):
                continue
            entry = ZipInfo(name, _STAMP)
            entry.compress_type = ZIP_STORED if name == "mimetype" else ZIP_DEFLATED
            archive.writestr(entry, data)


def prepare_external_ai_native_pair(
    payload: bytes, pictures: tuple[bytes, ...], *, question: Path, solution: Path
) -> int:
    """Extract native problem/solution parts and bind only the problem's live picture slots."""
    template = _load_template(payload)
    original_content = template.parts[_CONTENT]
    members = _bind_figures(template, pictures)
    question_part, solution_part = _native_sections(template)
    _write_package(
        question, template.parts, question_part, template.content.toxml(encoding="utf-8"), members
    )
    _write_package(solution, template.parts, solution_part, original_content)
    return template.layout.number
