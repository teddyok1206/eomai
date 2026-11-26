from __future__ import annotations

import ast
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from eom_orchestrator.migration import CURRENT_MIGRATION_REVISION

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _source(relative: str) -> str:
    return (REPOSITORY_ROOT / relative).read_text(encoding="utf-8")


def _catalog_resource_inventory(source: str) -> dict[str, str]:
    start = source.index("inspect_release() {")
    start = source.index("<<'PY'\n", start) + len("<<'PY'\n")
    end = source.index("\nPY\n", start)
    function = next(
        node
        for node in ast.parse(source[start:end]).body
        if isinstance(node, ast.FunctionDef) and node.name == "catalog_resources_from_registry"
    )
    # Run only the pure data reader, never imports or the deployment entrypoint.
    namespace: dict[str, object] = {"ast": ast}
    exec(
        compile(ast.Module(body=[function], type_ignores=[]), "Catalog inventory", "exec"),
        namespace,
    )
    reader = cast(Callable[[str], dict[str, str]], namespace[function.name])
    return reader(_source("packages/catalog_contracts/eom_catalog_contracts/validation.py"))


def _image_resource_inventory(source: str) -> dict[str, str]:
    start = source.index("image_resources = {")
    end = source.index("\nwith zipfile.ZipFile(platform_wheel)", start)
    assignment = ast.parse(source[start:end]).body[0]
    assert isinstance(assignment, ast.Assign) and isinstance(assignment.value, ast.DictComp)
    # Only the reviewed, side-effect-free expression runs; deployment does not.
    return cast(
        dict[str, str],
        eval(
            compile(ast.Expression(assignment.value), "<image-resource-inventory>", "eval"),
            {
                "Path": Path,
                "os": SimpleNamespace(environ={"REPOSITORY_ROOT": str(REPOSITORY_ROOT)}),
            },
        ),
    )


def _shell_commands(source: str) -> tuple[str, ...]:
    commands: list[str] = []
    continued = ""
    for raw_line in source.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        continued += (" " if continued else "") + line.removesuffix("\\").rstrip()
        if line.endswith("\\"):
            continue
        commands.append(continued)
        continued = ""
    return tuple(commands)


def test_service_user_bootstrap_preserves_secret_directory_boundary() -> None:
    source = _source("scripts/api/bootstrap_service_user.sh")

    assert "chmod o+x" not in source
    assert "chmod 0751" not in source
    assert "chmod 0711" not in source
    assert "root:eom:750" in source
    assert "usermod" not in source


def test_runtime_doctor_does_not_access_secret_path() -> None:
    source = _source("apps/application_api/eom_api/cli.py")

    assert "/etc/eom/secrets" not in source
    assert "secret_file_permission" not in source
    assert '"secret_environment"' in source


def test_systemd_manager_reads_secret_and_runtime_reads_service_config() -> None:
    source = _source("infra/systemd/eom-api.service")
    metadata = _source("scripts/api/verify_deployment_metadata.sh")
    verifier = _source("apps/application_api/eom_api/runtime_isolation_verifier.py")

    assert "EnvironmentFile=/etc/eom/secrets/api.env" in source
    assert "Environment=EOM_API_CONFIG=/etc/eom-api/api.yaml" in source
    assert "ReadOnlyPaths=/etc/eom-api/api.yaml" in source
    assert "ReadOnlyPaths=/etc/eom/local-image-provider.json" in source
    assert "InaccessiblePaths=/srv/eom/models/image" in source
    assert "ReadOnlyPaths=/etc/eom/api.yaml" not in source
    assert 'check_metadata "${SECRET_DIRECTORY}" "root:eom:750"' in metadata
    assert "eom-api must not belong to the eom group" in metadata
    start = verifier.index('"api_environment_read",')
    end = verifier.index("    ProbeSpec(", start)
    inventory = verifier[start:end]
    assert "AccessExpectation.DENIED" in inventory
    assert "systemd manager supplies the environment" in inventory


def test_deploy_release_uses_only_noninteractive_sudo() -> None:
    source = _source("scripts/api/deploy_release.sh")
    commands = _shell_commands(source)
    sudo_commands = [command for command in commands if re.search(r"(^|[;&|]\s*)sudo\s", command)]

    assert sudo_commands
    assert all(re.search(r"(^|[;&|]\s*)sudo\s+-n(?:\s|$)", command) for command in sudo_commands)
    assert not any("sudo -v" in command for command in commands)
    assert 'EXPECTED_BRANCHES=("main"' in source
    assert "prepare_runtime_dependencies\n    build_release" in source
    assert "eom-codex-auth identity must be deployed before the API unit" in source
    assert 'source "${RELEASE_OPERATOR_LIBRARY}"' in source
    assert 'run_release_operator MIGRATION_VERIFY_0099 "${COMMIT}"' in source
    catalog = _catalog_resource_inventory(source)
    assert catalog["legacy-assessment/legacy-item-extraction-batch-v2.schema.json"] == (
        "schemas/legacy-assessment/legacy-item-extraction-batch-v2.schema.json"
    )
    for resource in (
        "science-assessment-metadata-resolution-v1.schema.json",
        "science-assessment-web-acquisition-v1.schema.json",
        "science-assessment-web-corpus-manifest-v1.schema.json",
        "science-assessment-web-corpus-manifest-v2.schema.json",
        "science-assessment-web-corpus-plan-v1.schema.json",
    ):
        assert catalog[f"legacy-assessment/{resource}"] == f"schemas/legacy-assessment/{resource}"
    # Run only the build-time, side-effect-free resource expression. This checks
    # the actual inventory rather than requiring duplicated literal map entries.
    inventory = _image_resource_inventory(source)
    expected = {
        schema.name: schema.relative_to(REPOSITORY_ROOT).as_posix()
        for schema in (REPOSITORY_ROOT / "schemas/image-provider").glob("*.schema.json")
    }
    assert inventory == expected
    packaged = REPOSITORY_ROOT / "packages/image_contracts/eom_image_contracts/schemas"
    assert set(inventory) == {path.name for path in packaged.glob("*.schema.json")}
    for name, canonical in inventory.items():
        assert (REPOSITORY_ROOT / canonical).read_bytes() == (packaged / name).read_bytes()
    for callback in (
        "API_ROLE_BOOTSTRAP",
        "CATALOG_ROLE_RECONCILE",
        "HWPX_ROLE_RECONCILE",
    ):
        assert f'run_release_operator {callback} "${{COMMIT}}"' in source
    assert (
        'MOCK_EXAM_DEPLOYMENT_ADMISSION_TARGET="/usr/local/libexec/eom-api/'
        'verify-mock-exam-deployment-admission"'
    ) in source
    assert "sudo -n -u eom-api /usr/bin/env -i" in source
    assert '"${API_PYTHON}" -I "${MOCK_EXAM_DEPLOYMENT_ADMISSION_TARGET}"' in source
    assert source.index("verify_mock_exam_deployment_admission\n") < source.index(
        "prepare_runtime_dependencies\n"
    )
    assert source.count("    verify_mock_exam_deployment_admission\n") == 3
    first_admission = source.index("    verify_mock_exam_deployment_admission\n")
    second_admission = source.index(
        "    verify_mock_exam_deployment_admission\n", first_admission + 1
    )
    final_admission = source.rindex("    verify_mock_exam_deployment_admission\n")
    assert first_admission < second_admission < source.index("    install_wheels\n")
    assert source.index("    install_service\n") < final_admission
    assert source.index("require_clean_tree\n") < source.index(
        "verify_mock_exam_deployment_admission\n"
    )
    assert (
        source.index("install_wheels\n")
        < source.index("reconcile_installed_catalog_runtime_privileges\n")
        < source.index("reconcile_installed_hwpx_manager_runtime_privileges\n")
        < source.index("install_service\n")
    )


def test_mock_exam_deployment_admission_uses_installed_unprivileged_contract_boundary() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    guard = _source("scripts/api/verify_mock_exam_deployment_admission.py")
    boundary_start = deployment.index("verify_mock_exam_deployment_admission() {")
    boundary_end = deployment.index("\n}\n", boundary_start)
    boundary = deployment[boundary_start:boundary_end]

    install = "sudo -n install -o root -g root -m 0755 \\\n"
    execute = "sudo -n -u eom-api /usr/bin/env -i"
    assert boundary.index(install) < boundary.index(execute)
    assert '"${API_PYTHON}" -I "${MOCK_EXAM_DEPLOYMENT_ADMISSION_TARGET}"' in boundary
    assert 'if [[ -n "${RECOVERY_EXECUTION_ID}" ]]' in boundary
    assert "--admit-exact-retryable-blocked" in boundary
    assert '"${RECOVERY_CHECKPOINT_SHA256}"' in boundary
    assert "from eom_api_contracts.mock_exam_execution import (" in guard
    assert "MockExamProductionExecution," in guard
    assert "checkpoint: MockExamProductionExecution = TypeAdapter(" in guard
    assert ").validate_json(payload)" in guard
    assert "mock_exam_production_is_terminal," in guard
    assert 'CHECKPOINT_ROOT = Path("/var/lib/eom-api/mock-exam-production")' in guard
    assert "sys.path" not in guard
    assert "/home/eom/EOM" not in guard


def test_release_verifies_exact_slot_control_policy_successor_inventory() -> None:
    deployment = _source("scripts/api/deploy_release.sh")

    assert "from eom_workflow.control_schemas import control_schema_inventory" in deployment
    assert '"standard-control-bootstrap-v11"' in deployment
    assert '"knowledge-item-control-bootstrap-v8"' in deployment
    assert "load_control_schema(schema_name)" in deployment


def test_all_release_builders_accept_reviewed_main_commits() -> None:
    for relative in (
        "scripts/api/deploy_release.sh",
        "scripts/web_gui/build_release.sh",
        "scripts/observe/deploy_release.sh",
    ):
        source = _source(relative)
        assert 'EXPECTED_BRANCHES=("main"' in source
        assert "status --porcelain" in source
        assert "rev-parse HEAD" in source


def test_openapi_export_uses_repository_source_not_installed_runtime() -> None:
    source = _source("scripts/api/export_openapi.sh")

    assert "apps/application_api" in source
    assert 'export PYTHONPATH="${python_path}"' in source
    assert source.index('export PYTHONPATH="${python_path}"') < source.index(
        '"${PYTHON}" -m eom_api openapi export'
    )


def test_api_release_verifies_knowledge_contract_resources() -> None:
    source = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(source)

    for required in (
        "eom_catalog_contracts/knowledge.py",
        "eom_catalog_contracts/legacy_knowledge.py",
        "knowledge/knowledge-types-v1.schema.json",
        "knowledge/knowledge-analysis-request-v1.schema.json",
        "knowledge/knowledge-analysis-result-v1.schema.json",
        "knowledge/knowledge-analysis-types-v2.schema.json",
        "knowledge/knowledge-analysis-request-v2.schema.json",
        "knowledge/knowledge-analysis-worker-proposal-v1.schema.json",
        "knowledge/knowledge-analysis-proposal-receipt-v1.schema.json",
        "knowledge/knowledge-analysis-risk-policy-v1.schema.json",
        "knowledge/knowledge-analysis-review-decision-v1.schema.json",
        "knowledge/knowledge-analysis-result-v2.schema.json",
        "knowledge/knowledge-analysis-types-v3.schema.json",
        "knowledge/knowledge-analysis-types-v4.schema.json",
        "knowledge/knowledge-analysis-types-v5.schema.json",
        "knowledge/knowledge-assessment-page-image-observation-v2.schema.json",
        "knowledge/knowledge-analysis-request-v3.schema.json",
        "knowledge/knowledge-analysis-request-v4.schema.json",
        "knowledge/knowledge-analysis-request-v5.schema.json",
        "knowledge/knowledge-analysis-request-v6.schema.json",
        "knowledge/knowledge-analysis-request-v9.schema.json",
        "knowledge/knowledge-analysis-request-v10.schema.json",
        "knowledge/knowledge-analysis-worker-proposal-v2.schema.json",
        "knowledge/knowledge-analysis-worker-proposal-v3.schema.json",
        "knowledge/knowledge-analysis-worker-proposal-v4.schema.json",
        "knowledge/knowledge-analysis-proposal-receipt-v2.schema.json",
        "knowledge/knowledge-analysis-proposal-receipt-v3.schema.json",
        "knowledge/knowledge-analysis-proposal-receipt-v4.schema.json",
        "knowledge/knowledge-analysis-proposal-receipt-v5.schema.json",
        "knowledge/knowledge-analysis-proposal-receipt-v8.schema.json",
        "knowledge/knowledge-analysis-proposal-receipt-v9.schema.json",
        "knowledge/knowledge-analysis-result-v3.schema.json",
        "knowledge/knowledge-analysis-result-v4.schema.json",
        "knowledge/knowledge-analysis-result-v5.schema.json",
        "knowledge/knowledge-analysis-result-v6.schema.json",
        "knowledge/knowledge-analysis-result-v9.schema.json",
        "knowledge/knowledge-analysis-result-v10.schema.json",
        "knowledge/knowledge-analysis-worker-proposal-v7.schema.json",
        "knowledge/knowledge-analysis-worker-proposal-v8.schema.json",
        "knowledge/knowledge-analysis-solution-types-v1.schema.json",
        "knowledge/knowledge-analysis-solution-report-v1.schema.json",
        "knowledge/knowledge-graph-projection-v1.schema.json",
        "knowledge/knowledge-graph-projection-v2.schema.json",
        "knowledge/knowledge-graph-projection-v3.schema.json",
        "knowledge/knowledge-graph-publication-result-v1.schema.json",
        "knowledge/knowledge-graph-publication-v1.schema.json",
        "knowledge/knowledge-graph-publication-v2.schema.json",
        "knowledge/knowledge-graph-publication-v3.schema.json",
        "knowledge/knowledge-graph-publication-v4.schema.json",
        "knowledge/knowledge-graph-snapshot-manifest-v1.schema.json",
        "knowledge/knowledge-graph-snapshot-manifest-v2.schema.json",
        "knowledge/knowledge-graph-snapshot-manifest-v3.schema.json",
        "knowledge/knowledge-graph-snapshot-manifest-v4.schema.json",
        "knowledge/knowledge-graph-snapshot-manifest-v5.schema.json",
        "knowledge/knowledge-graph-snapshot-manifest-v6.schema.json",
        "knowledge/knowledge-graph-snapshot-manifest-v7.schema.json",
        "knowledge/knowledge-graph-structure-manifest-v1.schema.json",
        "knowledge/knowledge-graph-structure-manifest-v2.schema.json",
        "knowledge/knowledge-graph-structure-manifest-v3.schema.json",
        "knowledge/knowledge-graph-structure-manifest-v4.schema.json",
        "knowledge/education-retrieval-access-policy-v1.schema.json",
        "knowledge/education-retrieval-request-v1.schema.json",
        "knowledge/education-retrieval-request-v2.schema.json",
        "knowledge/evidence-bundle-manifest-v1.schema.json",
        "knowledge/evidence-bundle-manifest-v2.schema.json",
        "knowledge/evidence-bundle-manifest-v3.schema.json",
        "knowledge/evidence-bundle-manifest-v4.schema.json",
        "knowledge/evidence-bundle-manifest-v5.schema.json",
        "knowledge/evidence-bundle-publication-result-v1.schema.json",
        "knowledge/educational-retrieval-requirement-v1.schema.json",
        "knowledge/evidence-bundle-publication-result-v2.schema.json",
        "knowledge/evidence-bundle-publication-result-v3.schema.json",
        "knowledge/evidence-bundle-publication-result-v4.schema.json",
        "knowledge/evidence-bundle-publication-result-v5.schema.json",
        "legacy-knowledge/legacy-source-inventory-v1.schema.json",
        "legacy-knowledge/legacy-source-inventory-policy-v1.schema.json",
        "legacy-knowledge/legacy-source-inventory-v2.schema.json",
        "legacy-knowledge/legacy-source-relation-manifest-v1.schema.json",
        "legacy-knowledge/legacy-source-rights-review-v1.schema.json",
        "legacy-knowledge/legacy-source-rights-review-v2.schema.json",
        "legacy-knowledge/legacy-source-selection-v1.schema.json",
        "legacy-knowledge/legacy-source-selection-v2.schema.json",
        "legacy-knowledge/pdf-page-range-materialization-manifest-v1.schema.json",
        "legacy-knowledge/textbook-analysis-bundle-manifest-v1.schema.json",
        "legacy-knowledge/textbook-analysis-bundle-manifest-v2.schema.json",
        "educational-document/educational-document-registration-request-v2.schema.json",
        "educational-document/educational-document-revision-manifest-v2.schema.json",
        "educational-document/educational-document-registration-receipt-v2.schema.json",
        "catalog-application/catalog-application-request-v2.schema.json",
        "catalog-application/catalog-application-response-v2.schema.json",
        "catalog-application/catalog-application-request-v3.schema.json",
        "catalog-application/catalog-application-response-v3.schema.json",
        "catalog-application/catalog-application-request-v4.schema.json",
        "catalog-application/catalog-application-response-v4.schema.json",
        "catalog-application/catalog-application-request-v5.schema.json",
        "catalog-application/catalog-application-response-v5.schema.json",
        "catalog-application/catalog-application-response-v6.schema.json",
        "catalog-application/catalog-application-request-v6.schema.json",
        "catalog-application/catalog-application-request-v7.schema.json",
        "catalog-application/catalog-application-request-v8.schema.json",
        "catalog-application/catalog-application-response-v7.schema.json",
        "catalog-application/catalog-application-response-v8.schema.json",
        "catalog-application/catalog-application-response-v9.schema.json",
        "catalog-application/catalog-application-request-v10.schema.json",
        "catalog-application/catalog-application-response-v10.schema.json",
        "catalog-application/catalog-application-request-v15.schema.json",
        "catalog-application/catalog-application-request-v16.schema.json",
        "catalog-application/catalog-application-response-v15.schema.json",
        "catalog-application/catalog-application-response-v16.schema.json",
        "catalog-application/catalog-application-request-v18.schema.json",
        "catalog-application/catalog-application-response-v17.schema.json",
        "catalog-application/catalog-application-request-v19.schema.json",
        "catalog-application/catalog-application-response-v18.schema.json",
        "item-registry/item-revision-hwpx-eligibility-v1.schema.json",
        "item-registry/assessment-item-content-v2.schema.json",
        "item-registry/assessment-item-content-v3.schema.json",
        "catalog-application/catalog-item-media-request-v1.schema.json",
        "catalog-application/catalog-item-media-response-v1.schema.json",
        "catalog-application/catalog-item-component-media-request-v1.schema.json",
        "catalog-application/catalog-item-component-media-response-v1.schema.json",
        "catalog-application/catalog-assessment-page-list-request-v1.schema.json",
        "catalog-application/catalog-assessment-page-list-response-v1.schema.json",
        "catalog-application/catalog-assessment-page-media-request-v1.schema.json",
        "catalog-application/catalog-assessment-page-media-response-v1.schema.json",
        "catalog-application/pdf-document-review-page-media-request-v1.schema.json",
        "catalog-application/pdf-document-review-page-media-response-v1.schema.json",
        "knowledge/knowledge-analysis-batch-request-v1.schema.json",
        "knowledge/knowledge-analysis-batch-request-v2.schema.json",
        "knowledge/knowledge-analysis-batch-request-v3.schema.json",
        "legacy-usage/assessment-assembly-manifest-v1.schema.json",
        "legacy-usage/legacy-usage-import-manifest-v1.schema.json",
        "legacy-usage/legacy-usage-mapping-contract-v1.schema.json",
        "legacy-usage/legacy-usage-row-proposal-v1.schema.json",
        "legacy-usage/product-usage-graph-projection-v1.schema.json",
    ):
        if required.endswith(".schema.json"):
            assert required in catalog
        else:
            assert required in source
    for required in (
        "eom_api/routers/knowledge_analysis.py",
        "eom_api/services/catalog_application_client.py",
        "eom_catalog_service/knowledge_analysis_risk.py",
        "eom_catalog_service/knowledge_analysis_service.py",
        "eom_catalog_service/knowledge_analysis_sources.py",
        "eom_catalog_service/past_exam_source_provenance.py",
        "eom_catalog_service/legacy_usage_models.py",
        "eom_catalog_service/legacy_usage_service.py",
        "eom_catalog_service/legacy_knowledge_intake_service.py",
        "eom_catalog_service/legacy_source_inventory.py",
        "eomctl/knowledge.py",
        "eom_catalog_service/legacy_xlsx.py",
        "eom_catalog_service/runtime_privileges.py",
    ):
        assert required in source


def test_api_release_contains_creative_prepare_and_reauthorization_closure() -> None:
    source = _source("scripts/api/deploy_release.sh")
    for required in (
        "eomctl/creative_learning.py",
        "eom_orchestrator/external_item_learning_controls.py",
        "eom_orchestrator/external_item_learning_control_release.py",
        "eom_orchestrator/external_item_learning_policy_preparation.py",
        "eom_orchestrator/external_item_learning_execution.py",
        "eom_orchestrator/external_item_learning_page_render.py",
        "eom_orchestrator/external_item_learning_page_publication.py",
        "eom_workflow_runner/external_item_learning_admission.py",
        "eom_workflow_runner/external_item_learning_preparation.py",
        "eom_workflow_runner/external_item_learning_catalog_client.py",
        "eom_catalog_service/external_creative_learning_source.py",
        "eom_catalog_service/external_item_learning_preparation_service.py",
        "eom_catalog_service/external_item_learning_authorization_service.py",
        "eom_catalog_service/external_item_learning_authorization_dispatch.py",
        '"external-item-learning.v1.yaml", "external-item-learning.v2.yaml",',
        '"external-item-learning.v3.yaml",',
        'compile_definition(creative_definition, {"support"})',
        'compile_definition(creative_source_definition, {"support"})',
        'compile_definition(creative_office_definition, {"support"})',
        '["content", "external-items", "learning", "prepare", "--help"]',
        'load_role_input_schema("support", "workflow-role/1.33.0")',
        'load_codex_result_schema("external-item-learning-result@1.0")',
    ):
        assert required in source


def test_api_release_verifies_local_image_runtime_and_contract_resources() -> None:
    source = _source("scripts/api/deploy_release.sh")

    for required in (
        "eom_image_contracts/models.py",
        "eom_image_contracts/svg_label_layout.py",
        "eom_image_contracts/validation.py",
        "eom_orchestrator/svg_label_layout_validation.py",
        "eom_catalog_service/generated_stimulus.py",
        "eom_catalog_service/local_image_adapter.py",
        "eom_catalog_service/vector_stimulus.py",
        "eom_catalog_service/workflow_catalog.py",
        "local-image-flux2-reference-probe-command-v1.schema.json",
        "local-image-flux2-reference-probe-command-v2.schema.json",
        "local-image-flux2-reference-probe-plan-v1.schema.json",
        "local-image-flux2-reference-probe-plan-v2.schema.json",
        "local-image-flux2-reference-probe-result-v1.schema.json",
        "local-image-flux2-reference-probe-result-v2.schema.json",
        "local-image-model-candidate-manifest-v1.schema.json",
        "local-image-model-manifest-v1.schema.json",
        "local-image-generation-request-v1.schema.json",
        "local-image-generation-receipt-v1.schema.json",
        "local-image-provider-binding-v1.schema.json",
        "local-image-provider-binding-v7.schema.json",
        "local-image-reference-conditioned-composite-request-v7.schema.json",
        "local-image-reference-conditioned-composite-receipt-v7.schema.json",
        "local-image-institutional-style-evaluation-plan-v1.schema.json",
        "local-image-institutional-style-evaluation-result-v1.schema.json",
        "local-image-institutional-style-evaluation-review-v1.schema.json",
        "local-image-institutional-style-review-packet-v1.schema.json",
        "local-image-institutional-style-answer-key-v1.schema.json",
        "local-image-composite-request-v1.schema.json",
        "local-image-composite-receipt-v1.schema.json",
        "local-image-science-visual-campaign-crop-set-v1.schema.json",
        "local-image-science-visual-campaign-crop-set-v2.schema.json",
        "local-image-science-object-line-art-suitability-review-v1.schema.json",
        "local-image-science-object-line-art-crop-set-v1.schema.json",
        "svg-label-layout-validation-receipt-v1.schema.json",
        "local-image-science-campaign-lora-micro-probe-plan-v1.schema.json",
        "local-image-science-campaign-lora-micro-probe-plan-v2.schema.json",
        "local-image-science-campaign-lora-micro-probe-plan-v3.schema.json",
        "local-image-science-campaign-lora-micro-probe-command-v1.schema.json",
        "local-image-science-campaign-lora-micro-probe-command-v2.schema.json",
        "local-image-science-campaign-lora-micro-probe-command-v3.schema.json",
        "local-image-science-campaign-lora-micro-adapter-manifest-v1.schema.json",
        "local-image-science-campaign-lora-micro-adapter-manifest-v2.schema.json",
        "local-image-science-campaign-lora-micro-adapter-manifest-v3.schema.json",
        "local-image-science-campaign-lora-micro-probe-worker-result-v1.schema.json",
        "local-image-science-campaign-lora-micro-probe-worker-result-v2.schema.json",
        "local-image-science-campaign-lora-micro-probe-worker-result-v3.schema.json",
        "local-image-science-campaign-lora-micro-evaluation-command-v1.schema.json",
        "local-image-science-campaign-lora-micro-evaluation-command-v2.schema.json",
        "local-image-science-campaign-lora-micro-evaluation-command-v3.schema.json",
        "local-image-science-campaign-lora-micro-evaluation-result-v1.schema.json",
        "local-image-science-campaign-lora-micro-evaluation-result-v2.schema.json",
        "local-image-science-campaign-lora-micro-evaluation-result-v3.schema.json",
        "Image Contract schema wheel resources mismatch",
        "Image Contract schema resource drift",
    ):
        if required.endswith(".schema.json"):
            assert required in _image_resource_inventory(source)
        else:
            assert required in source


def test_api_release_verifies_content_team_contract_runtime() -> None:
    source = _source("scripts/api/deploy_release.sh")

    for required in (
        "eom_hwpx_contracts/content_team_equations.py",
        "eom_hwpx_contracts/content_team_markdown.py",
        "eom_hwpx_contracts/models.py",
        "eom_hwpx_contracts/validation.py",
        "eom_hwpx_contracts/schemas/hwpx-content-team-exam-render-request-v2.schema.json",
        "eom_hwpx_contracts/schemas/hwpx-content-team-exam-build-result-v2.schema.json",
        "eom_hwpx_manager/content_team_exam_service.py",
        "eom_hwpx_manager/assembly_render_projection.py",
    ):
        assert required in source
    assert "eom_hwpx_builder/content_team_handoff.py" not in source
    assert "eom_hwpx_manager/content_team_markdown.py" not in source
    assert "eom_hwpx_manager/content_team_equations.py" not in source


def test_hwpx_release_verifies_content_team_handoff_runtime() -> None:
    source = _source("scripts/hwpx/deploy_builder.sh")

    assert "eom_hwpx_builder/content_team_handoff.py" in source
    assert "hwpx-content-team-exam-render-request-v2.schema.json" in source
    assert "hwpx-content-team-exam-build-result-v2.schema.json" in source
    assert "hwpx-render-request-v1.schema.json" in source
    assert "hwpx-template-binding-manifest-v1.schema.json" in source
    assert "hwpx-kordoc-bridge-report-v1.schema.json" in source


def test_content_team_font_installer_pins_exact_files_and_never_depends_on_eomis() -> None:
    source = _source("scripts/catalog/install_content_team_svg_fonts.sh")

    for required in (
        "/usr/local/share/fonts/eom",
        "SMJGothicStd-Regular.otf",
        "NotoSansCJKkr-Regular.otf",
        "CenturyOldStyle-Regular.otf",
        "CenturyOldStyle-Italic.otf",
        "9200e1e46cca77f0ff9481c5345c3333caf22d50487418df74f830e4221adea1",
        "6bcb2a0703aa137e874fc2dffa85f6c21ba9a67fa329e81b8c801663af7e992a",
        "7f9420403e10e7e74f002fbb48e8034d48f64cbdbef556d4f964b266043de338",
        "44b00cbdab9fdb7b4307db79784c5b90cbc52c5ffb0add32ac8239d73e567809",
        "--source-dir",
        "--korean-fallback-source",
        "--verify-only",
        "fc-cache",
        "fontconfig resolved an unexpected font",
    ):
        assert required in source
    assert "/home/eom/EOMIS" not in source
    assert "curl" not in source
    assert "wget" not in source
    assert "pip install" not in source


def test_release_migration_wrapper_pins_source_and_database_owner() -> None:
    source = _source("scripts/api/migrate_release.sh")
    operator = _source("scripts/api/release_operator_runtime.py")

    assert "working tree must be clean" in source
    assert "source commit mismatch" in source
    # The presentation wrapper may inspect developer Git/config only as the
    # developer. All owner credentials and DB checks remain in the root helper.
    root_rejection = source.index('"$EUID" -ne 0')
    assert root_rejection < source.index('$(git -C "${REPOSITORY_ROOT}"')
    assert root_rejection < source.index(
        'source "${REPOSITORY_ROOT}/scripts/api/release_operator_boundary.sh"'
    )
    assert "standalone migration preflight must run without root" in source
    assert "POSTGRES_ENV" not in source
    assert "/etc/eom/secrets" not in source
    assert 'source "${REPOSITORY_ROOT}/scripts/api/release_operator_boundary.sh"' in source
    assert 'run_release_operator MIGRATION_VERIFY "${EXPECTED_COMMIT}"' in source
    assert 'run_release_operator MIGRATION_UPGRADE_0051 "${EXPECTED_COMMIT}"' in source
    assert 'run_release_operator MIGRATION_UPGRADE_0098_FROM_0097 "${EXPECTED_COMMIT}"' in source
    assert 'run_release_operator MIGRATION_UPGRADE_0099_FROM_0098 "${EXPECTED_COMMIT}"' in source
    assert 'run_release_operator MIGRATION_VERIFY_0099 "${EXPECTED_COMMIT}"' in source
    # Root migration must never reopen the mutable API interpreter or checkout
    # imports; exact source admission belongs to the protected operator adapter.
    for removed in ("run_reviewed_python", "SOURCE_PATHS", "PYTHONPATH", "alembic upgrade head"):
        assert removed not in source
    assert "/srv/eom/conda/envs/eom-api/bin/python" not in source
    assert 'os.environ.pop("EOM_DATABASE_URL", None)' in operator
    assert 'os.environ["EOM_POSTGRES_ENV"] = POSTGRES_ENV' in operator
    assert 'POSTGRES_ENV = "/etc/eom/secrets/postgres.env"' in operator
    owner_secret_guard = operator.partition("def check_postgres_environment()")[2].partition(
        "\ndef main("
    )[0]
    assert owner_secret_guard.index("require_root()") < owner_secret_guard.index(
        "protected_path(path)"
    )
    assert "not stat.S_ISREG(value.st_mode)" in owner_secret_guard
    assert "value.st_uid != 0" in owner_secret_guard
    assert "value.st_nlink != 1" in owner_secret_guard
    assert "stat.S_IMODE(value.st_mode) not in (0o600, 0o640)" in owner_secret_guard
    assert operator.index("check_postgres_environment()\n") < operator.index(
        "engine = build_engine()"
    )
    assert 'MIGRATION_REVISION = "20261010_0051"' in operator
    # Current releases retain independently admitted historical successors;
    # the legacy standalone wrapper still cannot turn into an implicit head upgrade.
    assert CURRENT_MIGRATION_REVISION == "20261126_0102"
    assert "target_revision != CURRENT_MIGRATION_REVISION" in operator
    assert 'owner[0] != owner[1] or owner[2] is not True or "app" not in owner[3]' in operator
    assert 'Callback.MIGRATION_UPGRADE_0051: (MIGRATION_REVISION, "20261009_0050")' in operator
    assert "allowed_predecessor is not None and current == allowed_predecessor" in operator
    assert "command.upgrade(configuration, target_revision)" in operator
    assert "current != target_revision" in operator
    assert 'command.upgrade(configuration, "head")' not in operator


def test_release_operator_boundary_requires_explicit_pins_without_unsafe_fallback() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    boundary = _source("scripts/api/release_operator_boundary.sh")
    operator = _source("scripts/api/release_operator_runtime.py")
    callback = boundary.partition("run_release_operator() {")[2]
    callback_enum = next(
        node
        for node in ast.parse(operator).body
        if isinstance(node, ast.ClassDef) and node.name == "Callback"
    )
    admitted_callbacks = {
        node.value.value
        for node in callback_enum.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }

    assert admitted_callbacks == {
        "MIGRATION_VERIFY",
        "MIGRATION_UPGRADE_0051",
        "MIGRATION_VERIFY_0052",
        "MIGRATION_UPGRADE_0052",
        "MIGRATION_VERIFY_0053",
        "MIGRATION_UPGRADE_0053",
        "MIGRATION_VERIFY_0054",
        "MIGRATION_UPGRADE_0054",
        "MIGRATION_VERIFY_0055",
        "MIGRATION_UPGRADE_0055",
        "MIGRATION_VERIFY_0056",
        "MIGRATION_UPGRADE_0056",
        "MIGRATION_VERIFY_0057",
        "MIGRATION_UPGRADE_0057",
        "MIGRATION_VERIFY_0058",
        "MIGRATION_UPGRADE_0058",
        "MIGRATION_VERIFY_0059",
        "MIGRATION_UPGRADE_0059",
        "MIGRATION_VERIFY_0060",
        "MIGRATION_UPGRADE_0060",
        "MIGRATION_VERIFY_0061",
        "MIGRATION_UPGRADE_0061",
        "MIGRATION_VERIFY_0062",
        "MIGRATION_UPGRADE_0062",
        "MIGRATION_VERIFY_0063",
        "MIGRATION_UPGRADE_0063",
        "MIGRATION_VERIFY_0064",
        "MIGRATION_UPGRADE_0064",
        "MIGRATION_UPGRADE_0064_FROM_0062",
        "MIGRATION_VERIFY_0066",
        "MIGRATION_UPGRADE_0066",
        "MIGRATION_UPGRADE_0066_FROM_0064",
        "MIGRATION_VERIFY_0068",
        "MIGRATION_UPGRADE_0068_FROM_0066",
        "MIGRATION_VERIFY_0069",
        "MIGRATION_UPGRADE_0069",
        "MIGRATION_VERIFY_0070",
        "MIGRATION_UPGRADE_0070",
        "MIGRATION_VERIFY_0071",
        "MIGRATION_UPGRADE_0071",
        "MIGRATION_VERIFY_0072",
        "MIGRATION_UPGRADE_0072",
        "MIGRATION_VERIFY_0073",
        "MIGRATION_UPGRADE_0073",
        "MIGRATION_VERIFY_0074",
        "MIGRATION_UPGRADE_0074",
        "MIGRATION_VERIFY_0076",
        "MIGRATION_UPGRADE_0076",
        "MIGRATION_UPGRADE_0076_FROM_0074",
        "MIGRATION_VERIFY_0077",
        "MIGRATION_UPGRADE_0077",
        "MIGRATION_VERIFY_0079",
        "MIGRATION_UPGRADE_0079",
        "MIGRATION_UPGRADE_0079_FROM_0077",
        "MIGRATION_VERIFY_0083",
        "MIGRATION_UPGRADE_0083_FROM_0079",
        "MIGRATION_VERIFY_0084",
        "MIGRATION_UPGRADE_0084_FROM_0079",
        "MIGRATION_UPGRADE_0084_FROM_0083",
        "MIGRATION_VERIFY_0087",
        "MIGRATION_UPGRADE_0087_FROM_0084",
        "MIGRATION_VERIFY_0093",
        "MIGRATION_UPGRADE_0093_FROM_0087",
        "MIGRATION_VERIFY_0094",
        "MIGRATION_UPGRADE_0094_FROM_0093",
        "MIGRATION_VERIFY_0095",
        "MIGRATION_UPGRADE_0095_FROM_0094",
        "MIGRATION_UPGRADE_0095_FROM_0093",
        "MIGRATION_VERIFY_0096",
        "MIGRATION_UPGRADE_0096_FROM_0095",
        "MIGRATION_UPGRADE_0096_FROM_0094",
        "MIGRATION_UPGRADE_0096_FROM_0093",
        "MIGRATION_VERIFY_0097",
        "MIGRATION_UPGRADE_0097_FROM_0096",
        "MIGRATION_VERIFY_0098",
        "MIGRATION_UPGRADE_0098_FROM_0097",
        "MIGRATION_VERIFY_0099",
        "MIGRATION_UPGRADE_0099_FROM_0098",
        "API_ROLE_BOOTSTRAP",
        "CATALOG_ROLE_RECONCILE",
        "HWPX_ROLE_RECONCILE",
        "PDF_RUNTIME_VERIFY",
        "API_ISOLATION_VERIFY",
    }
    allowed_arms = callback.partition('case "$callback" in')[2].partition("\n  esac")[0]
    assert admitted_callbacks == {
        name
        for names in re.findall(r"^\s+([A-Z0-9_|]+)\)\s+;;$", allowed_arms, re.MULTILINE)
        for name in names.split("|")
    }

    for setting in (
        "EOM_RELEASE_OPERATOR_LAUNCHER",
        "EOM_RELEASE_OPERATOR_RUNTIME_PREFIX",
        "EOM_RELEASE_OPERATOR_RUNTIME_SHA256",
        "EOM_RELEASE_OPERATOR_CONTEXT",
        "EOM_RELEASE_OPERATOR_CONTEXT_SHA256",
        "EOM_RELEASE_OPERATOR_LAUNCHER_SHA256",
        "EOM_RELEASE_OPERATOR_HELPER_SHA256",
    ):
        assert setting in callback
    assert '[[ -n "${!member:-}" ]]' in callback
    assert "*) _release_operator_fail; return 1;;" in callback
    assert '[[ "$expected_commit" =~ ^[0-9a-f]{40}$ ]]' in callback
    privileged_start = callback.index("if /usr/bin/sudo -n /usr/bin/env -i")
    assert callback.index("metadata=$(/usr/bin/stat -c") < privileged_start
    assert callback.index('actual=$(/usr/bin/sha256sum -- "$launcher")') < privileged_start
    assert callback.index('"$EOM_RELEASE_OPERATOR_LAUNCHER_SHA256"') < privileged_start
    assert '/usr/bin/bash "$launcher" EXECUTE' in callback
    assert "RELEASE_OPERATOR_TIMEOUT_STATE_UNKNOWN" in callback
    assert "REPOSITORY_ROOT" not in boundary
    assert "API_PYTHON" not in boundary
    assert "eval " not in boundary
    assert 'sudo -n "${API_PYTHON}"' not in deployment
    assert 'sudo -n /usr/bin/bash "${REPOSITORY_ROOT}/scripts/api/migrate_release.sh"' not in (
        deployment
    )


def test_release_operator_launcher_checks_protected_runtime_before_python() -> None:
    launcher = _source("scripts/api/release_operator_runtime.sh")
    operator = _source("scripts/api/release_operator_runtime.py")
    launch = launcher.index('"$PREFIX/bin/python" -I -B "$HELPER"')

    assert '[[ "$EUID" == 0 && $# == 9 ]]' in launcher
    assert "unset PYTHONPATH PYTHONHOME LD_PRELOAD LD_LIBRARY_PATH BASH_ENV ENV" in launcher
    for target in ("LAUNCHER", "HELPER", "CONTEXT", "PREFIX"):
        assert launcher.index(f'protected_path "${target}"') < launch
    for target in ("LAUNCHER", "HELPER", "CONTEXT"):
        assert launcher.index(f'"sha256:$(sha256sum -- "${target}"') < launch
    assert launcher.index('[[ -z "$invalid" ]]') < launch
    assert launcher.index('[[ "$MODE" == ADMIT ]]') < launch
    assert "--signal=TERM --kill-after=10s 180s" in launcher
    assert "API_PYTHON" not in launcher
    assert "/home/eom/EOM" not in launcher
    # A non-root helper invocation fails before opening any protected context or
    # secret; the top-level error boundary emits only a closed, redacted code.
    entry = operator.partition("def main(argv:")[2]
    assert entry.index("require_root()") < entry.index("load_context(")
    root_guard = operator.partition("def require_root()")[2].partition("\ndef identity(")[0]
    assert "os.geteuid() != 0" in root_guard
    assert "RELEASE_OPERATOR_ROOT_REQUIRED" in root_guard
    assert "code in ERROR_CODES" in entry
    assert 'print("RELEASE_OPERATOR_RUNTIME_REJECTED", file=sys.stderr)' in entry


def test_api_role_bootstrap_exec_preserves_timeout_process_identity() -> None:
    bootstrap = _source("scripts/api/bootstrap_runtime_role.sh")
    operator = _source("scripts/api/release_operator_runtime.py")

    # The fixed root child becomes its DB Python rather than leaving a detached
    # subprocess behind when subprocess.run or the outer group timeout expires.
    assert "exec \"${PYTHON}\" <<'PY'" in bootstrap
    assert 'print("Runtime database role and protected environment file are reconciled.")' in (
        bootstrap
    )
    assert "printf 'Runtime database role" not in bootstrap
    child = operator.partition("elif callback == Callback.API_ROLE_BOOTSTRAP:")[2].partition(
        "elif callback in (Callback.CATALOG_ROLE_RECONCILE"
    )[0]
    assert '"/usr/bin/bash", str(source / "scripts/api/bootstrap_runtime_role.sh")' in child
    assert "timeout=150" in child
    assert "/usr/bin/timeout" not in child
    assert "subprocess.TimeoutExpired" in child
    assert "RELEASE_OPERATOR_TIMEOUT_STATE_UNKNOWN" in child


def test_privileged_metadata_verifier_is_root_only_and_secret_safe() -> None:
    source = _source("scripts/api/verify_deployment_metadata.sh")

    assert '"$(id -u)" -ne 0' in source
    assert "EOM_API_DATABASE_URL" in source
    assert "EOM_API_TOKEN_HASH_KEY" in source
    assert "EOM_API_FINGERPRINT_KEY" in source
    assert "root:eom:750" in source
    assert "cat " not in source
    assert not re.search(
        r"printf[^\n]*EOM_API_(?:DATABASE_URL|TOKEN_HASH_KEY|FINGERPRINT_KEY)", source
    )


def test_privileged_metadata_verifier_rejects_secret_directory_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_id = tmp_path / "id"
    fake_id.write_text("#!/bin/sh\nprintf '0\\n'\n", encoding="ascii")
    fake_id.chmod(0o700)
    fake_stat = tmp_path / "stat"
    fake_stat.write_text("#!/bin/sh\nprintf 'root:eom:751\\n'\n", encoding="ascii")
    fake_stat.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")

    completed = subprocess.run(
        ("bash", str(REPOSITORY_ROOT / "scripts/api/verify_deployment_metadata.sh")),
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 1
    assert "metadata mismatch" in completed.stderr
    assert "EOM_API_" not in completed.stdout + completed.stderr


def test_runtime_verifier_separates_host_metadata_from_service_access() -> None:
    source = _source("scripts/api/verify_runtime_isolation.sh")

    assert '"$(id -u)" -ne 0' in source
    assert 'SERVICE_CONTEXT_VERIFIER="/srv/eom/conda/envs/eom-api/bin/' in source
    assert '"${SERVICE_CONTEXT_VERIFIER}"' in source
    assert "nsenter --target" not in source
    assert "test ! -r" not in source
    assert "runuser -u eom-api" not in source
    assert 'systemctl show --property=InaccessiblePaths --value "${SERVICE}"' in source
    assert 'systemctl show --property=CapabilityBoundingSet --value "${SERVICE}"' in source
    assert 'EXPECTED_SUPPLEMENTARY_GROUPS="eom-codex-auth"' in source
    assert "service supplementary groups mismatch" in source


def test_service_context_helper_has_fixed_command_and_probe_inventory() -> None:
    source = _source("apps/application_api/eom_api/runtime_isolation_verifier.py")
    pidfd_source = _source("apps/application_api/eom_api/runtime_isolation_pidfd.py")

    assert '"/usr/bin/nsenter"' in source
    assert '"/usr/bin/setpriv"' in source
    assert '"--bounding-set=-all"' in source
    assert '"--reset-env"' in source
    assert 'FIXED_CHILD_ARGUMENT: Final = "--fixed-service-probe"' in source
    assert "shell=True" not in source
    assert "eval(" not in source
    assert "os.system" not in source
    assert "caller_path" not in source
    assert "print(message" not in source
    assert "os.pidfd_open(" not in source
    assert '_LIBC_PIDFD_SYMBOL: Final = "pidfd_open"' in pidfd_source
    assert "syscall(" not in pidfd_source
    assert "shell=True" not in pidfd_source
    assert "PidfdBackend.NONE" in pidfd_source
    assert "use_main_pid" not in pidfd_source


def test_release_installs_runtime_verifier_and_packages_fixed_helper() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    package = _source("apps/application_api/pyproject.toml")

    assert (
        'RUNTIME_VERIFIER_TARGET="/usr/local/libexec/eom-api/verify-runtime-isolation"'
        in deployment
    )
    assert '"${RUNTIME_VERIFIER_SOURCE}" "${RUNTIME_VERIFIER_TARGET}"' in deployment
    assert 'sudo -n "${RUNTIME_VERIFIER_TARGET}"' not in deployment
    assert 'run_release_operator API_ISOLATION_VERIFY "${COMMIT}"' in deployment
    invocation_marker = "runtime_isolation_verifier_invocation=START"
    assert invocation_marker in deployment
    assert deployment.index(invocation_marker) < deployment.index(
        'run_release_operator API_ISOLATION_VERIFY "${COMMIT}"'
    )
    assert '"eom_api/runtime_isolation_verifier.py"' in deployment
    assert '"eom_api/runtime_isolation_pidfd.py"' in deployment
    assert "runtime isolation console entry point missing" in deployment
    assert "runtime_isolation_verifier_capability=READY" in deployment
    assert "eom_api.runtime_isolation_verifier --capabilities" in deployment
    assert 'eom-api-runtime-isolation = "eom_api.runtime_isolation_verifier:main"' in package


def test_release_verifies_emergency_admin_recovery_installed_wheel_boundary() -> None:
    deployment = _source("scripts/api/deploy_release.sh")

    for runtime_member in (
        "eom_operator_identity/errors.py",
        "eom_identity_service/local_admin_recovery.py",
        "eomctl/operator.py",
    ):
        assert f'"{runtime_member}"' in deployment
    for installed_module in (
        "eom_operator_identity.errors",
        "eom_identity_service.local_admin_recovery",
        "eomctl.operator",
    ):
        assert f'"{installed_module}"' in deployment
    assert "identity recovery runtime missing from wheel" in deployment
    assert "identity recovery runtime missing from RECORD" in deployment
    assert "eomctl console entry point missing" in deployment
    assert "eomctl = eomctl.cli:app" in deployment
    assert "installed-wheel eomctl emergency recovery command is unavailable" in deployment
    assert "installed eomctl emergency recovery command is unavailable" in deployment
    assert '["operator", "emergency-reset-admin-password", "--help"]' in deployment


def test_release_verifies_educational_document_schema_resources() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(deployment)

    for resource in (
        "educational-document-registration-receipt-v1.schema.json",
        "educational-document-registration-request-v1.schema.json",
        "educational-document-revision-manifest-v1.schema.json",
        "educational-document-rights-attestation-v1.schema.json",
        "educational-document-types-v1.schema.json",
    ):
        assert catalog[f"educational-document/{resource}"] == (
            f"schemas/educational-document/{resource}"
        )


def test_release_verifies_curriculum_schema_resources() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(deployment)
    resource = "integrated-science-editorial-outline-v1.schema.json"

    assert catalog[f"curriculum/{resource}"] == (f"schemas/curriculum/{resource}")


def test_release_verifies_mock_exam_assembly_protocol_and_policy_resources() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(deployment)

    for resource in (
        "mock-exam-assembly-cohort-v1.schema.json",
        "mock-exam-assembly-manifest-v1.schema.json",
        "mock-exam-assembly-manifest-v2.schema.json",
        "mock-exam-assembly-manifest-v3.schema.json",
        "mock-exam-assembly-plan-v1.schema.json",
        "mock-exam-assembly-plan-v2.schema.json",
        "mock-exam-production-plan-v2.schema.json",
        "mock-exam-production-plan-v3.schema.json",
        "mock-exam-production-plan-v4.schema.json",
        "mock-exam-production-plan-v5.schema.json",
        "mock-exam-assembly-policy-v1.schema.json",
        "mock-exam-layout-policy-v1.schema.json",
        "mock-exam-rating-policy-v1.schema.json",
    ):
        assert catalog[f"assessment-assembly/{resource}"] == (
            f"schemas/assessment-assembly/{resource}"
        )
    assert "integrated-science-mock-exam-assembly-v1.json" in deployment
    assert "integrated-science-mock-exam-layout-v1.json" in deployment
    assert "integrated-science-item-rating-v1.json" in deployment
    assert '"content/assembly-policies" / policy_name' in deployment
    for runtime in (
        "eom_catalog_contracts/approved_item_graph_publication.py",
        "eom_catalog_contracts/item_review.py",
        "eom_catalog_contracts/mock_exam_planner.py",
        "eom_catalog_contracts/mock_exam_production_plan.py",
        "eom_catalog_service/approved_item_graph_publication_service.py",
        "eom_catalog_service/automatic_item_graph_publication_service.py",
        "eom_catalog_service/mock_exam_candidate_repository.py",
        "eom_catalog_service/mock_exam_item_review_publication_service.py",
        "eom_catalog_service/mock_exam_assembly_service.py",
        "eom_api/routers/assessment_assemblies.py",
        "eom_api/mock_exam_production_cli.py",
        "eom_api/services/mock_exam_generation_block_resolver.py",
        "eom_api/services/mock_exam_production_application.py",
        "eom_api/services/mock_exam_production_checkpoint_store.py",
        "eom_api/services/mock_exam_production_composition.py",
        "eom_api/services/mock_exam_production_coordinator.py",
        "eom_api/services/mock_exam_production_release_resolver.py",
        "eom_api/services/mock_exam_production_runner.py",
    ):
        assert f'"{runtime}"' in deployment


def test_release_verifies_mock_exam_production_protocol_resources() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(deployment)

    assert '"pdf-document-review-control-bootstrap-v3"' in deployment
    assert '"pdf-document-review-control-bootstrap-v4"' in deployment
    assert '"pdf-document-review-control-bootstrap-v5"' in deployment
    assert '"resolved-execution-plan-v15"' in deployment
    assert '"document-review-evidence-validation-receipt"' in deployment

    for resource in (
        "mock-exam-item-review-decision-v1.schema.json",
        "mock-exam-item-review-decision-v2.schema.json",
        "mock-exam-item-review-decision-v3.schema.json",
        "mock-exam-item-review-publication-command-v1.schema.json",
        "mock-exam-item-review-publication-result-v1.schema.json",
        "mock-exam-item-review-publication-result-v2.schema.json",
        "mock-exam-item-review-publication-result-v3.schema.json",
        "mock-exam-production-plan-v1.schema.json",
        "mock-exam-production-plan-v3.schema.json",
        "mock-exam-production-plan-v4.schema.json",
        "mock-exam-production-plan-v5.schema.json",
        "mock-exam-review-eligibility-query-v1.schema.json",
        "mock-exam-review-eligibility-result-v1.schema.json",
        "mock-exam-review-eligibility-result-v2.schema.json",
        "mock-exam-review-eligibility-result-v3.schema.json",
    ):
        assert catalog[f"assessment-assembly/{resource}"] == (
            f"schemas/assessment-assembly/{resource}"
        )
    for resource in (
        "approved-item-graph-publication-command-v1.schema.json",
        "approved-item-graph-publication-result-v1.schema.json",
    ):
        assert catalog[f"knowledge/{resource}"] == (f"schemas/knowledge/{resource}")
    for resource in (
        "catalog-application-request-v11.schema.json",
        "catalog-application-response-v11.schema.json",
        "catalog-application-request-v12.schema.json",
        "catalog-application-response-v12.schema.json",
        "catalog-application-request-v13.schema.json",
        "catalog-application-response-v13.schema.json",
        "catalog-application-request-v15.schema.json",
        "catalog-application-request-v16.schema.json",
        "catalog-application-response-v16.schema.json",
        "catalog-application-request-v18.schema.json",
        "catalog-application-response-v17.schema.json",
        "catalog-application-request-v19.schema.json",
        "catalog-application-response-v18.schema.json",
    ):
        assert catalog[f"catalog-application/{resource}"] == (
            f"schemas/catalog-application/{resource}"
        )

    for resource in (
        "pdf-document-review-intake-request-v1.schema.json",
        "pdf-document-review-intake-response-v1.schema.json",
        "pdf-document-review-page-media-request-v1.schema.json",
        "pdf-document-review-page-media-response-v1.schema.json",
    ):
        assert catalog[f"catalog-application/{resource}"] == (
            f"schemas/catalog/catalog-application/{resource}"
        )
    assert catalog["document-review/pdf-document-review-intake-manifest-v1.schema.json"] == (
        "schemas/document-review/pdf-document-review-intake-manifest-v1.schema.json"
    )
    for runtime in (
        "eom_catalog_contracts/document_review.py",
        "eom_catalog_contracts/document_review_application.py",
        "eom_catalog_service/document_review_hwpx.py",
        "eom_catalog_service/document_review_hwpx_correction_service.py",
        "eom_catalog_service/office_converter_worker.py",
        "eom_catalog_service/office_document_converter.py",
        "eom_catalog_service/office_document_review_intake.py",
        "eom_catalog_service/pdf_document_review_intake.py",
    ):
        assert f'"{runtime}"' in deployment
    for resource in (
        "document-review-intake-request-v2.schema.json",
        "document-review-intake-response-v2.schema.json",
        "document-review-intake-request-v3.schema.json",
        "document-review-intake-response-v3.schema.json",
        "document-review-hwpx-correction-request-v1.schema.json",
        "document-review-hwpx-correction-response-v1.schema.json",
        "document-review-hwpx-correction-media-request-v1.schema.json",
        "document-review-hwpx-correction-media-response-v1.schema.json",
    ):
        assert catalog[f"catalog-application/{resource}"] == (
            f"schemas/catalog/catalog-application/{resource}"
        )
    for resource in (
        "document-review-intake-manifest-v2.schema.json",
        "document-review-source-upload-manifest-v1.schema.json",
        "document-review-intake-manifest-v3.schema.json",
        "office-document-conversion-outcome-v1.schema.json",
        "document-review-hwpx-correction-plan-v1.schema.json",
        "document-review-hwpx-correction-result-v1.schema.json",
    ):
        assert catalog[f"document-review/{resource}"] == (f"schemas/document-review/{resource}")

    recovery_resource = "legacy-item-extraction-validation-recovery-v1.schema.json"
    assert catalog[f"legacy-assessment/{recovery_resource}"] == (
        f"schemas/legacy-assessment/{recovery_resource}"
    )


def test_release_packages_curriculum_graph_capability_api_schema() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(deployment)
    # The release gate now derives its inventory from canonical schemas. A
    # hard-coded count/literal list was stale before this feature and cannot
    # protect additive resources or missing packaged predecessors.
    assert "schemas != expected_api_schemas" in deployment
    assert 'canonical_api_root.glob("*.schema.json")' in deployment
    canonical = REPOSITORY_ROOT / "schemas/api/v1"
    packaged = REPOSITORY_ROOT / "packages/api_contracts/eom_api_contracts/schemas"
    expected = {path.name for path in canonical.glob("*.schema.json")}
    observed = {path.name for path in packaged.glob("*.schema.json")}
    # Release staging overlays all canonical files, including legacy resources
    # that are intentionally not mirrored in the source package directory.
    assert observed <= expected and observed
    assert 'cp "${SOURCE_ROOT}"/schemas/api/v1/*.schema.json' in deployment
    for name in observed:
        assert (canonical / name).read_bytes() == (packaged / name).read_bytes()
    assert "chat-knowledge-v1.schema.json" in expected
    assert '"eom_api/services/chat_knowledge_service.py"' in deployment
    assert '"eom_api/services/chat_knowledge_query_adapter.py"' in deployment
    assert '"eom_api_contracts/mock_exam_execution.py"' in deployment
    assert '"eom_api_contracts/item_bank.py"' in deployment
    assert '"eom_api_contracts/mock_exam_retirement.py"' in deployment
    assert '"eom_api_contracts/workflows.py"' in deployment
    assert '"eom_api/routers/item_bank.py"' in deployment
    assert '"eom_api/routers/pdf_document_reviews.py"' in deployment
    assert '"eom_api/services/pdf_document_review_service.py"' in deployment
    assert '"eom_api/services/paired_document_review_service.py"' in deployment
    assert '"eom_api/services/document_review_annotation_service.py"' in deployment
    assert '"eom_api/services/pdf_upload_stager.py"' in deployment
    assert "/var/lib/eom-api/pdf-review-uploads" in deployment
    assert "API schema resource drift" in deployment
    assert "API schema resource missing from RECORD" in deployment
    assert "packaged OpenAPI differs from canonical release artifacts" in deployment
    assert "packaged OpenAPI checksum mismatch" in deployment
    assert "mock-exam contract package exports are incomplete" in deployment
    assert "mock-exam terminal-state contract export is incomplete" in deployment
    assert "mock-exam retirement contract package exports are incomplete" in deployment
    assert "educational quality review contract package exports are incomplete" in deployment
    assert "CreateEducationalQualityPlanCommand.__module__" in deployment
    assert "EducationalQualityReviewWorkbenchView.__module__" in deployment
    assert "legacy Graph automation must preserve its local 1..16 batch contract" in deployment
    assert "CURRENT_MIGRATION_REVISION != expected_migration_revision" in deployment
    assert (
        "expected_migration_revision = "
        'source_migration_revision(Path(os.environ["REPOSITORY_ROOT"]))' in deployment
    )
    assert "document-review-annotation-v1.schema.json" in expected
    assert "document-review-annotation-v2.schema.json" in expected
    assert "document-review-annotation-v3.schema.json" in expected
    assert '"eom_catalog_service/document_review_pdf_annotation.py"' in deployment
    assert '"eom_catalog_service/document_review_pdf_annotation_service.py"' in deployment
    assert {
        "document-review/document-review-pdf-annotation-manifest-v1.schema.json",
        "document-review/document-review-pdf-annotation-manifest-v2.schema.json",
        "document-review/document-review-pdf-annotation-manifest-v3.schema.json",
        "document-review/document-review-pdf-annotation-result-v1.schema.json",
        "document-review/document-review-pdf-annotation-result-v2.schema.json",
        "document-review/document-review-pdf-annotation-result-v3.schema.json",
        "catalog-application/document-review-pdf-annotation-request-v2.schema.json",
        "catalog-application/document-review-pdf-annotation-request-v3.schema.json",
        "catalog-application/document-review-pdf-annotation-response-v2.schema.json",
        "catalog-application/document-review-pdf-annotation-response-v3.schema.json",
        "catalog-application/document-review-evidence-request-v1.schema.json",
        "document-review/document-review-evidence-plan-v1.schema.json",
    } <= catalog.keys()
    operator = _source("scripts/api/release_operator_runtime.py")
    assert 'run_release_operator PDF_RUNTIME_VERIFY "${COMMIT}"' in deployment
    assert 'importlib.metadata.version("PyMuPDF") != "1.26.7"' in operator
    assert 'str(pymupdf.__version__) != "1.26.7"' in operator
    assert "read_api_native_data(" in operator
    # Exact native 0755 is a safe distribution mode; the focused operator tests
    # exercise modes/aliases rather than freezing the former all-0644 predicate.
    assert "(before.st_uid, before.st_gid, before.st_nlink) != (0, 0, 1)" in operator
    assert "stat.S_IMODE(before.st_mode) not in allowed_modes" in operator
    assert "reference.relative_to(context.runtime_prefix)" in operator
    assert "native_pdf_annotation_runtime=READY" not in deployment


def test_release_verifies_assessment_occurrence_graph_schema_resources() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(deployment)

    for resource in (
        "item-origin/assessment-occurrence-revision-v2.schema.json",
        "knowledge/knowledge-types-v2.schema.json",
        "knowledge/knowledge-graph-projection-v4.schema.json",
        "knowledge/knowledge-graph-publication-v5.schema.json",
        "knowledge/knowledge-graph-snapshot-manifest-v8.schema.json",
        "knowledge/knowledge-graph-structure-manifest-v5.schema.json",
    ):
        assert catalog[resource] == f"schemas/{resource}"


def test_release_verifies_guidance_schema_resources() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(deployment)
    resource = "eom-guidance-markdown-control-v1.schema.json"

    assert catalog[f"guidance/{resource}"] == (f"schemas/guidance/{resource}")


def test_release_isolated_verifier_compiles_all_knowledge_analysis_definitions() -> None:
    deployment = _source("scripts/api/deploy_release.sh")

    assert (
        "analysis_v1, analysis_v2, analysis_v3, analysis_v4, analysis_v5, analysis_v6" in deployment
    )
    assert (
        "for path in (analysis_v1, analysis_v2, analysis_v3, analysis_v4, "
        "analysis_v5, analysis_v6, analysis_v7, analysis_v8, "
        "analysis_v9, analysis_v10, analysis_v11, analysis_v12)" in deployment
    )
    assert (
        'analysis_versions != {"1.0.0", "2.0.0", "3.0.0", "4.0.0", '
        '"5.0.0", "6.0.0", "7.0.0", "8.0.0", "9.0.0", "10.0.0", "11.0.0", "12.0.0"}' in deployment
    )
    assert 'load_role_input_schema("support", "workflow-role/1.18.0")' in deployment
    assert 'load_role_input_schema("support", "workflow-role/1.21.0")' in deployment


def test_release_verifies_content_team_v3_installed_wheel_boundary() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    hwpx_deployment = _source("scripts/hwpx/deploy_builder.sh")
    runbook = _source("docs/architecture/CONTENT_TEAM_MOCK_EXAM_ITEM_PROTOCOL_V3.md")

    assert '"1.10",\n        "1.11",' in deployment
    assert "definition_v1_9, definition_v1_10, definition_v1_11" in deployment
    assert '"1.10.0", "1.11.0", "1.12.0", "1.13.0", "1.14.0", "1.15.0", "1.16.0"}' in deployment
    assert "MockExamProductionExecutionV3" in deployment
    assert "MockExamProductionExecutionV4" in deployment
    assert "MockExamProductionExecutionV5" in deployment
    assert '"mock-exam-production-execution/3.0",' in deployment
    assert '"mock-exam-production-execution/4.0",' in deployment
    assert '"mock-exam-production-execution/5.0",' in deployment
    for role in ("authoring", "image", "review", "item_management"):
        assert f'load_role_input_schema("{role}", "workflow-role/1.19.0")' in deployment
        assert f'load_role_input_schema("{role}", "workflow-role/1.20.0")' in deployment
        assert f'load_role_input_schema("{role}", "workflow-role/1.23.0")' in deployment
        assert f'load_role_input_schema("{role}", "workflow-role/1.24.0")' in deployment
    for control_schema in (
        "standard-control-bootstrap-v12",
        "knowledge-item-control-bootstrap-v9",
        "standard-control-bootstrap-v13",
        "knowledge-item-control-bootstrap-v10",
        "standard-control-bootstrap-v14",
        "knowledge-item-control-bootstrap-v11",
        "standard-control-bootstrap-v15",
        "knowledge-item-control-bootstrap-v12",
        "standard-control-bootstrap-v16",
        "knowledge-item-control-bootstrap-v13",
        "standard-control-bootstrap-v17",
        "knowledge-item-control-bootstrap-v14",
    ):
        assert control_schema in deployment
    for runtime in (
        "eom_image_contracts/safe_svg.py",
        "eom_image_contracts/svg_label_layout.py",
        "eom_orchestrator/svg_label_layout_validation.py",
        "svg-label-layout-validation-receipt-v1.schema.json",
        "hwpx-content-team-editorial-question-v2.schema.json",
        "hwpx-content-team-render-request-v3.schema.json",
        "hwpx-content-team-build-result-v3.schema.json",
        "hwpx-content-team-exam-render-request-v3.schema.json",
        "hwpx-content-team-exam-build-result-v3.schema.json",
    ):
        if runtime == "svg-label-layout-validation-receipt-v1.schema.json":
            assert runtime in _image_resource_inventory(deployment)
        else:
            assert runtime in deployment
    assert '"eom_hwpx_builder/cli.py"' in hwpx_deployment
    assert 'installed_builder / "content_team_renderer.py"' in hwpx_deployment
    assert (
        'repository / "services/hwpx_builder/eom_hwpx_builder/content_team_renderer.py"'
        in hwpx_deployment
    )
    assert "CONTENT_TEAM_EXAM_V3_RUNTIME=READY" in hwpx_deployment
    assert "installed HWPX V3 source drift" in hwpx_deployment
    assert "sha256:43b7659bb96845f97fc2c29f5b26eaf561b4ba36ed0a1ee811088aa7cd9675a8" in (
        hwpx_deployment
    )
    assert "content-team-exam-render-request/3.0" in hwpx_deployment
    api_deploy = "scripts/api/deploy_release.sh --install-preserve-workflow-runner-inactive"
    builder_install = "scripts/hwpx/deploy_builder.sh --install"
    builder_verify = "scripts/hwpx/deploy_builder.sh --verify"
    assert (
        runbook.index(api_deploy) < runbook.index(builder_install) < runbook.index(builder_verify)
    )
    knowledge_bootstrap = runbook.partition('"${EOMCTL}" control-plane bootstrap-knowledge-item')[
        2
    ].partition("\n\n")[0]
    assert "--evaluation-cases-total 4" in knowledge_bootstrap


def test_release_verifies_legacy_item_extraction_runtime_and_contracts() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    catalog = _catalog_resource_inventory(deployment)

    for runtime_member in (
        "eom_orchestrator/legacy_item_extraction_artifact.py",
        "eom_orchestrator/legacy_item_extraction_bootstrap.py",
        "eom_orchestrator/legacy_item_editorial_compatibility_artifact.py",
        "eom_orchestrator/legacy_item_editorial_compatibility_bootstrap.py",
        "eom_catalog_contracts/item_origin.py",
        "eom_catalog_contracts/legacy_assessment.py",
        "eom_catalog_contracts/legacy_item_media_compatibility.py",
        "eom_catalog_contracts/resources/legacy-assessment/legacy-item-media-pointer-compatibility-v1.json",
        "eom_catalog_service/item_origin_models.py",
        "eom_catalog_service/item_origin_service.py",
        "eom_catalog_service/legacy_assessment_bundle_discovery.py",
        "eom_catalog_service/legacy_assessment_models.py",
        "eom_catalog_service/legacy_assessment_packages.py",
        "eom_catalog_service/legacy_assessment_registry.py",
        "eom_catalog_service/legacy_assessment_rights.py",
        "eom_catalog_service/legacy_item_acceptance_service.py",
        "eom_catalog_service/legacy_item_extraction_service.py",
        "eom_catalog_service/legacy_item_editorial_compatibility_service.py",
        "eom_catalog_service/legacy_item_editorial_validation.py",
        "eom_catalog_service/legacy_item_learning_models.py",
        "eom_catalog_service/legacy_item_learning_service.py",
        "eom_catalog_service/legacy_item_promotion_service.py",
        "eom_catalog_service/legacy_item_media_compatibility_service.py",
        "eom_hwpx_manager/content_team_compatibility_evidence.py",
        "eomctl/legacy_assessment.py",
    ):
        assert f'"{runtime_member}"' in deployment
    for resource in (
        "item-origin/item-origin-types-v1.schema.json",
        "item-origin/organization-revision-v1.schema.json",
        "item-origin/assessment-occurrence-revision-v1.schema.json",
        "item-origin/item-origin-profile-v1.schema.json",
        "legacy-assessment/legacy-assessment-types-v1.schema.json",
        "legacy-assessment/assessment-source-bundle-proposal-v1.schema.json",
        "legacy-assessment/assessment-source-bundle-v1.schema.json",
        "legacy-assessment/assessment-layout-observation-v1.schema.json",
        "legacy-assessment/legacy-item-extraction-request-v1.schema.json",
        "legacy-assessment/legacy-item-extraction-receipt-v1.schema.json",
        "legacy-assessment/legacy-item-extraction-result-v1.schema.json",
        "legacy-assessment/legacy-item-media-pointer-compatibility-policy-v1.schema.json",
        "legacy-assessment/legacy-item-extraction-acceptance-v1.schema.json",
        "legacy-assessment/legacy-item-corpus-coverage-v1.schema.json",
        "legacy-assessment/legacy-item-promotion-request-v1.schema.json",
        "legacy-assessment/legacy-item-editorial-compatibility-policy-v1.schema.json",
        "legacy-assessment/legacy-item-editorial-compatibility-request-v1.schema.json",
        "legacy-assessment/legacy-item-editorial-compatibility-proposal-v1.schema.json",
        "legacy-assessment/legacy-item-editorial-compatibility-result-v1.schema.json",
    ):
        assert catalog[resource] == f"schemas/{resource}"
    assert '"config/workflows/legacy-item-extraction.v1.yaml"' in deployment
    assert '"config/workflows/legacy-item-editorial-compatibility.v1.yaml"' in deployment
    assert 'load_role_input_schema("support", "workflow-role/1.14.0")' in deployment
    assert 'load_role_input_schema("support", "workflow-role/1.16.0")' in deployment
    assert 'legacy.definition_key != "legacy-item-extraction"' in deployment
    assert 'legacy.definition_version != "1.0.0"' in deployment
    assert 'editorial.definition_key != "legacy-item-editorial-compatibility"' in deployment
    assert 'editorial.definition_version != "1.0.0"' in deployment


def test_release_install_normalizes_restrictive_operator_umask() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    install_body = deployment.partition("install_wheels() {")[2].partition("\n}")[0]

    assert "umask 022" in install_body
    install_command = "${API_PIP} install --no-deps --force-reinstall"
    assert install_command in install_body
    assert install_body.index("umask 022") < install_body.index(install_command)
    assert "runtime package ownership mismatch" in deployment
    assert "runtime package mode mismatch" in deployment
    assert "runtime entry point mode mismatch" in deployment
    assert "installed simulation mode mismatch" in deployment
    assert 'path.parent == installed_root / "bin"' in deployment


def test_shared_platform_release_restarts_every_long_lived_consumer() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    consumers = (
        "eom-catalog-application-runner.service",
        "eom-workflow-maintenance.service",
        "eom-workflow-runner.service",
        "eom-hwpx-application-runner.service",
        "eom-api.service",
    )

    for consumer in consumers:
        assert f'"{consumer}"' in deployment
    assert 'for consumer in "${PLATFORM_CONSUMER_SERVICES[@]}"' in deployment
    assert 'sudo -n systemctl restart "${consumer}"' in deployment
    assert 'systemctl is-active --quiet "${consumer}"' in deployment
    assert 'systemctl is-enabled --quiet "${consumer}"' in deployment
    assert 'systemctl show --property=MainPID --value "${consumer}"' in deployment
    assert '"eom-workflow-runner",' in deployment


def test_shared_platform_release_installs_pinned_workflow_runner_runtime_identity() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    unit = _source("infra/systemd/eom-workflow-runner.service")

    assert (
        'WORKFLOW_RUNNER_UNIT_SOURCE="${REPOSITORY_ROOT}/infra/systemd/${WORKFLOW_RUNNER_SERVICE}"'
        in deployment
    )
    assert 'WORKFLOW_RUNNER_RUNTIME_ENV_TARGET="/etc/eom/workflow-runtime.env"' in deployment
    assert "install_workflow_runner_runtime_identity" in deployment
    assert "EOM_RUNTIME_SOURCE_COMMIT=%s" in deployment
    assert '"root:root:644"' in deployment
    assert '"${WORKFLOW_RUNNER_UNIT_SOURCE}" "${WORKFLOW_RUNNER_UNIT_TARGET}"' in deployment
    assert "require_workflow_runner_runtime_identity" in deployment
    assert "EnvironmentFile=/etc/eom/workflow-runtime.env" in unit
    assert "ReadOnlyPaths=/etc/eom/workflow-runtime.env" in unit


def test_shared_platform_release_fences_transient_consumers_before_install() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    install_branch = deployment.partition('case "${ACTION}" in')[2]

    assert '"eom-workflow-runner-*.service"' in deployment
    assert "require_no_active_transient_platform_consumers()" in deployment
    assert "systemctl list-units" in deployment
    assert "--state=active" in deployment
    assert "active transient shared-runtime consumers must be quiesced" in deployment
    assert "require_no_active_transient_platform_consumers" in install_branch
    assert install_branch.index("require_no_active_transient_platform_consumers") < (
        install_branch.index("install_wheels")
    )


def test_shared_platform_release_requires_matching_protected_worker_before_wheel_install() -> None:
    deployment = _source("scripts/api/deploy_release.sh")
    install_branch = deployment.partition('case "${ACTION}" in')[2]
    guard = deployment.partition("verify_worker_executable_release_identity() {")[2].partition(
        "\n}"
    )[0]

    assert 'release_root="${1:-${SOURCE_ROOT}}"' in guard
    assert '"${release_root}/services/orchestrator/eom_orchestrator/worker_exec.py"' in guard
    assert '"${release_root}/services/orchestrator/eom_orchestrator/worker_systemd.py"' in guard
    assert '"${source_sha}" == "${expected_sha}"' in guard
    assert "/usr/local/libexec/eom-worker-exec" in guard
    assert "root:root:755:1" in guard
    assert 'cmp --silent "${source_executable}" "${installed_executable}"' in guard
    assert "WORKER_RUNTIME_DEPLOYMENT_REQUIRED" in guard
    assert '--verify-worker-exec-sha256 "sha256:${expected_sha}"' in guard
    assert install_branch.index(
        'verify_worker_executable_release_identity "${REPOSITORY_ROOT}"'
    ) < (install_branch.index("activate_workflow_runner_deployment_hold"))
    assert install_branch.index("verify_worker_executable_release_identity") < (
        install_branch.index("install_wheels")
    )


@pytest.mark.parametrize(
    "relative",
    [
        "scripts/api/bootstrap_service_user.sh",
        "scripts/api/bootstrap_runtime_role.sh",
        "scripts/api/deploy_release.sh",
        "scripts/api/migrate_release.sh",
        "scripts/api/release_operator_boundary.sh",
        "scripts/api/release_operator_runtime.sh",
        "scripts/api/verify_deployment_metadata.sh",
        "scripts/api/verify_runtime_isolation.sh",
        "scripts/api/workflow_runner_deployment_hold.sh",
    ],
)
def test_deployment_shell_has_valid_syntax(relative: str) -> None:
    completed = subprocess.run(
        ("bash", "-n", str(REPOSITORY_ROOT / relative)),
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_integration_fixture_requires_explicit_database_url_without_secret_fallback() -> None:
    source = _source("tests/integration/conftest.py")

    assert 'explicit_url = os.environ.get("EOM_DATABASE_URL")' in source
    assert "if not explicit_url:" in source
    assert "build_engine(explicit_url)" in source
    assert "engine = build_engine()" not in source
    assert "runtime secret-file fallback is forbidden" in source
