"""File-only preparation of a blank from the reviewed one-question Hancom template."""

from __future__ import annotations

import argparse
import copy
from pathlib import Path
from tempfile import TemporaryDirectory

from eom_hwpx_builder.content_team_handoff import EXPECTED_MEMBER_HASHES
from eom_hwpx_builder.curated_package_merge import merge_native_hwpx, write_native_package
from eom_hwpx_builder.curated_resources import NativeMergeProfile, fail
from eom_hwpx_builder.native_item_nodes import HP, NativeItemNodes
from eom_hwpx_builder.native_item_renderer import prepare_native_item_template
from eom_hwpx_builder.util import sha256_file
from eom_hwpx_builder.xmlsafe import local_name
from lxml import etree  # type: ignore[import-untyped]


def prepare_curated_blank(template: Path, output: Path) -> None:
    """Keep page and editable paragraph styles; omit every example and marker."""
    document = prepare_native_item_template(template, EXPECTED_MEMBER_HASHES["automation-template"])
    header = copy.deepcopy(document.header)
    original = document.sections[0][1]
    nodes = NativeItemNodes(original, header)
    properties = tuple(original.iter(HP + "secPr"))
    columns = tuple(original.iter(HP + "colPr"))
    if len(properties) != 1 or len(columns) != 1:
        fail("blank question template lacks the reviewed page and column settings")
    section = etree.Element(original.tag, nsmap=original.nsmap)
    page = nodes.paragraph()
    run = page[0]
    run.clear(keep_tail=True)
    run.set("charPrIDRef", nodes.styles["body"].character)
    run.append(copy.deepcopy(properties[0]))
    control = etree.SubElement(run, HP + "ctrl")
    control.append(copy.deepcopy(columns[0]))
    section.append(page)
    section.append(nodes.paragraph(role="stem"))
    section.append(nodes.paragraph())
    content = copy.deepcopy(document.content)
    for child in content.iter():
        if local_name(child.tag) == "title":
            child.text = "빈 문항"

    parts = {
        row.info.filename: row.data
        for row in document.package.entries
        if not row.info.filename.startswith("Preview/")
    }
    for path, root in (
        ("Contents/section0.xml", section),
        ("Contents/header.xml", header),
        ("Contents/content.hpf", content),
    ):
        parts[path] = etree.tostring(root, encoding="utf-8", xml_declaration=True, standalone=True)
    # Publish a native package whose manifest is rebuilt without the template's preview members.
    with TemporaryDirectory(prefix="curated-blank-", dir=output.parent) as temporary:
        candidate = Path(temporary) / "blank-candidate.hwpx"
        write_native_package(parts, candidate)
        merge_native_hwpx((candidate,), output, profile=NativeMergeProfile.EDITABLE_V2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare_curated_blank(args.template, args.output)
    print(sha256_file(args.output))


if __name__ == "__main__":
    main()
