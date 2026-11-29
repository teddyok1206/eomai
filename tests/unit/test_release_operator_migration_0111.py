"""Release Kakao periodic collection from exactly the deployed 0105 schema."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from jsonschema import Draft202012Validator

from scripts.api import release_operator_runtime as operator
from tests.unit.test_release_operator_migration_0084 import kakao_stage as kakao_stage
from tests.unit.test_release_operator_runtime import FakeEngine, _hash, _json
from tests.unit.test_release_operator_runtime import synthetic_stage as synthetic_stage

ROOT = Path(__file__).resolve().parents[2]
PREDECESSOR = "20261126_0105"
TARGET = "20261129_0111"
VERIFY = operator.Callback.MIGRATION_VERIFY_0111
UPGRADE = operator.Callback.MIGRATION_UPGRADE_0111_FROM_0105


@pytest.fixture
def periodic_stage(kakao_stage, monkeypatch):
    from eom_orchestrator import migration

    monkeypatch.setattr(migration, "CURRENT_MIGRATION_REVISION", TARGET)
    path, _, _ = kakao_stage
    value = json.loads(path.read_bytes())
    value.update(schema_version="release-operator-context/1.36", migration_revision=TARGET)
    path.write_bytes(_json(value))
    digest = _hash(path.read_bytes())
    return path, operator.load_context(path, digest, "a" * 40), digest


def test_admitted_and_historical_contexts_are_distinct(periodic_stage):
    path, context, digest = periodic_stage
    raw = (ROOT / "scripts/api/release_operator_context_v1_36.schema.json").read_bytes()
    historical = (ROOT / "scripts/api/release_operator_context_v1_35.schema.json").read_bytes()
    assert _hash(raw) == operator._SCHEMA_V1_36_SHA256
    assert _hash(historical) == operator._SCHEMA_V1_35_SHA256
    assert (
        raw == (ROOT / "schemas/operations/release-operator-context-v1_36.schema.json").read_bytes()
    )
    validator = Draft202012Validator(json.loads(raw))
    validator.check_schema(validator.schema)
    assert validator.is_valid(json.loads(path.read_bytes()))
    assert not validator.is_valid(
        {**json.loads(path.read_bytes()), "migration_revision": PREDECESSOR}
    )

    for name in ("release_operator_runtime.sh", "release_operator_boundary.sh"):
        assert f"{VERIFY}|{UPGRADE}" in (ROOT / "scripts/api" / name).read_text()
    cli = (ROOT / "scripts/api/migrate_release.sh").read_text()
    assert f'--upgrade-0111) run_release_operator {UPGRADE} "${{EXPECTED_COMMIT}}"' in cli
    assert f'--verify-0111) run_release_operator {VERIFY} "${{EXPECTED_COMMIT}}"' in cli
    assert (
        f'run_release_operator {VERIFY} "${{COMMIT}}"'
        in (ROOT / "scripts/api/deploy_release.sh").read_text()
    )

    operator.admit(path, context, digest)
    operator.verify_admission(path, context, digest)
    receipt = json.loads((path.parent / "operator-admission.json").read_bytes())
    assert receipt["schema_version"] == "release-operator-admission/1.36"
    assert receipt["migration_revision"] == TARGET


def test_migration_path_includes_only_the_six_reviewed_successors():
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    revisions = ScriptDirectory.from_config(config).iterate_revisions(TARGET, PREDECESSOR)
    assert [script.revision for script in revisions] == [
        f"20261129_{index:04d}" for index in range(111, 105, -1)
    ]


@pytest.mark.parametrize(
    ("callback", "live_head", "upgrades", "error_code"),
    [
        (VERIFY, TARGET, 0, None),
        (UPGRADE, PREDECESSOR, 1, None),
        (UPGRADE, TARGET, 0, None),
        (VERIFY, PREDECESSOR, 0, "RELEASE_OPERATOR_MIGRATION_HEAD_MISMATCH"),
        (UPGRADE, "20261123_0098", 0, "RELEASE_OPERATOR_MIGRATION_HEAD_MISMATCH"),
        (UPGRADE, "20261126_0104", 0, "RELEASE_OPERATOR_MIGRATION_HEAD_MISMATCH"),
        (UPGRADE, "20261129_0110", 0, "RELEASE_OPERATOR_MIGRATION_HEAD_MISMATCH"),
        (
            operator.Callback.MIGRATION_VERIFY_0105,
            TARGET,
            0,
            "RELEASE_OPERATOR_REVISION_UNSUPPORTED",
        ),
    ],
)
def test_exact_upgrade_or_read_only_observation(
    periodic_stage, monkeypatch, callback, live_head, upgrades, error_code
):
    from alembic import command
    from eom_api import build_info
    from eom_orchestrator import database

    path, context, _ = periodic_stage
    monkeypatch.setattr(build_info, "get_build_info", lambda: context)
    engine, calls = FakeEngine(live_head), []
    monkeypatch.setattr(database, "build_engine", lambda: engine)

    def upgrade(configuration, target):
        assert target == TARGET
        assert configuration.get_main_option("script_location") == str(
            path.parent / "source/migrations"
        )
        assert configuration.get_main_option("prepend_sys_path") == ""
        calls.append(target)
        engine.revision = target

    monkeypatch.setattr(command, "upgrade", upgrade)
    if error_code is None:
        operator.run_callback(path.parent, context, callback)
    else:
        with pytest.raises(operator.OperatorRuntimeError, match=error_code):
            operator.run_callback(path.parent, context, callback)
    assert len(calls) == upgrades

    previous = replace(
        context, schema_version="release-operator-context/1.35", migration_revision=PREDECESSOR
    )
    with pytest.raises(
        operator.OperatorRuntimeError, match="RELEASE_OPERATOR_REVISION_UNSUPPORTED"
    ):
        operator.run_callback(path.parent, previous, UPGRADE)
    assert len(calls) == upgrades
