"""Application transactions for immutable Codex control-plane records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any, Literal, cast

from eom_identifiers import canonical_json_bytes, content_sha256, new_worker_lease_id, sha256_bytes
from eom_workflow import (
    CodexAuthHealthView,
    CodexCapabilitySnapshot,
    ControlArtifactPointer,
    ExecutionPresetRevision,
    ExecutionPresetRevisionV2,
    InstructionBundleManifest,
    ReferenceBundleManifest,
    ResolvedExecutionPlan,
    ResolvedExecutionPlanV3,
    ResolvedExecutionPlanV11,
    ResolvedExecutionPlanV12,
    ResolvedExecutionPlanV16,
    ResolvedExecutionPlanV17,
    ResolvedExecutionPlanV18,
    ResolvedExecutionPlanV19,
    ResolvedExecutionPlanV20,
    ResolvedExecutionPlanV35,
    WorkerCapacityPolicy,
    WorkerCapacityPolicyV2,
    WorkerCapacityPolicyV3,
    WorkerCapacityPolicyV4,
    WorkerCapacityPolicyV5,
    WorkerCapacityPolicyV6,
    WorkerCapacityPolicyV7,
    WorkerLeaseView,
    validate_control_contract,
)
from eom_workflow.control_plane import (
    REGISTERED_VARIATION_PRESET_KEYS,
    BundleRevisionPointer,
    ResolvedExecutionPlanV43,
    WorkerRole,
    registered_variation_preset_key,
)
from eom_workflow.item_production_settings import SETTINGS_DEFINITION_KEY, SETTINGS_ROLE_PROTOCOL
from eom_workflow.public_similarity_control import (
    ResolvedExecutionPlanV30,
    ResolvedExecutionPlanV31,
    ResolvedExecutionPlanV36,
)
from eom_workflow.shared_worker_capacity import (
    PHYSICAL_ROLES,
    SharedWorkerCapacityPolicy,
    ordinary_slot_probe_order,
)
from eom_workflow.similarity_control import ResolvedExecutionPlanV23, ResolvedExecutionPlanV24
from jsonschema import ValidationError as JsonSchemaValidationError
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from eom_orchestrator.capability_snapshot_queries import (
    current_assignment_snapshot_clause,
    latest_binding_snapshot_clause,
)
from eom_orchestrator.chat_slot_reservation import (
    WORKER_HOST_CAPACITY_LOCK_ID as WORKER_HOST_CAPACITY_LOCK_ID,
)
from eom_orchestrator.chat_slot_reservation import (
    active_reserved_chat_count,
    ordinary_slot_allowed_clause,
)
from eom_orchestrator.control_models import (
    CodexAuthAssignmentRevisionRecord,
    CodexAuthBindingRecord,
    CodexAuthHealthEventRecord,
    CodexCapabilityEntryRecord,
    CodexCapabilitySnapshotRecord,
    CodexControlCommandRecord,
    ExecutionBundleRecord,
    ExecutionBundleRevisionRecord,
    ExecutionPresetRecord,
    ExecutionPresetRevisionRecord,
    ExecutionPresetRolePolicyRecord,
    ResolvedExecutionPlanRecord,
    ResolvedExecutionPlanStepRecord,
    WorkerCapacityPolicyRecord,
    WorkerCapacityPolicyRevisionRecord,
    WorkerCapacityPoolRecord,
    WorkerCapacityPoolRoleRecord,
    WorkerCapacityPoolSlotRecord,
    WorkerLeaseEventRecord,
    WorkerLeaseRecord,
)
from eom_orchestrator.models import (
    ArtifactRecord,
    ArtifactRevisionRecord,
    Base,
    JobRecord,
    ProtocolVersionRecord,
    WorkerSlotRecord,
)

MAX_CONTROL_DOCUMENT_BYTES = 512 * 1024
HELD_LEASE_STATES = ("ACTIVE", "RECONCILING")
# One transaction-scoped host lock serializes capacity checks even while immutable policy
# revisions coexist. The hexadecimal payload reads ``EOMCAP`` and is stable across processes.
# Shared automatic-learning guards and the two authoritative current-pointer publishers use this
# transaction lock.  It preserves the pin-vs-publication boundary without granting the Catalog
# runtime UPDATE privilege on control-plane identity tables.
LEGACY_ITEM_LEARNING_CONTROL_LOCK_ID = 0x454F4D4C4541524E


class ControlPlaneError(RuntimeError):
    """Stable, sanitized failure at the execution control-plane boundary."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ResolvedPlanDependencyEvidence:
    """Exact cross-component identities resolved before plan persistence."""

    workflow_id: str
    workflow_definition_key: str
    workflow_definition_version: str
    workflow_definition_sha256: str
    workflow_role_schema_version: str
    content_pack_release_id: str
    content_pack_sha256: str
    graph_snapshot_revision_id: str | None = None
    evidence_bundle_revision_id: str | None = None


@dataclass(frozen=True)
class BundleRevisionCAS:
    """Exact immutable predecessor required to advance one bundle current pointer."""

    bundle_revision_id: str
    manifest_sha256: str
    content_sha256: str


def compute_control_document_hash(document: dict[str, Any], hash_field: str) -> str:
    """Hash a canonical control document without its self-referential digest field."""

    if hash_field not in document:
        raise ControlPlaneError("CONTROL_DOCUMENT_INVALID", "control document hash field is absent")
    body = {key: value for key, value in document.items() if key != hash_field}
    return content_sha256(body)


def compute_control_document_artifact_hash(document: dict[str, Any]) -> str:
    """Hash the canonical newline-terminated bytes committed for a control document."""

    return sha256_bytes(canonical_json_bytes(document) + b"\n")


def _validated_document(
    schema_name: str,
    document: dict[str, Any],
    model_type: type[
        InstructionBundleManifest
        | ReferenceBundleManifest
        | WorkerCapacityPolicy
        | WorkerCapacityPolicyV2
        | WorkerCapacityPolicyV3
        | WorkerCapacityPolicyV4
        | WorkerCapacityPolicyV5
        | WorkerCapacityPolicyV6
        | SharedWorkerCapacityPolicy
        | ExecutionPresetRevision
        | ExecutionPresetRevisionV2
        | ResolvedExecutionPlan
        | ResolvedExecutionPlanV3
        | ResolvedExecutionPlanV11
        | ResolvedExecutionPlanV12
        | ResolvedExecutionPlanV16
        | ResolvedExecutionPlanV17
        | ResolvedExecutionPlanV18
        | ResolvedExecutionPlanV19
        | ResolvedExecutionPlanV20
        | CodexAuthHealthView
        | CodexCapabilitySnapshot
    ],
) -> tuple[
    InstructionBundleManifest
    | ReferenceBundleManifest
    | WorkerCapacityPolicy
    | WorkerCapacityPolicyV2
    | WorkerCapacityPolicyV3
    | WorkerCapacityPolicyV4
    | WorkerCapacityPolicyV5
    | WorkerCapacityPolicyV6
    | SharedWorkerCapacityPolicy
    | ExecutionPresetRevision
    | ExecutionPresetRevisionV2
    | ResolvedExecutionPlan
    | ResolvedExecutionPlanV3
    | ResolvedExecutionPlanV11
    | ResolvedExecutionPlanV12
    | ResolvedExecutionPlanV16
    | ResolvedExecutionPlanV17
    | ResolvedExecutionPlanV18
    | ResolvedExecutionPlanV19
    | ResolvedExecutionPlanV20
    | CodexAuthHealthView
    | CodexCapabilitySnapshot,
    dict[str, Any],
]:
    try:
        validate_control_contract(schema_name, document)
        model = model_type.model_validate(document)
    except (JsonSchemaValidationError, PydanticValidationError, ValueError) as exc:
        raise ControlPlaneError(
            "CONTROL_DOCUMENT_INVALID", f"{schema_name} contract validation failed"
        ) from exc
    normalized = model.model_dump(mode="json")
    if len(canonical_json_bytes(normalized)) > MAX_CONTROL_DOCUMENT_BYTES:
        raise ControlPlaneError("CONTROL_DOCUMENT_TOO_LARGE", "control document exceeds size limit")
    return model, normalized


def _require_declared_hash(document: dict[str, Any], hash_field: str) -> None:
    if document[hash_field] != compute_control_document_hash(document, hash_field):
        raise ControlPlaneError("CONTROL_HASH_MISMATCH", "control document hash does not match")


def _safe_logical_name(value: str) -> None:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "." in path.parts or "\\" in value:
        raise ControlPlaneError("CONTROL_POINTER_UNSAFE", "artifact logical member is unsafe")


def _manifest_file_entry(
    revision: ArtifactRevisionRecord, logical_name: str
) -> dict[str, Any] | None:
    files = revision.manifest.get("files")
    if isinstance(files, list):
        matching = [
            entry
            for entry in files
            if isinstance(entry, dict) and entry.get("file_name") == logical_name
        ]
        return matching[0] if len(matching) == 1 else None
    if revision.manifest.get("file_name") == logical_name:
        return revision.manifest
    return None


def _validate_artifact_pointer(
    session: Session,
    pointer: ControlArtifactPointer,
    *,
    expected_schema_ref: str | None = None,
    expected_media_type: str | None = None,
) -> ArtifactRevisionRecord:
    _safe_logical_name(pointer.logical_name)
    artifact = session.get(ArtifactRecord, pointer.artifact_id)
    revision = session.get(ArtifactRevisionRecord, pointer.artifact_revision_id)
    if artifact is None or revision is None:
        raise ControlPlaneError("CONTROL_POINTER_MISSING", "artifact pointer target is missing")
    if not artifact.approved or not revision.approved:
        raise ControlPlaneError(
            "CONTROL_POINTER_NOT_APPROVED", "artifact pointer target is not approved"
        )
    if revision.logical_artifact_id != pointer.artifact_id:
        raise ControlPlaneError("CONTROL_POINTER_STALE", "artifact revision owner does not match")
    if revision.content_hash != pointer.sha256:
        raise ControlPlaneError("CONTROL_POINTER_HASH_MISMATCH", "artifact pointer hash differs")
    if expected_schema_ref is not None and pointer.schema_ref != expected_schema_ref:
        raise ControlPlaneError(
            "CONTROL_POINTER_SCHEMA_MISMATCH", "artifact schema is incompatible"
        )
    if expected_media_type is not None and pointer.media_type != expected_media_type:
        raise ControlPlaneError("CONTROL_POINTER_MEDIA_MISMATCH", "artifact media is incompatible")
    member = _manifest_file_entry(revision, pointer.logical_name)
    if (
        member is None
        or member.get("sha256") != pointer.sha256
        or member.get("media_type") != pointer.media_type
        or member.get("schema_ref") != pointer.schema_ref
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_MANIFEST_MISMATCH", "artifact member manifest does not match pointer"
        )
    return revision


def resolve_control_artifact_pointer(
    session: Session,
    pointer: ControlArtifactPointer,
    *,
    expected_schema_ref: str | None = None,
    expected_media_type: str | None = None,
) -> ArtifactRevisionRecord:
    """Resolve one approved immutable member pointer for an infrastructure adapter."""

    return _validate_artifact_pointer(
        session,
        pointer,
        expected_schema_ref=expected_schema_ref,
        expected_media_type=expected_media_type,
    )


def _logical_bundle(
    session: Session,
    *,
    bundle_id: str,
    bundle_kind: Literal["INSTRUCTION", "REFERENCE"],
    bundle_key: str,
    created_by: str,
) -> ExecutionBundleRecord:
    by_key = session.scalar(
        select(ExecutionBundleRecord).where(
            ExecutionBundleRecord.bundle_kind == bundle_kind,
            ExecutionBundleRecord.bundle_key == bundle_key,
        )
    )
    by_id = session.get(ExecutionBundleRecord, bundle_id)
    if by_key is not None and by_key.bundle_id != bundle_id:
        raise ControlPlaneError("CONTROL_LOGICAL_CONFLICT", "bundle key already has another ID")
    if by_id is not None and (by_id.bundle_kind != bundle_kind or by_id.bundle_key != bundle_key):
        raise ControlPlaneError("CONTROL_LOGICAL_CONFLICT", "bundle ID has another identity")
    if by_id is not None:
        return by_id
    record = ExecutionBundleRecord(
        bundle_id=bundle_id,
        bundle_kind=bundle_kind,
        bundle_key=bundle_key,
        current_revision_id=None,
        state="ACTIVE",
        created_by=created_by,
    )
    session.add(record)
    session.flush()
    return record


def record_bundle_revision(
    session: Session,
    *,
    bundle_key: str,
    manifest_artifact: ControlArtifactPointer,
    document: dict[str, Any],
    created_by: str,
) -> ExecutionBundleRevisionRecord:
    """Validate and insert one immutable Instruction or Reference Bundle Revision."""

    schema_name = (
        "instruction-bundle-manifest"
        if document.get("schema_version") == "instruction-bundle-manifest/1.0"
        else "reference-bundle-manifest"
    )
    model_type: type[InstructionBundleManifest | ReferenceBundleManifest]
    expected_ref: str
    bundle_kind: Literal["INSTRUCTION", "REFERENCE"]
    if schema_name == "instruction-bundle-manifest":
        model_type = InstructionBundleManifest
        expected_ref = "eom://schemas/workflow/instruction-bundle-manifest/1.0"
        bundle_kind = "INSTRUCTION"
    else:
        model_type = ReferenceBundleManifest
        expected_ref = "eom://schemas/workflow/reference-bundle-manifest/1.0"
        bundle_kind = "REFERENCE"
    model, normalized = _validated_document(schema_name, document, model_type)
    if not isinstance(model, (InstructionBundleManifest, ReferenceBundleManifest)):
        raise AssertionError("validated bundle model has the wrong type")
    _require_declared_hash(normalized, "content_sha256")
    _validate_artifact_pointer(
        session,
        manifest_artifact,
        expected_schema_ref=expected_ref,
        expected_media_type="application/json",
    )
    components = model.components if isinstance(model, InstructionBundleManifest) else model.entries
    for component in components:
        _validate_artifact_pointer(session, component.artifact)

    logical = _logical_bundle(
        session,
        bundle_id=model.bundle_id,
        bundle_kind=bundle_kind,
        bundle_key=bundle_key,
        created_by=created_by,
    )
    existing = session.get(ExecutionBundleRevisionRecord, model.bundle_revision_id)
    if existing is not None:
        if (
            existing.bundle_id != model.bundle_id
            or existing.bundle_kind != bundle_kind
            or existing.revision_number != model.revision_number
            or existing.state != model.state
            or existing.manifest_artifact_id != manifest_artifact.artifact_id
            or existing.manifest_artifact_revision_id != manifest_artifact.artifact_revision_id
            or existing.manifest_sha256 != manifest_artifact.sha256
            or existing.content_sha256 != model.content_sha256
            or existing.canonical_document != normalized
        ):
            raise ControlPlaneError(
                "CONTROL_REVISION_CONFLICT", "bundle revision ID has different immutable content"
            )
        return existing
    same_number = session.scalar(
        select(ExecutionBundleRevisionRecord).where(
            ExecutionBundleRevisionRecord.bundle_id == model.bundle_id,
            ExecutionBundleRevisionRecord.revision_number == model.revision_number,
        )
    )
    if same_number is not None:
        raise ControlPlaneError(
            "CONTROL_REVISION_CONFLICT", "bundle revision number is already occupied"
        )
    record = ExecutionBundleRevisionRecord(
        bundle_revision_id=model.bundle_revision_id,
        bundle_id=logical.bundle_id,
        bundle_kind=bundle_kind,
        revision_number=model.revision_number,
        schema_version=model.schema_version,
        state=model.state,
        manifest_artifact_id=manifest_artifact.artifact_id,
        manifest_artifact_revision_id=manifest_artifact.artifact_revision_id,
        manifest_sha256=manifest_artifact.sha256,
        content_sha256=model.content_sha256,
        canonical_document=normalized,
        created_by=created_by,
    )
    session.add(record)
    session.flush()
    return record


def publish_bundle_revision(
    session: Session, *, bundle_id: str, bundle_revision_id: str
) -> ExecutionBundleRevisionRecord:
    logical = session.execute(
        select(ExecutionBundleRecord)
        .where(ExecutionBundleRecord.bundle_id == bundle_id)
        .with_for_update()
    ).scalar_one_or_none()
    revision = session.get(ExecutionBundleRevisionRecord, bundle_revision_id)
    if logical is None or revision is None or revision.bundle_id != bundle_id:
        raise ControlPlaneError("CONTROL_POINTER_MISSING", "bundle revision is missing")
    if revision.state != "RELEASED":
        raise ControlPlaneError("CONTROL_REVISION_NOT_RELEASED", "bundle revision is not released")
    if logical.current_revision_id == bundle_revision_id:
        return revision
    if logical.current_revision_id is not None:
        current = session.get(ExecutionBundleRevisionRecord, logical.current_revision_id)
        if current is None or current.revision_number >= revision.revision_number:
            raise ControlPlaneError(
                "CONTROL_CURRENT_REVISION_STALE", "bundle publication cannot move backward"
            )
    logical.current_revision_id = bundle_revision_id
    session.flush()
    return revision


def publish_bundle_revision_successor(
    session: Session,
    *,
    bundle_id: str,
    bundle_revision_id: str,
    predecessor: BundleRevisionCAS,
) -> ExecutionBundleRevisionRecord:
    """Publish one adjacent successor only when the exact predecessor is current.

    Exact replay is allowed when the requested successor is already current. Any
    unrelated current revision, dangling pointer, hash drift, or skipped revision
    fails without moving the logical pointer.
    """

    logical = session.execute(
        select(ExecutionBundleRecord)
        .where(ExecutionBundleRecord.bundle_id == bundle_id)
        .with_for_update()
    ).scalar_one_or_none()
    target = session.get(ExecutionBundleRevisionRecord, bundle_revision_id)
    prior = session.get(
        ExecutionBundleRevisionRecord,
        predecessor.bundle_revision_id,
    )
    if logical is None or logical.state != "ACTIVE":
        raise ControlPlaneError("CONTROL_POINTER_MISSING", "bundle is unavailable")
    if (
        target is None
        or target.bundle_id != bundle_id
        or target.state != "RELEASED"
        or prior is None
        or prior.bundle_id != bundle_id
        or prior.state != "RELEASED"
    ):
        raise ControlPlaneError("CONTROL_POINTER_MISSING", "bundle revision is missing")
    if (
        prior.manifest_sha256 != predecessor.manifest_sha256
        or prior.content_sha256 != predecessor.content_sha256
    ):
        raise ControlPlaneError(
            "CONTROL_POINTER_HASH_MISMATCH",
            "bundle predecessor hash differs",
        )
    if target.revision_number != prior.revision_number + 1:
        raise ControlPlaneError(
            "CONTROL_CURRENT_REVISION_STALE",
            "bundle successor is not adjacent to its predecessor",
        )
    if logical.current_revision_id == target.bundle_revision_id:
        return target
    if logical.current_revision_id != prior.bundle_revision_id:
        raise ControlPlaneError(
            "CONTROL_CURRENT_REVISION_STALE",
            "bundle current revision differs from the pinned predecessor",
        )
    logical.current_revision_id = target.bundle_revision_id
    session.flush()
    return target


def record_capacity_policy_revision(
    session: Session,
    *,
    policy_key: str,
    document: dict[str, Any],
    created_by: str,
) -> WorkerCapacityPolicyRevisionRecord:
    schema_version = document.get("schema_version")
    if schema_version == "worker-capacity-policy/1.0":
        model, normalized = _validated_document(
            "worker-capacity-policy", document, WorkerCapacityPolicy
        )
    elif schema_version == "worker-capacity-policy/1.1":
        model, normalized = _validated_document(
            "worker-capacity-policy-v2", document, WorkerCapacityPolicyV2
        )
    elif schema_version == "worker-capacity-policy/1.2":
        model, normalized = _validated_document(
            "worker-capacity-policy-v3", document, WorkerCapacityPolicyV3
        )
    elif schema_version == "worker-capacity-policy/1.3":
        model, normalized = _validated_document(
            "worker-capacity-policy-v4", document, WorkerCapacityPolicyV4
        )
    elif schema_version == "worker-capacity-policy/1.4":
        model, normalized = _validated_document(
            "worker-capacity-policy-v5", document, WorkerCapacityPolicyV5
        )
    elif schema_version == "worker-capacity-policy/1.5":
        model, normalized = _validated_document(
            "worker-capacity-policy-v6", document, WorkerCapacityPolicyV6
        )
    elif schema_version == "worker-capacity-policy/1.6":
        model, normalized = _validated_document(
            "worker-capacity-policy-v7", document, WorkerCapacityPolicyV7
        )
    elif schema_version == "worker-capacity-policy/1.7":
        model, normalized = _validated_document(
            "worker-capacity-policy-v8", document, SharedWorkerCapacityPolicy
        )
    else:
        raise ControlPlaneError(
            "CONTROL_DOCUMENT_INVALID", "worker capacity schema version is unsupported"
        )
    if not isinstance(
        model,
        (
            WorkerCapacityPolicy,
            WorkerCapacityPolicyV2,
            WorkerCapacityPolicyV3,
            WorkerCapacityPolicyV4,
            WorkerCapacityPolicyV5,
            WorkerCapacityPolicyV6,
            SharedWorkerCapacityPolicy,
        ),
    ):
        raise AssertionError("validated capacity model has the wrong type")
    _require_declared_hash(normalized, "content_sha256")
    logical_by_key = session.scalar(
        select(WorkerCapacityPolicyRecord).where(
            WorkerCapacityPolicyRecord.policy_key == policy_key
        )
    )
    logical = session.get(WorkerCapacityPolicyRecord, model.capacity_policy_id)
    if logical_by_key is not None and logical_by_key.capacity_policy_id != model.capacity_policy_id:
        raise ControlPlaneError("CONTROL_LOGICAL_CONFLICT", "capacity key has another ID")
    if logical is not None and logical.policy_key != policy_key:
        raise ControlPlaneError("CONTROL_LOGICAL_CONFLICT", "capacity ID has another key")
    if logical is None:
        logical = WorkerCapacityPolicyRecord(
            capacity_policy_id=model.capacity_policy_id,
            policy_key=policy_key,
            current_revision_id=None,
            state="ACTIVE",
            created_by=created_by,
        )
        session.add(logical)
        session.flush()

    existing = session.get(WorkerCapacityPolicyRevisionRecord, model.capacity_policy_revision_id)
    if existing is not None:
        if (
            existing.canonical_document != normalized
            or existing.content_sha256 != model.content_sha256
        ):
            raise ControlPlaneError(
                "CONTROL_REVISION_CONFLICT", "capacity revision has different immutable content"
            )
        return existing
    same_number = session.scalar(
        select(WorkerCapacityPolicyRevisionRecord).where(
            WorkerCapacityPolicyRevisionRecord.capacity_policy_id == model.capacity_policy_id,
            WorkerCapacityPolicyRevisionRecord.revision_number == model.revision_number,
        )
    )
    if same_number is not None:
        raise ControlPlaneError(
            "CONTROL_REVISION_CONFLICT", "capacity revision number is already occupied"
        )

    configured_slots: dict[str, WorkerSlotRecord] = {}
    for pool in model.pools:
        for slot_key in pool.slot_keys:
            slot_id = slot_key.removeprefix("slot")
            slot = session.get(WorkerSlotRecord, slot_id)
            if slot is None:
                raise ControlPlaneError(
                    "CONTROL_CAPACITY_SLOT_MISSING", "capacity policy references an unknown slot"
                )
            configured_slots[slot_id] = slot
        actual_roles: set[str] = set()
        for key in pool.slot_keys:
            native_role = configured_slots[key.removeprefix("slot")].role
            if isinstance(model, SharedWorkerCapacityPolicy):
                try:
                    actual_roles.update(
                        model.execution_roles_for_slot(
                            pool_key=pool.pool_key, slot_key=key, native_role=native_role
                        )
                    )
                except ValueError as exc:
                    raise ControlPlaneError(
                        "CONTROL_CAPACITY_ROLE_MISMATCH", "shared slot identity differs"
                    ) from exc
                continue
            if isinstance(model, (WorkerCapacityPolicyV5, WorkerCapacityPolicyV6)):
                try:
                    native_role = model.execution_role_for_slot(
                        pool_key=pool.pool_key, slot_key=key, native_role=native_role
                    )
                except ValueError as exc:
                    raise ControlPlaneError(
                        "CONTROL_CAPACITY_ROLE_MISMATCH", "delegated native slot role differs"
                    ) from exc
            actual_roles.add(native_role)
        if not actual_roles.issubset(set(pool.roles)) or not set(pool.roles).issubset(actual_roles):
            raise ControlPlaneError(
                "CONTROL_CAPACITY_ROLE_MISMATCH", "capacity pool roles do not match fixed slots"
            )
    if len(configured_slots) > model.max_configured_slots:
        raise ControlPlaneError(
            "CONTROL_CAPACITY_LIMIT_INVALID", "capacity policy exceeds configured slot limit"
        )

    record = WorkerCapacityPolicyRevisionRecord(
        capacity_policy_revision_id=model.capacity_policy_revision_id,
        capacity_policy_id=model.capacity_policy_id,
        revision_number=model.revision_number,
        schema_version=model.schema_version,
        state=model.state,
        max_configured_slots=model.max_configured_slots,
        max_active_codex=model.max_active_codex,
        max_active_per_slot=model.max_active_per_slot,
        max_active_gpu=model.max_active_gpu,
        max_active_knowledge_analysis=model.max_active_knowledge_analysis,
        content_sha256=model.content_sha256,
        canonical_document=normalized,
        created_by=created_by,
    )
    session.add(record)
    session.flush()
    for pool in model.pools:
        session.add(
            WorkerCapacityPoolRecord(
                capacity_policy_revision_id=model.capacity_policy_revision_id,
                pool_key=pool.pool_key,
                max_active=pool.max_active,
            )
        )
        for role in pool.roles:
            session.add(
                WorkerCapacityPoolRoleRecord(
                    capacity_policy_revision_id=model.capacity_policy_revision_id,
                    pool_key=pool.pool_key,
                    role=role,
                )
            )
        for slot_key in pool.slot_keys:
            session.add(
                WorkerCapacityPoolSlotRecord(
                    capacity_policy_revision_id=model.capacity_policy_revision_id,
                    pool_key=pool.pool_key,
                    slot_id=slot_key.removeprefix("slot"),
                )
            )
    session.flush()
    return record


def publish_capacity_policy_revision(
    session: Session, *, capacity_policy_id: str, capacity_policy_revision_id: str
) -> WorkerCapacityPolicyRevisionRecord:
    session.execute(select(func.pg_advisory_xact_lock(LEGACY_ITEM_LEARNING_CONTROL_LOCK_ID)))
    logical = session.execute(
        select(WorkerCapacityPolicyRecord)
        .where(WorkerCapacityPolicyRecord.capacity_policy_id == capacity_policy_id)
        .with_for_update()
    ).scalar_one_or_none()
    revision = session.get(WorkerCapacityPolicyRevisionRecord, capacity_policy_revision_id)
    if logical is None or revision is None or revision.capacity_policy_id != capacity_policy_id:
        raise ControlPlaneError("CONTROL_POINTER_MISSING", "capacity policy revision is missing")
    if revision.state != "RELEASED":
        raise ControlPlaneError("CONTROL_REVISION_NOT_RELEASED", "capacity policy is not released")
    if logical.current_revision_id == capacity_policy_revision_id:
        return revision
    if logical.current_revision_id is not None:
        current = session.get(WorkerCapacityPolicyRevisionRecord, logical.current_revision_id)
        if current is None or current.revision_number >= revision.revision_number:
            raise ControlPlaneError(
                "CONTROL_CURRENT_REVISION_STALE", "capacity publication cannot move backward"
            )
    logical.current_revision_id = capacity_policy_revision_id
    session.flush()
    return revision


def _validate_bundle_pointer(
    session: Session,
    pointer: Any,
    *,
    expected_kind: Literal["INSTRUCTION", "REFERENCE"],
) -> ExecutionBundleRevisionRecord:
    record = session.get(ExecutionBundleRevisionRecord, pointer.bundle_revision_id)
    if (
        record is None
        or record.bundle_id != pointer.bundle_id
        or record.bundle_kind != expected_kind
        or record.state != "RELEASED"
        or record.manifest_artifact_id != pointer.manifest_artifact.artifact_id
        or record.manifest_artifact_revision_id != pointer.manifest_artifact.artifact_revision_id
        or record.manifest_sha256 != pointer.manifest_sha256
        or record.manifest_sha256 != pointer.manifest_artifact.sha256
    ):
        raise ControlPlaneError(
            "CONTROL_BUNDLE_POINTER_INVALID", "preset or plan bundle pointer is stale"
        )
    _validate_artifact_pointer(session, pointer.manifest_artifact)
    return record


def resolve_released_instruction_bundle(
    session: Session, pointer: BundleRevisionPointer
) -> InstructionBundleManifest:
    """Resolve released control metadata; actual member bytes remain a staging check.

    This does not authorize a worker or an Item source. Both comparison-plan
    resolution and protected materialization use this exact immutable control
    boundary, without following a mutable bundle current pointer.
    """

    try:
        checked = BundleRevisionPointer.model_validate(pointer.model_dump(mode="json"))
    except ValueError as exc:
        raise ControlPlaneError(
            "CONTROL_BUNDLE_POINTER_INVALID", "instruction bundle pointer is invalid"
        ) from exc
    if checked.manifest_artifact.schema_ref != (
        "eom://schemas/workflow/instruction-bundle-manifest/1.0"
    ):
        raise ControlPlaneError("CONTROL_POINTER_SCHEMA_MISMATCH", "instruction schema differs")
    if checked.manifest_artifact.media_type != "application/json":
        raise ControlPlaneError("CONTROL_POINTER_MEDIA_MISMATCH", "instruction media differs")
    record = _validate_bundle_pointer(session, checked, expected_kind="INSTRUCTION")
    try:
        validate_control_contract("instruction-bundle-manifest", record.canonical_document)
        manifest = InstructionBundleManifest.model_validate(record.canonical_document)
    except (ValueError, JsonSchemaValidationError) as exc:
        raise ControlPlaneError(
            "CONTROL_INSTRUCTION_DOCUMENT_INVALID", "instruction bundle document is invalid"
        ) from exc
    if (
        manifest.bundle_id != checked.bundle_id
        or manifest.bundle_revision_id != checked.bundle_revision_id
        or manifest.bundle_revision_id != record.bundle_revision_id
        or manifest.revision_number != record.revision_number
        or manifest.schema_version != record.schema_version
        or manifest.state != "RELEASED"
        or manifest.content_sha256 != record.content_sha256
        or manifest.content_sha256
        != compute_control_document_hash(record.canonical_document, "content_sha256")
    ):
        raise ControlPlaneError(
            "CONTROL_INSTRUCTION_HASH_MISMATCH", "instruction bundle identity or hash differs"
        )
    return manifest


def record_execution_preset_revision(
    session: Session,
    *,
    preset_key: str,
    document: dict[str, Any],
    created_by: str,
) -> ExecutionPresetRevisionRecord:
    schema_version = document.get("schema_version")
    if schema_version == "execution-preset-revision/1.0":
        schema_name = "execution-preset-revision"
        model_type: type[ExecutionPresetRevision | ExecutionPresetRevisionV2] = (
            ExecutionPresetRevision
        )
    elif schema_version == "execution-preset-revision/2.0":
        schema_name = "execution-preset-revision-v2"
        model_type = ExecutionPresetRevisionV2
    else:
        raise ControlPlaneError(
            "CONTROL_DOCUMENT_INVALID", "execution preset schema version is unsupported"
        )
    model, normalized = _validated_document(schema_name, document, model_type)
    if not isinstance(model, (ExecutionPresetRevision, ExecutionPresetRevisionV2)):
        raise AssertionError("validated preset model has the wrong type")
    _require_declared_hash(normalized, "content_sha256")
    capacity = session.get(WorkerCapacityPolicyRevisionRecord, model.capacity_policy_revision_id)
    if capacity is None or capacity.state != "RELEASED":
        raise ControlPlaneError(
            "CONTROL_CAPACITY_POINTER_INVALID", "preset capacity policy is not released"
        )
    pools = {
        pool.pool_key
        for pool in session.scalars(
            select(WorkerCapacityPoolRecord).where(
                WorkerCapacityPoolRecord.capacity_policy_revision_id
                == model.capacity_policy_revision_id
            )
        )
    }
    pool_roles = {
        (row.pool_key, row.role)
        for row in session.scalars(
            select(WorkerCapacityPoolRoleRecord).where(
                WorkerCapacityPoolRoleRecord.capacity_policy_revision_id
                == model.capacity_policy_revision_id
            )
        )
    }
    for policy in model.role_policies:
        _validate_bundle_pointer(session, policy.instruction_bundle, expected_kind="INSTRUCTION")
        if policy.reference_bundle is not None:
            _validate_bundle_pointer(session, policy.reference_bundle, expected_kind="REFERENCE")
        if (
            policy.worker_pool_key not in pools
            or (
                policy.worker_pool_key,
                policy.role,
            )
            not in pool_roles
        ):
            raise ControlPlaneError(
                "CONTROL_PRESET_POOL_INVALID", "preset role is not admitted by its worker pool"
            )
    for version in model.compatible_workflow_protocols:
        if session.get(ProtocolVersionRecord, version) is None:
            raise ControlPlaneError(
                "CONTROL_PROTOCOL_POINTER_MISSING", "preset workflow protocol is not registered"
            )

    by_key = session.scalar(
        select(ExecutionPresetRecord).where(ExecutionPresetRecord.preset_key == preset_key)
    )
    logical = session.get(ExecutionPresetRecord, model.preset_id)
    if by_key is not None and by_key.preset_id != model.preset_id:
        raise ControlPlaneError("CONTROL_LOGICAL_CONFLICT", "preset key has another ID")
    if logical is not None and logical.preset_key != preset_key:
        raise ControlPlaneError("CONTROL_LOGICAL_CONFLICT", "preset ID has another key")
    if logical is None:
        logical = ExecutionPresetRecord(
            preset_id=model.preset_id,
            preset_key=preset_key,
            current_revision_id=None,
            state="ACTIVE",
            created_by=created_by,
        )
        session.add(logical)
        session.flush()
    existing = session.get(ExecutionPresetRevisionRecord, model.preset_revision_id)
    if existing is not None:
        if (
            existing.canonical_document != normalized
            or existing.content_sha256 != model.content_sha256
        ):
            raise ControlPlaneError(
                "CONTROL_REVISION_CONFLICT", "preset revision has different immutable content"
            )
        return existing
    same_number = session.scalar(
        select(ExecutionPresetRevisionRecord).where(
            ExecutionPresetRevisionRecord.preset_id == model.preset_id,
            ExecutionPresetRevisionRecord.revision_number == model.revision_number,
        )
    )
    if same_number is not None:
        raise ControlPlaneError(
            "CONTROL_REVISION_CONFLICT", "preset revision number is already occupied"
        )
    record = ExecutionPresetRevisionRecord(
        preset_revision_id=model.preset_revision_id,
        preset_id=model.preset_id,
        revision_number=model.revision_number,
        schema_version=model.schema_version,
        state=model.state,
        display_name=model.display_name,
        description=model.description,
        capacity_policy_revision_id=model.capacity_policy_revision_id,
        general_knowledge_policy=model.general_knowledge_policy,
        compatible_workflow_protocols=list(model.compatible_workflow_protocols),
        content_sha256=model.content_sha256,
        canonical_document=normalized,
        created_by=created_by,
    )
    session.add(record)
    session.flush()
    for policy in model.role_policies:
        session.add(
            ExecutionPresetRolePolicyRecord(
                preset_revision_id=model.preset_revision_id,
                role=policy.role,
                model_candidates=[
                    candidate.model_dump(mode="json") for candidate in policy.model_candidates
                ],
                instruction_bundle_revision_id=policy.instruction_bundle.bundle_revision_id,
                reference_bundle_revision_id=(
                    policy.reference_bundle.bundle_revision_id
                    if policy.reference_bundle is not None
                    else None
                ),
                worker_pool_key=policy.worker_pool_key,
                timeout_seconds=policy.timeout_seconds,
                sandbox=policy.sandbox,
                network=policy.network,
            )
        )
    session.flush()
    return record


def publish_execution_preset_revision(
    session: Session, *, preset_id: str, preset_revision_id: str
) -> ExecutionPresetRevisionRecord:
    session.execute(select(func.pg_advisory_xact_lock(LEGACY_ITEM_LEARNING_CONTROL_LOCK_ID)))
    logical = session.execute(
        select(ExecutionPresetRecord)
        .where(ExecutionPresetRecord.preset_id == preset_id)
        .with_for_update()
    ).scalar_one_or_none()
    revision = session.get(ExecutionPresetRevisionRecord, preset_revision_id)
    if logical is None or revision is None or revision.preset_id != preset_id:
        raise ControlPlaneError("CONTROL_POINTER_MISSING", "preset revision is missing")
    if revision.state != "RELEASED":
        raise ControlPlaneError("CONTROL_REVISION_NOT_RELEASED", "preset revision is not released")
    if logical.current_revision_id == preset_revision_id:
        return revision
    if logical.current_revision_id is not None:
        current = session.get(ExecutionPresetRevisionRecord, logical.current_revision_id)
        if current is None or current.revision_number >= revision.revision_number:
            raise ControlPlaneError(
                "CONTROL_CURRENT_REVISION_STALE", "preset publication cannot move backward"
            )
    logical.current_revision_id = preset_revision_id
    session.flush()
    return revision


def record_resolved_execution_plan(
    session: Session,
    *,
    document: dict[str, Any],
    dependencies: ResolvedPlanDependencyEvidence,
) -> ResolvedExecutionPlanRecord:
    schema_version = document.get("schema_version")
    successor = schema_version in {
        "resolved-execution-plan/18.0",
        "resolved-execution-plan/20.0",
    }
    model_type = (
        ResolvedExecutionPlanV20
        if schema_version == "resolved-execution-plan/20.0"
        else ResolvedExecutionPlanV18
        if successor
        else ResolvedExecutionPlan
    )
    schema_name = (
        "resolved-execution-plan-v20"
        if schema_version == "resolved-execution-plan/20.0"
        else "resolved-execution-plan-v18"
        if successor
        else "resolved-execution-plan"
    )
    model, normalized = _validated_document(schema_name, document, model_type)
    if not isinstance(model, ResolvedExecutionPlan):
        raise AssertionError("validated execution plan has the wrong type")
    _require_declared_hash(normalized, "plan_sha256")
    if (
        dependencies.workflow_id != model.workflow_id
        or dependencies.workflow_definition_key != model.workflow_definition_key
        or dependencies.workflow_definition_version != model.workflow_definition_version
        or dependencies.workflow_definition_sha256 != model.workflow_definition_sha256
        or dependencies.content_pack_release_id != model.content_pack_release_id
        or dependencies.content_pack_sha256 != model.content_pack_sha256
        or dependencies.graph_snapshot_revision_id != model.graph_snapshot_revision_id
        or dependencies.evidence_bundle_revision_id != model.evidence_bundle_revision_id
    ):
        raise ControlPlaneError(
            "CONTROL_PLAN_DEPENDENCY_MISMATCH", "resolved plan dependencies changed"
        )
    preset = session.get(ExecutionPresetRevisionRecord, model.preset_revision_id)
    policy_protocol = dependencies.workflow_role_schema_version
    if model.workflow_definition_key == SETTINGS_DEFINITION_KEY:
        # This plan borrows only the released ordinary authoring role's model, bundle and
        # shared pool. Its settings wire protocol is separately pinned by its definition.
        logical = session.get(ExecutionPresetRecord, model.preset_id)
        if (
            policy_protocol != SETTINGS_ROLE_PROTOCOL
            or model.workflow_definition_version != "1.0.0"
            or model.graph_snapshot_revision_id is not None
            or model.evidence_bundle_revision_id is not None
            or len(model.steps) != 1
            or model.steps[0].step_key != "prepare"
            or model.steps[0].role != WorkerRole.AUTHORING
            or model.steps[0].general_knowledge_mode != "DENIED"
            or preset is None
            or preset.schema_version != "execution-preset-revision/2.0"
            or logical is None
            or logical.state != "ACTIVE"
            or logical.preset_key
            not in (REGISTERED_VARIATION_PRESET_KEYS | {"knowledge-grounded-item"})
        ):
            raise ControlPlaneError(
                "CONTROL_PRESET_POLICY_INVALID", "settings plan differs from its ordinary role"
            )
        policy_protocol = "workflow-role/1.24.0"
    if (
        preset is None
        or preset.preset_id != model.preset_id
        or preset.state != "RELEASED"
        or preset.content_sha256 != model.preset_sha256
        or preset.capacity_policy_revision_id != model.capacity_policy_revision_id
        or policy_protocol not in preset.compatible_workflow_protocols
    ):
        raise ControlPlaneError("CONTROL_PRESET_POINTER_INVALID", "resolved preset is stale")
    role_policies = {
        row.role: row
        for row in session.scalars(
            select(ExecutionPresetRolePolicyRecord).where(
                ExecutionPresetRolePolicyRecord.preset_revision_id == model.preset_revision_id
            )
        )
    }
    for step in model.steps:
        policy = role_policies.get(step.role)
        candidates = [] if policy is None else policy.model_candidates
        if (
            policy is None
            or {"model": step.model, "reasoning_effort": step.reasoning_effort} not in candidates
            or policy.instruction_bundle_revision_id != step.instruction_bundle.bundle_revision_id
            or policy.reference_bundle_revision_id
            != (
                step.reference_bundle.bundle_revision_id
                if step.reference_bundle is not None
                else None
            )
            or policy.worker_pool_key != step.worker_pool_key
            or policy.timeout_seconds != step.timeout_seconds
            or policy.sandbox != step.sandbox
            or policy.network != step.network
            or (
                preset.general_knowledge_policy == "DENY"
                and step.general_knowledge_mode != "DENIED"
            )
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_POLICY_MISMATCH", "resolved plan step differs from preset"
            )
        escalation = getattr(step, "escalation_candidate", None)
        if isinstance(model, (ResolvedExecutionPlanV12, ResolvedExecutionPlanV18)):
            expected = (
                candidates[1] if step.role == WorkerRole.REVIEW and len(candidates) == 2 else None
            )
            if (escalation is None) != (expected is None) or (
                escalation is not None and escalation.model_dump(mode="json") != expected
            ):
                raise ControlPlaneError(
                    "CONTROL_PLAN_POLICY_MISMATCH",
                    "resolved plan escalation candidate differs from preset",
                )
        _validate_bundle_pointer(session, step.instruction_bundle, expected_kind="INSTRUCTION")
        if step.reference_bundle is not None:
            _validate_bundle_pointer(session, step.reference_bundle, expected_kind="REFERENCE")

    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == model.workflow_id
        )
    )
    if existing is not None:
        if existing.plan_sha256 != model.plan_sha256 or existing.canonical_document != normalized:
            raise ControlPlaneError(
                "CONTROL_PLAN_CONFLICT", "workflow already has a different execution plan"
            )
        return existing
    if session.get(ResolvedExecutionPlanRecord, model.plan_id) is not None:
        raise ControlPlaneError("CONTROL_PLAN_CONFLICT", "execution plan ID is already used")
    record = ResolvedExecutionPlanRecord(
        plan_id=model.plan_id,
        workflow_id=model.workflow_id,
        preset_id=model.preset_id,
        preset_revision_id=model.preset_revision_id,
        capacity_policy_revision_id=model.capacity_policy_revision_id,
        graph_snapshot_revision_id=model.graph_snapshot_revision_id,
        evidence_bundle_revision_id=model.evidence_bundle_revision_id,
        plan_sha256=model.plan_sha256,
        resolver_version=model.resolver_version,
        canonical_document=normalized,
        resolved_at=model.resolved_at,
    )
    session.add(record)
    session.flush()
    for step in model.steps:
        session.add(
            ResolvedExecutionPlanStepRecord(
                plan_id=model.plan_id,
                step_key=step.step_key,
                role=step.role,
                model=step.model,
                reasoning_effort=step.reasoning_effort,
                instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
                reference_bundle_revision_id=(
                    step.reference_bundle.bundle_revision_id
                    if step.reference_bundle is not None
                    else None
                ),
                worker_pool_key=step.worker_pool_key,
                timeout_seconds=step.timeout_seconds,
                sandbox=step.sandbox,
                network=step.network,
                general_knowledge_mode=step.general_knowledge_mode,
            )
        )
    session.flush()
    return record


def record_knowledge_backed_execution_plan(
    session: Session,
    *,
    document: dict[str, Any],
    dependencies: ResolvedPlanDependencyEvidence,
) -> ResolvedExecutionPlanRecord:
    """Persist one knowledge-backed plan after validating exact immutable pointers."""

    schema_version = document.get("schema_version")
    schema_name = {
        "resolved-execution-plan/11.0": "resolved-execution-plan-v11",
        "resolved-execution-plan/12.0": "resolved-execution-plan-v12",
        "resolved-execution-plan/16.0": "resolved-execution-plan-v16",
        "resolved-execution-plan/17.0": "resolved-execution-plan-v17",
        "resolved-execution-plan/19.0": "resolved-execution-plan-v19",
        "resolved-execution-plan/23.0": "resolved-execution-plan-v23",
        "resolved-execution-plan/24.0": "resolved-execution-plan-v24",
        "resolved-execution-plan/30.0": "resolved-execution-plan-v30",
        "resolved-execution-plan/31.0": "resolved-execution-plan-v31",
        "resolved-execution-plan/35.0": "resolved-execution-plan-v35",
        "resolved-execution-plan/36.0": "resolved-execution-plan-v36",
        "resolved-execution-plan/43.0": "resolved-execution-plan-v43",
    }.get(str(schema_version), "resolved-execution-plan-v3")
    model_type: type[
        ResolvedExecutionPlanV3
        | ResolvedExecutionPlanV11
        | ResolvedExecutionPlanV12
        | ResolvedExecutionPlanV16
        | ResolvedExecutionPlanV17
        | ResolvedExecutionPlanV19
    ]
    if schema_version == "resolved-execution-plan/11.0":
        model_type = ResolvedExecutionPlanV11
    elif schema_version == "resolved-execution-plan/12.0":
        model_type = ResolvedExecutionPlanV12
    elif schema_version == "resolved-execution-plan/16.0":
        model_type = ResolvedExecutionPlanV16
    elif schema_version == "resolved-execution-plan/17.0":
        model_type = ResolvedExecutionPlanV17
    elif schema_version == "resolved-execution-plan/19.0":
        model_type = ResolvedExecutionPlanV19
    elif schema_version == "resolved-execution-plan/23.0":
        model_type = ResolvedExecutionPlanV23
    elif schema_version == "resolved-execution-plan/24.0":
        model_type = ResolvedExecutionPlanV24
    elif schema_version == "resolved-execution-plan/30.0":
        model_type = ResolvedExecutionPlanV30
    elif schema_version == "resolved-execution-plan/31.0":
        model_type = ResolvedExecutionPlanV31
    elif schema_version == "resolved-execution-plan/35.0":
        model_type = ResolvedExecutionPlanV35
    elif schema_version == "resolved-execution-plan/36.0":
        model_type = ResolvedExecutionPlanV36
    elif schema_version == "resolved-execution-plan/43.0":
        model_type = ResolvedExecutionPlanV43
    else:
        model_type = ResolvedExecutionPlanV3
    model, normalized = _validated_document(schema_name, document, model_type)
    if not isinstance(model, ResolvedExecutionPlanV3):
        raise AssertionError("validated knowledge-backed plan has the wrong type")
    _require_declared_hash(normalized, "plan_sha256")
    if (
        dependencies.workflow_id != model.workflow_id
        or dependencies.workflow_definition_key != model.workflow_definition_key
        or dependencies.workflow_definition_version != model.workflow_definition_version
        or dependencies.workflow_definition_sha256 != model.workflow_definition_sha256
        or dependencies.content_pack_release_id != model.content_pack_release_id
        or dependencies.content_pack_sha256 != model.content_pack_sha256
        or dependencies.graph_snapshot_revision_id
        != model.graph_snapshot.graph_snapshot_revision_id
        or dependencies.evidence_bundle_revision_id != model.evidence_bundle_revision_id
    ):
        raise ControlPlaneError(
            "CONTROL_PLAN_DEPENDENCY_MISMATCH", "knowledge-backed plan dependencies changed"
        )
    preset_record = session.get(ExecutionPresetRevisionRecord, model.preset_revision_id)
    if (
        preset_record is None
        or preset_record.preset_id != model.preset_id
        or preset_record.state != "RELEASED"
        or preset_record.content_sha256 != model.preset_sha256
        or preset_record.capacity_policy_revision_id != model.capacity_policy_revision_id
        or dependencies.workflow_role_schema_version
        not in preset_record.compatible_workflow_protocols
    ):
        raise ControlPlaneError("CONTROL_PRESET_POINTER_INVALID", "resolved preset is stale")
    try:
        preset = ExecutionPresetRevisionV2.model_validate(preset_record.canonical_document)
    except PydanticValidationError as exc:
        raise ControlPlaneError(
            "CONTROL_PRESET_POLICY_INVALID", "knowledge-backed plan requires a V2 preset"
        ) from exc
    if isinstance(model, ResolvedExecutionPlanV43):
        logical_preset = session.get(ExecutionPresetRecord, preset_record.preset_id)
        if logical_preset is None or logical_preset.preset_key != registered_variation_preset_key(
            model.registered_variation.level
        ):
            raise ControlPlaneError(
                "CONTROL_VARIATION_PRESET_MISMATCH", "variation level differs from its preset"
            )
    if (
        preset.retrieval_policy.access_policy_revision_id != model.access_policy_revision_id
        or preset.retrieval_policy.access_policy_sha256 != model.access_policy_sha256
        or model.retrieval_requirement.corpus_key not in preset.retrieval_policy.allowed_corpus_keys
        or model.retrieval_requirement.query_kind not in preset.retrieval_policy.allowed_query_kinds
        or not set(model.retrieval_requirement.source_classes).issubset(
            preset.retrieval_policy.allowed_source_classes
        )
    ):
        raise ControlPlaneError(
            "CONTROL_PLAN_POLICY_MISMATCH", "retrieval evidence differs from preset policy"
        )
    policies = {policy.role: policy for policy in preset.role_policies}
    for step in model.steps:
        policy = policies.get(step.role)
        if (
            policy is None
            or {"model": step.model, "reasoning_effort": step.reasoning_effort}
            not in [candidate.model_dump(mode="json") for candidate in policy.model_candidates]
            or policy.instruction_bundle != step.instruction_bundle
            or policy.reference_bundle != step.reference_bundle
            or policy.worker_pool_key != step.worker_pool_key
            or policy.timeout_seconds != step.timeout_seconds
            or policy.sandbox != step.sandbox
            or policy.network != step.network
            or policy.evidence_access != step.evidence_access
            or (
                preset.general_knowledge_policy == "DENY"
                and step.general_knowledge_mode != "DENIED"
            )
        ):
            raise ControlPlaneError(
                "CONTROL_PLAN_POLICY_MISMATCH", "resolved plan step differs from V2 preset"
            )
        _validate_bundle_pointer(session, step.instruction_bundle, expected_kind="INSTRUCTION")
        if step.reference_bundle is not None:
            _validate_bundle_pointer(session, step.reference_bundle, expected_kind="REFERENCE")

    existing = session.scalar(
        select(ResolvedExecutionPlanRecord).where(
            ResolvedExecutionPlanRecord.workflow_id == model.workflow_id
        )
    )
    if existing is not None:
        if existing.plan_sha256 != model.plan_sha256 or existing.canonical_document != normalized:
            raise ControlPlaneError(
                "CONTROL_PLAN_CONFLICT", "workflow already has a different execution plan"
            )
        return existing
    if session.get(ResolvedExecutionPlanRecord, model.plan_id) is not None:
        raise ControlPlaneError("CONTROL_PLAN_CONFLICT", "execution plan ID is already used")
    record = ResolvedExecutionPlanRecord(
        plan_id=model.plan_id,
        workflow_id=model.workflow_id,
        preset_id=model.preset_id,
        preset_revision_id=model.preset_revision_id,
        capacity_policy_revision_id=model.capacity_policy_revision_id,
        graph_snapshot_revision_id=model.graph_snapshot.graph_snapshot_revision_id,
        evidence_bundle_revision_id=model.evidence_bundle_revision_id,
        plan_sha256=model.plan_sha256,
        resolver_version=model.resolver_version,
        canonical_document=normalized,
        resolved_at=model.resolved_at,
    )
    session.add(record)
    session.flush()
    for step in model.steps:
        session.add(
            ResolvedExecutionPlanStepRecord(
                plan_id=model.plan_id,
                step_key=step.step_key,
                role=step.role,
                model=step.model,
                reasoning_effort=step.reasoning_effort,
                instruction_bundle_revision_id=step.instruction_bundle.bundle_revision_id,
                reference_bundle_revision_id=(
                    step.reference_bundle.bundle_revision_id
                    if step.reference_bundle is not None
                    else None
                ),
                worker_pool_key=step.worker_pool_key,
                timeout_seconds=step.timeout_seconds,
                sandbox=step.sandbox,
                network=step.network,
                general_knowledge_mode=step.general_knowledge_mode,
            )
        )
    session.flush()
    return record


def record_auth_health(session: Session, *, document: dict[str, Any]) -> CodexAuthBindingRecord:
    model, _ = _validated_document("codex-auth-health-view", document, CodexAuthHealthView)
    if not isinstance(model, CodexAuthHealthView):
        raise AssertionError("validated auth health model has the wrong type")
    slot_id = model.slot_key.removeprefix("slot")
    if session.get(WorkerSlotRecord, slot_id) is None:
        raise ControlPlaneError("CONTROL_AUTH_SLOT_MISSING", "authentication slot is unknown")
    binding = session.get(CodexAuthBindingRecord, model.binding_id)
    by_slot = session.scalar(
        select(CodexAuthBindingRecord).where(CodexAuthBindingRecord.worker_slot_id == slot_id)
    )
    if by_slot is not None and by_slot.binding_id != model.binding_id:
        raise ControlPlaneError("CONTROL_AUTH_BINDING_CONFLICT", "slot has another auth binding")
    assignment = (
        session.get(
            CodexAuthAssignmentRevisionRecord,
            binding.current_assignment_revision_id,
        )
        if binding is not None and binding.current_assignment_revision_id is not None
        else None
    )
    label_change_is_assigned = (
        binding is not None
        and assignment is not None
        and assignment.binding_id == binding.binding_id
        and assignment.account_label == model.account_label
    )
    label_changed = binding is not None and binding.account_label != model.account_label
    if binding is not None and (
        binding.worker_slot_id != slot_id
        or (binding.account_label != model.account_label and not label_change_is_assigned)
    ):
        raise ControlPlaneError(
            "CONTROL_AUTH_BINDING_CONFLICT", "auth binding identity cannot change"
        )
    if binding is None:
        binding = CodexAuthBindingRecord(
            binding_id=model.binding_id,
            worker_slot_id=slot_id,
            account_label=model.account_label,
            state=model.state,
            reason_code=model.reason_code,
            codex_cli_version=model.codex_cli_version,
            observed_at=model.observed_at,
            valid_until=model.valid_until,
            resource_version=1,
        )
        session.add(binding)
    else:
        if label_change_is_assigned:
            binding.account_label = model.account_label
        if (
            not label_changed
            and binding.state == model.state
            and binding.reason_code == model.reason_code
            and binding.codex_cli_version == model.codex_cli_version
            and binding.observed_at == model.observed_at
            and binding.valid_until == model.valid_until
        ):
            return binding
        if binding.observed_at is not None and model.observed_at <= binding.observed_at:
            raise ControlPlaneError(
                "CONTROL_AUTH_OBSERVATION_STALE", "auth observation is not newer"
            )
        binding.state = model.state
        binding.reason_code = model.reason_code
        binding.codex_cli_version = model.codex_cli_version
        binding.observed_at = model.observed_at
        binding.valid_until = model.valid_until
        binding.resource_version += 1
    sequence = session.scalar(
        select(func.coalesce(func.max(CodexAuthHealthEventRecord.sequence), 0)).where(
            CodexAuthHealthEventRecord.binding_id == model.binding_id
        )
    )
    session.add(
        CodexAuthHealthEventRecord(
            binding_id=model.binding_id,
            sequence=int(sequence or 0) + 1,
            state=model.state,
            reason_code=model.reason_code,
            codex_cli_version=model.codex_cli_version,
            observed_at=model.observed_at,
            valid_until=model.valid_until,
        )
    )
    session.flush()
    return binding


def record_capability_snapshot(
    session: Session, *, document: dict[str, Any]
) -> CodexCapabilitySnapshotRecord:
    model, normalized = _validated_document(
        "codex-capability-snapshot", document, CodexCapabilitySnapshot
    )
    if not isinstance(model, CodexCapabilitySnapshot):
        raise AssertionError("validated capability model has the wrong type")
    _require_declared_hash(normalized, "snapshot_sha256")
    binding = session.get(CodexAuthBindingRecord, model.binding_id)
    if binding is None:
        raise ControlPlaneError("CONTROL_AUTH_BINDING_MISSING", "capability binding is missing")
    if binding.codex_cli_version != model.codex_cli_version:
        raise ControlPlaneError(
            "CONTROL_CAPABILITY_CLI_MISMATCH", "capability CLI version differs from binding"
        )
    existing = session.get(CodexCapabilitySnapshotRecord, model.capability_snapshot_id)
    if existing is not None:
        if (
            existing.snapshot_sha256 != model.snapshot_sha256
            or existing.canonical_document != normalized
        ):
            raise ControlPlaneError(
                "CONTROL_CAPABILITY_CONFLICT", "capability snapshot ID has different content"
            )
        return existing
    same_hash = session.scalar(
        select(CodexCapabilitySnapshotRecord).where(
            CodexCapabilitySnapshotRecord.binding_id == model.binding_id,
            CodexCapabilitySnapshotRecord.snapshot_sha256 == model.snapshot_sha256,
        )
    )
    if same_hash is not None:
        return same_hash
    record = CodexCapabilitySnapshotRecord(
        capability_snapshot_id=model.capability_snapshot_id,
        binding_id=model.binding_id,
        codex_cli_version=model.codex_cli_version,
        source=model.source,
        observed_at=model.observed_at,
        valid_until=model.valid_until,
        snapshot_sha256=model.snapshot_sha256,
        canonical_document=normalized,
    )
    session.add(record)
    session.flush()
    for capability in model.capabilities:
        for effort in capability.reasoning_efforts:
            session.add(
                CodexCapabilityEntryRecord(
                    capability_snapshot_id=model.capability_snapshot_id,
                    model=capability.model,
                    reasoning_effort=effort,
                    state=capability.state,
                )
            )
    session.flush()
    return record


def _held_count(session: Session, *conditions: Any) -> int:
    return int(
        session.scalar(
            select(func.count(WorkerLeaseRecord.lease_id)).where(
                WorkerLeaseRecord.state.in_(HELD_LEASE_STATES), *conditions
            )
        )
        or 0
    )


def _held_gpu_work_count(session: Session) -> int:
    """Shared slots count execution purpose; old leases retain their physical GPU meaning."""
    return int(
        session.scalar(
            select(func.count(WorkerLeaseRecord.lease_id))
            .join(
                WorkerCapacityPolicyRevisionRecord,
                WorkerCapacityPolicyRevisionRecord.capacity_policy_revision_id
                == WorkerLeaseRecord.capacity_policy_revision_id,
            )
            .join(JobRecord, JobRecord.job_id == WorkerLeaseRecord.job_id)
            .join(WorkerSlotRecord, WorkerSlotRecord.slot_id == WorkerLeaseRecord.worker_slot_id)
            .where(
                WorkerLeaseRecord.state.in_(HELD_LEASE_STATES),
                or_(
                    and_(
                        WorkerCapacityPolicyRevisionRecord.schema_version
                        == "worker-capacity-policy/1.7",
                        JobRecord.request["role"].astext == "image",
                    ),
                    and_(
                        WorkerCapacityPolicyRevisionRecord.schema_version
                        != "worker-capacity-policy/1.7",
                        WorkerSlotRecord.gpu.is_(True),
                    ),
                ),
            )
        )
        or 0
    )


def capacity_worker_role_clause(
    policy: WorkerCapacityPolicyRevisionRecord,
    *,
    pool_key: str,
    execution_role: str,
) -> ColumnElement[bool]:
    """Translate only an exact released capacity's explicit native-role grant."""
    native_role_clause = WorkerSlotRecord.role == execution_role
    if policy.schema_version == "worker-capacity-policy/1.7":
        value, normalized = _validated_document(
            "worker-capacity-policy-v8", policy.canonical_document, SharedWorkerCapacityPolicy
        )
        assert isinstance(value, SharedWorkerCapacityPolicy)
        _require_declared_hash(normalized, "content_sha256")
        if (
            value.capacity_policy_revision_id != policy.capacity_policy_revision_id
            or value.capacity_policy_id != policy.capacity_policy_id
            or value.content_sha256 != policy.content_sha256
            or value.state != "RELEASED"
            or policy.state != "RELEASED"
            or any(
                getattr(value, name) != getattr(policy, name)
                for name in (
                    "revision_number",
                    "max_configured_slots",
                    "max_active_codex",
                    "max_active_per_slot",
                    "max_active_gpu",
                    "max_active_knowledge_analysis",
                )
            )
        ):
            raise ControlPlaneError(
                "CONTROL_CAPACITY_POINTER_INVALID", "shared capacity identity differs"
            )
        pool = next((row for row in value.pools if row.pool_key == pool_key), None)
        if pool is None or execution_role not in pool.roles:
            raise ControlPlaneError("CONTROL_CAPACITY_ROLE_MISMATCH", "shared role is absent")
        return or_(
            *(
                and_(
                    WorkerSlotRecord.slot_id == key.removeprefix("slot"),
                    WorkerSlotRecord.role == PHYSICAL_ROLES[key],
                )
                for key in pool.slot_keys
            )
        )
    if policy.schema_version not in {
        "worker-capacity-policy/1.4",
        "worker-capacity-policy/1.5",
        "worker-capacity-policy/1.6",
    }:
        return native_role_clause
    profiles: dict[str, tuple[str, type[WorkerCapacityPolicyV5 | WorkerCapacityPolicyV6]]] = {
        "worker-capacity-policy/1.4": ("worker-capacity-policy-v5", WorkerCapacityPolicyV5),
        "worker-capacity-policy/1.5": ("worker-capacity-policy-v6", WorkerCapacityPolicyV6),
        "worker-capacity-policy/1.6": ("worker-capacity-policy-v7", WorkerCapacityPolicyV7),
    }
    name, model_type = profiles[policy.schema_version]
    value, normalized = _validated_document(
        name,
        policy.canonical_document,
        model_type,
    )
    assert isinstance(value, (WorkerCapacityPolicyV5, WorkerCapacityPolicyV6))
    _require_declared_hash(normalized, "content_sha256")
    if (
        value.capacity_policy_revision_id != policy.capacity_policy_revision_id
        or value.capacity_policy_id != policy.capacity_policy_id
        or value.content_sha256 != policy.content_sha256
        or value.state != "RELEASED"
        or policy.state != "RELEASED"
        or any(
            getattr(value, field) != getattr(policy, field)
            for field in (
                "revision_number",
                "max_configured_slots",
                "max_active_codex",
                "max_active_per_slot",
                "max_active_gpu",
                "max_active_knowledge_analysis",
            )
        )
    ):
        raise ControlPlaneError(
            "CONTROL_CAPACITY_POINTER_INVALID", "delegated capacity does not resolve exactly"
        )
    delegations = tuple(
        grant
        for grant in value.delegated_slot_roles
        if grant.pool_key == pool_key and grant.execution_role == execution_role
    )
    grants = tuple(
        and_(
            WorkerSlotRecord.slot_id == grant.slot_key.removeprefix("slot"),
            WorkerSlotRecord.role == grant.native_role,
        )
        for grant in delegations
    )
    if not grants:
        return native_role_clause
    return or_(
        and_(
            native_role_clause,
            WorkerSlotRecord.slot_id.not_in(
                tuple(grant.slot_key.removeprefix("slot") for grant in delegations)
            ),
        ),
        *grants,
    )


def acquire_worker_lease(
    session: Session,
    *,
    plan_id: str,
    step_key: str,
    job_id: str,
    attempt: int,
    workload_class: Literal["CODEX", "KNOWLEDGE_ANALYSIS"],
    acquired_at: datetime,
    ttl: timedelta,
) -> WorkerLeaseRecord:
    """Atomically reserve one deterministic eligible fixed worker slot."""

    if acquired_at.tzinfo is None or acquired_at.utcoffset() != timedelta(0):
        raise ControlPlaneError("CONTROL_TIME_INVALID", "lease acquisition time must use UTC")
    if not timedelta(seconds=30) <= ttl <= timedelta(hours=2):
        raise ControlPlaneError("CONTROL_LEASE_TTL_INVALID", "lease TTL is outside bounds")
    plan = session.get(ResolvedExecutionPlanRecord, plan_id)
    step = session.get(ResolvedExecutionPlanStepRecord, (plan_id, step_key))
    job = session.get(JobRecord, job_id)
    if plan is None or step is None or job is None:
        raise ControlPlaneError("CONTROL_LEASE_POINTER_MISSING", "lease dependency is missing")
    existing = session.scalar(
        select(WorkerLeaseRecord).where(
            WorkerLeaseRecord.job_id == job_id,
            WorkerLeaseRecord.state.in_(HELD_LEASE_STATES),
        )
    )
    if existing is not None:
        if (
            existing.workflow_id != plan.workflow_id
            or existing.pool_key != step.worker_pool_key
            or existing.attempt != attempt
            or existing.workload_class != workload_class
        ):
            raise ControlPlaneError(
                "CONTROL_LEASE_JOB_MISMATCH", "held lease belongs to another execution"
            )
        return existing
    request = job.request
    step_runs = Base.metadata.tables.get("workflow_step_runs")
    if step_runs is None:
        raise ControlPlaneError(
            "CONTROL_MODEL_COMPOSITION_INVALID", "workflow step model is not registered"
        )
    step_run_id = request.get("step_run_id")
    stored_step = (
        session.execute(
            select(
                step_runs.c.workflow_id,
                step_runs.c.step_key,
                step_runs.c.attempt,
                step_runs.c.worker_role,
                step_runs.c.platform_job_id,
            ).where(step_runs.c.step_run_id == step_run_id)
        ).one_or_none()
        if isinstance(step_run_id, str)
        else None
    )
    if (
        job.status != "QUEUED"
        or request.get("workflow_id") != plan.workflow_id
        or request.get("role") != step.role
        or request.get("attempt") != attempt
        or stored_step is None
        or stored_step.workflow_id != plan.workflow_id
        or stored_step.step_key != step_key
        or stored_step.attempt != attempt
        or stored_step.worker_role != step.role
        or stored_step.platform_job_id != job_id
    ):
        raise ControlPlaneError("CONTROL_LEASE_JOB_MISMATCH", "job does not match plan step")
    session.execute(select(func.pg_advisory_xact_lock(WORKER_HOST_CAPACITY_LOCK_ID)))
    policy = session.execute(
        select(WorkerCapacityPolicyRevisionRecord)
        .where(
            WorkerCapacityPolicyRevisionRecord.capacity_policy_revision_id
            == plan.capacity_policy_revision_id
        )
        .with_for_update()
    ).scalar_one_or_none()
    pool = session.get(
        WorkerCapacityPoolRecord,
        (plan.capacity_policy_revision_id, step.worker_pool_key),
    )
    if policy is None or policy.state != "RELEASED" or pool is None:
        raise ControlPlaneError(
            "CONTROL_CAPACITY_POINTER_INVALID", "lease capacity policy is unavailable"
        )
    existing = session.scalar(
        select(WorkerLeaseRecord).where(
            WorkerLeaseRecord.job_id == job_id,
            WorkerLeaseRecord.state.in_(HELD_LEASE_STATES),
        )
    )
    if existing is not None:
        if (
            existing.workflow_id != plan.workflow_id
            or existing.pool_key != step.worker_pool_key
            or existing.attempt != attempt
            or existing.workload_class != workload_class
        ):
            raise ControlPlaneError(
                "CONTROL_LEASE_JOB_MISMATCH", "held lease belongs to another execution"
            )
        return existing
    pool_role = session.get(
        WorkerCapacityPoolRoleRecord,
        (plan.capacity_policy_revision_id, step.worker_pool_key, step.role),
    )
    if pool_role is None:
        raise ControlPlaneError(
            "CONTROL_CAPACITY_ROLE_MISMATCH", "plan role is absent from its capacity pool"
        )
    if _held_count(session) + active_reserved_chat_count(session) >= policy.max_active_codex:
        raise ControlPlaneError("CONTROL_CAPACITY_EXHAUSTED", "global worker capacity is full")
    if (
        _held_count(
            session,
            WorkerLeaseRecord.capacity_policy_revision_id == plan.capacity_policy_revision_id,
            WorkerLeaseRecord.pool_key == step.worker_pool_key,
        )
        >= pool.max_active
    ):
        raise ControlPlaneError("CONTROL_CAPACITY_EXHAUSTED", "worker pool is full")
    if (
        workload_class == "KNOWLEDGE_ANALYSIS"
        and _held_count(
            session,
            WorkerLeaseRecord.workload_class == "KNOWLEDGE_ANALYSIS",
        )
        >= policy.max_active_knowledge_analysis
    ):
        raise ControlPlaneError(
            "CONTROL_KNOWLEDGE_CAPACITY_EXHAUSTED", "knowledge analysis capacity is full"
        )
    if (
        policy.schema_version == "worker-capacity-policy/1.7"
        and step.role == "image"
        and _held_gpu_work_count(session) >= policy.max_active_gpu
    ):
        raise ControlPlaneError("CONTROL_CAPACITY_EXHAUSTED", "GPU worker capacity is full")

    eligible = session.execute(
        select(
            WorkerSlotRecord,
            CodexAuthBindingRecord,
            CodexCapabilitySnapshotRecord,
        )
        .join(
            WorkerCapacityPoolSlotRecord,
            WorkerCapacityPoolSlotRecord.slot_id == WorkerSlotRecord.slot_id,
        )
        .join(
            CodexAuthBindingRecord,
            CodexAuthBindingRecord.worker_slot_id == WorkerSlotRecord.slot_id,
        )
        .join(
            CodexCapabilitySnapshotRecord,
            CodexCapabilitySnapshotRecord.binding_id == CodexAuthBindingRecord.binding_id,
        )
        .join(
            CodexCapabilityEntryRecord,
            and_(
                CodexCapabilityEntryRecord.capability_snapshot_id
                == CodexCapabilitySnapshotRecord.capability_snapshot_id,
                CodexCapabilityEntryRecord.model == step.model,
                CodexCapabilityEntryRecord.reasoning_effort == step.reasoning_effort,
                CodexCapabilityEntryRecord.state == "AVAILABLE",
            ),
        )
        .where(
            WorkerCapacityPoolSlotRecord.capacity_policy_revision_id
            == plan.capacity_policy_revision_id,
            WorkerCapacityPoolSlotRecord.pool_key == step.worker_pool_key,
            WorkerSlotRecord.enabled.is_(True),
            ordinary_slot_allowed_clause(WorkerSlotRecord.slot_id),
            capacity_worker_role_clause(
                policy, pool_key=step.worker_pool_key, execution_role=step.role
            ),
            CodexAuthBindingRecord.state == "READY",
            CodexAuthBindingRecord.valid_until > acquired_at,
            CodexCapabilitySnapshotRecord.valid_until > acquired_at,
            current_assignment_snapshot_clause(),
            latest_binding_snapshot_clause(),
            CodexCapabilitySnapshotRecord.codex_cli_version
            == CodexAuthBindingRecord.codex_cli_version,
            ~exists(
                select(CodexControlCommandRecord.command_id).where(
                    CodexControlCommandRecord.binding_id == CodexAuthBindingRecord.binding_id,
                    CodexControlCommandRecord.command_type == "OBSERVE",
                    CodexControlCommandRecord.state == "PROCESSING",
                    CodexControlCommandRecord.lease_expires_at > acquired_at,
                )
            ),
        )
        .order_by(
            WorkerSlotRecord.slot_id,
            CodexCapabilitySnapshotRecord.observed_at.desc(),
        )
    ).all()
    if policy.schema_version == "worker-capacity-policy/1.7":
        order = {slot: index for index, slot in enumerate(ordinary_slot_probe_order(job_id))}
        eligible = sorted(eligible, key=lambda row: order[row[0].slot_id])
    busy_slots = set(
        session.scalars(
            select(WorkerLeaseRecord.worker_slot_id).where(
                WorkerLeaseRecord.state.in_(HELD_LEASE_STATES)
            )
        )
    )
    selected: (
        tuple[WorkerSlotRecord, CodexAuthBindingRecord, CodexCapabilitySnapshotRecord] | None
    ) = None
    visited_slots: set[str] = set()
    for slot, binding, snapshot in eligible:
        if slot.slot_id in visited_slots:
            continue
        visited_slots.add(slot.slot_id)
        if slot.slot_id in busy_slots:
            continue
        if (
            policy.schema_version != "worker-capacity-policy/1.7"
            and slot.gpu
            and _held_gpu_work_count(session) >= policy.max_active_gpu
        ):
            continue
        selected = (slot, binding, snapshot)
        break
    if selected is None:
        raise ControlPlaneError("CONTROL_ELIGIBLE_SLOT_UNAVAILABLE", "no eligible slot is ready")
    slot, binding, _ = selected
    lease = WorkerLeaseRecord(
        lease_id=new_worker_lease_id(),
        capacity_policy_revision_id=plan.capacity_policy_revision_id,
        pool_key=step.worker_pool_key,
        worker_slot_id=slot.slot_id,
        binding_id=binding.binding_id,
        workflow_id=plan.workflow_id,
        job_id=job_id,
        attempt=attempt,
        workload_class=workload_class,
        state="ACTIVE",
        acquired_at=acquired_at,
        expires_at=acquired_at + ttl,
        released_at=None,
        release_reason=None,
    )
    session.add(lease)
    try:
        session.flush()
    except IntegrityError as exc:
        raise ControlPlaneError(
            "CONTROL_LEASE_RACE", "worker lease lost a concurrent race"
        ) from exc
    session.add(
        WorkerLeaseEventRecord(
            lease_id=lease.lease_id,
            sequence=1,
            event_type="LEASE_ACQUIRED",
            prior_state=None,
            new_state="ACTIVE",
            reason_code=None,
        )
    )
    session.flush()
    return lease


def _append_lease_event(
    session: Session,
    *,
    lease: WorkerLeaseRecord,
    event_type: str,
    prior_state: str,
    reason_code: str,
) -> None:
    sequence = session.scalar(
        select(func.coalesce(func.max(WorkerLeaseEventRecord.sequence), 0)).where(
            WorkerLeaseEventRecord.lease_id == lease.lease_id
        )
    )
    session.add(
        WorkerLeaseEventRecord(
            lease_id=lease.lease_id,
            sequence=int(sequence or 0) + 1,
            event_type=event_type,
            prior_state=prior_state,
            new_state=lease.state,
            reason_code=reason_code,
        )
    )


def begin_expired_lease_reconciliation(
    session: Session, *, lease_id: str, observed_at: datetime
) -> WorkerLeaseRecord:
    return begin_worker_lease_reconciliation(
        session,
        lease_id=lease_id,
        observed_at=observed_at,
        reason_code="LEASE_TTL_EXPIRED",
    )


def begin_worker_lease_reconciliation(
    session: Session,
    *,
    lease_id: str,
    observed_at: datetime,
    reason_code: Literal["LEASE_TTL_EXPIRED", "PROCESS_TERMINAL_UNCONFIRMED"],
) -> WorkerLeaseRecord:
    """Hold capacity until exact fixed-unit absence is established."""

    lease = session.execute(
        select(WorkerLeaseRecord).where(WorkerLeaseRecord.lease_id == lease_id).with_for_update()
    ).scalar_one_or_none()
    if lease is None:
        raise ControlPlaneError("CONTROL_LEASE_MISSING", "worker lease is missing")
    if lease.state == "RECONCILING":
        return lease
    if lease.state != "ACTIVE" or (
        reason_code == "LEASE_TTL_EXPIRED" and observed_at < lease.expires_at
    ):
        raise ControlPlaneError(
            "CONTROL_LEASE_STATE_INVALID", "only an eligible active lease can reconcile"
        )
    if observed_at < lease.acquired_at:
        raise ControlPlaneError("CONTROL_TIME_INVALID", "lease reconciliation predates acquisition")
    lease.state = "RECONCILING"
    _append_lease_event(
        session,
        lease=lease,
        event_type="LEASE_RECONCILIATION_STARTED",
        prior_state="ACTIVE",
        reason_code=reason_code,
    )
    session.flush()
    return lease


def terminalize_worker_lease(
    session: Session,
    *,
    lease_id: str,
    terminal_state: Literal["RELEASED", "EXPIRED"],
    reason_code: str,
    released_at: datetime,
) -> WorkerLeaseRecord:
    lease = session.execute(
        select(WorkerLeaseRecord).where(WorkerLeaseRecord.lease_id == lease_id).with_for_update()
    ).scalar_one_or_none()
    if lease is None:
        raise ControlPlaneError("CONTROL_LEASE_MISSING", "worker lease is missing")
    if lease.state in {"RELEASED", "EXPIRED"}:
        if (
            lease.state == terminal_state
            and lease.release_reason == reason_code
            and lease.released_at == released_at
        ):
            return lease
        raise ControlPlaneError("CONTROL_LEASE_STATE_INVALID", "lease is already terminal")
    if terminal_state == "EXPIRED" and lease.state != "RECONCILING":
        raise ControlPlaneError(
            "CONTROL_LEASE_STATE_INVALID", "lease must reconcile before expiring"
        )
    if released_at < lease.acquired_at:
        raise ControlPlaneError("CONTROL_TIME_INVALID", "lease release predates acquisition")
    prior = lease.state
    lease.state = terminal_state
    lease.released_at = released_at
    lease.release_reason = reason_code
    _append_lease_event(
        session,
        lease=lease,
        event_type="LEASE_RELEASED" if terminal_state == "RELEASED" else "LEASE_EXPIRED",
        prior_state=prior,
        reason_code=reason_code,
    )
    session.flush()
    return lease


def worker_lease_view(lease: WorkerLeaseRecord) -> WorkerLeaseView:
    return WorkerLeaseView(
        lease_id=lease.lease_id,
        capacity_policy_revision_id=lease.capacity_policy_revision_id,
        pool_key=lease.pool_key,
        slot_key=f"slot{lease.worker_slot_id}",
        binding_id=lease.binding_id,
        workflow_id=lease.workflow_id,
        job_id=lease.job_id,
        attempt=lease.attempt,
        state=cast(Literal["ACTIVE", "RELEASED", "EXPIRED", "RECONCILING"], lease.state),
        acquired_at=lease.acquired_at.astimezone(UTC),
        expires_at=lease.expires_at.astimezone(UTC),
        released_at=(lease.released_at.astimezone(UTC) if lease.released_at else None),
        release_reason=lease.release_reason,
    )
