"""Exact, review-visible Registry material without Graph or embedding dependencies."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_service.models import ItemRecord, ItemRevisionRecord
from eom_catalog_service.registered_variation_workspace import (
    CatalogRegisteredVariationWorkspaceReader,
)
from eom_catalog_service.registry_service import RegistryService
from eom_catalog_service.settings import CatalogSettings
from eom_identifiers import content_sha256, sha256_file
from eom_identity_service.models import OperatorRecord
from eom_item_registry import RegistryError
from eom_operator_identity import PermissionKey
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.models import ArtifactRecord, ArtifactRevisionRecord, JobRecord
from eom_workflow.item_production_settings import (
    SETTINGS_DEFINITION_KEY,
    ItemProductionSettingsSource,
    ItemProductionSettingsWork,
)
from eom_workflow_runner.models import WorkflowInstanceRecord

from tests.unit.test_assessment_item_content import item_content

_CONTENT_NAME = "assessment-item-content.json"
_CONTENT_SCHEMA = "eom.assessment.item-content/1.0"
_CONTENT_TYPE = "assessment-item-content"


def _artifact(root: Path, name: str, kind: str, payload: object):
    logical_id, revision_id, job_id = (
        prefix + uuid4().hex for prefix in ("artifact_", "rev_", "job_")
    )
    directory = root / logical_id / revision_id
    directory.mkdir(parents=True)
    member = directory / name
    member.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    sha = sha256_file(member)
    manifest = {
        "job_id": job_id,
        "logical_artifact_id": logical_id,
        "revision_id": revision_id,
        "artifact_type": kind,
        "primary_file": name,
        "files": [
            {
                "file_name": name,
                "sha256": sha,
                "bytes": member.stat().st_size,
                "schema_ref": _CONTENT_SCHEMA,
                "media_type": "application/json",
            }
        ],
    }
    revision = SimpleNamespace(
        revision_id=revision_id,
        logical_artifact_id=logical_id,
        job_id=job_id,
        content_hash=sha,
        content_bytes=member.stat().st_size,
        manifest_hash=content_sha256(manifest),
        approved=True,
        nas_path=str(directory),
        manifest=manifest,
    )
    logical = SimpleNamespace(
        logical_artifact_id=logical_id, job_id=job_id, artifact_type=kind, approved=True
    )
    job = SimpleNamespace(
        job_id=job_id,
        status="SUCCEEDED",
        task_type=kind,
        logical_artifact_id=logical_id,
        revision_id=revision_id,
    )
    return revision, {
        (ArtifactRevisionRecord, revision_id): revision,
        (ArtifactRecord, logical_id): logical,
        (JobRecord, job_id): job,
    }


def _registered_original(tmp_path, source_kind):
    item_id = "item_" + uuid4().hex
    revision_id = "itemrev_" + uuid4().hex
    manifest, manifest_rows = _artifact(
        tmp_path,
        "item-revision-manifest.json",
        "item-revision-manifest",
        {"item_revision_id": revision_id},
    )
    payload = item_content()
    payload["title"] = f"합성 {source_kind} 문항"
    payload["body"] = [block for block in payload["body"] if block.get("type") != "image"]
    content, content_rows = _artifact(tmp_path, _CONTENT_NAME, _CONTENT_TYPE, payload)
    revision = SimpleNamespace(
        item_id=item_id,
        item_revision_id=revision_id,
        revision_state="APPROVED",
        workflow_definition_version="1.16.0",
        manifest_artifact_id=manifest.logical_artifact_id,
        manifest_artifact_revision_id=manifest.revision_id,
        manifest_sha256=manifest.content_hash,
        metadata_json={"source_kind": source_kind},
    )
    item = SimpleNamespace(
        item_id=item_id,
        lifecycle_state="ACTIVE",
        current_revision_id="itemrev_" + "f" * 32,
    )
    rows = {
        (ItemRecord, item_id): item,
        (ItemRevisionRecord, revision_id): revision,
        **manifest_rows,
        **content_rows,
    }
    component = SimpleNamespace(
        ordinal=0,
        schema_ref=_CONTENT_SCHEMA,
        media_type="application/json",
        logical_name=_CONTENT_NAME,
        artifact_id=content.logical_artifact_id,
        artifact_revision_id=content.revision_id,
        sha256=content.content_hash,
    )
    target = OriginItemRevisionPointer(
        item_id=item_id, item_revision_id=revision_id, item_manifest_sha256=manifest.content_hash
    )
    return target, item, revision, content, rows, component


@pytest.fixture
def registry(tmp_path):
    target, item, revision, content, rows, component = _registered_original(tmp_path, "PAST_EXAM")
    session = MagicMock()
    session.get.side_effect = lambda model, identity: rows.get((model, identity))
    session.scalar.return_value = component
    owner = object.__new__(RegistryService)
    owner.sessions = MagicMock()
    owner.sessions.return_value.__enter__.return_value = session
    return owner, target, item, revision, content


@pytest.mark.parametrize("state", ["APPROVED", "IN_REVIEW", "SUPERSEDED"])
def test_accepts_only_exact_version_with_validated_scientific_content(registry, state):
    owner, target, item, revision, content = registry
    revision.revision_state = state
    source = owner.resolve_registered_variation_source(target)
    assert source.target == target
    assert source.target.item_revision_id != item.current_revision_id
    assert source.content.sha256 == content.content_hash
    assert source.content.member_path == _CONTENT_NAME


def test_rejects_other_manifest_and_revoked_source(registry):
    owner, target, item, _, _ = registry
    with pytest.raises(RegistryError, match="manifest differs"):
        owner.resolve_registered_variation_source(
            target.model_copy(update={"item_manifest_sha256": "sha256:" + "1" * 64})
        )
    item.lifecycle_state = "RETIRED"
    with pytest.raises(RegistryError, match="not a readable"):
        owner.resolve_registered_variation_source(target)


def test_corrupt_canonical_content_bytes_cannot_be_pinned(registry):
    owner, target, _, _, content = registry
    (Path(content.nas_path) / _CONTENT_NAME).write_bytes(b"{}")
    with pytest.raises(RegistryError):
        owner.resolve_registered_variation_source(target)


def test_mixed_origin_settings_read_keeps_exact_bytes_and_order(tmp_path):
    past, creative = (
        _registered_original(tmp_path, origin) for origin in ("PAST_EXAM", "CREATIVE")
    )
    rows = past[4] | creative[4]
    components = {fixture[0].item_revision_id: fixture[5] for fixture in (past, creative)}
    session = MagicMock()
    session.get.side_effect = lambda model, identity, **_kwargs: rows.get((model, identity))
    session.scalar.side_effect = lambda stmt: components[
        stmt.compile().params["item_revision_id_1"]
    ]
    session.scalars.return_value = (
        PermissionKey.ITEM_READ,
        PermissionKey.WORKFLOW_START,
        PermissionKey.KNOWLEDGE_GRAPH_RETRIEVE,
    )
    registry = object.__new__(RegistryService)
    registry.settings = CatalogSettings(nas_artifact_root=tmp_path)
    sources = tuple(
        ItemProductionSettingsSource(
            original=registry.resolve_registered_variation_source_in_session(session, fixture[0]),
            curriculum_unit_key=None,
        )
        for fixture in (past, creative)
    )
    work = ItemProductionSettingsWork(
        operator_id="operator_" + uuid4().hex,
        list_id="variationlist_" + uuid4().hex,
        list_version=1,
        input_sha256="sha256:" + "a" * 64,
        mode="SHALLOW",
        guidance=None,
        sources=sources,
    )
    workflow_id = "workflow_" + uuid4().hex
    rows[(WorkflowInstanceRecord, workflow_id)] = SimpleNamespace(
        definition_key=SETTINGS_DEFINITION_KEY,
        created_actor_type="human",
        created_actor_id=work.operator_id,
        initial_request={"item_production_settings": work.model_dump(mode="json")},
    )
    actor = SimpleNamespace(status="ACTIVE", deleted_at=None, must_change_password=False)
    rows[(OperatorRecord, work.operator_id)] = actor
    reader = CatalogRegisteredVariationWorkspaceReader(registry)
    reader.authorize_settings(session, workflow_id=workflow_id, work=work)
    actual = tuple(reader.iter_settings_originals(session, work=work, maximum_bytes=16384))
    paths = tuple(Path(fixture[3].nas_path) / _CONTENT_NAME for fixture in (past, creative))
    assert actual == tuple((ordinal, path.read_bytes()) for ordinal, path in enumerate(paths, 1))
    # A different source file at the same path must not become the second input.
    paths[1].write_bytes(paths[1].read_bytes().replace(b"CREATIVE", b"CREATIVX", 1))
    with pytest.raises(ControlPlaneError) as corrupt:
        tuple(reader.iter_settings_originals(session, work=work, maximum_bytes=16384))
    assert corrupt.value.code == "CONTROL_VARIATION_SOURCE_INVALID"
    actor.status = "DISABLED"
    with pytest.raises(ControlPlaneError) as revoked:
        reader.authorize_settings(session, workflow_id=workflow_id, work=work)
    assert revoked.value.code == "CONTROL_VARIATION_OPERATOR_INELIGIBLE"
