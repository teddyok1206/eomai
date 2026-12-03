"""Logical Item and immutable Item Revision application service."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO, Literal, cast

from eom_catalog_contracts import (
    ASSESSMENT_ITEM_CONTENT_FILE_NAME,
    ASSESSMENT_ITEM_CONTENT_SCHEMA_REF,
    ASSESSMENT_ITEM_CONTENT_V2_SCHEMA_REF,
    ASSESSMENT_ITEM_CONTENT_V3_SCHEMA_REF,
    CATALOG_ASSESSMENT_PAGE_MAX_BYTES,
    CATALOG_ITEM_MEDIA_MAX_BYTES,
    PDF_DOCUMENT_REVIEW_PAGE_MAX_BYTES,
    ApproveItemRevisionCommandV1,
    AssessmentItemContent,
    AssessmentItemContentContract,
    AssessmentItemContentV1_1,
    AssessmentLayoutObservation,
    AssessmentPageImagePointer,
    ImageBlock,
    ItemRevisionApprovalReceiptV1,
    ItemRevisionHwpxEligibilityV1,
    ItemRevisionManifestV2,
    MediaArtifactPointer,
    OfficeDocumentReviewIntakeManifest,
    OfficeDocumentReviewIntakeManifestV3,
    PdfDocumentReviewIntakeManifest,
    PdfDocumentReviewPageMediaQuery,
    validate_contract,
)
from eom_catalog_contracts.creative_visual_presentation import ItemVisualPresentation
from eom_catalog_contracts.item_origin import OriginItemRevisionPointer
from eom_catalog_contracts.registered_item_variation_source import (
    RegisteredItemVariationSource,
    RegisteredVariationContentPointer,
)
from eom_identifiers import canonical_json_bytes, content_sha256, sha256_file
from eom_item_registry import (
    ComponentPointer,
    ItemRevisionApprovalMode,
    ItemRevisionState,
    ItemState,
    PastExamVariationSourcePointer,
    RegistrationRequest,
    RegistryError,
    RegistryErrorCode,
    new_item_component_id,
    new_item_id,
    new_item_metadata_id,
    new_item_provenance_id,
    new_item_relationship_id,
    new_item_revision_id,
    require_revision_transition,
)
from eom_orchestrator.database import build_session_factory, transaction
from eom_orchestrator.models import ArtifactRecord, ArtifactRevisionRecord, JobRecord
from eom_workflow_runner.models import WorkflowInstanceRecord, WorkflowStepRunRecord
from jsonschema import Draft202012Validator
from jsonschema import ValidationError as JsonSchemaValidationError
from sqlalchemy import Engine, and_, or_, select
from sqlalchemy.orm import Session

from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.item_content_contract import ITEM_CONTENT_SCHEMAS, read_item_content
from eom_catalog_service.item_human_reference import next_item_human_reference
from eom_catalog_service.item_repository import append_item_event
from eom_catalog_service.legacy_assessment_models import (
    AssessmentLayoutObservationRecord,
    AssessmentSourceBundleRevisionRecord,
)
from eom_catalog_service.legacy_item_extraction_batch_models import (
    LegacyItemExtractionBatchWorkUnitRecord,
)
from eom_catalog_service.models import (
    ContentIntakeBatchRecord,
    ContentPackRecord,
    ContentPackReleaseRecord,
    ItemComponentRecord,
    ItemEventRecord,
    ItemMetadataSnapshotRecord,
    ItemProvenanceRecord,
    ItemRecord,
    ItemRelationshipRecord,
    ItemRevisionRecord,
    UsageRecord,
)
from eom_catalog_service.office_document_review_intake import (
    OFFICE_DOCUMENT_REVIEW_PROTOCOL_VERSION,
    OFFICE_DOCUMENT_REVIEW_V3_PROTOCOL_VERSION,
)
from eom_catalog_service.pack_resources import PackResourceResolver
from eom_catalog_service.pdf_document_review_intake import (
    PDF_DOCUMENT_REVIEW_PROTOCOL_VERSION,
)
from eom_catalog_service.settings import CatalogSettings
from eom_catalog_service.staging import stage_registry_manifest


def _stat_identity(value: os.stat_result) -> tuple[int, int, int, int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_uid,
        value.st_gid,
        value.st_nlink,
        value.st_size,
        value.st_mtime_ns,
    )


@dataclass(frozen=True)
class ResolvedItemMedia:
    """Validated descriptor for one pinned image block; storage paths stay private."""

    stream: BinaryIO
    media_type: Literal["image/png", "image/jpeg"]
    content_length: int
    sha256: str

    def iter_chunks(self) -> Generator[bytes, None, None]:
        try:
            while chunk := self.stream.read(1024 * 1024):
                yield chunk
        finally:
            self.stream.close()


@dataclass(frozen=True)
class ResolvedAssessmentPages:
    """Ordered immutable page pointers for one batch-scoped assessment occurrence."""

    pages: tuple[AssessmentPageImagePointer, ...]


@dataclass(frozen=True)
class ResolvedPastExamVariationContent:
    """Small exact source projection safe to bind into a registration request."""

    item_id: str
    item_revision_id: str
    artifact_id: str
    artifact_revision_id: str
    schema_ref: str
    sha256: str


class RegistryService:
    def __init__(self, engine: Engine, settings: CatalogSettings | None = None) -> None:
        self.engine = engine
        self.settings = settings or CatalogSettings.from_environment()
        self.sessions = build_session_factory(engine)
        self.artifacts = CatalogArtifactService(engine, self.settings)
        self.pack_resources = PackResourceResolver()

    def register(
        self, request: RegistrationRequest, *, intake_channel: Literal["EXTERNAL_AI"] | None = None
    ) -> ItemRevisionRecord:
        with self.sessions() as session:
            existing = session.scalar(
                select(ItemRevisionRecord).where(
                    ItemRevisionRecord.registration_key == request.registration_key
                )
            )
            if existing is not None:
                session.expunge(existing)
                return existing
            pack, pack_record, workflow = self._validate_registration_references(session, request)
            self._validate_metadata(session, pack, request.metadata)
            self._validate_components(session, request)
            self._validate_variation_source(session, request.past_exam_variation_source)
            if request.mode == "CREATE_ITEM":
                item_id = new_item_id()
                revision_number = 1
            else:
                if request.item_id is None or request.base_revision_id is None:
                    raise RegistryError(
                        RegistryErrorCode.ITEM_REVISION_CONFLICT,
                        "revision registration requires item and base revision pointers",
                    )
                item = session.get(ItemRecord, request.item_id)
                if item is None or item.current_revision_id != request.base_revision_id:
                    raise RegistryError(
                        RegistryErrorCode.ITEM_REVISION_CONFLICT,
                        "base revision is stale",
                    )
                base = session.get(ItemRevisionRecord, request.base_revision_id)
                if base is None or base.revision_state != ItemRevisionState.APPROVED.value:
                    raise RegistryError(
                        RegistryErrorCode.ITEM_REVISION_NOT_APPROVED,
                        "base revision is not approved",
                    )
                item_id = item.item_id
                revision_number = base.revision_number + 1
            pack_key = pack_record.pack_key

        revision_id = new_item_revision_id()
        metadata_hash = content_sha256(request.metadata)
        manifest = self._manifest(
            request,
            item_id=item_id,
            revision_id=revision_id,
            revision_number=revision_number,
            pack=pack,
            pack_key=pack_key,
            metadata_hash=metadata_hash,
            created_at=workflow.created_at,
        )
        manifest_schema = (
            "item-revision-manifest-v2"
            if request.approval_mode == ItemRevisionApprovalMode.POST_REGISTRATION_HUMAN_REVIEW
            else "item-revision-manifest"
        )
        validate_contract(manifest_schema, manifest)
        if manifest_schema == "item-revision-manifest-v2":
            ItemRevisionManifestV2.model_validate(manifest)
        manifest_path = self._stage_registration_manifest(request.registration_key, manifest)
        artifact = self.artifacts.commit_file_set(
            files={"item-revision-manifest.json": manifest_path},
            primary_file="item-revision-manifest.json",
            artifact_type="item-revision-manifest",
            idempotency_key=f"item-registration:{request.registration_key}",
            request={"registration_key": request.registration_key},
            result={"item_id": item_id, "item_revision_id": revision_id},
        )

        with transaction(self.sessions) as session:
            existing = session.scalar(
                select(ItemRevisionRecord).where(
                    ItemRevisionRecord.registration_key == request.registration_key
                )
            )
            if existing is not None:
                session.expunge(existing)
                return existing
            if request.mode == "CREATE_ITEM":
                item = ItemRecord(
                    item_id=item_id,
                    human_reference_code=next_item_human_reference(session)
                    if intake_channel
                    else None,
                    intake_channel=intake_channel,
                    lifecycle_state=ItemState.ACTIVE.value,
                    current_revision_id=None,
                    created_by=request.created_by,
                    lock_version=1,
                )
                session.add(item)
                session.flush()
            else:
                assert request.item_id is not None and request.base_revision_id is not None
                item = session.execute(
                    select(ItemRecord)
                    .where(ItemRecord.item_id == request.item_id)
                    .with_for_update()
                ).scalar_one()
                if item.current_revision_id != request.base_revision_id:
                    raise RegistryError(
                        RegistryErrorCode.CATALOG_CONCURRENCY_CONFLICT,
                        "current item revision changed during registration",
                    )
                base = session.execute(
                    select(ItemRevisionRecord)
                    .where(ItemRevisionRecord.item_revision_id == request.base_revision_id)
                    .with_for_update()
                ).scalar_one()
                if base.revision_state != ItemRevisionState.APPROVED.value:
                    raise RegistryError(
                        RegistryErrorCode.ITEM_REVISION_NOT_APPROVED,
                        "base revision is no longer approved",
                    )
            post_registration_review = (
                request.approval_mode == ItemRevisionApprovalMode.POST_REGISTRATION_HUMAN_REVIEW
            )
            revision_state = (
                ItemRevisionState.IN_REVIEW.value
                if post_registration_review
                else ItemRevisionState.APPROVED.value
            )
            approved_at = None if post_registration_review else datetime.now(UTC)
            approved_by = None if post_registration_review else request.created_by
            revision = ItemRevisionRecord(
                item_revision_id=revision_id,
                item_id=item.item_id,
                revision_number=revision_number,
                revision_state=revision_state,
                registration_key=request.registration_key,
                content_pack_release_id=request.content_pack_release_id,
                workflow_id=request.workflow_id,
                workflow_definition_version=request.workflow_definition_version,
                source_workflow_step_run_id=request.source_workflow_step_run_id,
                manifest_artifact_id=artifact.artifact_id,
                manifest_artifact_revision_id=artifact.revision_id,
                manifest_sha256=artifact.content_hash,
                item_type_key=request.item_type_key,
                primary_taxonomy_ref=request.primary_taxonomy_ref,
                difficulty_band=request.difficulty_band,
                metadata_json=request.metadata,
                metadata_sha256=metadata_hash,
                created_by=request.created_by,
                approved_at=approved_at,
                approved_by=approved_by,
                lock_version=1,
            )
            session.add(revision)
            session.flush()
            self._add_revision_children(session, revision, request, metadata_hash)
            self._add_variation_lineage(session, revision, request)
            prior_revision = item.current_revision_id
            if prior_revision is not None:
                base = session.get(ItemRevisionRecord, prior_revision)
                assert base is not None
                base.revision_state = ItemRevisionState.SUPERSEDED.value
                base.superseded_at = datetime.now(UTC)
                base.superseded_by_revision_id = revision.item_revision_id
                base.lock_version += 1
            item.current_revision_id = revision.item_revision_id
            item.lock_version += 1
            append_item_event(
                session,
                item,
                item_revision_id=revision.item_revision_id,
                event_type=("ITEM_CREATED" if prior_revision is None else "ITEM_REVISED"),
                prior_state=None if prior_revision is None else ItemRevisionState.APPROVED.value,
                new_state=revision_state,
                actor_id=request.created_by,
                source="REGISTRATION_SERVICE",
                idempotency_key=request.registration_key,
                payload={
                    "revision_number": revision_number,
                    "approval_mode": request.approval_mode.value,
                },
            )
            session.flush()
            session.expunge(revision)
            return revision

    def approve_revision(
        self, command: ApproveItemRevisionCommandV1
    ) -> ItemRevisionApprovalReceiptV1:
        """Approve one current IN_REVIEW revision after exact HWPX output validation."""

        with transaction(self.sessions) as session:
            revision = session.execute(
                select(ItemRevisionRecord)
                .where(ItemRevisionRecord.item_revision_id == command.item_revision_id)
                .with_for_update()
            ).scalar_one_or_none()
            if revision is None:
                raise RegistryError(
                    RegistryErrorCode.ITEM_REVISION_NOT_FOUND,
                    "Item Revision does not exist",
                )
            item = session.execute(
                select(ItemRecord).where(ItemRecord.item_id == revision.item_id).with_for_update()
            ).scalar_one()
            replay = session.scalar(
                select(ItemEventRecord).where(
                    ItemEventRecord.item_revision_id == revision.item_revision_id,
                    ItemEventRecord.event_type == "ITEM_REVISION_APPROVED",
                    ItemEventRecord.idempotency_key == command.idempotency_key,
                )
            )
            if replay is not None:
                receipt = replay.payload.get("approval_receipt")
                if not isinstance(receipt, dict):
                    raise RegistryError(
                        RegistryErrorCode.ITEM_APPROVAL_RECEIPT_INVALID,
                        "stored Item approval receipt is invalid",
                    )
                parsed_receipt = ItemRevisionApprovalReceiptV1.model_validate(receipt)
                if (
                    parsed_receipt.item_revision_id != command.item_revision_id
                    or parsed_receipt.approval_submission_sha256 != command.submission_sha256
                ):
                    raise RegistryError(
                        RegistryErrorCode.ITEM_APPROVAL_RECEIPT_INVALID,
                        "Item approval idempotency key was reused with different input",
                    )
                return parsed_receipt
            if revision.lock_version != command.expected_revision_version:
                raise RegistryError(
                    RegistryErrorCode.CATALOG_CONCURRENCY_CONFLICT,
                    "Item Revision approval version is stale",
                )
            if (
                item.current_revision_id != revision.item_revision_id
                or revision.workflow_definition_version != "1.16.0"
                or revision.revision_state != ItemRevisionState.IN_REVIEW.value
            ):
                raise RegistryError(
                    RegistryErrorCode.ITEM_APPROVAL_INELIGIBLE,
                    "Item Revision is not current and awaiting post-registration approval",
                )
            output = session.get(ArtifactRevisionRecord, command.hwpx_output_artifact_revision_id)
            artifact = session.get(ArtifactRecord, command.hwpx_output_artifact_id)
            self._require_hwpx_approval_output(
                revision=revision,
                artifact=artifact,
                output=output,
                command=command,
            )
            self._require_post_registration_manifest(session, item, revision)
            require_revision_transition(ItemRevisionState.IN_REVIEW, ItemRevisionState.APPROVED)
            approved_at = datetime.now(UTC)
            receipt_body = {
                "schema_version": "item-revision-approval-receipt/1.0",
                "item_id": item.item_id,
                "item_revision_id": revision.item_revision_id,
                "item_revision_number": revision.revision_number,
                "prior_revision_state": "IN_REVIEW",
                "approved_revision_state": "APPROVED",
                "manifest_artifact_id": revision.manifest_artifact_id,
                "manifest_artifact_revision_id": revision.manifest_artifact_revision_id,
                "manifest_sha256": revision.manifest_sha256,
                "workflow_id": revision.workflow_id,
                "registration_step_run_id": revision.source_workflow_step_run_id,
                "hwpx_build_id": command.hwpx_build_id,
                "hwpx_output_artifact_id": command.hwpx_output_artifact_id,
                "hwpx_output_artifact_revision_id": command.hwpx_output_artifact_revision_id,
                "hwpx_output_sha256": command.hwpx_output_sha256,
                "approved_by": command.approved_by,
                "approved_at": approved_at.isoformat().replace("+00:00", "Z"),
                "reason_sha256": content_sha256(command.reason),
                "idempotency_key": command.idempotency_key,
                "approval_submission_sha256": command.submission_sha256,
            }
            receipt = ItemRevisionApprovalReceiptV1.model_validate(
                receipt_body | {"receipt_sha256": content_sha256(receipt_body)}
            )
            validate_contract("item-revision-approval-receipt", receipt.model_dump(mode="json"))
            revision.revision_state = ItemRevisionState.APPROVED.value
            revision.approved_at = approved_at
            revision.approved_by = command.approved_by
            revision.lock_version += 1
            item.lock_version += 1
            append_item_event(
                session,
                item,
                item_revision_id=revision.item_revision_id,
                event_type="ITEM_REVISION_APPROVED",
                prior_state=ItemRevisionState.IN_REVIEW.value,
                new_state=ItemRevisionState.APPROVED.value,
                actor_id=command.approved_by,
                source="CATALOG_APPLICATION",
                idempotency_key=command.idempotency_key,
                payload={"approval_receipt": receipt.model_dump(mode="json")},
            )
            session.flush()
            return receipt

    def require_hwpx_review_eligibility(
        self, item_revision_id: str
    ) -> ItemRevisionHwpxEligibilityV1:
        """Return a pinned proof only for a current IN_REVIEW Revision with an exact V2 manifest."""

        with self.sessions() as session:
            revision = session.get(ItemRevisionRecord, item_revision_id)
            if revision is None:
                raise RegistryError(
                    RegistryErrorCode.ITEM_REVISION_NOT_FOUND,
                    "Item Revision does not exist",
                )
            item = session.get(ItemRecord, revision.item_id)
            if (
                item is None
                or item.current_revision_id != revision.item_revision_id
                or revision.workflow_definition_version != "1.16.0"
                or revision.revision_state != ItemRevisionState.IN_REVIEW.value
            ):
                raise RegistryError(
                    RegistryErrorCode.ITEM_APPROVAL_INELIGIBLE,
                    "Item Revision is not current and awaiting post-registration approval",
                )
            self._require_post_registration_manifest(session, item, revision)
            body = {
                "schema_version": "item-revision-hwpx-eligibility/1.0",
                "eligible": True,
                "item_id": item.item_id,
                "item_revision_id": revision.item_revision_id,
                "item_revision_number": revision.revision_number,
                "revision_state": revision.revision_state,
                "workflow_id": revision.workflow_id,
                "workflow_definition_version": revision.workflow_definition_version,
                "manifest_artifact_id": revision.manifest_artifact_id,
                "manifest_artifact_revision_id": revision.manifest_artifact_revision_id,
                "manifest_sha256": revision.manifest_sha256,
            }
            value = body | {"eligibility_sha256": content_sha256(body)}
            validate_contract("item-revision-hwpx-eligibility", value)
            return ItemRevisionHwpxEligibilityV1.model_validate(value)

    @classmethod
    def _require_post_registration_manifest(
        cls,
        session: Session,
        item: ItemRecord,
        revision: ItemRevisionRecord,
    ) -> ItemRevisionManifestV2:
        manifest_artifact = session.get(ArtifactRecord, revision.manifest_artifact_id)
        manifest_revision = session.get(
            ArtifactRevisionRecord, revision.manifest_artifact_revision_id
        )
        if (
            manifest_artifact is None
            or manifest_revision is None
            or not manifest_artifact.approved
            or not manifest_revision.approved
            or manifest_artifact.artifact_type != "item-revision-manifest"
            or manifest_revision.logical_artifact_id != revision.manifest_artifact_id
            or manifest_revision.content_hash != revision.manifest_sha256
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_MANIFEST_INVALID,
                "Item Revision manifest pointer is stale",
            )
        try:
            manifest_value = json.loads(
                cls._artifact_primary_file(manifest_revision).read_text(encoding="utf-8")
            )
            validate_contract("item-revision-manifest-v2", manifest_value)
            manifest = ItemRevisionManifestV2.model_validate(manifest_value)
        except (
            OSError,
            UnicodeError,
            ValueError,
            JsonSchemaValidationError,
            RegistryError,
        ) as exc:
            raise RegistryError(
                RegistryErrorCode.ITEM_MANIFEST_INVALID,
                "post-registration Item manifest is invalid",
            ) from exc

        workflow = session.get(WorkflowInstanceRecord, revision.workflow_id)
        pack_release = session.get(ContentPackReleaseRecord, revision.content_pack_release_id)
        pack = (
            session.get(ContentPackRecord, pack_release.content_pack_id)
            if pack_release is not None
            else None
        )
        metadata = session.scalar(
            select(ItemMetadataSnapshotRecord).where(
                ItemMetadataSnapshotRecord.item_revision_id == revision.item_revision_id
            )
        )
        components = tuple(
            session.scalars(
                select(ItemComponentRecord)
                .where(ItemComponentRecord.item_revision_id == revision.item_revision_id)
                .order_by(ItemComponentRecord.component_type, ItemComponentRecord.ordinal)
            )
        )
        manifest_components = tuple(
            (
                component.component_type,
                component.ordinal,
                component.schema_ref,
                component.media_type,
                component.artifact_id,
                component.artifact_revision_id,
                component.sha256,
                component.logical_name,
                component.required,
            )
            for component in manifest.components
        )
        stored_components = tuple(
            (
                component.component_type,
                component.ordinal,
                component.schema_ref,
                component.media_type,
                component.artifact_id,
                component.artifact_revision_id,
                component.sha256,
                component.logical_name,
                component.required,
            )
            for component in components
        )
        if (
            workflow is None
            or pack_release is None
            or pack is None
            or metadata is None
            or manifest.item_id != item.item_id
            or manifest.item_revision_id != revision.item_revision_id
            or manifest.revision_number != revision.revision_number
            or manifest.workflow.workflow_id != revision.workflow_id
            or manifest.workflow.definition_key != "generic-item-development"
            or manifest.workflow.definition_key != workflow.definition_key
            or manifest.workflow.definition_version != workflow.definition_version
            or manifest.workflow.definition_version != revision.workflow_definition_version
            or manifest.content_pack.release_id != revision.content_pack_release_id
            or manifest.content_pack.pack_key != pack.pack_key
            or manifest.content_pack.version != pack_release.version
            or manifest.content_pack.sha256 != pack_release.bundle_sha256
            or manifest.metadata.schema_ref != metadata.schema_ref
            or manifest.metadata.sha256 != revision.metadata_sha256
            or manifest.metadata.sha256 != metadata.metadata_sha256
            or manifest_components != stored_components
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_MANIFEST_INVALID,
                "post-registration Item manifest identity differs",
            )
        return manifest

    @staticmethod
    def _require_hwpx_approval_output(
        *,
        revision: ItemRevisionRecord,
        artifact: ArtifactRecord | None,
        output: ArtifactRevisionRecord | None,
        command: ApproveItemRevisionCommandV1,
    ) -> None:
        """Validate the immutable HWPX artifact identity without querying HWPX state tables."""

        if (
            output is None
            or artifact is None
            or not output.approved
            or not artifact.approved
            or output.logical_artifact_id != command.hwpx_output_artifact_id
            or output.content_hash != command.hwpx_output_sha256
            or artifact.artifact_type != "hwpx-content-team-build"
            or output.manifest.get("manifest_version") != "content-team-hwpx-artifact/1.0"
            or output.manifest.get("artifact_type") != "hwpx-content-team-build"
            or output.manifest.get("primary_file") != "content-team-item.hwpx"
            or output.manifest.get("content_hash") != command.hwpx_output_sha256
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_APPROVAL_HWPX_INVALID,
                "validated HWPX output pointer does not resolve",
            )
        try:
            RegistryService._artifact_primary_file(output)
        except RegistryError as exc:
            raise RegistryError(
                RegistryErrorCode.ITEM_APPROVAL_HWPX_INVALID,
                "validated HWPX output bytes are missing or stale",
            ) from exc
        builder_result = output.result.get("builder_result")
        if not isinstance(builder_result, dict) or (
            builder_result.get("status") != "SUCCEEDED"
            or builder_result.get("build_id") != command.hwpx_build_id
            or builder_result.get("item_revision_id") != revision.item_revision_id
            or builder_result.get("output_sha256") != command.hwpx_output_sha256
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_APPROVAL_HWPX_INVALID,
                "validated HWPX output does not bind the requested build and Item Revision",
            )

    def resolve_past_exam_variation_content(
        self, item_revision_id: str
    ) -> ResolvedPastExamVariationContent:
        """Resolve one immutable Item-content pointer without exposing storage paths."""

        with self.sessions() as session:
            revision, component = self._resolved_variation_source(session, item_revision_id)
            return ResolvedPastExamVariationContent(
                item_id=revision.item_id,
                item_revision_id=revision.item_revision_id,
                artifact_id=component.artifact_id,
                artifact_revision_id=component.artifact_revision_id,
                schema_ref=component.schema_ref,
                sha256=component.sha256,
            )

    def resolve_registered_variation_source(
        self, target: OriginItemRevisionPointer
    ) -> RegisteredItemVariationSource:
        """For an authorized application caller: pin the selected revision, never current/latest."""
        with self.sessions() as session:
            return self.resolve_registered_variation_source_in_session(session, target)

    @classmethod
    def resolve_registered_variation_source_in_session(
        cls, session: Session, target: OriginItemRevisionPointer
    ) -> RegisteredItemVariationSource:
        manifest, component, content_revision, source = cls._registered_variation_records(
            session, target
        )
        cls._artifact_primary_file(manifest)
        cls._validate_item_content_component(
            session,
            ComponentPointer(
                component_type="ITEM_CONTENT",
                ordinal=component.ordinal,
                schema_ref=component.schema_ref,
                media_type=component.media_type,
                artifact_id=component.artifact_id,
                artifact_revision_id=component.artifact_revision_id,
                sha256=component.sha256,
                logical_name=component.logical_name,
            ),
            content_revision,
        )
        return source

    @classmethod
    def require_registered_variation_pointers(
        cls, session: Session, source: RegisteredItemVariationSource
    ) -> None:
        """Recheck lifecycle and identity; byte reading belongs to the workspace boundary."""
        *_, actual = cls._registered_variation_records(session, source.target)
        if actual != source:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID, "variation source pointer changed"
            )

    @classmethod
    def _registered_variation_records(
        cls, session: Session, target: OriginItemRevisionPointer
    ) -> tuple[
        ArtifactRevisionRecord,
        ItemComponentRecord,
        ArtifactRevisionRecord,
        RegisteredItemVariationSource,
    ]:
        revision = session.get(ItemRevisionRecord, target.item_revision_id)
        item = session.get(ItemRecord, target.item_id)
        if (
            revision is None
            or item is None
            or revision.item_id != target.item_id
            or item.lifecycle_state in {ItemState.RETIRED.value, ItemState.DELETED_SOFT.value}
            or (
                not cls._revision_is_readable_for_review(revision)
                and revision.revision_state != ItemRevisionState.SUPERSEDED.value
            )
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_REVISION_NOT_APPROVED,
                "variation target is not a readable registered Item revision",
            )
        manifest = session.get(ArtifactRevisionRecord, revision.manifest_artifact_revision_id)
        manifest_artifact = session.get(ArtifactRecord, revision.manifest_artifact_id)
        if (
            revision.manifest_sha256 != target.item_manifest_sha256
            or manifest is None
            or not manifest.approved
            or manifest_artifact is None
            or not manifest_artifact.approved
            or manifest.logical_artifact_id != revision.manifest_artifact_id
            or manifest.content_hash != target.item_manifest_sha256
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID, "variation target manifest differs"
            )
        component = session.scalar(
            select(ItemComponentRecord).where(
                ItemComponentRecord.item_revision_id == revision.item_revision_id,
                ItemComponentRecord.component_type == "ITEM_CONTENT",
                ItemComponentRecord.ordinal == 0,
            )
        )
        if component is None or component.logical_name != ASSESSMENT_ITEM_CONTENT_FILE_NAME:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID, "variation Item material is missing"
            )
        content_revision = session.get(ArtifactRevisionRecord, component.artifact_revision_id)
        content_artifact = session.get(ArtifactRecord, component.artifact_id)
        if (
            content_revision is None
            or not content_revision.approved
            or content_artifact is None
            or not content_artifact.approved
            or content_revision.logical_artifact_id != component.artifact_id
            or content_revision.content_hash != component.sha256
            or content_revision.manifest.get("primary_file") != component.logical_name
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID, "variation Item content differs"
            )
        source = RegisteredItemVariationSource(
            target=target,
            content=RegisteredVariationContentPointer(
                artifact_id=component.artifact_id,
                artifact_revision_id=component.artifact_revision_id,
                sha256=component.sha256,
                schema_ref=component.schema_ref,
            ),
        )
        return manifest, component, content_revision, source

    def _stage_registration_manifest(
        self,
        registration_key: str,
        manifest: dict[str, Any],
    ) -> Path:
        return stage_registry_manifest(self.settings, registration_key, manifest)

    def list_items(
        self,
        *,
        limit: int = 50,
        cursor: str | None = None,
        unused_only: bool = False,
        item_state: str | None = None,
        revision_state: str | None = None,
        item_type_key: str | None = None,
    ) -> dict[str, Any]:
        if not 1 <= limit <= 200:
            raise RegistryError(RegistryErrorCode.CATALOG_QUERY_INVALID, "invalid page size")
        with self.sessions() as session:
            query = select(ItemRecord, ItemRevisionRecord).join(
                ItemRevisionRecord,
                ItemRevisionRecord.item_revision_id == ItemRecord.current_revision_id,
            )
            if item_state is not None:
                query = query.where(ItemRecord.lifecycle_state == item_state)
            if revision_state is not None:
                query = query.where(ItemRevisionRecord.revision_state == revision_state)
            if item_type_key is not None:
                query = query.where(ItemRevisionRecord.item_type_key == item_type_key)
            if unused_only:
                query = query.where(
                    ~select(UsageRecord.usage_record_id)
                    .where(UsageRecord.item_id == ItemRecord.item_id)
                    .exists()
                )
            if cursor:
                created_at, item_id = self._decode_cursor(cursor)
                query = query.where(
                    or_(
                        ItemRecord.created_at < created_at,
                        and_(ItemRecord.created_at == created_at, ItemRecord.item_id < item_id),
                    )
                )
            rows = session.execute(
                query.order_by(ItemRecord.created_at.desc(), ItemRecord.item_id.desc()).limit(
                    limit + 1
                )
            ).all()
            page = rows[:limit]
            next_cursor = None
            if len(rows) > limit and page:
                next_cursor = self._encode_cursor(page[-1][0])
            return {
                "items": [self.item_dict(item, revision) for item, revision in page],
                "next_cursor": next_cursor,
            }

    def inspect_item(self, item_id: str) -> dict[str, Any]:
        with self.sessions() as session:
            item = session.get(ItemRecord, item_id)
            if item is None:
                raise RegistryError(RegistryErrorCode.ITEM_NOT_FOUND, "item not found")
            current = (
                session.get(ItemRevisionRecord, item.current_revision_id)
                if item.current_revision_id
                else None
            )
            revisions = list(
                session.scalars(
                    select(ItemRevisionRecord)
                    .where(ItemRevisionRecord.item_id == item_id)
                    .order_by(ItemRevisionRecord.revision_number)
                )
            )
            return self.item_dict(item, current) | {
                "revisions": [self.revision_dict(revision) for revision in revisions]
            }

    def inspect_revision(self, revision_id: str) -> dict[str, Any]:
        with self.sessions() as session:
            revision = session.get(ItemRevisionRecord, revision_id)
            if revision is None:
                raise RegistryError(
                    RegistryErrorCode.ITEM_REVISION_NOT_FOUND, "item revision not found"
                )
            components = list(
                session.scalars(
                    select(ItemComponentRecord)
                    .where(ItemComponentRecord.item_revision_id == revision_id)
                    .order_by(ItemComponentRecord.component_type, ItemComponentRecord.ordinal)
                )
            )
            return self.revision_dict(revision) | {
                "components": [self.component_dict(item) for item in components]
            }

    def inspect_revisions(self, revision_ids: tuple[str, ...]) -> tuple[dict[str, Any], ...]:
        """Resolve an ordered immutable revision set in two indexed queries."""

        if not revision_ids or len(revision_ids) != len(set(revision_ids)):
            raise RegistryError(
                RegistryErrorCode.ITEM_REVISION_CONFLICT,
                "item revision set must be non-empty and unique",
            )
        with self.sessions() as session:
            revisions = {
                revision.item_revision_id: revision
                for revision in session.scalars(
                    select(ItemRevisionRecord).where(
                        ItemRevisionRecord.item_revision_id.in_(revision_ids)
                    )
                )
            }
            if len(revisions) != len(revision_ids):
                raise RegistryError(
                    RegistryErrorCode.ITEM_REVISION_NOT_FOUND,
                    "item revision set is incomplete",
                )
            components_by_revision: dict[str, list[ItemComponentRecord]] = {
                revision_id: [] for revision_id in revision_ids
            }
            for component in session.scalars(
                select(ItemComponentRecord)
                .where(ItemComponentRecord.item_revision_id.in_(revision_ids))
                .order_by(
                    ItemComponentRecord.item_revision_id,
                    ItemComponentRecord.component_type,
                    ItemComponentRecord.ordinal,
                )
            ):
                components_by_revision[component.item_revision_id].append(component)
            return tuple(
                self.revision_dict(revisions[revision_id])
                | {
                    "components": [
                        self.component_dict(component)
                        for component in components_by_revision[revision_id]
                    ]
                }
                for revision_id in revision_ids
            )

    def load_item_content(self, revision_id: str) -> AssessmentItemContentContract:
        """Resolve and validate the exact canonical content pinned by one revision."""

        with self.sessions() as session:
            return self._load_item_content(session, revision_id)

    def load_item_visual_presentation(self, revision_id: str) -> ItemVisualPresentation:
        """Read the source-bound rendering; never substitute canonical Item history."""
        from eom_catalog_service.creative_visual_presentation_service import (
            CreativeVisualPresentationService,
        )

        return CreativeVisualPresentationService(
            self.engine, source=self, settings=self.settings
        ).read(revision_id)

    def load_item_media(self, revision_id: str, block_id: str) -> ResolvedItemMedia:
        """Open exactly one image block after revalidating its immutable pointer and bytes."""

        with self.sessions() as session:
            revision = session.get(ItemRevisionRecord, revision_id)
            if revision is None:
                raise RegistryError(
                    RegistryErrorCode.ITEM_REVISION_NOT_FOUND,
                    "item revision not found",
                )
            if not self._revision_is_readable_for_review(revision):
                raise RegistryError(
                    RegistryErrorCode.ITEM_REVISION_NOT_APPROVED,
                    "item revision is not approved or awaiting supported human review",
                )
            content = (
                self.load_item_visual_presentation(revision_id).content
                if block_id.startswith("block_restored_")
                else self._load_item_content(session, revision_id)
            )
            matches = [
                block
                for block in (
                    content.body
                    if isinstance(content, (AssessmentItemContent, AssessmentItemContentV1_1))
                    else ()
                )
                if isinstance(block, ImageBlock) and block.block_id == block_id
            ]
            if len(matches) != 1:
                raise RegistryError(
                    RegistryErrorCode.ITEM_COMPONENT_INVALID,
                    "item media block does not resolve",
                )
            pointer = matches[0].artifact
            path = self._resolve_media_file(session, pointer)
            return self._open_validated_media(path, pointer)

    def load_item_component_media(
        self,
        revision_id: str,
        component_type: Literal["IMAGE"],
        ordinal: int,
    ) -> ResolvedItemMedia:
        """Open one exact content-team image component through its immutable pointer."""

        with self.sessions() as session:
            revision = session.get(ItemRevisionRecord, revision_id)
            if revision is None:
                raise RegistryError(
                    RegistryErrorCode.ITEM_REVISION_NOT_FOUND,
                    "item revision not found",
                )
            if not self._revision_is_readable_for_review(revision):
                raise RegistryError(
                    RegistryErrorCode.ITEM_REVISION_NOT_APPROVED,
                    "item revision is not approved or awaiting supported human review",
                )
            if component_type != "IMAGE":
                raise RegistryError(
                    RegistryErrorCode.ITEM_COMPONENT_INVALID, "unsupported component"
                )
            pointer = self._registered_component_image_pointer(session, revision_id, ordinal)
            path = self._resolve_media_file(session, pointer)
            return self._open_validated_media(path, pointer)

    @staticmethod
    def _registered_component_image_pointer(
        session: Session, revision_id: str, ordinal: int
    ) -> MediaArtifactPointer:
        component = session.scalar(
            select(ItemComponentRecord).where(
                ItemComponentRecord.item_revision_id == revision_id,
                ItemComponentRecord.component_type == "IMAGE",
                ItemComponentRecord.ordinal == ordinal,
            )
        )
        metadata = component.metadata_json if component is not None else None
        if (
            component is None
            or component.required is not True
            or component.schema_ref != "eom://schemas/generated-item/stimulus-png/3.0"
            or component.media_type != "image/png"
            or component.logical_name != f"content-team-visual-{ordinal}.png"
            or not isinstance(metadata, dict)
            or metadata.get("visual_ordinal") != ordinal
            or metadata.get("label") not in {"", "(가)", "(나)"}
            or metadata.get("artifact_member") != "generated-stimulus.png"
            or metadata.get("width_px") != 800
            or metadata.get("height_px") != 500
            or not isinstance(metadata.get("alt_text"), str)
            or not 0 < len(metadata["alt_text"]) <= 1000
            or not isinstance(metadata.get("source_image_result_revision_id"), str)
            or re.fullmatch(r"rev_[0-9a-f]{32}", metadata["source_image_result_revision_id"])
            is None
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "item image component is missing or malformed",
            )
        artifact_revision = session.get(
            ArtifactRevisionRecord,
            component.artifact_revision_id,
        )
        if (
            artifact_revision is None
            or artifact_revision.logical_artifact_id != component.artifact_id
            or artifact_revision.content_hash != component.sha256
            or not artifact_revision.approved
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "item image component pointer does not resolve",
            )
        return MediaArtifactPointer(
            artifact_id=component.artifact_id,
            artifact_revision_id=component.artifact_revision_id,
            artifact_member=metadata["artifact_member"],
            sha256=component.sha256,
            media_type="image/png",
        )

    def registered_variation_stimuli(
        self,
        session: Session,
        source: RegisteredItemVariationSource,
        content: AssessmentItemContentContract,
    ) -> tuple[tuple[int, MediaArtifactPointer], ...]:
        """Only the exact main-stimulus uses; keep positions for authoring and review."""
        if isinstance(content, (AssessmentItemContent, AssessmentItemContentV1_1)):
            return tuple(
                (ordinal, block.artifact)
                for ordinal, block in enumerate(content.body)
                if isinstance(block, ImageBlock) and block.purpose == "stimulus"
            )
        return tuple(
            (
                ordinal,
                self._registered_component_image_pointer(
                    session, source.target.item_revision_id, ordinal
                ),
            )
            for ordinal, visual in enumerate(content.visuals)
            if visual.kind == "IMAGE"
        )

    def read_registered_variation_stimulus(
        self, session: Session, pointer: MediaArtifactPointer, *, maximum_bytes: int
    ) -> bytes:
        path = self._resolve_media_file(session, pointer)
        expected = (
            self.settings.nas_artifact_root
            / pointer.artifact_id
            / pointer.artifact_revision_id
            / pointer.artifact_member
        )
        if path != expected:
            raise RegistryError(RegistryErrorCode.ITEM_COMPONENT_INVALID, "noncanonical stimulus")
        media = self._open_validated_media(
            path, pointer, maximum_bytes=min(maximum_bytes, CATALOG_ITEM_MEDIA_MAX_BYTES)
        )
        with media.stream:
            payload = media.stream.read(media.content_length + 1)
        if len(payload) != media.content_length:
            raise RegistryError(RegistryErrorCode.ITEM_COMPONENT_INVALID, "stimulus size changed")
        return payload

    def assessment_pages(
        self,
        extraction_batch_id: str,
        assessment_occurrence_revision_id: str,
    ) -> ResolvedAssessmentPages:
        """Resolve page metadata through one exact batch, bundle, and layout chain."""

        with self.sessions() as session:
            layout = self._assessment_layout(
                session,
                extraction_batch_id=extraction_batch_id,
                assessment_occurrence_revision_id=assessment_occurrence_revision_id,
            )
            values: list[AssessmentPageImagePointer] = []
            for page in layout.pages:
                pointer = MediaArtifactPointer(
                    artifact_id=page.page.image.artifact_id,
                    artifact_revision_id=page.page.image.artifact_revision_id,
                    artifact_member=page.page.image.member_path,
                    sha256=page.page.image.sha256,
                    media_type="image/png",
                )
                path = self._resolve_media_file(session, pointer)
                metadata = path.lstat()
                if metadata.st_size > CATALOG_ASSESSMENT_PAGE_MAX_BYTES:
                    raise RegistryError(
                        RegistryErrorCode.ITEM_COMPONENT_INVALID,
                        "assessment page image exceeds its delivery bound",
                    )
                values.append(
                    AssessmentPageImagePointer(
                        page_input_id=page.page.page_input_id,
                        source_role=page.page.source_role,
                        physical_page=page.page.physical_page,
                        artifact_id=pointer.artifact_id,
                        artifact_revision_id=pointer.artifact_revision_id,
                        member_path=pointer.artifact_member,
                        sha256=pointer.sha256,
                        content_length=metadata.st_size,
                        width_px=page.page.width_px,
                        height_px=page.page.height_px,
                    )
                )
            ordered = tuple(
                sorted(
                    values,
                    key=lambda value: (
                        0 if value.source_role == "PROBLEM_DOCUMENT" else 1,
                        value.physical_page,
                        value.page_input_id,
                    ),
                )
            )
            return ResolvedAssessmentPages(pages=ordered)

    def load_assessment_page_media(
        self,
        extraction_batch_id: str,
        assessment_occurrence_revision_id: str,
        page_input_id: str,
    ) -> ResolvedItemMedia:
        """Open one exact exam page PNG after full batch and layout validation."""

        with self.sessions() as session:
            layout = self._assessment_layout(
                session,
                extraction_batch_id=extraction_batch_id,
                assessment_occurrence_revision_id=assessment_occurrence_revision_id,
            )
            matches = tuple(
                page.page for page in layout.pages if page.page.page_input_id == page_input_id
            )
            if len(matches) != 1:
                raise RegistryError(
                    RegistryErrorCode.ITEM_COMPONENT_INVALID,
                    "assessment page image does not resolve",
                )
            page = matches[0]
            pointer = MediaArtifactPointer(
                artifact_id=page.image.artifact_id,
                artifact_revision_id=page.image.artifact_revision_id,
                artifact_member=page.image.member_path,
                sha256=page.image.sha256,
                media_type="image/png",
            )
            path = self._resolve_media_file(session, pointer)
            return self._open_validated_media(
                path,
                pointer,
                maximum_bytes=CATALOG_ASSESSMENT_PAGE_MAX_BYTES,
            )

    def load_pdf_document_review_page_media(
        self,
        request: PdfDocumentReviewPageMediaQuery,
    ) -> ResolvedItemMedia:
        """Open one page only after revalidating its full immutable intake lineage."""

        with self.sessions() as session:
            pointer = request.page_image
            artifact = session.get(ArtifactRecord, pointer.artifact_id)
            revision = session.get(ArtifactRevisionRecord, pointer.artifact_revision_id)
            job = session.get(JobRecord, revision.job_id) if revision is not None else None
            try:
                manifest_path = (
                    self._artifact_primary_file(revision) if revision is not None else None
                )
                raw_manifest: object = (
                    json.loads(manifest_path.read_text(encoding="utf-8"))
                    if manifest_path is not None
                    else None
                )
                if not isinstance(raw_manifest, dict):
                    raise ValueError("document-review intake manifest is not an object")
                manifest = self._document_review_intake_manifest(raw_manifest)
            except (OSError, UnicodeError, ValueError, JsonSchemaValidationError) as exc:
                raise RegistryError(
                    RegistryErrorCode.ITEM_COMPONENT_INVALID,
                    "document-review intake manifest is invalid",
                ) from exc
            page_matches = tuple(
                page for page in manifest.pages if page.page_number == request.page_number
            )
            expected_request = job.request if job is not None else None
            expected_result = revision.result if revision is not None else None
            if isinstance(manifest, PdfDocumentReviewIntakeManifest):
                is_pdf = True
                source_pdf_sha256 = manifest.source_pdf_sha256
                expected_artifact_type = "pdf-document-review-source"
                expected_protocol_version = PDF_DOCUMENT_REVIEW_PROTOCOL_VERSION
                request_matches = (
                    isinstance(expected_request, dict)
                    and expected_request.get("document_id") == request.document_id
                    and expected_request.get("document_revision_id") == request.document_revision_id
                    and expected_request.get("source_pdf_sha256") == source_pdf_sha256
                    and expected_request.get("original_filename") == manifest.original_filename
                    and expected_request.get("renderer")
                    == manifest.renderer.model_dump(mode="json")
                )
            else:
                is_pdf = False
                source_pdf_sha256 = manifest.review_pdf.sha256
                expected_artifact_type = (
                    "document-review-source-v2"
                    if isinstance(manifest, OfficeDocumentReviewIntakeManifest)
                    else "document-review-projection-v3"
                )
                expected_protocol_version = (
                    OFFICE_DOCUMENT_REVIEW_PROTOCOL_VERSION
                    if isinstance(manifest, OfficeDocumentReviewIntakeManifest)
                    else OFFICE_DOCUMENT_REVIEW_V3_PROTOCOL_VERSION
                )
                request_matches = (
                    isinstance(expected_request, dict)
                    and expected_request.get("source_sha256") == manifest.original_source.sha256
                    and expected_request.get("original_filename") == manifest.original_filename
                    and expected_request.get("source_format") == manifest.source_format
                    and expected_request.get("conversion")
                    == manifest.conversion.model_dump(mode="json")
                )
            expected_task_type = expected_artifact_type
            result_matches = (
                expected_result.get("document_id") == request.document_id
                and expected_result.get("document_revision_id") == request.document_revision_id
                and expected_result.get("source_pdf_sha256" if is_pdf else "review_pdf_sha256")
                == source_pdf_sha256
                and expected_result.get("page_count") == manifest.page_count
                and expected_result.get("manifest_sha256") == manifest.manifest_sha256
                if isinstance(expected_result, dict)
                else False
            )
            if (
                artifact is None
                or revision is None
                or job is None
                or not artifact.approved
                or not revision.approved
                or artifact.artifact_type != expected_artifact_type
                or artifact.job_id != job.job_id
                or revision.logical_artifact_id != artifact.logical_artifact_id
                or revision.job_id != job.job_id
                or revision.content_hash != content_sha256(raw_manifest)
                or job.status != "SUCCEEDED"
                or job.completed_at is None
                or job.protocol_version != expected_protocol_version
                or job.task_type != expected_task_type
                or job.logical_artifact_id != pointer.artifact_id
                or job.revision_id != pointer.artifact_revision_id
                or not request_matches
                or not result_matches
                or manifest.document_id != request.document_id
                or manifest.document_revision_id != request.document_revision_id
                or len(page_matches) != 1
                or page_matches[0].member_path != pointer.member_path
                or page_matches[0].sha256 != pointer.sha256
                or page_matches[0].content_length != pointer.content_length
            ):
                raise RegistryError(
                    RegistryErrorCode.ITEM_COMPONENT_INVALID,
                    "document-review page pointer does not resolve through its intake lineage",
                )
            media_pointer = MediaArtifactPointer(
                artifact_id=pointer.artifact_id,
                artifact_revision_id=pointer.artifact_revision_id,
                artifact_member=pointer.member_path,
                sha256=pointer.sha256,
                media_type="image/png",
            )
            path = self._resolve_media_file(session, media_pointer)
            if path.lstat().st_size != pointer.content_length:
                raise RegistryError(
                    RegistryErrorCode.ITEM_COMPONENT_INVALID,
                    "document-review page length differs from its pinned pointer",
                )
            return self._open_validated_media(
                path,
                media_pointer,
                maximum_bytes=PDF_DOCUMENT_REVIEW_PAGE_MAX_BYTES,
            )

    @staticmethod
    def _document_review_intake_manifest(
        raw_manifest: dict[str, object],
    ) -> (
        PdfDocumentReviewIntakeManifest
        | OfficeDocumentReviewIntakeManifest
        | OfficeDocumentReviewIntakeManifestV3
    ):
        schema_version = raw_manifest.get("schema_version")
        if schema_version == "pdf-document-review-intake-manifest/1.0":
            validate_contract("pdf-document-review-intake-manifest", raw_manifest)
            return PdfDocumentReviewIntakeManifest.model_validate(raw_manifest)
        if schema_version == "document-review-intake-manifest/2.0":
            validate_contract("document-review-intake-manifest-v2", raw_manifest)
            return OfficeDocumentReviewIntakeManifest.model_validate(raw_manifest)
        if schema_version == "document-review-intake-manifest/3.0":
            validate_contract("document-review-intake-manifest-v3", raw_manifest)
            return OfficeDocumentReviewIntakeManifestV3.model_validate(raw_manifest)
        raise ValueError("unsupported document-review intake manifest")

    @staticmethod
    def _assessment_layout(
        session: Session,
        *,
        extraction_batch_id: str,
        assessment_occurrence_revision_id: str,
    ) -> AssessmentLayoutObservation:
        rows = tuple(
            session.execute(
                select(AssessmentSourceBundleRevisionRecord, AssessmentLayoutObservationRecord)
                .join(
                    LegacyItemExtractionBatchWorkUnitRecord,
                    LegacyItemExtractionBatchWorkUnitRecord.assessment_source_bundle_revision_id
                    == AssessmentSourceBundleRevisionRecord.assessment_source_bundle_revision_id,
                )
                .join(
                    AssessmentLayoutObservationRecord,
                    AssessmentLayoutObservationRecord.assessment_source_bundle_revision_id
                    == AssessmentSourceBundleRevisionRecord.assessment_source_bundle_revision_id,
                )
                .where(
                    LegacyItemExtractionBatchWorkUnitRecord.extraction_batch_id
                    == extraction_batch_id,
                    AssessmentSourceBundleRevisionRecord.assessment_occurrence_revision_id
                    == assessment_occurrence_revision_id,
                )
                .distinct()
            )
        )
        if len(rows) != 1:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "assessment batch has no unique immutable layout",
            )
        bundle, layout_record = rows[0]
        artifact = session.get(ArtifactRecord, layout_record.artifact_id)
        revision = session.get(ArtifactRevisionRecord, layout_record.artifact_revision_id)
        if (
            artifact is None
            or revision is None
            or not artifact.approved
            or not revision.approved
            or revision.logical_artifact_id != layout_record.artifact_id
            or layout_record.assessment_source_bundle_id != bundle.assessment_source_bundle_id
            or layout_record.bundle_manifest_sha256 != bundle.bundle_manifest_sha256
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "assessment layout pointer is missing or stale",
            )
        target = RegistryService._artifact_member_file(
            revision,
            layout_record.artifact_member_path,
            layout_record.artifact_sha256,
        )
        try:
            metadata = target.lstat()
            if metadata.st_size < 1 or metadata.st_size > 16 * 1024 * 1024:
                raise ValueError("assessment layout exceeds its byte bound")
            descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                opened = os.fstat(descriptor)
                raw = os.read(descriptor, metadata.st_size + 1)
                if (
                    len(raw) != metadata.st_size
                    or os.read(descriptor, 1)
                    or _stat_identity(opened) != _stat_identity(os.fstat(descriptor))
                ):
                    raise ValueError("assessment layout changed while reading")
            finally:
                os.close(descriptor)
            value: object = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("assessment layout is not an object")
            validate_contract("assessment-layout-observation", value)
            layout = AssessmentLayoutObservation.model_validate(value)
        except (OSError, UnicodeError, ValueError) as exc:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "assessment layout artifact is invalid",
            ) from exc
        if (
            layout.assessment_layout_observation_id
            != layout_record.assessment_layout_observation_id
            or layout.bundle.assessment_source_bundle_id != bundle.assessment_source_bundle_id
            or layout.bundle.assessment_source_bundle_revision_id
            != bundle.assessment_source_bundle_revision_id
            or layout.bundle.bundle_manifest_sha256 != bundle.bundle_manifest_sha256
            or layout.observation_sha256 != layout_record.observation_sha256
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "assessment layout content differs from its DB pointer",
            )
        return layout

    @staticmethod
    def _open_validated_media(
        path: Path,
        pointer: MediaArtifactPointer,
        *,
        maximum_bytes: int = CATALOG_ITEM_MEDIA_MAX_BYTES,
    ) -> ResolvedItemMedia:
        descriptor = -1
        stream: BinaryIO | None = None
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            stream = os.fdopen(descriptor, "rb")
            metadata = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_size < 1
                or metadata.st_size > maximum_bytes
            ):
                raise ValueError("item media size or type is outside the delivery contract")
            digest = hashlib.sha256()
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
            if "sha256:" + digest.hexdigest() != pointer.sha256:
                raise ValueError("item media changed after pointer validation")
            stream.seek(0)
        except (OSError, ValueError) as exc:
            if stream is not None:
                stream.close()
            elif descriptor >= 0:
                os.close(descriptor)
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "item media is unavailable or stale",
            ) from exc
        assert stream is not None
        return ResolvedItemMedia(
            stream=stream,
            media_type=pointer.media_type,
            content_length=metadata.st_size,
            sha256=pointer.sha256,
        )

    @staticmethod
    def _load_item_content(session: Session, revision_id: str) -> AssessmentItemContentContract:
        revision = session.get(ItemRevisionRecord, revision_id)
        if revision is None:
            raise RegistryError(
                RegistryErrorCode.ITEM_REVISION_NOT_FOUND,
                "item revision not found",
            )
        component = session.scalar(
            select(ItemComponentRecord).where(
                ItemComponentRecord.item_revision_id == revision_id,
                ItemComponentRecord.component_type == "ITEM_CONTENT",
                ItemComponentRecord.ordinal == 0,
            )
        )
        if component is None:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "item revision has no canonical content component",
            )
        artifact_revision = session.get(
            ArtifactRevisionRecord,
            component.artifact_revision_id,
        )
        if (
            artifact_revision is None
            or artifact_revision.logical_artifact_id != component.artifact_id
            or artifact_revision.content_hash != component.sha256
            or not artifact_revision.approved
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "item content component pointer does not resolve",
            )
        pointer = ComponentPointer(
            component_type="ITEM_CONTENT",
            ordinal=component.ordinal,
            schema_ref=component.schema_ref,
            media_type=component.media_type,
            artifact_id=component.artifact_id,
            artifact_revision_id=component.artifact_revision_id,
            sha256=component.sha256,
            logical_name=component.logical_name,
            required=component.required,
            metadata=component.metadata_json,
        )
        return RegistryService._validate_item_content_component(session, pointer, artifact_revision)

    def relationships(self, item_id: str) -> list[dict[str, Any]]:
        with self.sessions() as session:
            if session.get(ItemRecord, item_id) is None:
                raise RegistryError(RegistryErrorCode.ITEM_NOT_FOUND, "item not found")
            rows = session.scalars(
                select(ItemRelationshipRecord)
                .where(
                    or_(
                        ItemRelationshipRecord.source_item_id == item_id,
                        ItemRelationshipRecord.target_item_id == item_id,
                    )
                )
                .order_by(ItemRelationshipRecord.created_at)
            )
            return [
                {
                    "item_relationship_id": row.item_relationship_id,
                    "source_item_id": row.source_item_id,
                    "target_item_id": row.target_item_id,
                    "relationship_type": row.relationship_type,
                    "created_at": row.created_at,
                }
                for row in rows
            ]

    def retire(self, item_id: str, *, actor_id: str, reason: str) -> ItemRecord:
        with transaction(self.sessions) as session:
            item = session.execute(
                select(ItemRecord).where(ItemRecord.item_id == item_id).with_for_update()
            ).scalar_one_or_none()
            if item is None:
                raise RegistryError(RegistryErrorCode.ITEM_NOT_FOUND, "item not found")
            if item.lifecycle_state == ItemState.RETIRED.value:
                session.expunge(item)
                return item
            prior = item.lifecycle_state
            item.lifecycle_state = ItemState.RETIRED.value
            item.retired_at = datetime.now(UTC)
            item.retirement_reason = reason
            item.lock_version += 1
            append_item_event(
                session,
                item,
                item_revision_id=item.current_revision_id,
                event_type="ITEM_RETIRED",
                prior_state=prior,
                new_state=ItemState.RETIRED.value,
                actor_id=actor_id,
                source="EOMCTL",
            )
            session.flush()
            session.expunge(item)
            return item

    def _validate_registration_references(
        self, session: Session, request: RegistrationRequest
    ) -> tuple[ContentPackReleaseRecord, ContentPackRecord, WorkflowInstanceRecord]:
        pack = session.get(ContentPackReleaseRecord, request.content_pack_release_id)
        if pack is None or pack.state not in {"RELEASED", "DEPRECATED"}:
            raise RegistryError(
                RegistryErrorCode.ITEM_REGISTRATION_FAILED,
                "content pack release is not eligible",
            )
        pack_record = session.get(ContentPackRecord, pack.content_pack_id)
        workflow = session.get(WorkflowInstanceRecord, request.workflow_id)
        step = session.get(WorkflowStepRunRecord, request.source_workflow_step_run_id)
        if (
            pack_record is None
            or workflow is None
            or step is None
            or step.workflow_id != workflow.workflow_id
            or workflow.definition_key != request.workflow_definition_key
            or workflow.definition_version != request.workflow_definition_version
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_REGISTRATION_FAILED,
                "workflow or pack pointer does not resolve",
            )
        compatible = any(
            item.get("key") == workflow.definition_key
            and workflow.definition_version in item.get("versions", [])
            for item in pack.compatibility_json.get("workflow_definitions", [])
            if isinstance(item, dict)
        )
        if not compatible:
            raise RegistryError(
                RegistryErrorCode.ITEM_REGISTRATION_FAILED,
                "content pack is incompatible with the pinned workflow definition",
            )
        batches = list(
            session.scalars(
                select(ContentIntakeBatchRecord).where(
                    ContentIntakeBatchRecord.intake_batch_id.in_(request.source_intake_batch_ids)
                )
            )
        )
        if len(batches) != len(set(request.source_intake_batch_ids)) or any(
            batch.state not in {"ACCEPTED", "IMPORTED"} for batch in batches
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_REGISTRATION_FAILED,
                "source Intake pointer does not resolve",
            )
        return pack, pack_record, workflow

    def _validate_metadata(
        self,
        session: Session,
        pack: ContentPackReleaseRecord,
        metadata: dict[str, Any],
    ) -> None:
        schema_bytes = self.pack_resources.read(
            session, pack, "metadata-schemas/item-metadata.schema.json"
        )
        schema = cast(dict[str, Any], json.loads(schema_bytes))
        Draft202012Validator(schema).validate(metadata)

    @staticmethod
    def _validate_components(session: Session, request: RegistrationRequest) -> None:
        positions: set[tuple[str, int]] = set()
        for pointer in request.components:
            position = (pointer.component_type, pointer.ordinal)
            if position in positions:
                raise RegistryError(
                    RegistryErrorCode.ITEM_COMPONENT_DUPLICATE,
                    "duplicate item component position",
                )
            positions.add(position)
            revision = session.get(ArtifactRevisionRecord, pointer.artifact_revision_id)
            if (
                revision is None
                or revision.logical_artifact_id != pointer.artifact_id
                or revision.content_hash != pointer.sha256
                or not revision.approved
            ):
                raise RegistryError(
                    RegistryErrorCode.ITEM_COMPONENT_INVALID,
                    "component artifact pointer does not resolve",
                )
            if pointer.component_type == "ITEM_CONTENT":
                RegistryService._validate_item_content_component(session, pointer, revision)

    @staticmethod
    def _validate_item_content_component(
        session: Session,
        pointer: ComponentPointer,
        revision: ArtifactRevisionRecord,
    ) -> AssessmentItemContentContract:
        if (
            pointer.ordinal != 0
            or pointer.schema_ref not in ITEM_CONTENT_SCHEMAS
            or pointer.media_type != "application/json"
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "canonical item content component identity is invalid",
            )
        primary = RegistryService._artifact_primary_file(revision)
        try:
            raw: object = json.loads(primary.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("item content is not an object")
            content = read_item_content(pointer.schema_ref, raw)
        except (OSError, UnicodeError, ValueError) as exc:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "canonical item content artifact is invalid",
            ) from exc

        for block in getattr(content, "body", ()):
            artifact_pointer = getattr(block, "artifact", None)
            if artifact_pointer is None:
                continue
            RegistryService._resolve_media_file(session, artifact_pointer)
        return content

    @staticmethod
    def _resolve_media_file(session: Session, pointer: MediaArtifactPointer) -> Path:
        artifact = session.get(ArtifactRecord, pointer.artifact_id)
        media_revision = session.get(ArtifactRevisionRecord, pointer.artifact_revision_id)
        if (
            artifact is None
            or media_revision is None
            or not artifact.approved
            or not media_revision.approved
            or media_revision.logical_artifact_id != pointer.artifact_id
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "item content media pointer does not resolve",
            )
        media_primary = RegistryService._artifact_member_file(
            media_revision,
            pointer.artifact_member,
            pointer.sha256,
        )
        RegistryService._validate_media_file(media_primary, pointer.media_type)
        return media_primary

    @staticmethod
    def _artifact_primary_file(revision: ArtifactRevisionRecord) -> Path:
        primary_name = revision.manifest.get("primary_file")
        if not isinstance(primary_name, str):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "component artifact has no typed primary file",
            )
        return RegistryService._artifact_member_file(
            revision,
            primary_name,
            revision.content_hash,
        )

    @staticmethod
    def _artifact_member_file(
        revision: ArtifactRevisionRecord,
        member_name: str,
        expected_sha256: str,
    ) -> Path:
        files = revision.manifest.get("files")
        entries = (
            [
                entry
                for entry in files
                if isinstance(entry, dict) and entry.get("file_name") == member_name
            ]
            if isinstance(files, list)
            else []
        )
        if len(entries) != 1 or entries[0].get("sha256") != expected_sha256:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "component artifact member is missing or stale",
            )
        relative = Path(member_name)
        root = Path(revision.nas_path)
        candidate = root / relative
        if relative.is_absolute() or ".." in relative.parts or "\\" in member_name:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "component artifact member is unsafe or stale",
            )
        try:
            root_metadata = root.lstat()
            if not stat.S_ISDIR(root_metadata.st_mode) or root.is_symlink():
                raise ValueError("component artifact root is unsafe")
            resolved_root = root.resolve(strict=True)
            current = root
            for component in relative.parts:
                current = current / component
                metadata = current.lstat()
                if stat.S_ISLNK(metadata.st_mode):
                    raise ValueError("component path contains a symlink")
            metadata = candidate.lstat()
            if (
                not stat.S_ISREG(metadata.st_mode)
                or not candidate.resolve(strict=True).is_relative_to(resolved_root)
                or sha256_file(candidate) != expected_sha256
                or entries[0].get("bytes") != metadata.st_size
            ):
                raise ValueError("component file is stale or unsafe")
        except (OSError, ValueError) as exc:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "component artifact member is unsafe or stale",
            ) from exc
        return candidate

    @staticmethod
    def _validate_media_file(path: Path, media_type: str) -> None:
        try:
            with path.open("rb") as stream:
                prefix = stream.read(12)
                stream.seek(-2, 2)
                suffix = stream.read(2)
        except OSError as exc:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "item content media artifact is unreadable",
            ) from exc
        valid = (
            media_type == "image/png"
            and path.suffix.casefold() == ".png"
            and prefix.startswith(b"\x89PNG\r\n\x1a\n")
        ) or (
            media_type == "image/jpeg"
            and path.suffix.casefold() in {".jpg", ".jpeg"}
            and prefix.startswith(b"\xff\xd8\xff")
            and suffix == b"\xff\xd9"
        )
        if not valid:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "item content media type does not match pinned artifact bytes",
            )

    @staticmethod
    def _manifest(
        request: RegistrationRequest,
        *,
        item_id: str,
        revision_id: str,
        revision_number: int,
        pack: ContentPackReleaseRecord,
        pack_key: str,
        metadata_hash: str,
        created_at: datetime,
    ) -> dict[str, Any]:
        provenance: list[dict[str, Any]] = [
            {"type": "MANUAL_EXTERNAL_SOURCE", "intake_batch_id": batch_id}
            for batch_id in sorted(request.source_intake_batch_ids)
        ]
        if request.past_exam_variation_source is not None:
            source = request.past_exam_variation_source
            provenance.append(
                {
                    "type": "PAST_EXAM_VARIATION",
                    "source_item_id": source.item_id,
                    "source_item_revision_id": source.item_revision_id,
                    "source_artifact_id": source.content_artifact_id,
                    "source_artifact_revision_id": source.content_artifact_revision_id,
                    "source_sha256": source.content_sha256,
                    "plan_id": source.plan_id,
                    "plan_sha256": source.plan_sha256,
                    "evidence_bundle_revision_id": source.evidence_bundle_revision_id,
                    "evidence_manifest_sha256": source.evidence_manifest_sha256,
                }
            )
        post_registration_review = (
            request.approval_mode == ItemRevisionApprovalMode.POST_REGISTRATION_HUMAN_REVIEW
        )
        manifest = {
            "schema_version": "2.0" if post_registration_review else "1.0",
            "item_id": item_id,
            "item_revision_id": revision_id,
            "revision_number": revision_number,
            "content_pack": {
                "release_id": pack.content_pack_release_id,
                "pack_key": pack_key,
                "version": pack.version,
                "sha256": pack.bundle_sha256,
            },
            "source_intake": {"batch_ids": sorted(request.source_intake_batch_ids)},
            "workflow": {
                "workflow_id": request.workflow_id,
                "definition_key": request.workflow_definition_key,
                "definition_version": request.workflow_definition_version,
            },
            "components": [
                {
                    "component_type": component.component_type,
                    "ordinal": component.ordinal,
                    "schema_ref": component.schema_ref,
                    "media_type": component.media_type,
                    "artifact_id": component.artifact_id,
                    "artifact_revision_id": component.artifact_revision_id,
                    "sha256": component.sha256,
                    "logical_name": component.logical_name,
                    "required": component.required,
                }
                for component in sorted(
                    request.components, key=lambda item: (item.component_type, item.ordinal)
                )
            ],
            "metadata": {"schema_ref": request.metadata_schema_ref, "sha256": metadata_hash},
            "provenance": provenance,
            "created_at": created_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        }
        if post_registration_review:
            manifest |= {
                "revision_state": "IN_REVIEW",
                "approval_policy": {
                    "mode": "POST_REGISTRATION_HUMAN_REVIEW",
                    "initial_revision_state": "IN_REVIEW",
                    "required_review_artifact": "VALIDATED_HWPX",
                },
            }
        return manifest

    @staticmethod
    def _add_revision_children(
        session: Session,
        revision: ItemRevisionRecord,
        request: RegistrationRequest,
        metadata_hash: str,
    ) -> None:
        for pointer in request.components:
            session.add(
                ItemComponentRecord(
                    item_component_id=new_item_component_id(),
                    item_revision_id=revision.item_revision_id,
                    component_type=pointer.component_type,
                    ordinal=pointer.ordinal,
                    schema_ref=pointer.schema_ref,
                    media_type=pointer.media_type,
                    artifact_id=pointer.artifact_id,
                    artifact_revision_id=pointer.artifact_revision_id,
                    sha256=pointer.sha256,
                    logical_name=pointer.logical_name,
                    required=pointer.required,
                    metadata_json=pointer.metadata,
                )
            )
        session.add(
            ItemMetadataSnapshotRecord(
                item_metadata_snapshot_id=new_item_metadata_id(),
                item_revision_id=revision.item_revision_id,
                schema_ref=request.metadata_schema_ref,
                schema_version="1.0",
                taxonomy_refs=(
                    [request.primary_taxonomy_ref] if request.primary_taxonomy_ref else []
                ),
                tag_keys=list(request.tag_keys),
                difficulty_band=request.difficulty_band or "PLACEHOLDER_DIFFICULTY",
                item_type_key=request.item_type_key,
                estimated_time_seconds=request.estimated_time_seconds,
                metadata_json=request.metadata,
                metadata_sha256=metadata_hash,
            )
        )
        for batch_id in request.source_intake_batch_ids:
            session.add(
                ItemProvenanceRecord(
                    item_provenance_id=new_item_provenance_id(),
                    item_revision_id=revision.item_revision_id,
                    provenance_type="MANUAL_EXTERNAL_SOURCE",
                    source_key=batch_id,
                    source_reference=batch_id,
                    source_intake_batch_id=batch_id,
                    source_file_id=None,
                    source_artifact_id=None,
                    source_artifact_revision_id=None,
                    source_sha256=None,
                    notes=None,
                )
            )

    @staticmethod
    def _resolved_variation_source(
        session: Session, item_revision_id: str
    ) -> tuple[ItemRevisionRecord, ItemComponentRecord]:
        revision = session.get(ItemRevisionRecord, item_revision_id)
        if revision is None or revision.revision_state not in {
            ItemRevisionState.APPROVED.value,
            ItemRevisionState.SUPERSEDED.value,
        }:
            raise RegistryError(
                RegistryErrorCode.ITEM_REVISION_NOT_APPROVED,
                "past-exam variation source revision is not immutable and approved",
            )
        components = tuple(
            session.scalars(
                select(ItemComponentRecord).where(
                    ItemComponentRecord.item_revision_id == item_revision_id,
                    ItemComponentRecord.component_type == "ITEM_CONTENT",
                    ItemComponentRecord.ordinal == 0,
                )
            )
        )
        if len(components) != 1:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "past-exam variation source requires one Item-content component",
            )
        component = components[0]
        if component.media_type != "application/json" or component.schema_ref not in {
            ASSESSMENT_ITEM_CONTENT_SCHEMA_REF,
            ASSESSMENT_ITEM_CONTENT_V2_SCHEMA_REF,
            ASSESSMENT_ITEM_CONTENT_V3_SCHEMA_REF,
            "eom://schemas/item-registry/assessment-item-content-v1",
            "eom://schemas/item-registry/assessment-item-content-v2",
            "eom://schemas/item-registry/assessment-item-content-v3",
        }:
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "past-exam variation source Item content is incompatible",
            )
        return revision, component

    @classmethod
    def _validate_variation_source(
        cls,
        session: Session,
        source: PastExamVariationSourcePointer | None,
    ) -> None:
        if source is None:
            return
        revision, component = cls._resolved_variation_source(session, source.item_revision_id)
        if (
            revision.item_id != source.item_id
            or component.artifact_id != source.content_artifact_id
            or component.artifact_revision_id != source.content_artifact_revision_id
            or component.schema_ref != source.content_schema_ref
            or component.sha256 != source.content_sha256
        ):
            raise RegistryError(
                RegistryErrorCode.ITEM_COMPONENT_INVALID,
                "past-exam variation source pointer is stale",
            )

    @classmethod
    def _add_variation_lineage(
        cls,
        session: Session,
        revision: ItemRevisionRecord,
        request: RegistrationRequest,
    ) -> None:
        source = request.past_exam_variation_source
        if source is None:
            return
        cls._validate_variation_source(session, source)
        session.add(
            ItemRelationshipRecord(
                item_relationship_id=new_item_relationship_id(),
                source_item_id=revision.item_id,
                target_item_id=source.item_id,
                relationship_type="PAST_EXAM_VARIANT_OF",
            )
        )
        session.add(
            ItemProvenanceRecord(
                item_provenance_id=new_item_provenance_id(),
                item_revision_id=revision.item_revision_id,
                provenance_type="PAST_EXAM_VARIATION",
                source_key=source.item_revision_id,
                source_reference=(
                    f"{source.item_id}@{source.item_revision_id};"
                    f"plan={source.plan_id};evidence={source.evidence_bundle_revision_id}"
                ),
                source_intake_batch_id=None,
                source_file_id=None,
                source_artifact_id=source.content_artifact_id,
                source_artifact_revision_id=source.content_artifact_revision_id,
                source_sha256=source.content_sha256,
                notes=(
                    f"plan_sha256={source.plan_sha256};"
                    f"evidence_manifest_sha256={source.evidence_manifest_sha256}"
                ),
            )
        )

    @staticmethod
    def item_dict(item: ItemRecord, revision: ItemRevisionRecord | None) -> dict[str, Any]:
        return {
            "item_id": item.item_id,
            "human_reference_code": item.human_reference_code,
            "lifecycle_state": item.lifecycle_state,
            "current_revision_id": item.current_revision_id,
            "created_at": item.created_at,
            "created_by": item.created_by,
            "current_revision": RegistryService.revision_dict(revision) if revision else None,
        }

    @staticmethod
    def revision_dict(revision: ItemRevisionRecord) -> dict[str, Any]:
        return {
            "item_revision_id": revision.item_revision_id,
            "item_id": revision.item_id,
            "revision_number": revision.revision_number,
            "revision_state": revision.revision_state,
            "content_pack_release_id": revision.content_pack_release_id,
            "workflow_id": revision.workflow_id,
            "workflow_definition_version": revision.workflow_definition_version,
            "manifest_artifact_id": revision.manifest_artifact_id,
            "manifest_artifact_revision_id": revision.manifest_artifact_revision_id,
            "manifest_sha256": revision.manifest_sha256,
            "item_type_key": revision.item_type_key,
            "primary_taxonomy_ref": revision.primary_taxonomy_ref,
            "difficulty_band": revision.difficulty_band,
            "metadata_sha256": revision.metadata_sha256,
            "created_at": revision.created_at,
            "approved_at": revision.approved_at,
            "approved_by": revision.approved_by,
            "superseded_by_revision_id": revision.superseded_by_revision_id,
        }

    @staticmethod
    def _revision_is_readable_for_review(revision: ItemRevisionRecord) -> bool:
        return revision.revision_state == ItemRevisionState.APPROVED.value or (
            revision.revision_state == ItemRevisionState.IN_REVIEW.value
            and revision.workflow_definition_version == "1.16.0"
        )

    @staticmethod
    def component_dict(component: ItemComponentRecord) -> dict[str, Any]:
        return {
            "item_component_id": component.item_component_id,
            "component_type": component.component_type,
            "ordinal": component.ordinal,
            "schema_ref": component.schema_ref,
            "media_type": component.media_type,
            "artifact_id": component.artifact_id,
            "artifact_revision_id": component.artifact_revision_id,
            "sha256": component.sha256,
            "logical_name": component.logical_name,
            "required": component.required,
            "metadata": component.metadata_json,
        }

    @staticmethod
    def _encode_cursor(item: ItemRecord) -> str:
        value = canonical_json_bytes(
            {"created_at": item.created_at.isoformat(), "item_id": item.item_id}
        )
        return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_cursor(value: str) -> tuple[datetime, str]:
        try:
            padded = value + "=" * (-len(value) % 4)
            raw = json.loads(base64.urlsafe_b64decode(padded))
            created_at = datetime.fromisoformat(raw["created_at"])
            item_id = str(raw["item_id"])
            if created_at.tzinfo is None or not item_id.startswith("item_"):
                raise ValueError
            return created_at, item_id
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise RegistryError(
                RegistryErrorCode.CATALOG_CURSOR_INVALID, "invalid catalog cursor"
            ) from exc
