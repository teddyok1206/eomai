"""Test the reviewed OXT's actual Java classes without a live review or DB."""

import hashlib
import os
import subprocess
import zipfile
from pathlib import Path

import pytest
from eom_catalog_service.office_conversion_profiles import DOCUMENT_REVIEW_OFFICE_PROFILE

ROOT = Path(__file__).resolve().parents[2]


def test_shipped_importer_accepts_official_positions_and_standalone_relations(
    tmp_path: Path,
) -> None:
    profile = DOCUMENT_REVIEW_OFFICE_PROFILE
    override = os.environ.get("EOM_TEST_OFFICE_REVIEW_V4_OXT")
    bundle = Path(override) if override else profile.h2orestart_bundle
    if override is None and not bundle.is_file():
        pytest.skip("build the pinned OXT and set EOM_TEST_OFFICE_REVIEW_V4_OXT")
    assert hashlib.sha256(bundle.read_bytes()).hexdigest() == profile.h2orestart_sha256
    jar = tmp_path / "H2Orestart.jar"
    with zipfile.ZipFile(bundle) as archive:
        jar.write_bytes(archive.read("H2Orestart.jar"))
    classpath = f"{jar}:/usr/share/java/libreoffice-24.2.7.jar"
    subprocess.run(
        [
            "/usr/bin/java",
            "-m",
            "jdk.compiler/com.sun.tools.javac.Main",
            "-cp",
            classpath,
            "-d",
            str(tmp_path),
            str(ROOT / "tests/fixtures/h2orestart/ReviewCompatibilityCases.java"),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    tested = subprocess.run(
        ["/usr/bin/java", "-cp", f"{tmp_path}:{classpath}", "ReviewCompatibilityCases"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    assert tested.stdout == b"H2ORESTART_REVIEW_COMPATIBILITY_PASS"
