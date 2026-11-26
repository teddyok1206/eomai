from __future__ import annotations

import subprocess
import sys
import zipfile
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from eom_workflow import schemas as workflow_schemas
from eom_workflow.control_schemas import control_schema_inventory, load_control_schema
from eom_workflow.schemas import (
    INPUT_SCHEMA_FILES,
    INPUT_SCHEMA_FILES_V1_4,
    RESULT_SCHEMA_FILES,
    WorkflowSchemaError,
    load_content_team_editorial_material_schema,
    load_content_team_image_route_schema,
    load_content_team_material_requirement_schema,
    load_content_team_material_requirement_v2_schema,
    load_definition_schema,
    load_inference_transfer_workflow_request_schema,
    load_inference_transfer_workflow_request_schema_v11,
    load_json_schema,
    load_knowledge_item_brief_schema,
    load_knowledge_item_brief_v2_schema,
    load_knowledge_item_brief_v3_schema,
    load_knowledge_item_brief_v4_schema,
    load_knowledge_item_brief_v5_schema,
    load_role_input_schema,
    load_role_result_schema,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CANONICAL_SCHEMA_ROOT = REPOSITORY_ROOT / "schemas/workflow"
RESOURCE_ROOT = files("eom_workflow").joinpath("resources")
EXPECTED_RESOURCES = frozenset(
    path.relative_to(CANONICAL_SCHEMA_ROOT).as_posix()
    for path in CANONICAL_SCHEMA_ROOT.rglob("*.schema.json")
)


def test_workflow_schema_resources_match_canonical_sources() -> None:
    mapped_names = (
        *INPUT_SCHEMA_FILES.values(),
        *INPUT_SCHEMA_FILES_V1_4.values(),
        *RESULT_SCHEMA_FILES.values(),
    )
    assert len(mapped_names) == len(set(mapped_names))
    assert {
        "workflow-definition.schema.json",
        "knowledge-item-brief-v1.schema.json",
        "knowledge-item-brief-v2.schema.json",
        "knowledge-item-brief-v3.schema.json",
        "knowledge-item-brief-v4.schema.json",
        "knowledge-item-brief-v5.schema.json",
        "content-team-material-requirement-v1.schema.json",
        "content-team-material-requirement-v2.schema.json",
        "roles/content-team-editorial-material-v1.schema.json",
        "roles/content-team-image-route-v1.schema.json",
        *(f"roles/{name}" for name in mapped_names),
    } <= EXPECTED_RESOURCES
    actual = {
        path.relative_to(Path(str(RESOURCE_ROOT))).as_posix()
        for path in Path(str(RESOURCE_ROOT)).rglob("*.schema.json")
    }
    assert actual == EXPECTED_RESOURCES
    for logical_name in sorted(EXPECTED_RESOURCES):
        assert (
            RESOURCE_ROOT.joinpath(logical_name).read_bytes()
            == (CANONICAL_SCHEMA_ROOT / logical_name).read_bytes()
        )


def test_workflow_schemas_load_from_package_resources() -> None:
    assert load_definition_schema()["$id"].endswith("/workflow-definition.schema.json")
    assert load_inference_transfer_workflow_request_schema()["$id"] == (
        "eom://schemas/workflow/inference-transfer-workflow-request/1.0"
    )
    assert load_inference_transfer_workflow_request_schema_v11()["$id"] == (
        "eom://schemas/workflow/inference-transfer-workflow-request/1.1"
    )
    assert load_knowledge_item_brief_schema()["$id"].endswith("knowledge-item-brief-v1")
    assert load_knowledge_item_brief_v2_schema()["$id"].endswith("knowledge-item-brief-v2")
    assert load_knowledge_item_brief_v3_schema()["$id"].endswith("knowledge-item-brief-v3")
    assert load_knowledge_item_brief_v4_schema()["$id"].endswith("knowledge-item-brief-v4")
    assert load_knowledge_item_brief_v5_schema()["$id"].endswith("knowledge-item-brief-v5")
    assert load_content_team_material_requirement_schema()["$id"].endswith(
        "content-team-material-requirement/1.0"
    )
    assert load_content_team_material_requirement_v2_schema()["$id"].endswith(
        "content-team-material-requirement/2.0"
    )
    assert load_content_team_editorial_material_schema()["$id"].endswith(
        "content-team-editorial-material/1.0"
    )
    assert load_content_team_image_route_schema()["$id"].endswith("content-team-image-route/1.0")
    for role in INPUT_SCHEMA_FILES:
        assert load_role_input_schema(role)["$id"].endswith("-input.schema.json")
    for role in INPUT_SCHEMA_FILES_V1_4:
        assert load_role_input_schema(role, "workflow-role/1.4.0")["$id"].endswith(
            "-input-v1.schema.json"
        )
    for schema_id in RESULT_SCHEMA_FILES:
        assert "-result" in load_role_result_schema(schema_id)["$id"]
    for name, _ in control_schema_inventory():
        assert isinstance(load_control_schema(name), dict)


def test_cached_role_schema_materialization_returns_isolated_public_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workflow_schemas._role_result_schema.cache_clear()
    original_loader = workflow_schemas.load_json_schema
    calls = 0

    def counted_loader(resource: Any, logical_name: str) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return original_loader(resource, logical_name)

    monkeypatch.setattr(workflow_schemas, "load_json_schema", counted_loader)
    first = load_role_result_schema("authoring-result@12.0")
    second = load_role_result_schema("authoring-result@12.0")

    assert calls == 1
    assert first == second
    assert first is not second
    first["x-caller-mutation"] = True
    assert "x-caller-mutation" not in load_role_result_schema("authoring-result@12.0")


def test_cached_content_team_schema_materialization_returns_isolated_public_values() -> None:
    first = load_content_team_editorial_material_schema()
    second = load_content_team_editorial_material_schema()
    assert first == second
    assert first is not second
    first["x-caller-mutation"] = True
    assert "x-caller-mutation" not in load_content_team_editorial_material_schema()


def test_missing_workflow_schema_is_a_typed_resource_error(tmp_path: Path) -> None:
    with pytest.raises(
        WorkflowSchemaError,
        match=(
            r"workflow schema resource unavailable: roles/missing.schema.json "
            r"\(package=eom_workflow, distribution=eom-platform@"
        ),
    ):
        load_json_schema(tmp_path / "missing.schema.json", "roles/missing.schema.json")


@pytest.fixture(scope="module")
def platform_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    wheel_dir = tmp_path_factory.mktemp("workflow-wheel")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            "--wheel-dir",
            str(wheel_dir),
            str(REPOSITORY_ROOT),
        ],
        cwd=wheel_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    wheels = tuple(wheel_dir.glob("eom_platform-*.whl"))
    assert len(wheels) == 1
    return wheels[0]


@pytest.fixture(scope="module")
def installed_platform(platform_wheel: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("installed-workflow-wheel")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-index",
            "--no-compile",
            "--target",
            str(target),
            str(platform_wheel),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return target


@pytest.fixture(scope="module")
def installed_kakao_contracts(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The optional role inventory needs its matching pure wheel, not browser/PDF runtime code."""
    wheel_dir = tmp_path_factory.mktemp("kakao-contract-wheel")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-index",
            "--no-build-isolation",
            "--wheel-dir",
            str(wheel_dir),
            str(REPOSITORY_ROOT / "packages/kakao_archive_contracts"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    wheels = tuple(wheel_dir.glob("eom_kakao_archive_contracts-*.whl"))
    assert len(wheels) == 1
    target = tmp_path_factory.mktemp("installed-kakao-contract-wheel")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-index",
            "--no-compile",
            "--target",
            str(target),
            str(wheels[0]),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return target


def test_built_wheel_contains_workflow_schemas(platform_wheel: Path) -> None:
    prefix = "eom_workflow/resources/"
    with zipfile.ZipFile(platform_wheel) as archive:
        names = set(archive.namelist())
        packaged = {
            name.removeprefix(prefix)
            for name in names
            if name.startswith(prefix) and name.endswith(".schema.json")
        }
        assert packaged == EXPECTED_RESOURCES
        record_name = next(name for name in names if name.endswith(".dist-info/RECORD"))
        record = archive.read(record_name).decode("utf-8")
        for logical_name in EXPECTED_RESOURCES:
            member = prefix + logical_name
            assert archive.read(member) == (CANONICAL_SCHEMA_ROOT / logical_name).read_bytes()
            assert member in record


def test_installed_wheel_parses_refresh_intent_without_checkout(
    installed_platform: Path, tmp_path: Path
) -> None:
    from eom_identifiers import canonical_json_bytes

    from tests.unit.test_local_embedding_index_refresh_contracts import refresh_case

    payload = tmp_path / "synthetic-index-refresh-request.json"
    _, body, _, _ = refresh_case()
    payload.write_bytes(canonical_json_bytes(body))
    program = """
import json
import sys
from pathlib import Path
installed = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(installed))
import eom_workflow.local_embedding_index_refresh as contract
import eom_catalog_service.embedding_index_refresh_plan as planner
from eom_workflow.local_embedding_request import parse_local_embedding_executable_request
for module in (contract, planner):
    assert Path(module.__file__).resolve().is_relative_to(installed)
raw = Path(sys.argv[2]).read_bytes()
request = contract.parse_index_refresh_request(json.loads(raw))
assert contract.index_refresh_request_bytes(request) == raw
assert parse_local_embedding_executable_request(request) == request
assert not any(Path(value).is_relative_to(sys.argv[3]) for value in sys.path if value)
print("INSTALLED_REFRESH_CONTRACT=PASS; PARSING_IS_NOT_AUTHORITY")
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            program,
            str(installed_platform),
            str(payload),
            str(REPOSITORY_ROOT),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "INSTALLED_REFRESH_CONTRACT=PASS" in result.stdout


def test_installed_wheel_loads_schemas_without_source_checkout(
    installed_platform: Path, installed_kakao_contracts: Path, tmp_path: Path
) -> None:
    definition = tmp_path / "generic-item-development.v1.1.yaml"
    definition.write_bytes(
        (REPOSITORY_ROOT / "config/workflows/generic-item-development.v1.1.yaml").read_bytes()
    )
    transfer_definition = tmp_path / "item-inference-transfer-comparison.v1.yaml"
    transfer_definition.write_bytes(
        (
            REPOSITORY_ROOT / "config/workflows/item-inference-transfer-comparison.v1.yaml"
        ).read_bytes()
    )
    axes_definition = tmp_path / "item-inference-transfer-comparison.v1_1.yaml"
    axes_definition.write_bytes(
        (
            REPOSITORY_ROOT / "config/workflows/item-inference-transfer-comparison.v1_1.yaml"
        ).read_bytes()
    )
    script = """
from __future__ import annotations
import importlib.util
import sys
from pathlib import Path

installed_root = Path(sys.argv[1]).resolve()
repository = sys.argv[2]
definition_path = Path(sys.argv[3])
transfer_definition_path = Path(sys.argv[4])
axes_definition_path = Path(sys.argv[5])
sys.path.insert(0, str(installed_root))
optional_contract_root = Path(sys.argv[6]).resolve()
sys.path.insert(0, str(optional_contract_root))
import eom_kakao_archive_contracts.concept_validation as concept_validation
assert Path(concept_validation.__file__).resolve().is_relative_to(optional_contract_root)

from eom_workflow.compiler import compile_definition
from eom_workflow.control_schemas import control_schema_inventory, load_control_schema
from eom_workflow.inference_transfer import (
    TRANSFER_PAIR_PROTOCOL, TRANSFER_PAIR_RESULT_SCHEMA,
    TRANSFER_PAIR_PROTOCOL_V11, TRANSFER_PAIR_RESULT_SCHEMA_V11,
)
from eom_workflow.schemas import (
    INPUT_SCHEMA_FILES,
    RESULT_SCHEMA_FILES,
    load_definition_schema,
    load_inference_transfer_workflow_request_schema,
    load_inference_transfer_workflow_request_schema_v11,
    load_role_input_schema,
    load_role_result_schema,
)

spec = importlib.util.find_spec("eom_workflow")
assert spec is not None and spec.origin is not None
assert Path(spec.origin).resolve().is_relative_to(installed_root)
assert repository not in spec.origin
load_definition_schema()
for role in INPUT_SCHEMA_FILES:
    load_role_input_schema(role)
for schema_id in RESULT_SCHEMA_FILES:
    load_role_result_schema(schema_id)
load_role_input_schema("support", TRANSFER_PAIR_PROTOCOL)
load_role_result_schema(TRANSFER_PAIR_RESULT_SCHEMA)
load_role_input_schema("support", TRANSFER_PAIR_PROTOCOL_V11)
load_role_result_schema(TRANSFER_PAIR_RESULT_SCHEMA_V11)
from eom_catalog_contracts.inference_transfer_pair_result_v11 import PairComparisonResultV11
from eom_catalog_contracts.inference_transfer_invocation_v11 import (
    InferenceTransferPairSubmitRequestV11,
    InferenceTransferWorkflowReadResultV11,
)
from eom_catalog_contracts.inference_transfer_workflow_binding_v11 import (
    parse_workflow_binding_request_v11,
)
from eom_catalog_service.inference_transfer_workflow_dispatch_v11 import (
    dispatch_inference_transfer_workflow_frame_v11,
)
from eom_catalog_service.inference_transfer_service import InferenceTransferApplicationService
from eom_catalog_contracts.inference_transfer_experiment import (
    InferenceTransferExperimentRequest,
    InferenceTransferExperimentResult,
)
from eom_catalog_contracts.inference_transfer_snapshot import (
    InferenceTransferSnapshotPrepareRequest,
    InferenceTransferSnapshotReadRequest,
    InferenceTransferSnapshotAuthorizeRequest,
)
from eom_catalog_contracts.inference_transfer_snapshot_binding import (
    parse_binding_request,
    parse_binding_reply,
)
from eom_catalog_contracts.validation import load_schema as load_catalog_schema
from eom_catalog_service.inference_transfer_experiment import (
    run_staged_inference_transfer_experiment,
)
from eom_catalog_service.inference_transfer_worker_preparation import (
    prepare_inference_transfer_worker_comparison,
)
from eom_workflow.inference_transfer_control import ResolvedExecutionPlanV21
from eom_workflow.inference_transfer_bootstrap_contract import (
    InferenceTransferBootstrapManifest,
    validate_inference_transfer_reviewed_instruction,
)
from eom_workflow.inference_transfer_workflow import InferenceTransferWorkflowRequest
from eom_workflow.inference_transfer_materialization import (
    InferenceTransferMaterializationContext,
    validate_inference_transfer_workflow_plan,
)
from eom_catalog_service.inference_transfer_item_projection import project_staged_item_entry
from eom_catalog_service.inference_transfer_snapshot_service import (
    InferenceTransferSnapshotApplicationService,
)
from eom_catalog_service.inference_transfer_snapshot_catalog_adapter import (
    CatalogInferenceTransferSnapshotSourceAdapter,
)
from eom_catalog_service.inference_transfer_snapshot_dispatch import (
    dispatch_snapshot_frame,
)
from eom_workflow_runner.inference_transfer_admission import InferenceTransferSubmissionContext
from eom_orchestrator.execution_materializer import preflight_inference_transfer_materialization
from eom_orchestrator.inference_transfer_resolution import (
    resolve_inference_transfer_execution_plan,
)
from eom_orchestrator.inference_transfer_bootstrap import (
    prepare_inference_transfer_controls,
    release_inference_transfer_controls,
)
from eom_orchestrator.inference_transfer_snapshot_staging import (
    stage_snapshot_experiment,
    reauthorize_staged_experiment,
)
from eom_workflow_runner.inference_transfer_executor import PlatformInferenceTransferExecutor
from eom_workflow_runner.role_execution_port import RoleExecutionResult
from eom_workflow_runner.role_execution_binding import bind_platform_role_job
from eom_catalog_contracts.kakao_concept_authorization import (
    KakaoConceptAuthorizationRequest,
)
from eom_orchestrator.kakao_concept_execution import KakaoConceptExecutionContext
from eom_workflow_runner.kakao_concept_catalog_client import CatalogKakaoConceptSourceReader
from eom_catalog_service.kakao_concept_authorization import (
    CatalogKakaoConceptAuthorizationService,
)
load_catalog_schema("kakao-concept-authorization-v1")
load_catalog_schema("kakao-concept-knowledge-v1")
from eom_catalog_contracts.kakao_concept_knowledge import KakaoConceptKnowledge
from eom_catalog_service.kakao_concept_composition import prepare_kakao_concept_composition
from eom_catalog_service.kakao_concept_phase_results import read_kakao_concept_phase_result
from eom_catalog_service.kakao_concept_study import prepare_kakao_concept_study
from eom_catalog_contracts.kakao_study_store import KakaoStudyCreate
from eom_catalog_service.kakao_study_service import KakaoStudyService
load_catalog_schema("kakao-study-store-v1")
from eom_catalog_contracts.kakao_study_export import KakaoStudyExportCreate
from eom_catalog_service.kakao_study_pdf_inputs import KakaoSavedStudyPdfSource
load_catalog_schema("kakao-study-export-v1")
from eom_catalog_contracts.kakao_delivery_rpc import KakaoStudyView, ReadKakaoStudySelectionRequest
load_catalog_schema("catalog-kakao-study-v1")
from eom_catalog_service.kakao_concept_continuation import KakaoConceptCoordinator
from eom_catalog_service.kakao_concept_workflow_submission import start_kakao_concept_task
from eom_catalog_contracts.kakao_concept_rpc import ConceptView, ReadConceptRequest
from eom_catalog_service.kakao_concept_reads import read_kakao_concept, open_kakao_concept_page
from eom_orchestrator.kakao_concept_artifact import stage_kakao_concept_artifact
from eom_orchestrator.kakao_support_bootstrap import bootstrap_kakao_concepts
from eom_orchestrator.kakao_support_bootstrap import bootstrap_kakao_reports
load_catalog_schema("catalog-kakao-concept-v1")
KakaoConceptAuthorizationRequest(
    workflow_id="workflow_" + "1" * 32, step_run_id="steprun_" + "2" * 32,
    plan_id="execplan_" + "3" * 32, plan_sha256="sha256:" + "4" * 64,
    work_sha256="sha256:" + "5" * 64,
)
load_inference_transfer_workflow_request_schema()
load_inference_transfer_workflow_request_schema_v11()
load_catalog_schema("item-inference-transfer")
load_catalog_schema("item-inference-transfer-experiment")
load_catalog_schema("item-inference-transfer-snapshot")
load_catalog_schema("item-inference-transfer-snapshot-binding")
load_catalog_schema("item-inference-transfer-pair-result-v1.1")
load_catalog_schema("item-inference-transfer-invocation-v1.1")
load_catalog_schema("item-inference-transfer-workflow-binding-v1.1")
assert "torch" not in sys.modules and "transformers" not in sys.modules
for name, _ in control_schema_inventory():
    load_control_schema(name)
compiled = compile_definition(
    definition_path,
    {"authoring", "image", "review", "item_management"},
)
assert compiled.definition.definition_key == "generic-item-development"
assert compiled.definition.definition_version == "1.1.0"
transfer = compile_definition(transfer_definition_path, {"support"})
assert transfer.definition.definition_key == "item-inference-transfer-comparison"
assert transfer.definition.definition_version == "1.0.0"
axes = compile_definition(axes_definition_path, {"support"})
assert axes.definition.definition_key == "item-inference-transfer-comparison"
assert axes.definition.definition_version == "1.1.0"
print("installed_workflow_wheel_resources=PASS")
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(installed_platform),
            str(REPOSITORY_ROOT),
            str(definition),
            str(transfer_definition),
            str(axes_definition),
            str(installed_kakao_contracts),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "installed_workflow_wheel_resources=PASS"


def test_installed_orchestrator_uses_explicit_external_worker_configuration(
    installed_platform: Path, tmp_path: Path
) -> None:
    worker_config = tmp_path / "worker-slots.yaml"
    worker_config.write_bytes((REPOSITORY_ROOT / "config/worker-slots.example.yaml").read_bytes())
    script = """
from __future__ import annotations
import importlib.util
import os
import sys
from pathlib import Path

installed_root = Path(sys.argv[1]).resolve()
repository = sys.argv[2]
config = Path(sys.argv[3]).resolve()
sys.path.insert(0, str(installed_root))
os.environ["EOM_WORKER_CONFIG"] = str(config)

from eom_orchestrator.doctor import runtime_configuration_check
from eom_orchestrator.runtime_configuration import resolve_worker_configuration
from eom_orchestrator.settings import DEFAULT_WORKER_CONFIG, Settings, WorkerConfigSource

spec = importlib.util.find_spec("eom_orchestrator")
assert spec is not None and spec.origin is not None
assert Path(spec.origin).resolve().is_relative_to(installed_root)
assert repository not in spec.origin
settings = Settings.from_environment()
assert settings.worker_config == config
assert settings.worker_config_source is WorkerConfigSource.ENVIRONMENT
assert DEFAULT_WORKER_CONFIG == Path("/etc/eom/worker-slots.yaml")
assert settings.worker_config != Path(sys.prefix) / "config" / "worker-slots.example.yaml"
resolved = resolve_worker_configuration(settings)
assert resolved.live_worker.slot_id == "01"
assert runtime_configuration_check(settings).passed
print("installed_orchestrator_configuration=PASS")
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(installed_platform),
            str(REPOSITORY_ROOT),
            str(worker_config),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "installed_orchestrator_configuration=PASS"


def test_installed_workflow_runner_uses_external_operator_configuration(
    installed_platform: Path, tmp_path: Path
) -> None:
    definition = tmp_path / "generic-item-development.yaml"
    actors = tmp_path / "human-actors.yaml"
    runner = tmp_path / "workflow-runner.yaml"
    prompts = tmp_path / "workflow-prompts"
    definition.write_bytes(
        (REPOSITORY_ROOT / "config/workflows/generic-item-development.v1.2.yaml").read_bytes()
    )
    actors.write_bytes((REPOSITORY_ROOT / "config/human-actors.example.yaml").read_bytes())
    runner.write_bytes((REPOSITORY_ROOT / "config/workflow-runner.example.yaml").read_bytes())
    prompts.mkdir()
    script = """
from __future__ import annotations
import importlib.util
import os
import sys
from pathlib import Path

installed_root = Path(sys.argv[1]).resolve()
repository = sys.argv[2]
definition, actors, runner, prompts = map(Path, sys.argv[3:])
sys.path.insert(0, str(installed_root))
os.environ["EOM_WORKFLOW_DEFINITION"] = str(definition)
os.environ["EOM_HUMAN_ACTOR_CONFIG"] = str(actors)
os.environ["EOM_WORKFLOW_RUNNER_CONFIG"] = str(runner)
os.environ["EOM_WORKFLOW_PROMPT_ROOT"] = str(prompts)

from eom_workflow import compile_definition_data
from eom_workflow_runner.settings import (
    DEFAULT_HUMAN_ACTOR_CONFIG,
    DEFAULT_WORKFLOW_DEFINITION,
    DEFAULT_WORKFLOW_PROMPT_ROOT,
    DEFAULT_WORKFLOW_RUNNER_CONFIG,
    WorkflowSettings,
    load_workflow_yaml,
)

spec = importlib.util.find_spec("eom_workflow_runner")
assert spec is not None and spec.origin is not None
assert Path(spec.origin).resolve().is_relative_to(installed_root)
assert repository not in spec.origin
settings = WorkflowSettings.from_environment()
assert settings.definition_path == definition
assert settings.actor_config_path == actors
assert settings.runner_config_path == runner
assert settings.prompt_root == prompts
assert settings.load_actors().role_for("reviewer_01") == "reviewer"
assert settings.load_runner().command_lease_seconds == 7500
compiled = compile_definition_data(
    load_workflow_yaml(settings.definition_path),
    str(settings.definition_path),
    {"authoring", "image", "review", "item_management"},
)
assert compiled.definition.definition_version == "1.2.0"
assert DEFAULT_WORKFLOW_DEFINITION == Path("/etc/eom/workflows/generic-item-development.yaml")
assert DEFAULT_HUMAN_ACTOR_CONFIG == Path("/etc/eom/human-actors.yaml")
assert DEFAULT_WORKFLOW_RUNNER_CONFIG == Path("/etc/eom/workflow-runner.yaml")
assert DEFAULT_WORKFLOW_PROMPT_ROOT == Path("/etc/eom/workflow-prompts")
print("installed_workflow_runner_configuration=PASS")
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(installed_platform),
            str(REPOSITORY_ROOT),
            str(definition),
            str(actors),
            str(runner),
            str(prompts),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "installed_workflow_runner_configuration=PASS"
