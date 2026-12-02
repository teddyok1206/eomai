"""Build the fixed Office review importer over the exact choice-layout v3 bundle."""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path

from scripts.catalog.build_h2orestart_equations import repack, sha

BASE_SHA256 = "1aaabf0114d6ec1cee130c9f5b01d756a321ba0525d0ea211cccec01acfeb99a"
SOURCE_SHA256 = "240dcb94d231fafea449bb0d5030aee13ae7d385e6a08dde87e1b45a6dc0bb91"
STYLE_SHA256 = "fb7069830c378cb0de54491703e389bd70e7896c2d93c4fbcd9839e28f3cb551"
SOURCE = Path("source/HwpDoc/paragraph/Ctrl_PageNumPos.java")
STYLE = Path("source/soffice/HancomEquationStyle.java")
PROVENANCE = Path(__file__).resolve().parents[2] / "third_party/h2orestart/0.7.14-eom.4"


def build(base: Path, upstream: Path, output: Path) -> Path:
    base_bytes, source_bytes = base.read_bytes(), upstream.read_bytes()
    style_bytes = (PROVENANCE.parent / "0.7.14-eom.2" / STYLE.name).read_bytes()
    if (sha(base_bytes), sha(source_bytes), sha(style_bytes)) != (
        BASE_SHA256,
        SOURCE_SHA256,
        STYLE_SHA256,
    ):
        raise ValueError("H2ORESTART_BUILD_INPUT_HASH_MISMATCH")
    output.mkdir(mode=0o700, exist_ok=False)
    with zipfile.ZipFile(io.BytesIO(base_bytes)) as bundle:
        entries = [(i.filename, bundle.read(i), i.compress_type) for i in bundle.infolist()]
        jar_bytes = bundle.read("H2Orestart.jar")

    with tempfile.TemporaryDirectory(prefix="review-import-", dir=output) as temporary:
        workspace = Path(temporary)
        source = workspace / SOURCE
        source.parent.mkdir(parents=True)
        source.write_bytes(source_bytes)
        style = workspace / STYLE
        style.parent.mkdir(parents=True)
        style.write_bytes(style_bytes)
        subprocess.run(
            [
                "/usr/bin/git",
                "apply",
                "--unidiff-zero",
                "--ignore-whitespace",
                str(PROVENANCE / "Ctrl_PageNumPos-hwpx-positions.patch"),
                str(PROVENANCE / "HancomEquationStyle-standalone-relations.patch"),
            ],
            cwd=workspace,
            check=True,
            capture_output=True,
            timeout=30,
        )
        jar = workspace / "base.jar"
        jar.write_bytes(jar_bytes)
        classes = workspace / "classes"
        classes.mkdir()
        subprocess.run(
            [
                "/usr/bin/java",
                "-m",
                "jdk.compiler/com.sun.tools.javac.Main",
                "-source",
                "8",
                "-target",
                "8",
                "-encoding",
                "UTF-8",
                "-cp",
                str(jar) + ":/usr/share/java/libreoffice-24.2.7.jar",
                "-d",
                str(classes),
                str(source),
                str(style),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        replacements = {
            path.relative_to(classes).as_posix(): path.read_bytes()
            for path in classes.rglob("*.class")
        }
        expected = {
            "HwpDoc/paragraph/Ctrl_PageNumPos.class",
            "HwpDoc/paragraph/Ctrl_PageNumPos$NumPos.class",
            "soffice/HancomEquationStyle.class",
        }
        if replacements.keys() != expected or any(
            value[:8] != b"\xca\xfe\xba\xbe\0\0\x004" for value in replacements.values()
        ):
            raise ValueError("H2ORESTART_BUILD_CLASSES_MISMATCH")
        with zipfile.ZipFile(io.BytesIO(jar_bytes)) as original:
            inner = [
                (
                    i.filename,
                    replacements.pop(i.filename, original.read(i)),
                    i.compress_type,
                )
                for i in original.infolist()
            ]
        if replacements:
            raise ValueError("H2ORESTART_BUILD_CLASS_MISSING_FROM_BASE")
        patched_jar = repack(inner)

    updated = []
    for name, value, compression in entries:
        if name == "H2Orestart.jar":
            value = patched_jar
        elif name == "description.xml":
            marker = b'<version value="0.7.14.3"/>'
            if value.count(marker) != 1:
                raise ValueError("H2ORESTART_BUILD_VERSION_MISMATCH")
            value = value.replace(marker, b'<version value="0.7.14.4"/>')
        updated.append((name, value, compression))
    result = repack(updated)
    target = output / "H2Orestart-0.7.14-eom.4.oxt"
    with target.open("xb") as stream:
        stream.write(result)
    report = {
        "base_sha256": BASE_SHA256,
        "bundle_sha256": sha(result),
        "jar_sha256": sha(patched_jar),
        "upstream_page_number_sha256": SOURCE_SHA256,
        "prior_equation_style_sha256": STYLE_SHA256,
    }
    (output / "build-manifest.json").write_text(json.dumps(report, sort_keys=True) + "\n")
    print(json.dumps(report, sort_keys=True))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-bundle", type=Path, required=True)
    parser.add_argument("--upstream-page-number-source", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    arguments = parser.parse_args()
    build(arguments.base_bundle, arguments.upstream_page_number_source, arguments.output_directory)
