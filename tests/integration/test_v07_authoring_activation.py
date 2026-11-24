"""Real isolated PostgreSQL and local Artifact storage; no model or production access."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from eom_catalog_service.content_pack_service import ContentPackService
from eom_catalog_service.knowledge_item_v07_activation import KnowledgeItemV07Activation
from eom_catalog_service.models import ContentPackReleaseRecord
from eom_catalog_service.settings import CatalogSettings
from eom_catalog_service.workflow_catalog import WorkflowCatalogService
from eom_content_pack import ContentPackError
from eom_identifiers import new_execution_preset_id, new_execution_preset_revision_id
from eom_orchestrator.control_artifact_resolution import resolve_control_artifact_member
from eom_orchestrator.control_bootstrap import bootstrap_standard_control_plane
from eom_orchestrator.control_models import (
    ExecutionBundleRecord,
    ExecutionBundleRevisionRecord,
    ExecutionPresetEvaluationRecord,
    ExecutionPresetRecord,
    ExecutionPresetRevisionRecord,
)
from eom_orchestrator.control_service import (
    ControlPlaneError,
    compute_control_document_hash,
    publish_execution_preset_revision,
    record_execution_preset_revision,
    resolve_released_instruction_bundle,
)
from eom_orchestrator.execution_resolver import pinned_knowledge_backed_preset
from eom_orchestrator.knowledge_item_bootstrap import (
    bootstrap_knowledge_item_control_plane,
    load_knowledge_item_bootstrap_manifest,
)
from eom_orchestrator.knowledge_item_prompt_successor import (
    GRAPH_AUTHORING_PRESET_KEYS,
    graph_prompt_family,
    read_graph_authoring_presets,
)
from eom_orchestrator.preset_lifecycle import deprecate_execution_preset
from eom_orchestrator.settings import Settings
from eom_protocol.artifact_members import ArtifactMemberPointer
from eom_workflow import WorkflowRequest
from eom_workflow.control_plane import ReferenceBundleManifest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config/control-plane"
CONTENT = ROOT / "content"
ACTOR = "v07-isolated-integration"
COMMIT = "d" * 40
ENVIRONMENT = "development"
PACK = "generated-knowledge-item"


def _policy_without_prompts(revision):
    document = revision.model_dump(
        mode="json",
        exclude={"preset_revision_id", "revision_number", "content_sha256", "created_at"},
    )
    for role in document["role_policies"]:
        role.pop("instruction_bundle")
        role.pop("reference_bundle")
    return document


def test_v07_activation_is_atomic_replayable_and_independent_of_standard(
    integration_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Path(str(integration_engine.url.query.get("host", "")))
    assert host.parent.parent == Path("/tmp") and host.name == "socket"
    assert host.parent.name.startswith("eom-variation-postgres.")
    assert (integration_engine.url.database or "").startswith("eom_v07_test_")
    with integration_engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT inet_server_addr() IS NULL").scalar_one()
    staging = tmp_path / "staging"
    nas = tmp_path / "nas"
    staging.mkdir(mode=0o750)
    nas.mkdir()
    settings = Settings(
        worker_config=(ROOT / "config/worker-slots.example.yaml").resolve(),
        staging_root=staging,
        nas_artifact_root=nas,
        workspace_root=tmp_path / "workspace",
        worker_home_root=tmp_path / "worker-homes",
        codex_binary=Path("/usr/local/bin/codex"),
        codex_capability_policy=(ROOT / "config/codex-capabilities.example.yaml").resolve(),
        worker_timeout_seconds=1800,
    )
    catalog_settings = CatalogSettings(staging_root=staging, nas_artifact_root=nas)
    catalog_settings.content_pack_staging_root.mkdir(mode=0o750)
    standard = bootstrap_standard_control_plane(
        integration_engine,
        config_directory=CONFIG / "standard-item-v17",
        content_directory=CONTENT,
        source_commit=COMMIT,
        actor_id=ACTOR,
        evaluation_cases_total=1,
        settings=settings,
    )
    grounded = bootstrap_knowledge_item_control_plane(
        integration_engine,
        config_directory=CONFIG / "knowledge-grounded-item-v14",
        source_commit=COMMIT,
        actor_id=ACTOR,
        evaluation_cases_total=1,
        settings=settings,
    )
    manifest = load_knowledge_item_bootstrap_manifest(CONFIG / "knowledge-grounded-item-v15")
    with Session(integration_engine) as session, session.begin():
        before = session.get(ExecutionPresetRevisionRecord, grounded.preset_revision_id)
        assert before is not None
        for key, effort in zip(GRAPH_AUTHORING_PRESET_KEYS[1:], ("xhigh", "low"), strict=True):
            roles = [
                role
                | {"model_candidates": [{"model": "operator-model", "reasoning_effort": effort}]}
                for role in before.canonical_document["role_policies"]
            ]
            document = before.canonical_document | {
                "preset_id": new_execution_preset_id(),
                "preset_revision_id": new_execution_preset_revision_id(),
                "revision_number": 1,
                "role_policies": roles,
            }
            document["content_sha256"] = compute_control_document_hash(document, "content_sha256")
            record = record_execution_preset_revision(
                session, preset_key=key, document=document, created_by=ACTOR
            )
            publish_execution_preset_revision(
                session, preset_id=record.preset_id, preset_revision_id=record.preset_revision_id
            )
        retired = deprecate_execution_preset(
            session,
            preset_id=standard.preset_id,
            deprecated_by=ACTOR,
            deprecated_at=datetime.now(UTC),
        )
        retired_id = retired.preset_revision_id
    packs = ContentPackService(integration_engine, catalog_settings)
    old_release = packs.import_source(CONTENT / "packs" / PACK / "1.20.19")
    packs.release(old_release.content_pack_release_id, actor_id=ACTOR)
    old_activation = packs.activate(
        old_release.content_pack_release_id, environment=ENVIRONMENT, actor_id=ACTOR
    )
    with Session(integration_engine) as session, session.begin():
        with pytest.raises(ContentPackError) as stale:
            packs.activate_in_session(
                session,
                old_release.content_pack_release_id,
                environment=ENVIRONMENT,
                actor_id=ACTOR,
                expected_activation_id="activation-from-another-request",
            )
        assert stale.value.code == "CONTENT_PACK_ACTIVATION_CONFLICT"
    with Session(integration_engine) as session:
        baseline = read_graph_authoring_presets(session, manifest)
        assert graph_prompt_family(baseline) == "17"
        bundle_heads = dict(
            session.execute(
                select(ExecutionBundleRecord.bundle_id, ExecutionBundleRecord.current_revision_id)
            ).all()
        )
    owner = KnowledgeItemV07Activation(
        integration_engine, settings=settings, catalog_settings=catalog_settings
    )
    apply = owner.packs.activate_in_session

    def fail_after_pack_write(*args, **kwargs):
        apply(*args, **kwargs)
        raise ControlPlaneError("TEST_PROMPT_ACTIVATION_INTERRUPTED", "test rollback")

    def activate():
        return owner.activate(
            source_root=ROOT,
            source_commit=COMMIT,
            actor_id=ACTOR,
            environment=ENVIRONMENT,
        )

    with monkeypatch.context() as fault:
        fault.setattr(owner.packs, "activate_in_session", fail_after_pack_write)
        with pytest.raises(ControlPlaneError) as interrupted:
            activate()
        assert interrupted.value.code == "TEST_PROMPT_ACTIVATION_INTERRUPTED"
    assert packs.resolve(pack_key=PACK, environment=ENVIRONMENT)["activation_id"] == (
        old_activation.activation_id
    )
    with Session(integration_engine) as session:
        assert read_graph_authoring_presets(session, manifest) == baseline

    completed = activate()
    assert completed.changed and completed.active.pack_version == "1.20.20"
    replay = activate()
    assert not replay.changed and replay.active == completed.active
    with Session(integration_engine) as session:
        current = read_graph_authoring_presets(session, manifest)
        assert graph_prompt_family(current) == "18"
        assert [entry.revision.preset_revision_id for entry in current] == [
            entry.revision_id for entry in completed.active.presets
        ]
        for old, new in zip(baseline, current, strict=True):
            assert _policy_without_prompts(old.revision) == _policy_without_prompts(new.revision)
            assert old.key == new.key
            assert (
                pinned_knowledge_backed_preset(
                    session,
                    preset_key=old.key,
                    preset_id=old.revision.preset_id,
                    preset_revision_id=old.revision.preset_revision_id,
                    preset_content_sha256=old.revision.content_sha256,
                    workflow_role_schema_version="workflow-role/1.24.0",
                )
                == old.revision
            )
        standard_row = session.get(ExecutionPresetRecord, standard.preset_id)
        assert standard_row is not None and standard_row.state == "RETIRED"
        assert standard_row.current_revision_id == standard.preset_revision_id
        assert session.get(ExecutionPresetRevisionRecord, retired_id) is not None
        assert (
            session.get(ContentPackReleaseRecord, old_release.content_pack_release_id).state
            == "RELEASED"
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(ExecutionPresetEvaluationRecord)
                .where(ExecutionPresetEvaluationRecord.summary_code == "CONTRACT_VALIDATION")
            )
            == 3
        )
        for key, revision_id in bundle_heads.items():
            assert session.get(ExecutionBundleRecord, key).current_revision_id == revision_id
        authoring = current[0].revision.role_policies[0]
        instructions = resolve_released_instruction_bundle(session, authoring.instruction_bundle)
        assert instructions.revision_number == 18
        references = session.get(
            ExecutionBundleRevisionRecord, authoring.reference_bundle.bundle_revision_id
        )
        guide = next(
            entry.artifact
            for entry in ReferenceBundleManifest.model_validate(
                references.canonical_document
            ).entries
            if entry.reference_key == "content-team-integrated-science-authoring-v07"
        )
    stored_guide = resolve_control_artifact_member(
        integration_engine,
        ArtifactMemberPointer(
            artifact_id=guide.artifact_id,
            artifact_revision_id=guide.artifact_revision_id,
            member_path=guide.logical_name,
            sha256=guide.sha256,
            schema_ref=guide.schema_ref,
            media_type=guide.media_type,
        ),
        maximum_bytes=512 * 1024,
    )
    assert (
        stored_guide
        == (
            CONFIG
            / "standard-item-v18/references/guidance"
            / "content-team-integrated-science-authoring-v07.md"
        ).read_bytes()
    )
    request = WorkflowRequest.model_validate_json(
        (CONTENT / "packs" / PACK / "1.20.20/fixtures/smoke-request.json").read_bytes()
    ).model_dump(mode="json")
    request["image_mode"] = "skip"
    request["profiles"]["image"] = None
    request["item_brief"]["material_requirement"]["form"] = "TEXT"
    context = WorkflowCatalogService(integration_engine, catalog_settings).bind_request(
        WorkflowRequest.model_validate(request),
        definition_key="generic-item-development",
        definition_version="1.16.0",
    )
    assert context["content_pack"]["release_id"] == completed.active.pack_release_id
    assert context["content_pack"]["version"] == "1.20.20"
