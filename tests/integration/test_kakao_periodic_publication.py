"""Exact plan publication/recovery with disposable PostgreSQL and synthetic local files."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from eom_catalog_contracts.kakao_periodic import KakaoPeriodicPlan
from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_periodic_plan import PeriodicCheckpoint, PeriodicCollectionPlan
from eom_catalog_service.kakao_periodic_publication import publish_periodic_plan, read_periodic_plan
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.file_set_control_artifacts import ControlFileSetPublisher
from eom_orchestrator.models import JobRecord
from eom_orchestrator.settings import Settings
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.integration.test_catalog_artifact_created_recovery import _settings
from tests.unit.test_kakao_periodic_plan import make_plan

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


@pytest.fixture
def boundary(integration_engine, tmp_path):
    settings = _settings(tmp_path)
    base = make_plan().spec.model_dump(mode="json")
    base["window_key"] = "sha256:" + uuid4().hex + uuid4().hex
    return SimpleNamespace(
        engine=integration_engine,
        publisher=ControlFileSetPublisher(
            integration_engine,
            Settings(
                staging_root=settings.staging_root, nas_artifact_root=settings.nas_artifact_root
            ),
        ),
        artifacts=CatalogArtifactService(integration_engine, settings),
        plan=PeriodicCollectionPlan(KakaoPeriodicPlan.model_validate(base)),
    )


def allow():
    pass  # Synthetic application boundary, no live channel/operator permission implied.


def write(boundary, *, authorization=allow, plan=None):
    return publish_periodic_plan(
        boundary.plan if plan is None else plan,
        publisher=boundary.publisher,
        source_commit="a" * 40,
        authorize=authorization,
    )


def read(boundary, pointer, *, authorization=allow, expected_binding=None):
    plan = boundary.plan
    return read_periodic_plan(
        pointer,
        expected_binding_id=expected_binding or plan.spec.source_binding_id,
        expected_window_key=plan.window_key,
        artifacts=boundary.artifacts,
        authorize=authorization,
    )


def jobs(boundary):
    key = "kakao:periodic-plan:" + boundary.plan.window_key.removeprefix("sha256:")
    with Session(boundary.engine) as session:
        return list(session.scalars(select(JobRecord).where(JobRecord.idempotency_key == key)))


def test_concurrent_periodic_window_publication_uses_one_job_and_one_immutable_plan(boundary):
    barrier = Barrier(2)

    def worker():
        barrier.wait(timeout=5)
        return write(boundary)

    with ThreadPoolExecutor(max_workers=2) as threads:
        a, b = threads.submit(worker), threads.submit(worker)
        first, second = a.result(timeout=20), b.result(timeout=20)
    assert first == second
    restored = read(boundary, first)
    assert restored == boundary.plan
    assert PeriodicCheckpoint(restored.plan_sha256).next(restored, authorized_session=True)[0] == (
        boundary.plan.room_key(0)
    )
    (stored,) = jobs(boundary)
    assert stored.status == "SUCCEEDED"
    assert len(stored.request["members"]) == 1
    assert set(stored.request["members"][0]) == {
        "file_name",
        "sha256",
        "bytes",
        "schema_ref",
        "media_type",
    }


def test_plan_publication_loss_after_commit_replays_original_and_conflicts_with_new_pin(boundary):
    calls = 0

    def interrupted():
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("synthetic caller lost the commit response")

    with pytest.raises(RuntimeError, match="lost the commit response"):
        write(boundary, authorization=interrupted)
    (first,) = jobs(boundary)
    assert first.status == "SUCCEEDED"
    stored = write(boundary)
    assert (first.logical_artifact_id, first.revision_id) == (
        stored.artifact_id,
        stored.artifact_revision_id,
    )
    old = boundary.plan.spec
    new = KakaoPeriodicPlan.model_validate(
        old.model_dump(mode="json") | {"inventory_revision_id": "kakaoinventoryrev_" + "9" * 32}
    )
    with pytest.raises(ControlPlaneError):
        write(boundary, plan=PeriodicCollectionPlan(new))
    assert read(boundary, stored) == boundary.plan
    assert len(jobs(boundary)) == 1


def test_plan_recovery_rechecks_authority_and_rejects_cross_binding_and_dangling_pointers(boundary):
    def denied():
        raise PermissionError("synthetic permission revoked")

    with pytest.raises(PermissionError):
        write(boundary, authorization=denied)
    assert jobs(boundary) == []
    stored = write(boundary)
    with pytest.raises(KakaoArchiveError, match="PERIODIC_PLAN_INVALID"):
        read(boundary, stored, expected_binding="kakaobinding_" + "f" * 32)
    for corrupt in ({"artifact_revision_id": "rev_" + "a" * 32}, {"sha256": "sha256:" + "a" * 64}):
        with pytest.raises(KakaoArchiveError, match="PERIODIC_PLAN_INVALID"):
            read(boundary, stored.model_copy(update=corrupt))
    calls = 0

    def revoked_after_io():
        nonlocal calls
        calls += 1
        if calls == 2:
            denied()

    with pytest.raises(PermissionError):
        read(boundary, stored, authorization=revoked_after_io)
    assert read(boundary, stored) == boundary.plan
