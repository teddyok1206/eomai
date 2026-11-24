"""Activate the shared v07 authoring Pack and its three reviewed Graph preset successors."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from eom_image_contracts import SVG_LABEL_LAYOUT_PACK_BUNDLES
from eom_orchestrator.control_artifacts import ControlArtifactPublisher
from eom_orchestrator.control_bootstrap import publish_standard_v18_prompt_revisions
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.database import build_session_factory, transaction
from eom_orchestrator.knowledge_item_bootstrap import (
    EXPECTED_V15_BASE_INSTRUCTION_MEMBER_SHA256S,
    load_knowledge_item_bootstrap_manifest,
)
from eom_orchestrator.knowledge_item_prompt_successor import (
    GraphAuthoringPreset,
    graph_prompt_family,
    prepare_graph_prompt_drafts,
    publish_prompt_successor_evaluation,
    read_graph_authoring_presets,
)
from eom_orchestrator.preset_lifecycle import (
    record_execution_preset_evaluation,
    release_execution_preset,
)
from eom_orchestrator.settings import Settings
from sqlalchemy import Engine

from eom_catalog_service.content_pack_files import compile_pack
from eom_catalog_service.content_pack_service import ContentPackService
from eom_catalog_service.settings import CatalogSettings

PACK_KEY = "generated-knowledge-item"
PREVIOUS_PACK_VERSION = "1.20.19"
V07_PACK_VERSION = "1.20.20"
V07_PACK_SOURCE_SHA256 = "sha256:9b18b0649b524cb399910cd34e57c67b8ee4442b615e50a7dedc4f219e84cc5e"


@dataclass(frozen=True, slots=True)
class GraphPromptPin:
    key: str
    revision_id: str
    content_sha256: str


@dataclass(frozen=True, slots=True)
class AuthoringPromptActivation:
    environment: str
    activation_id: str
    pack_release_id: str
    pack_version: str
    pack_sha256: str
    presets: tuple[GraphPromptPin, ...]


@dataclass(frozen=True, slots=True)
class AuthoringPromptActivationResult:
    active: AuthoringPromptActivation
    changed: bool


def _pins(consumers: tuple[GraphAuthoringPreset, ...]) -> tuple[GraphPromptPin, ...]:
    return tuple(
        GraphPromptPin(entry.key, entry.revision.preset_revision_id, entry.revision.content_sha256)
        for entry in consumers
    )


class KnowledgeItemV07Activation:
    def __init__(
        self,
        engine: Engine,
        *,
        settings: Settings | None = None,
        catalog_settings: CatalogSettings | None = None,
    ) -> None:
        self.engine = engine
        self.sessions = build_session_factory(engine)
        self.settings = settings or Settings.from_environment()
        self.packs = ContentPackService(engine, catalog_settings)

    def activate(
        self,
        *,
        source_root: Path,
        source_commit: str,
        actor_id: str,
        environment: str,
    ) -> AuthoringPromptActivationResult:
        if (
            environment not in {"development", "test"}
            or not re.fullmatch(r"[0-9a-f]{40}", source_commit)
            or not 1 <= len(actor_id) <= 128
        ):
            raise ControlPlaneError("CONTROL_BOOTSTRAP_INVALID", "v07 activation input differs")
        controls = source_root / "config/control-plane"
        content = source_root / "content"
        manifest = load_knowledge_item_bootstrap_manifest(controls / "knowledge-grounded-item-v15")
        with self.sessions() as session:
            baseline = read_graph_authoring_presets(session, manifest)
        family = graph_prompt_family(baseline)
        pack = self.packs.resolve(pack_key=PACK_KEY, environment=environment)
        old = AuthoringPromptActivation(
            environment,
            pack["activation_id"],
            pack["content_pack_release_id"],
            pack["version"],
            pack["bundle_sha256"],
            _pins(baseline),
        )
        expected_version = V07_PACK_VERSION if family == "18" else PREVIOUS_PACK_VERSION
        if (old.pack_version, old.pack_sha256) != (
            expected_version,
            SVG_LABEL_LAYOUT_PACK_BUNDLES[expected_version],
        ):
            raise ControlPlaneError(
                "CONTROL_PROMPT_PACK_BASE_STALE", "active authoring pack and prompts do not match"
            )
        if family == "18":
            return AuthoringPromptActivationResult(old, False)

        pack_source = content / "packs" / PACK_KEY / V07_PACK_VERSION
        if compile_pack(pack_source).source_tree_sha256 != V07_PACK_SOURCE_SHA256:
            raise ControlPlaneError("CONTROL_PROMPT_PACK_HASH_MISMATCH", "v07 pack source differs")
        materials = publish_standard_v18_prompt_revisions(
            self.engine,
            config_directory=controls / "standard-item-v18",
            content_directory=content,
            source_commit=source_commit,
            actor_id=actor_id,
            settings=self.settings,
            expected_instruction_hashes=EXPECTED_V15_BASE_INSTRUCTION_MEMBER_SHA256S,
        )
        target = self.packs.import_source(pack_source)
        if (target.version, target.source_tree_sha256, target.bundle_sha256) != (
            V07_PACK_VERSION,
            V07_PACK_SOURCE_SHA256,
            SVG_LABEL_LAYOUT_PACK_BUNDLES[V07_PACK_VERSION],
        ):
            raise ControlPlaneError("CONTROL_PROMPT_PACK_HASH_MISMATCH", "v07 pack release differs")
        self.packs.release(target.content_pack_release_id, actor_id=actor_id)

        with transaction(self.sessions) as session:
            drafts = prepare_graph_prompt_drafts(
                session,
                manifest=manifest,
                baseline=baseline,
                materials=materials,
                actor_id=actor_id,
                created_at=datetime.now(UTC),
            )
        publisher = ControlArtifactPublisher(self.engine, self.settings)
        evaluations = tuple(
            publish_prompt_successor_evaluation(publisher, draft, source_commit=source_commit)
            for draft in drafts
        )

        with transaction(self.sessions) as session:
            if read_graph_authoring_presets(session, manifest, lock=True) != baseline:
                raise ControlPlaneError(
                    "CONTROL_PRESET_BASE_STALE", "Graph authoring preset changed"
                )
            released = []
            for before, draft, evaluation in zip(baseline, drafts, evaluations, strict=True):
                record_execution_preset_evaluation(
                    session,
                    document=evaluation.report.model_dump(mode="json"),
                    report_artifact=evaluation.artifact,
                    created_by=actor_id,
                )
                row = release_execution_preset(
                    session,
                    draft_revision_id=draft.revision_id,
                    released_by=actor_id,
                    released_at=datetime.now(UTC),
                )
                released.append(
                    GraphPromptPin(before.key, row.preset_revision_id, row.content_sha256)
                )
            after = read_graph_authoring_presets(session, manifest)
            if graph_prompt_family(after) != "18" or _pins(after) != tuple(released):
                raise ControlPlaneError("CONTROL_PRESET_POINTER_INVALID", "v07 preset pins differ")
            activation = self.packs.activate_in_session(
                session,
                target.content_pack_release_id,
                environment=environment,
                actor_id=actor_id,
                expected_activation_id=old.activation_id,
            )
            return AuthoringPromptActivationResult(
                AuthoringPromptActivation(
                    environment,
                    activation.activation_id,
                    target.content_pack_release_id,
                    target.version,
                    target.bundle_sha256,
                    tuple(released),
                ),
                True,
            )
