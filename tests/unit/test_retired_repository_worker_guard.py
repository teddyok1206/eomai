"""Keep the legacy denial optional without changing any other worker masks."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "scripts/workflow/install_retired_repository_guard.sh"
LEGACY = "/home/eom/EOMIS"


def render(unit: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(GUARD), "render"],
        input=unit,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize(
    "unit",
    sorted((ROOT / "infra/systemd").glob("eom-worker-*.service"))
    + [
        ROOT / "infra/systemd" / name
        for name in (
            "eom-workflow-runner.service",
            "eom-workflow-maintenance.service",
            "eom-codex-auth-broker.service",
        )
    ],
    ids=lambda unit: unit.name,
)
def test_pinned_unit_keeps_all_denials(unit: Path) -> None:
    source = unit.read_text()
    masks = [
        path
        for line in source.splitlines()
        if line.startswith("InaccessiblePaths=")
        for path in line.split("=", 1)[1].split()
    ]
    outcome = render(source)
    assert outcome.returncode == 0, outcome.stderr
    expected = " ".join("-" + path if path == LEGACY else path for path in masks)
    assert outcome.stdout == f"[Service]\nInaccessiblePaths=\nInaccessiblePaths={expected}\n"


def test_only_exact_retired_path_is_changed() -> None:
    outcome = render(
        f"[Service]\nInaccessiblePaths={LEGACY}-unrelated /mnt/nas -/missing-device {LEGACY}\n"
    )
    assert outcome.returncode == 0, outcome.stderr
    assert outcome.stdout.splitlines()[-1] == (
        f"InaccessiblePaths={LEGACY}-unrelated /mnt/nas -/missing-device -{LEGACY}"
    )


@pytest.mark.parametrize(
    "masks",
    (
        "/mnt/nas",
        f"-{LEGACY}",
        f"{LEGACY} {LEGACY}",
        f'{LEGACY} "/other mask"',
        f"{LEGACY}\nInaccessiblePaths=",
    ),
)
def test_unknown_or_changed_base_is_rejected(masks: str) -> None:
    outcome = render(f"[Service]\nInaccessiblePaths={masks}\n")
    assert outcome.returncode != 0
    assert not outcome.stdout
