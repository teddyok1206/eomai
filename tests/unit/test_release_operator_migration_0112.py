"""The protected retained-window release admits only its verified migration path."""

import json
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from eom_orchestrator.migration import CURRENT_MIGRATION_REVISION
from jsonschema import Draft202012Validator

from scripts.api import release_operator_runtime as operator
from tests.unit.test_release_operator_migration_0084 import kakao_stage as kakao_stage
from tests.unit.test_release_operator_runtime import _hash, _json
from tests.unit.test_release_operator_runtime import synthetic_stage as synthetic_stage

ROOT = Path(__file__).resolve().parents[2]
TARGET = "20261130_0112"
UPGRADE = operator.Callback.MIGRATION_UPGRADE_0112_FROM_0105
VERIFY = operator.Callback.MIGRATION_VERIFY_0112


def test_current_context_and_symmetric_shell_boundaries(kakao_stage):
    path, _, _ = kakao_stage
    value = json.loads(path.read_bytes())
    value.update(schema_version="release-operator-context/1.37", migration_revision=TARGET)
    path.write_bytes(_json(value))
    digest = _hash(path.read_bytes())
    resource = (ROOT / "scripts/api/release_operator_context_v1_37.schema.json").read_bytes()
    assert (
        resource
        == (ROOT / "schemas/operations/release-operator-context-v1_37.schema.json").read_bytes()
    )
    assert _hash(resource) == operator._SCHEMA_V1_37_SHA256
    validator = Draft202012Validator(json.loads(resource))
    validator.check_schema(validator.schema)
    assert validator.is_valid(value)
    assert not validator.is_valid(value | {"migration_revision": "20261129_0111"})
    context = operator.load_context(path, digest, "a" * 40)
    operator.admit(path, context, digest)
    operator.verify_admission(path, context, digest)
    assert CURRENT_MIGRATION_REVISION == TARGET
    assert operator._MIGRATION_CALLBACKS[VERIFY] == (TARGET, None)
    assert operator._MIGRATION_CALLBACKS[UPGRADE] == (TARGET, "20261126_0105")
    for name in ("release_operator_runtime.sh", "release_operator_boundary.sh"):
        assert f"{VERIFY}|{UPGRADE}" in (ROOT / "scripts/api" / name).read_text()
    assert (
        f'run_release_operator {VERIFY} "${{COMMIT}}"'
        in (ROOT / "scripts/api/deploy_release.sh").read_text()
    )


def test_only_new_window_migration_extends_the_reviewed_chain():
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    revisions = ScriptDirectory.from_config(config).iterate_revisions(TARGET, "20261126_0105")
    assert [script.revision for script in revisions] == [
        TARGET,
        *(f"20261129_{index:04d}" for index in range(111, 105, -1)),
    ]
