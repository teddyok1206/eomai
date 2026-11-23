"""Disposable, Unix-socket-only PostgreSQL checks for list revision semantics."""

import importlib
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from eom_api.errors import ApiError
from eom_api.services.item_variation_lists import ItemVariationLists
from eom_api.services.item_variation_runs import ItemVariationRuns
from eom_api_contracts.item_variation_execution import (
    ItemVariationRegistration,
    ItemVariationRunControls,
    ItemVariationRunInput,
)
from eom_api_contracts.item_variation_lists import ItemVariationListInput
from eom_api_contracts.workflows import WorkflowExpectedResolutionV1
from eom_identity_service.models import OperatorRecord
from sqlalchemy import URL, create_engine, inspect
from sqlalchemy.orm import Session

from tests.api.test_item_variation_lists import _payload, _target

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def disposable():
    configured = os.environ.get("EOM_VARIATION_TEST_SOCKET")
    if not configured:
        pytest.skip("use an explicit disposable variation cluster's private Unix socket")
    socket = Path(configured).resolve(strict=True)
    assert socket.parent.parent == Path("/tmp") and socket.name == "socket"
    assert re.fullmatch(r"eom-variation-postgres\.[A-Za-z0-9]{8}", socket.parent.name)
    assert (socket / ".s.PGSQL.55491").is_socket()
    assert socket.stat().st_mode & 0o077 == 0
    url = URL.create(
        "postgresql+psycopg",
        database="postgres",
        query={"host": str(socket), "port": "55491"},
    )
    admin = create_engine(url)
    schema = "variationtest_" + uuid4().hex
    with admin.begin() as connection:
        assert connection.exec_driver_sql("SELECT inet_server_addr() IS NULL").scalar_one()
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema},pg_catalog"})
    try:
        migration = importlib.import_module(
            "migrations.versions.20261123_0098_item_variation_lists"
        )
        with engine.begin() as connection:
            OperatorRecord.__table__.create(connection)
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                assert inspect(connection).has_table("item_variation_lists")
                assert inspect(connection).has_table("item_variation_run_children")
                migration.downgrade()
                assert not inspect(connection).has_table("item_variation_lists")
                assert not inspect(connection).has_table("item_variation_run_children")
                migration.upgrade()
        actors = tuple("operator_" + uuid4().hex for _ in range(2))
        with Session(engine) as session, session.begin():
            session.add_all(
                OperatorRecord(
                    operator_id=actor,
                    username=actor,
                    normalized_username=actor,
                    display_name="합성 계정",
                    status="ACTIVE",
                    must_change_password=False,
                    created_by="disposable-variation-list-test",
                )
                for actor in actors
            )
        yield engine, actors
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


def test_parallel_creation_converges_and_preserves_owner_and_order(disposable):
    engine, (owner, other) = disposable
    store = ItemVariationLists(engine, b"disposable-cursor", lambda _: None)
    request = ItemVariationListInput.model_validate(_payload())
    barrier = Barrier(4)

    def create(_: int):
        barrier.wait(timeout=10)
        return store.create(owner, "same-create", request)

    with ThreadPoolExecutor(max_workers=4) as pool:
        created = tuple(pool.map(create, range(4)))
    assert len({value.list_id for value in created}) == 1
    assert created[0].input.targets == request.targets
    assert store.get(owner, created[0].list_id) == created[0]
    assert store.recent(other, limit=20, cursor=None).data == ()
    with pytest.raises(ApiError, match="No owned"):
        store.get(other, created[0].list_id)
    with pytest.raises(ApiError) as conflict:
        store.create(owner, "same-create", request.model_copy(update={"title": "다른 이름"}))
    assert conflict.value.status == 409


def test_concurrent_replacements_require_version_and_replay_only_winner(disposable):
    engine, (owner, _) = disposable
    store = ItemVariationLists(engine, b"disposable-cursor", lambda _: None)
    request = ItemVariationListInput.model_validate(_payload())
    created = store.create(owner, "replace-base", request)
    barrier = Barrier(2)

    def update(index: int):
        value = request.model_copy(
            update={"title": f"수정 {index}", "targets": request.targets[::-1]}
        )
        key = f"edit-{index}"
        barrier.wait(timeout=10)
        try:
            return key, value, store.replace(owner, created.list_id, 1, key, value)
        except ApiError as error:
            assert error.status == 412
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = tuple(pool.map(update, range(2)))
    successes = [result for result in outcomes if result is not None]
    assert len(successes) == 1
    key, value, receipt = successes[0]
    assert receipt.version == 2 and receipt.input.targets == request.targets[::-1]
    assert store.replace(owner, created.list_id, 1, key, value) == receipt
    with pytest.raises(ApiError) as conflict:
        store.replace(owner, created.list_id, 1, key, request)
    assert conflict.value.status == 409


def test_durable_three_child_window_reclaims_old_identity_and_frees_slots(disposable):
    engine, (owner, other) = disposable
    lists = ItemVariationLists(engine, b"disposable-cursor", lambda _: None)
    value = ItemVariationListInput.model_validate(
        _payload() | {"targets": [_target(key) for key in "12345"]}
    )
    saved = lists.create(owner, "run-list", value)
    store = ItemVariationRuns(engine)
    controls = ItemVariationRunControls(
        expected_resolution=WorkflowExpectedResolutionV1(
            workflow_definition_key="generic-item-development",
            workflow_definition_version="1.16.0",
            workflow_definition_sha256="sha256:" + "1" * 64,
            content_pack_release_id="packrel_" + "2" * 32,
            content_pack_key="generated-knowledge-item",
            content_pack_version="1.20.19",
            content_pack_bundle_sha256="sha256:" + "3" * 64,
            content_pack_source_tree_sha256="sha256:" + "4" * 64,
            execution_preset_id="execpreset_" + "5" * 32,
            execution_preset_revision_id="execpresetrev_" + "6" * 32,
            execution_preset_key="registered-item-variation-" + value.variation_level.lower(),
            execution_preset_content_sha256="sha256:" + "7" * 64,
        ),
        input=ItemVariationRunInput(
            list_version=saved.version, curriculum_fallback_key="eom.is.large.1"
        ),
        session_id="apisession_" + "8" * 32,
        request_id="webreq_fixture",
        authenticated_at=datetime.now(UTC),
    )
    run_id = store.enqueue(owner, "same-run", saved.list_id, controls=controls)
    newer = lists.replace(
        owner,
        saved.list_id,
        1,
        "edit-while-running",
        value.model_copy(update={"targets": value.targets[::-1]}),
    )
    assert store.enqueue(owner, "same-run", saved.list_id, controls=controls) == run_id
    assert store.replay(owner, "same-run", saved.list_id, controls.input) == run_id
    assert store.get(owner, run_id).list_version == 1
    assert store.latest(owner, saved.list_id).run_id == run_id
    with pytest.raises(ApiError) as unrelated:
        store.get(other, run_id)
    assert unrelated.value.status == 404
    assert newer.version == 2
    with pytest.raises(ApiError) as stale:
        store.enqueue(owner, "new-run-but-stale", saved.list_id, controls=controls)
    assert stale.value.status == 412
    with pytest.raises(ApiError) as unauthorized:
        store.enqueue(other, "cant-start", saved.list_id, controls=controls)
    assert unauthorized.value.status == 404

    barrier = Barrier(3)
    now = datetime.now(UTC)
    lease = timedelta(minutes=2)

    def reserve(_index):
        barrier.wait(timeout=10)
        return ItemVariationRuns(engine).reserve(now, lease=lease)

    with ThreadPoolExecutor(max_workers=3) as pool:
        reservations = tuple(pool.map(reserve, range(3)))
    assert sorted(map(len, reservations)) == [0, 0, 3]
    first = next(result for result in reservations if result)
    assert tuple(claim.admission.target for claim in first) == value.targets[:3]
    assert all(
        claim.controls.expected_resolution == controls.expected_resolution for claim in first
    )
    assert all(claim.admission.run_id == run_id for claim in first)

    workflows = tuple("workflow_" + uuid4().hex for _ in range(4))
    assert store.record_admission(first[0], workflow_id=workflows[0])
    assert store.record_admission(first[1], workflow_id=workflows[1])
    assert store.reserve(now, lease=lease) == ()
    registered = ItemVariationRegistration(
        workflow_id=workflows[0],
        item_id="item_" + "a" * 32,
        item_revision_id="itemrev_" + "a" * 32,
        item_manifest_sha256="sha256:" + "a" * 64,
    )
    assert store.record_registration(registered)
    assert store.record_registration(registered)
    (order,) = store.ready_for_output()
    assert order.registration == registered
    build_id = "hwpxbuild_" + "a" * 32
    assert store.record_output(order, build_id=build_id)
    assert not store.record_output(order, build_id="hwpxbuild_" + "b" * 32)
    assert not store.ready_for_output()
    assert store.get(owner, run_id).children[0].hwpx_build_id == build_id
    assert store.record_workflow_failure(workflows[1], "WORKER_RESULT_INVALID")
    assert store.record_workflow_failure(workflows[1], "WORKER_RESULT_INVALID")
    assert not store.record_workflow_failure(workflows[0], "WORKER_RESULT_INVALID")
    next_claims = ItemVariationRuns(engine).reserve(now + lease, lease=lease)
    assert tuple(claim.admission.ordinal for claim in next_claims) == (3, 4, 5)
    assert next_claims[0].admission == first[2].admission
    assert next_claims[0].token != first[2].token
    assert not store.record_admission(first[2], workflow_id=workflows[2])
    assert store.record_admission(next_claims[0], workflow_id=workflows[2])
    assert store.record_admission_refusal(
        next_claims[1], error_code="ITEM_VARIATION_TARGET_UNAVAILABLE"
    )
