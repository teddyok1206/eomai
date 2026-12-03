"""External AI reference issuance has one exact additive production upgrade."""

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
TARGET = "20261203_0113"
PREVIOUS = "20261130_0112"
UPGRADE = operator.Callback.MIGRATION_UPGRADE_0113_FROM_0112
VERIFY = operator.Callback.MIGRATION_VERIFY_0113


def test_current_context_requires_exact_head_and_reuses_existing_wheel_closure(kakao_stage):
    path, _, _ = kakao_stage
    value = json.loads(path.read_bytes())
    value.update(schema_version="release-operator-context/1.38", migration_revision=TARGET)
    path.write_bytes(_json(value))
    digest = _hash(path.read_bytes())
    resource = (ROOT / "scripts/api/release_operator_context_v1_38.schema.json").read_bytes()
    assert (
        resource
        == (ROOT / "schemas/operations/release-operator-context-v1_38.schema.json").read_bytes()
    )
    assert _hash(resource) == operator._SCHEMA_V1_38_SHA256
    validator = Draft202012Validator(json.loads(resource))
    validator.check_schema(validator.schema)
    assert validator.is_valid(value)
    assert not validator.is_valid(value | {"migration_revision": PREVIOUS})
    context = operator.load_context(path, digest, "a" * 40)
    operator.admit(path, context, digest)
    operator.verify_admission(path, context, digest)
    assert CURRENT_MIGRATION_REVISION == TARGET
    assert operator._MIGRATION_CALLBACKS[VERIFY] == (TARGET, None)
    assert operator._MIGRATION_CALLBACKS[UPGRADE] == (TARGET, PREVIOUS)
    for name in ("release_operator_runtime.sh", "release_operator_boundary.sh"):
        assert f"{VERIFY}|{UPGRADE}" in (ROOT / "scripts/api" / name).read_text()
    assert (
        f'run_release_operator {VERIFY} "${{COMMIT}}"'
        in (ROOT / "scripts/api/deploy_release.sh").read_text()
    )


def test_only_external_ai_identity_schema_extends_the_predecessor():
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    revisions = ScriptDirectory.from_config(config).iterate_revisions(TARGET, PREVIOUS)
    assert [script.revision for script in revisions] == [TARGET]
