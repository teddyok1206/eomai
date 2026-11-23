"""One durable merge Job per variation run, through the existing publication owner."""

from threading import RLock

from eom_hwpx_contracts.variation_merge import (
    MERGE_PROTOCOL,
    MERGE_PROTOCOL_SHA256,
    VariationHwpxMergeOrder,
)
from eom_identifiers import content_sha256, new_job_id, new_logical_artifact_id, new_revision_id
from eom_orchestrator.artifact_publication_lock import artifact_publication_lock
from eom_orchestrator.database import build_session_factory, transaction
from eom_orchestrator.models import JobRecord
from eom_orchestrator.repository import ensure_protocol_version, submit_structured_job
from eom_orchestrator.state_machine import JobState
from sqlalchemy import Engine, select

from eom_hwpx_manager.errors import HwpxManagerError, HwpxManagerErrorCode

MERGE_ARTIFACT_TYPE = "variation-hwpx-assembly"
MERGE_OUTPUT_FILE = "variation-assembled.hwpx"
MERGE_MEDIA = "application/vnd.hancom.hwpx"
MERGE_OUTPUT_SCHEMA = "eom://schemas/hwpx/variation-assembled/1.0"
DEQUEUE_STATES = (JobState.CREATED.value, JobState.COMMITTING.value)
MERGE_CLAIM_LOCK = RLock()


def merge_key(run_id: str) -> str:
    return f"variation-merge:{run_id}"


def merge_workspace_id(job: JobRecord) -> str:
    return "hwpxbuild_" + job.job_id.removeprefix("job_")


def checked_merge_order(job: JobRecord) -> VariationHwpxMergeOrder:
    order = VariationHwpxMergeOrder.model_validate(job.request)
    if (
        job.task_type != MERGE_ARTIFACT_TYPE
        or job.protocol_version != MERGE_PROTOCOL
        or job.idempotency_key != merge_key(order.run_id)
        or job.request_hash
        != content_sha256(
            {
                "protocol_version": MERGE_PROTOCOL,
                "task_type": MERGE_ARTIFACT_TYPE,
                "request": order.model_dump(mode="json"),
            }
        )
    ):
        raise HwpxManagerError(HwpxManagerErrorCode.HWPX_RESULT_INVALID, "merge Job pin differs")
    return order


class VariationMergeQueue:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.sessions = build_session_factory(engine)

    def request(self, order: VariationHwpxMergeOrder) -> str:
        key = merge_key(order.run_id)
        with (
            artifact_publication_lock(
                self.engine,
                namespace="eom:variation-merge-admission",
                idempotency_key=key,
                local_lock=MERGE_CLAIM_LOCK,
            ),
            transaction(self.sessions) as session,
        ):
            ensure_protocol_version(session, MERGE_PROTOCOL, MERGE_PROTOCOL_SHA256)
            job, _ = submit_structured_job(
                session,
                job_id=new_job_id(),
                protocol_version=MERGE_PROTOCOL,
                idempotency_key=key,
                task_type=MERGE_ARTIFACT_TYPE,
                request=order.model_dump(mode="json"),
                logical_artifact_id=new_logical_artifact_id(),
                revision_id=new_revision_id(),
            )
            return job.job_id

    def read(self, job_id: str, *, owner: str, run_id: str) -> JobRecord | None:
        with self.sessions() as session:
            job = session.get(JobRecord, job_id)
            if job is None or job.task_type != MERGE_ARTIFACT_TYPE:
                return None
            order = checked_merge_order(job)
            if order.operator_id != owner or order.run_id != run_id:
                return None
            return job

    def next_job(self) -> str | None:
        with self.sessions() as session:
            return session.scalar(
                select(JobRecord.job_id)
                .where(
                    JobRecord.task_type == MERGE_ARTIFACT_TYPE,
                    JobRecord.status.in_(DEQUEUE_STATES),
                )
                .order_by(JobRecord.created_at, JobRecord.job_id)
                .limit(1)
            )
