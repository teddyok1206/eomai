"""Exact, review-visible Registry material without Graph or embedding dependencies."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_service.models import ItemRecord, ItemRevisionRecord
from eom_catalog_service.registry_service import RegistryService
from eom_identifiers import sha256_file
from eom_item_registry import RegistryError
from eom_orchestrator.models import ArtifactRecord, ArtifactRevisionRecord

from tests.unit.test_assessment_item_content import item_content

_CONTENT_NAME = "assessment-item-content.json"


def _artifact(directory: Path, name: str, logical_id: str, revision_id: str, payload: object):
    directory.mkdir()
    member = directory / name
    member.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    sha = sha256_file(member)
    return SimpleNamespace(
        revision_id=revision_id,
        logical_artifact_id=logical_id,
        content_hash=sha,
        approved=True,
        nas_path=str(directory),
        manifest={
            "primary_file": name,
            "files": [{"file_name": name, "sha256": sha, "bytes": member.stat().st_size}],
        },
    )


@pytest.fixture
def registry(tmp_path):
    item_id = "item_" + "a" * 32
    revision_id = "itemrev_" + "b" * 32
    manifest = _artifact(
        tmp_path / "manifest",
        "item-revision-manifest.json",
        "artifact_" + "7" * 32,
        "rev_" + "8" * 32,
        {"item_revision_id": revision_id},
    )
    payload = item_content()
    payload["body"] = [block for block in payload["body"] if block.get("type") != "image"]
    content = _artifact(
        tmp_path / "content",
        _CONTENT_NAME,
        "artifact_" + "3" * 32,
        "rev_" + "4" * 32,
        payload,
    )
    revision = SimpleNamespace(
        item_id=item_id,
        item_revision_id=revision_id,
        revision_state="APPROVED",
        workflow_definition_version="1.16.0",
        manifest_artifact_id=manifest.logical_artifact_id,
        manifest_artifact_revision_id=manifest.revision_id,
        manifest_sha256=manifest.content_hash,
    )
    item = SimpleNamespace(
        item_id=item_id,
        lifecycle_state="ACTIVE",
        current_revision_id="itemrev_" + "f" * 32,
    )
    rows = {
        (ItemRecord, item_id): item,
        (ItemRevisionRecord, revision_id): revision,
        (ArtifactRevisionRecord, manifest.revision_id): manifest,
        (ArtifactRevisionRecord, content.revision_id): content,
        (ArtifactRecord, manifest.logical_artifact_id): SimpleNamespace(approved=True),
        (ArtifactRecord, content.logical_artifact_id): SimpleNamespace(approved=True),
    }
    session = MagicMock()
    session.get.side_effect = lambda model, identity: rows.get((model, identity))
    session.scalar.return_value = SimpleNamespace(
        ordinal=0,
        schema_ref="eom.assessment.item-content/1.0",
        media_type="application/json",
        logical_name=_CONTENT_NAME,
        artifact_id=content.logical_artifact_id,
        artifact_revision_id=content.revision_id,
        sha256=content.content_hash,
    )
    owner = object.__new__(RegistryService)
    owner.sessions = MagicMock()
    owner.sessions.return_value.__enter__.return_value = session
    target = OriginItemRevisionPointer(
        item_id=item_id, item_revision_id=revision_id, item_manifest_sha256=manifest.content_hash
    )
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
