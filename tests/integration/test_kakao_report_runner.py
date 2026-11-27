"""The actual Workflow and Orchestrator use a fake inference process in a disposable DB."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_report_authorization import KakaoReportAuthorizationRequest
from eom_catalog_service.kakao_report_authorization import (
    CatalogKakaoReportAuthorizationService,
    dispatch_kakao_report_authorization,
)
from eom_catalog_service.kakao_report_batch_execution import KakaoReportBatchExecution
from eom_catalog_service.kakao_report_workflow import KakaoReportWorkflowAdapter
from eom_identifiers import content_sha256, new_capability_snapshot_id
from eom_orchestrator import orchestrator as platform
from eom_orchestrator.control_artifacts import ControlArtifactPublisher
from eom_orchestrator.control_bootstrap import _publish_instruction_bundle
from eom_orchestrator.control_models import CodexAuthBindingRecord, WorkerLeaseRecord
from eom_orchestrator.control_service import record_auth_health, record_capability_snapshot
from eom_orchestrator.database import build_session_factory
from eom_orchestrator.general_chat_socket import ChatSocketEndpoint
from eom_orchestrator.models import ArtifactRevisionRecord, JobRecord
from eom_orchestrator.orchestrator import Orchestrator
from eom_orchestrator.settings import Settings
from eom_orchestrator.worker import CodexWorkerAdapter, PreparedWorkerWorkspace, WorkerRun
from eom_orchestrator.worker_exec import _load_image_inputs
from eom_workflow.kakao_report_request import REPORT_RESULT_MEMBER, REPORT_WORKER_INPUT_PATH
from eom_workflow_runner import engine as runner_module
from eom_workflow_runner import kakao_report_catalog_client as report_client
from eom_workflow_runner.engine import PlatformRoleJobExecutor, WorkflowRunner
from eom_workflow_runner.models import WorkflowCommandRecord, WorkflowInstanceRecord
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.integration.test_content_planning_runtime_role import catalog_role as catalog_role
from tests.integration.test_kakao_report_workflow_admission import _publish_test_preset
from tests.integration.test_kakao_report_workflow_admission import (
    batch_case as batch_case,
)
from tests.integration.test_kakao_report_workflow_admission import (
    catalog_report_case as catalog_report_case,
)
from tests.integration.test_kakao_report_workflow_admission import (
    catalog_report_role as catalog_report_role,
)
from tests.integration.test_kakao_report_workflow_admission import (
    report_source_writer as report_source_writer,
)
from tests.integration.test_kakao_report_workflow_admission import (
    source_store as source_store,
)
from tests.integration.test_workflow_engine import (
    FakeWorkflowCatalog,
    ReadyWorkflowRuntime,
    _static_actor_authorizer,
    _workflow_settings,
)

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


def _publish_test_instructions(engine, settings, now):
    identity = uuid4().hex
    publisher = ControlArtifactPublisher(engine, settings)
    options = dict(
        schema_ref="eom://schemas/workflow/instruction-member/1.0",
        media_type="text/markdown",
        artifact_type="control_markdown",
        source_commit="f" * 40,
        created_at=now,
    )
    rule = (
        ROOT / "config/control-plane/kakao-report-coupling-v1/instructions/kakao-report-coupling.md"
    ).read_bytes()
    system = publisher.publish_bytes(
        payload=b"# Isolated fixture platform\n",
        logical_name="platform.md",
        idempotency_key="report-platform-test-" + identity,
        **options,
    ).pointer
    instruction = publisher.publish_bytes(
        payload=rule,
        logical_name="report.md",
        idempotency_key="report-role-test-" + identity,
        **options,
    ).pointer
    return _publish_instruction_bundle(
        publisher,
        build_session_factory(engine),
        role="support",
        platform_artifact=system,
        role_artifact=instruction,
        identity_key="report-test:" + identity,
        bundle_key="report-test-" + identity,
        role_relative_path="instructions/report.md",
        source_commit="f" * 40,
        actor_id="disposable-report-test",
        created_at=now,
    )


def _observe_disposable_support_capacity(engine, now):
    with Session(engine) as session, session.begin():
        bindings = tuple(
            session.scalars(
                select(CodexAuthBindingRecord).where(
                    CodexAuthBindingRecord.worker_slot_id.in_(("01", "02", "03", "04", "05"))
                )
            )
        )
        assert len(bindings) == 5
        for binding in bindings:
            timestamp = max(now, binding.observed_at + timedelta(microseconds=1))
            health = dict(
                binding_id=binding.binding_id,
                slot_key=f"slot{binding.worker_slot_id}",
                account_label=binding.account_label,
                state="READY",
                reason_code=None,
                codex_cli_version=binding.codex_cli_version,
                observed_at=timestamp.isoformat().replace("+00:00", "Z"),
                valid_until=(timestamp + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
            )
            record_auth_health(
                session, document=health | {"schema_version": "codex-auth-health-view/1.0"}
            )
            capability = {
                key: health[key]
                for key in ("binding_id", "codex_cli_version", "observed_at", "valid_until")
            } | dict(
                schema_version="codex-capability-snapshot/1.0",
                capability_snapshot_id=new_capability_snapshot_id(),
                source="LOCAL_OBSERVATION",
                capabilities=[
                    dict(model="gpt-5.6-terra", reasoning_efforts=["high"], state="AVAILABLE")
                ],
            )
            record_capability_snapshot(
                session, document=capability | {"snapshot_sha256": content_sha256(capability)}
            )


class SyntheticReportProcess(CodexWorkerAdapter):
    def __init__(self, settings):
        super().__init__(settings)
        self.launches = []
        self.frames = {}
        self.failure = None
        self.completed = {}
        self.recovered = []

    def prepare_structured_workspace(
        self, *, job_id, input_document, output_schema, prompt_text, slot
    ):
        self.frames[job_id] = input_document
        workspace = self.settings.workspace_root / job_id
        workspace.mkdir(mode=0o2770, parents=True)
        workspace.chmod(0o2770)
        return PreparedWorkerWorkspace(
            job_id, workspace, workspace / "schema.json", workspace / "prompt"
        )

    def run_prepared(self, *, prepared, slot, staging, timeout_seconds):
        try:
            return self._run(prepared, slot, staging)
        except Exception as error:
            self.failure = repr(error)
            raise

    def _run(self, prepared, slot, staging):
        job, workspace = prepared.job_id, prepared.workspace
        invocation = json.loads((workspace / "codex-invocation.json").read_bytes())
        input_document = self.frames[job]
        body = json.loads((workspace / REPORT_WORKER_INPUT_PATH).read_bytes())
        manifest = workspace / "codex-image-inputs.json"
        filenames = (
            tuple(
                path.name
                for path in _load_image_inputs(
                    manifest,
                    workspace=workspace,
                    group_id=os.getgid(),
                    expected_plan_id=invocation["plan_id"],
                )
            )
            if manifest.exists()
            else ()
        )
        assert set(input_document["request"]) == {"request_name", "input_sha256", "photo_keys"}
        assert not list(workspace.rglob("report-index.json"))
        self.launches.append((slot.slot_id, body["messages"][0]["text"], filenames))
        result = {
            key: input_document[key]
            for key in (
                "schema_version",
                "protocol_version",
                "job_id",
                "workflow_id",
                "step_run_id",
                "role",
                "artifact",
            )
        } | dict(
            status="ok",
            completed_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            output=dict(
                schema_version="kakao-report-coupling-result/1.0",
                input_sha256=input_document["request"]["input_sha256"],
                groups=[dict(student_message_keys=["M0001"], reply_message_keys=["M0002"])],
                photo_candidates=[],
            ),
        )
        result_path = workspace / "result.json"
        result_path.write_text(json.dumps(result))
        stdout, stderr = staging / "synthetic.stdout", staging / "synthetic.stderr"
        stdout.touch()
        stderr.touch()
        run = WorkerRun(0, result_path, stdout, stderr, "synthetic-report")
        self.completed[job] = run
        return run

    def recover_completed_structured(self, *, job_id, slot, staging):
        self.recovered.append(job_id)
        return self.completed.get(job_id)


class SimulatedReportRunnerLoss(BaseException):
    """Model the Runner disappearing after the canonical file-set rename."""


@pytest.mark.parametrize("batch_case", [True], indirect=True)
def test_actual_runner_shared_claim_accepts_photo_and_reopens_each_student(
    catalog_report_case, monkeypatch, tmp_path
):
    engine, actor, artifacts, request, batches, inputs = catalog_report_case
    now = datetime.now(UTC)
    settings = Settings(
        worker_config=ROOT / "config/worker-slots.example.yaml",
        workspace_root=tmp_path / "report-workspaces",
        staging_root=artifacts.settings.staging_root,
        nas_artifact_root=artifacts.settings.nas_artifact_root,
    )
    instruction = _publish_test_instructions(engine, settings, now)
    _publish_test_preset(engine, instruction=instruction)
    _observe_disposable_support_capacity(engine, now)
    authority = CatalogKakaoReportAuthorizationService(batches.scopes)
    frames = []

    def exchange(_endpoint, value, **_options):
        frames.append(KakaoReportAuthorizationRequest.model_validate(value))
        reply = json.loads(dispatch_kakao_report_authorization(value, authority))
        if reply["status"] == "SUCCESS" and len(frames) == 1:
            changed = value | {"work_sha256": "sha256:" + "a" * 64}
            denied = json.loads(dispatch_kakao_report_authorization(changed, authority))
            assert denied["status"] == "FAILED" and denied["work_sha256"] is None
        return reply

    monkeypatch.setattr(report_client, "exchange_chat_frame", exchange)
    original_prepare = report_client.prepare_kakao_report_execution_context
    endpoint = ChatSocketEndpoint(tmp_path / "unused-test.sock", os.getuid(), os.getgid())
    monkeypatch.setattr(
        runner_module,
        "prepare_kakao_report_execution_context",
        lambda *args, **kwargs: original_prepare(*args, **kwargs, endpoint=endpoint),
    )
    monkeypatch.setattr(
        platform, "grp", SimpleNamespace(getgrnam=lambda _name: SimpleNamespace(gr_gid=os.getgid()))
    )
    adapter = SyntheticReportProcess(settings)
    orchestrator = Orchestrator(engine, settings, adapter)
    runner_settings = _workflow_settings()
    runner = WorkflowRunner(
        engine,
        runner_settings,
        PlatformRoleJobExecutor(engine, runner_settings, orchestrator),
        catalog=FakeWorkflowCatalog(),
        actor_authorizer=_static_actor_authorizer(),
        readiness=ReadyWorkflowRuntime(),
        available_roles=frozenset({"support"}),
    )
    workflow_adapter = KakaoReportWorkflowAdapter(batches.scopes)
    batch_execution = KakaoReportBatchExecution(batches, inputs, artifacts, workflow_adapter)
    batch = batches.create(actor, request, idempotency_key="report-runner-e2e-" + uuid4().hex)
    commit_file_set = platform.commit_file_set_artifact
    committed_paths = []

    def lose_after_first_commit(staged, root):
        path = commit_file_set(staged, root)
        committed_paths.append(path)
        if len(committed_paths) == 1:
            raise SimulatedReportRunnerLoss
        return path

    monkeypatch.setattr(platform, "commit_file_set_artifact", lose_after_first_commit)
    for index in range(2):
        tick = now + timedelta(seconds=10 + 10 * index)
        assert batch_execution.advance_once(now=tick) == "PREPARED"
        assert batch_execution.advance_once(now=tick) == "SUBMITTED"
        child = batches.due(tick)
        assert child.access.child_id == batch.children[index].child_id
        link = child.workflow
        before_launches = len(adapter.launches)
        if index == 0:
            with pytest.raises(SimulatedReportRunnerLoss):
                runner.run_once(link.workflow_id)
            with Session(engine) as session, session.begin():
                original = session.get(WorkflowCommandRecord, link.start_command_id)
                assert original.state == "PROCESSING"
                # Expire this one synthetic command so the normal claim path recovers it.
                original.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        assert runner.run_once(link.workflow_id) is not None
        with Session(engine) as session:
            workflow = session.get(WorkflowInstanceRecord, link.workflow_id)
            command = session.get(WorkflowCommandRecord, link.start_command_id)
            job = session.scalar(
                select(JobRecord).where(JobRecord.request["workflow_id"].astext == link.workflow_id)
            )
            assert workflow.state == "COMPLETED", (
                command.state,
                command.error_code,
                None if job is None else (job.status, job.error_code, job.error_message),
                adapter.failure,
            )
            result = session.get(ArtifactRevisionRecord, job.revision_id)
            lease = session.scalar(
                select(WorkerLeaseRecord).where(WorkerLeaseRecord.job_id == job.job_id)
            )
            assert job.status == "SUCCEEDED" and lease.state == "RELEASED"
            assert lease.pool_key == "support" and lease.worker_slot_id in {
                "01",
                "02",
                "03",
                "04",
                "05",
            }
            assert (
                result.manifest["primary_file"] == REPORT_RESULT_MEMBER
                and "output" not in result.result
            )
        assert batch_execution.advance_once(now=tick) == "DRAFT_READY"
        state = batches.get(actor, request.source_binding_id, batch.batch_id)
        assert state.children[index].state == "DRAFT_READY"
        if index == 0:
            assert state.children[1].state == "WAITING"
        rebuilt = KakaoReportBatchExecution(batches, inputs, artifacts, workflow_adapter)
        reopened = rebuilt.reopen_draft(
            actor, request.source_binding_id, batch.batch_id, child.access.child_id
        )
        assert reopened.draft.groups[0].student_message_keys == ("M0001",)
        assert runner.run_once(link.workflow_id) is None
        assert len(adapter.launches) == before_launches + 1
    assert [launch[1:] for launch in adapter.launches] == [
        ("개별 질문 하나", ("P0001.png",)),
        ("다른 학생 질문", ()),
    ]
    assert len({frame.work_sha256 for frame in frames}) == 2
    assert len(adapter.recovered) == 1
    assert len(committed_paths) == 3 and committed_paths[0] == committed_paths[1]
