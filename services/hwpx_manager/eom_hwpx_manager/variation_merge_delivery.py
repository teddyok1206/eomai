"""Render one durable merge Job with the existing native HWPX Builder and acceptance."""

import os
from dataclasses import dataclass
from pathlib import Path

from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.settings import CatalogSettings
from eom_hwpx_contracts.curated_occurrences import (
    CuratedNativeOccurrenceSegment,
    CuratedOccurrenceRenderRequest,
    parse_mixed_render_result,
)
from eom_hwpx_contracts.validation import parse_json_object
from eom_hwpx_contracts.variation_merge import (
    MERGE_PROTOCOL,
    MERGE_PROTOCOL_SHA256,
    VariationHwpxDownloadRequest,
    VariationHwpxMergeOrder,
)
from eom_identifiers import content_sha256
from eom_identity_service.models import OperatorRecord
from eom_identity_service.repository import effective_permissions
from eom_operator_identity import OperatorStatus, PermissionKey
from eom_orchestrator.artifact_publication_lock import artifact_publication_lock
from eom_orchestrator.database import transaction
from eom_orchestrator.models import ArtifactRevisionRecord, JobEventRecord, JobRecord
from eom_orchestrator.repository import IdempotencyConflict
from eom_orchestrator.state_machine import JobState, record_job_observation, transition_job
from sqlalchemy import Engine, select

from eom_hwpx_manager.adapter import read_stable_regular_file
from eom_hwpx_manager.application_adapter import FixedCuratedBuilderAdapter
from eom_hwpx_manager.application_service import HwpxApplicationService, SecureHwpxDownload
from eom_hwpx_manager.curated_materialization import CuratedMaterialization
from eom_hwpx_manager.curated_output_acceptance import verify_curated_output
from eom_hwpx_manager.errors import HwpxManagerError, HwpxManagerErrorCode
from eom_hwpx_manager.settings import HwpxSettings
from eom_hwpx_manager.variation_merge_queue import (
    DEQUEUE_STATES,
    MERGE_ARTIFACT_TYPE,
    MERGE_CLAIM_LOCK,
    MERGE_MEDIA,
    MERGE_OUTPUT_FILE,
    MERGE_OUTPUT_SCHEMA,
    VariationMergeQueue,
    checked_merge_order,
    merge_workspace_id,
)

_DISPATCHED = "HWPX_VARIATION_MERGE_DISPATCHED"
_MAX = 256 * 1024**2


@dataclass(frozen=True, slots=True)
class MergeObservation:
    build_id: str
    state: str


class VariationMergeDelivery:
    def __init__(self, engine: Engine, items: HwpxApplicationService) -> None:
        self.items = items
        self.queue = VariationMergeQueue(engine)
        self.settings = HwpxSettings.from_environment()
        self.adapter = FixedCuratedBuilderAdapter(self.settings)
        self.artifacts = CatalogArtifactService(
            engine,
            CatalogSettings(
                staging_root=self.settings.staging_root / "variation-merged",
                nas_artifact_root=self.settings.nas_artifact_root,
            ),
        )

    def request(self, order: VariationHwpxMergeOrder) -> str:
        self._authorize(order.operator_id, PermissionKey.HWPX_BUILD_CREATE)
        try:
            return self.queue.request(order)
        except IdempotencyConflict as exc:
            raise HwpxManagerError(
                HwpxManagerErrorCode.HWPX_RESULT_INVALID, "submitted merge order differs"
            ) from exc

    def process_next(self) -> MergeObservation | None:
        job_id = self.queue.next_job()
        if job_id is None:
            return None
        with artifact_publication_lock(
            self.queue.engine,
            namespace="eom:variation-merge-rendering",
            idempotency_key=job_id,
            local_lock=MERGE_CLAIM_LOCK,
        ):
            with self.queue.sessions() as session:
                job = session.get(JobRecord, job_id)
            if job is None or job.status not in DEQUEUE_STATES:
                return None
            build_id = merge_workspace_id(job)
            if self.adapter.build_may_be_active(build_id):
                return None
            try:
                order = checked_merge_order(job)
                self._authorize(order.operator_id, PermissionKey.HWPX_BUILD_CREATE)
                self._finish(job, order)
            except (OSError, ValueError, HwpxManagerError) as exc:
                if self.adapter.build_may_be_active(build_id):
                    return None
                code = (
                    exc.code.value if isinstance(exc, HwpxManagerError) else "HWPX_RESULT_INVALID"
                )
                with transaction(self.queue.sessions) as session:
                    row = session.scalar(
                        select(JobRecord).where(JobRecord.job_id == job_id).with_for_update()
                    )
                    if row is not None and row.status == "CREATED":
                        failed = transition_job(
                            session,
                            job_id,
                            JobState.FAILED,
                            "HWPX_VARIATION_MERGE_FAILED",
                            data={"error_code": code},
                        )
                        failed.error_code = code
                        return MergeObservation(build_id, "FAILED")
                # An already started Artifact commit is recoverable under the same Job.
                return None
            return MergeObservation(build_id, "SUCCEEDED")

    def _authorize(self, operator_id: str, permission: PermissionKey) -> None:
        # Like the curated delivery owner, this role reads lifecycle and RBAC,
        # not the private credential projection used by account management.
        with self.queue.sessions() as session:
            operator = session.get(OperatorRecord, operator_id)
            if (
                operator is not None
                and operator.status == OperatorStatus.ACTIVE
                and operator.deleted_at is None
                and not operator.must_change_password
                and permission in effective_permissions(session, operator_id)
            ):
                return
        raise HwpxManagerError(
            HwpxManagerErrorCode.HWPX_APPLICATION_REVISION_INELIGIBLE,
            "variation HWPX operator no longer has permission",
        )

    def _stage(
        self, workspace: Path, job: JobRecord, order: VariationHwpxMergeOrder
    ) -> CuratedMaterialization:
        paths = self.items.resolve_ordered_output_files(
            order, canonical_root=self.settings.nas_artifact_root
        )
        sizes = tuple(path.stat().st_size for path in paths)
        if sum(sizes) > _MAX:
            raise ValueError("variation HWPX staged size exceeds its bound")
        segments = tuple(
            CuratedNativeOccurrenceSegment(
                position=index,
                local_file=f"inputs/{index:03d}.hwpx",
                source_format="HWPX",
                sha256=source.sha256,
                size_bytes=size,
            )
            for index, (source, size) in enumerate(zip(order.sources, sizes, strict=True), 1)
        )
        identity = content_sha256(order.model_dump(mode="json"))
        request = CuratedOccurrenceRenderRequest(
            build_id=merge_workspace_id(job),
            assembly_revision_id="assemblyrev_" + identity[7:39],
            assembly_manifest_sha256=identity,
            input_plan_sha256=identity,
            segments=segments,
            handoff=None,
            converter=None,
        )
        for source, segment in zip(paths, segments, strict=True):
            self.adapter.stage_file(
                workspace, segment.local_file, source, expected_sha256=segment.sha256
            )
        self.adapter.write_json(workspace, "request.json", request.model_dump(mode="json"))
        return CuratedMaterialization(request, (), ())

    def _record_dispatch(self, job: JobRecord) -> bool:
        with transaction(self.queue.sessions) as session:
            current = session.scalar(
                select(JobRecord).where(JobRecord.job_id == job.job_id).with_for_update()
            )
            if (
                current is None
                or current.status != "CREATED"
                or session.scalar(
                    select(JobEventRecord.event_id)
                    .where(
                        JobEventRecord.job_id == job.job_id,
                        JobEventRecord.event == _DISPATCHED,
                    )
                    .limit(1)
                )
                is not None
            ):
                return False
            record_job_observation(
                session,
                job.job_id,
                _DISPATCHED,
                expected_state=JobState.CREATED,
                data={"build_id": merge_workspace_id(job)},
            )
            return True

    def _finish(self, job: JobRecord, order: VariationHwpxMergeOrder) -> None:
        workspace = self.adapter.open_workspace(merge_workspace_id(job))
        staged = self._stage(workspace, job, order)
        result_file = workspace / "result.json"
        if not result_file.exists() and not result_file.is_symlink():
            if not self._record_dispatch(job):
                raise HwpxManagerError(
                    HwpxManagerErrorCode.HWPX_BUILD_INTERRUPTED, "merge stopped without a result"
                )
            try:
                self.adapter.run(
                    workspace,
                    self.adapter.operation,
                    ["--request", "request.json", "--result", "result.json"],
                    workspace / "manager-logs",
                )
            except HwpxManagerError:
                if not result_file.is_file():
                    raise
        result = parse_mixed_render_result(
            parse_json_object(read_stable_regular_file(result_file, max_bytes=2 * 1024**2))
        )
        accepted = verify_curated_output(workspace, staged, result)
        self._authorize(order.operator_id, PermissionKey.HWPX_BUILD_CREATE)
        artifact = self.artifacts.commit_file_set(
            files={MERGE_OUTPUT_FILE: workspace / "output/assembled.hwpx"},
            primary_file=MERGE_OUTPUT_FILE,
            artifact_type=MERGE_ARTIFACT_TYPE,
            idempotency_key=job.idempotency_key,
            request=order.model_dump(mode="json"),
            result=result.model_dump(mode="json"),
            protocol_version=MERGE_PROTOCOL,
            protocol_schema_hash=MERGE_PROTOCOL_SHA256,
            expected_file_sha256={MERGE_OUTPUT_FILE: accepted.sha256},
            file_metadata={
                MERGE_OUTPUT_FILE: {
                    "schema_ref": MERGE_OUTPUT_SCHEMA,
                    "media_type": MERGE_MEDIA,
                }
            },
        )
        if (artifact.job_id, artifact.revision_id, artifact.content_hash) != (
            job.job_id,
            job.revision_id,
            accepted.sha256,
        ):
            raise ValueError("merged output publication identity differs")

    def secure_download(self, request: VariationHwpxDownloadRequest) -> SecureHwpxDownload:
        job_id = "job_" + request.build_id.removeprefix("hwpxbuild_")
        with self.queue.sessions() as session:
            job = session.get(JobRecord, job_id)
            if job is None or job.task_type != MERGE_ARTIFACT_TYPE:
                raise HwpxManagerError(
                    HwpxManagerErrorCode.HWPX_APPLICATION_BUILD_NOT_FOUND, "merge build not found"
                )
            order = checked_merge_order(job)
            revision = session.get(ArtifactRevisionRecord, job.revision_id)
            if (
                order.operator_id != request.operator_id
                or order.run_id != request.run_id
                or job.status != "SUCCEEDED"
                or revision is None
                or not revision.approved
                or revision.job_id != job.job_id
                or revision.logical_artifact_id != job.logical_artifact_id
                or revision.result.get("output_sha256") != revision.content_hash
                or revision.result.get("source_sha256")
                != [source.sha256 for source in order.sources]
            ):
                raise HwpxManagerError(
                    HwpxManagerErrorCode.HWPX_APPLICATION_DOWNLOAD_UNAVAILABLE,
                    "no exact validated merge output",
                )
        self._authorize(order.operator_id, PermissionKey.HWPX_READ)
        opened = self.artifacts.open_verified_member(
            artifact_id=job.logical_artifact_id,
            revision_id=job.revision_id,
            member_path=MERGE_OUTPUT_FILE,
            sha256=revision.content_hash,
            schema_ref=MERGE_OUTPUT_SCHEMA,
            media_type=MERGE_MEDIA,
            max_bytes=_MAX,
        )
        try:
            return SecureHwpxDownload(
                os.dup(opened.stream.fileno()),
                f"eom-variation-{request.run_id[-8:]}.hwpx",
                opened.content_length,
                opened.sha256,
            )
        finally:
            opened.stream.close()
