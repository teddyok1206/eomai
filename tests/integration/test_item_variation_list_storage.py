"""Disposable, Unix-socket-only PostgreSQL checks for list revision semantics."""

import importlib
import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock
from uuid import uuid4
from zipfile import ZipFile

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from eom_api.errors import ApiError
from eom_api.runtime_privileges import UPDATE_COLUMN_PRIVILEGES
from eom_api.services.item_variation_lists import ItemVariationLists
from eom_api.services.item_variation_runs import ItemVariationRuns
from eom_api_contracts.item_variation_execution import (
    DirectItemProductionRunInput,
    ItemProductionPreparationRef,
    ItemProductionRunInput,
    ItemVariationRegistration,
    ItemVariationRunControls,
    ItemVariationRunInput,
)
from eom_api_contracts.item_variation_lists import ItemProductionListInput, ItemVariationListInput
from eom_api_contracts.workflows import WorkflowExpectedResolutionV1
from eom_catalog_service.artifacts import CatalogArtifactService
from eom_catalog_service.settings import CatalogSettings
from eom_hwpx_contracts.curated_occurrences import parse_mixed_render_result
from eom_hwpx_contracts.variation_merge import (
    VariationHwpxDocument,
    VariationHwpxDownloadRequest,
    VariationHwpxMergeOrder,
)
from eom_hwpx_manager.errors import HwpxManagerError, HwpxManagerErrorCode
from eom_hwpx_manager.settings import HwpxSettings
from eom_hwpx_manager.variation_merge_delivery import VariationMergeDelivery
from eom_identifiers import canonical_json_bytes, sha256_file
from eom_identity_service.models import (
    OperatorCredentialRecord,
    OperatorRecord,
    OperatorRoleAssignmentRecord,
    PermissionRecord,
    RolePermissionRecord,
    RoleRecord,
)
from eom_identity_service.repository import require_role, seed_builtin_rbac
from eom_operator_identity import PermissionKey, RoleKey
from eom_orchestrator.models import (
    ArtifactRecord,
    ArtifactRevisionRecord,
    JobEventRecord,
    JobRecord,
    ProtocolVersionRecord,
    WorkerSlotRecord,
)
from sqlalchemy import URL, create_engine, inspect
from sqlalchemy.orm import Session

from tests.api.test_item_variation_lists import _payload, _target
from tests.unit.test_item_production_settings import _settings

pytestmark = pytest.mark.integration


@pytest.fixture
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
        configured_migration = importlib.import_module(
            "migrations.versions.20261123_0099_configured_item_production"
        )
        with engine.begin() as connection:
            for model in (
                OperatorRecord,
                ProtocolVersionRecord,
                WorkerSlotRecord,
                JobRecord,
                JobEventRecord,
                ArtifactRecord,
                ArtifactRevisionRecord,
            ):
                model.__table__.create(connection)
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                configured_migration.upgrade()
                assert inspect(connection).has_table("item_production_evidence_preparations")
                configured_migration.downgrade()
                assert inspect(connection).has_table("item_variation_lists")
                assert inspect(connection).has_table("item_variation_run_children")
                migration.downgrade()
                assert not inspect(connection).has_table("item_variation_lists")
                assert not inspect(connection).has_table("item_variation_run_children")
                migration.upgrade()
                configured_migration.upgrade()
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


@pytest.fixture
def disposable_api(disposable):
    owner_engine, actors = disposable
    role = "variation_api_" + uuid4().hex
    tables = ("item_variation_lists", "item_variation_runs", "item_variation_run_children")
    allowed_updates = dict(UPDATE_COLUMN_PRIVILEGES)
    with owner_engine.begin() as connection:
        schema = connection.exec_driver_sql("SELECT current_schema()").scalar_one()
        assert re.fullmatch(r"variationtest_[a-f0-9]{32}", schema)
        connection.exec_driver_sql(f"CREATE ROLE {role} NOLOGIN")
        connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
        for table in tables:
            columns = ", ".join(allowed_updates[table])
            connection.exec_driver_sql(f"GRANT SELECT, INSERT ON {table} TO {role}")
            connection.exec_driver_sql(f"GRANT UPDATE ({columns}) ON {table} TO {role}")
    engine = create_engine(
        owner_engine.url,
        connect_args={"options": f"-csearch_path={schema},pg_catalog -crole={role}"},
    )
    try:
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT current_user").scalar_one() == role
            assert not connection.exec_driver_sql(
                "SELECT has_column_privilege(current_user, 'item_variation_run_children', "
                "'target_json', 'UPDATE') OR "
                "has_column_privilege(current_user, 'item_variation_runs', 'controls_json', "
                "'UPDATE') OR has_table_privilege(current_user, 'jobs', 'INSERT')"
            ).scalar_one()
        yield engine, actors
    finally:
        engine.dispose()
        with owner_engine.begin() as connection:
            connection.exec_driver_sql(f"DROP OWNED BY {role}")
            connection.exec_driver_sql(f"DROP ROLE {role}")


def test_merge_identity_check_does_not_need_credentials(disposable):
    owner_engine, (owner, unassigned) = disposable
    role = "variation_hwpx_" + uuid4().hex
    auth_tables = (
        RoleRecord,
        PermissionRecord,
        RolePermissionRecord,
        OperatorRoleAssignmentRecord,
    )
    with owner_engine.begin() as connection:
        schema = connection.exec_driver_sql("SELECT current_schema()").scalar_one()
        assert re.fullmatch(r"variationtest_[a-f0-9]{32}", schema)
        for model in (*auth_tables, OperatorCredentialRecord):
            model.__table__.create(connection)
        connection.exec_driver_sql(f"CREATE ROLE {role} NOLOGIN")
        connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
        lifecycle = ", ".join(model.__tablename__ for model in (OperatorRecord, *auth_tables))
        connection.exec_driver_sql(f"GRANT SELECT ON {lifecycle} TO {role}")
    engine = create_engine(
        owner_engine.url,
        connect_args={"options": f"-csearch_path={schema},pg_catalog -crole={role}"},
    )
    try:
        with Session(owner_engine) as session, session.begin():
            seed_builtin_rbac(session)
            session.add(
                OperatorRoleAssignmentRecord(
                    operator_role_assignment_id="assignment_" + uuid4().hex,
                    operator_id=owner,
                    role_id=require_role(session, RoleKey.ADMIN).role_id,
                    assigned_by="disposable-variation-test",
                    assigned_at=datetime.now(UTC),
                )
            )
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT current_user").scalar_one() == role
            assert not connection.exec_driver_sql(
                "SELECT has_any_column_privilege(current_user, 'operator_credentials', 'SELECT')"
            ).scalar_one()
        service = VariationMergeDelivery(engine, Mock())
        service._authorize(owner, PermissionKey.HWPX_BUILD_CREATE)
        service._authorize(owner, PermissionKey.HWPX_READ)
        with pytest.raises(HwpxManagerError) as denied:
            service._authorize(unassigned, PermissionKey.HWPX_BUILD_CREATE)
        assert denied.value.code is HwpxManagerErrorCode.HWPX_APPLICATION_REVISION_INELIGIBLE
        with Session(owner_engine) as session, session.begin():
            operator = session.get(OperatorRecord, owner)
            assert operator is not None
            operator.must_change_password = True
        with pytest.raises(HwpxManagerError):
            service._authorize(owner, PermissionKey.HWPX_READ)
    finally:
        engine.dispose()
        with owner_engine.begin() as connection:
            connection.exec_driver_sql(f"DROP OWNED BY {role}")
            connection.exec_driver_sql(f"DROP ROLE {role}")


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


@pytest.mark.parametrize(("mode", "direct"), [("NEW", False), ("SHALLOW", False), ("NEW", True)])
def test_two_configured_children_keep_their_settings_through_registration(
    disposable_api, mode, direct
):
    engine, (owner, _) = disposable_api
    lists = ItemVariationLists(engine, b"disposable-cursor", lambda _: None)
    sources = (None, None) if mode == "NEW" else (_target("1"), _target("2"))
    rows = (
        _settings(),
        _settings().model_copy(update={"topic": "다른 주제", "difficulty": "hard"}),
    )
    draft = ItemProductionListInput.model_validate(
        {
            "schema_version": "item-production-list-input/2.0",
            "title": "설정이 다른 두 문항",
            "mode": mode,
            "guidance": "서로 다른 문항 두 개를 출제합니다."
            if mode == "NEW" and not direct
            else None,
            "entries": [{"source": source, "settings": None} for source in sources],
        }
    )
    saved = lists.create(
        owner,
        "configured-list",
        draft,
    )
    ref = ItemProductionPreparationRef(
        workflow_id="workflow_" + "b" * 32,
        artifact_revision_id="rev_" + "c" * 32,
        artifact_sha256="sha256:" + "d" * 64,
    )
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
            execution_preset_key=(
                "knowledge-grounded-item" if mode == "NEW" else "registered-item-variation-shallow"
            ),
            execution_preset_content_sha256="sha256:" + "7" * 64,
        ),
        input=(
            DirectItemProductionRunInput(
                schema_version="item-production-run-input/3.0", list_version=1
            )
            if direct
            else ItemProductionRunInput(
                schema_version="item-production-run-input/2.0", list_version=1
            )
        ),
        session_id="apisession_" + "8" * 32,
        request_id="webreq_fixture",
        authenticated_at=datetime.now(UTC),
        corpus_key="integrated-science-textbooks",
        preparation=None if direct else ref,
    )
    store = ItemVariationRuns(engine)
    with pytest.raises(ApiError) as missing:
        store.enqueue(
            owner,
            "prepared-run",
            saved.list_id,
            controls=controls,
            prepared_settings=() if direct else rows[:1],
        )
    assert missing.value.error_code == "ITEM_PRODUCTION_SETTINGS_REQUIRED"
    if direct:
        saved = lists.replace(
            owner,
            saved.list_id,
            1,
            "completed-settings",
            draft.model_copy(
                update={
                    "entries": tuple(
                        entry.model_copy(update={"settings": setting})
                        for entry, setting in zip(draft.entries, rows, strict=True)
                    ),
                }
            ),
        )
        with pytest.raises(ApiError) as stale:
            store.enqueue(owner, "prepared-run", saved.list_id, controls=controls)
        assert stale.value.error_code == "ITEM_VARIATION_LIST_VERSION_STALE"
        controls = controls.model_copy(
            update={"input": controls.input.model_copy(update={"list_version": 2})}
        )
        gate = Barrier(2)

        def enqueue_same() -> str:
            gate.wait(timeout=10)
            return ItemVariationRuns(engine).enqueue(
                owner, "prepared-run", saved.list_id, controls=controls
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            claimed = [pool.submit(enqueue_same) for _ in range(2)]
            run_id, duplicate = (work.result(timeout=20) for work in claimed)
        assert run_id == duplicate
    else:
        run_id = store.enqueue(
            owner, "prepared-run", saved.list_id, controls=controls, prepared_settings=rows
        )
    pinned_version = saved.version
    lists.replace(
        owner,
        saved.list_id,
        pinned_version,
        "edited-after-prep",
        draft.model_copy(update={"title": "수정"}),
    )
    restarted = ItemVariationRuns(engine)
    assert restarted.replay(owner, "prepared-run", saved.list_id, controls.input) == run_id
    view = restarted.get(owner, run_id)
    assert view.list_version == pinned_version and view.variation_level == mode
    assert tuple(child.settings for child in view.children) == rows
    claims = restarted.reserve(datetime.now(UTC), lease=timedelta(minutes=2))
    assert tuple(claim.admission.ordinal for claim in claims) == (1, 2)
    for digit, claim, source in zip("ef", claims, sources, strict=True):
        workflow_id = "workflow_" + uuid4().hex
        assert restarted.record_admission(claim, workflow_id=workflow_id)
        receipt = ItemVariationRegistration(
            workflow_id=workflow_id,
            item_id="item_" + digit * 32,
            item_revision_id="itemrev_" + digit * 32,
            item_manifest_sha256="sha256:" + digit * 64,
        )
        if source is not None:
            with pytest.raises(ValueError, match="distinct Item"):
                restarted.record_registration(
                    receipt.model_copy(update={"item_id": source["item_id"]})
                )
        assert restarted.record_registration(receipt)
        assert restarted.record_registration(receipt)
    completed = restarted.get(owner, run_id)
    assert tuple(child.state for child in completed.children) == ("REGISTERED", "REGISTERED")
    assert tuple(child.settings for child in completed.children) == rows
    assert tuple(order.ordinal for order in restarted.ready_for_output()) == (1, 2)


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


def test_durable_three_child_window_reclaims_old_identity_and_frees_slots(disposable_api):
    engine, (owner, other) = disposable_api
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
    assert store.record_admission_retry(
        next_claims[2], error_code="CATALOG_APPLICATION_UNAVAILABLE"
    )
    assert store.get(owner, run_id).children[4].preparation_error_code == (
        "CATALOG_APPLICATION_UNAVAILABLE"
    )
    merge_id = "job_" + "e" * 32
    assert store.record_merge(owner, run_id, job_id=merge_id)
    assert store.merge_pointer(owner, run_id) == (merge_id, None)


def test_real_native_combined_job_recovers_result_without_rendering_twice(disposable, tmp_path):
    engine, (owner, other) = disposable
    builder_python = os.environ.get("EOM_VARIATION_TEST_HWPX_PYTHON")
    if not builder_python:
        pytest.skip("opt in with the separate HWPX Conda interpreter")
    assert Path(builder_python).is_absolute()
    subprocess.run(
        [
            builder_python,
            "-B",
            "-c",
            "import sys; from pathlib import Path; "
            "from tests.hwpx.test_curated_native_merge import source; "
            "p=Path(sys.argv[1]); source(p,'first.hwpx'); source(p,'second.hwpx',second=True)",
            str(tmp_path),
        ],
        check=True,
        timeout=45,
    )
    originals = (tmp_path / "first.hwpx", tmp_path / "second.hwpx")
    order = VariationHwpxMergeOrder(
        run_id="variationrun_" + uuid4().hex,
        operator_id=owner,
        sources=tuple(
            VariationHwpxDocument(
                build_id="hwpxbuild_" + uuid4().hex,
                item_revision_id="itemrev_" + uuid4().hex,
                artifact_id="artifact_" + uuid4().hex,
                artifact_revision_id="rev_" + uuid4().hex,
                sha256=sha256_file(path),
            )
            for path in originals
        ),
    )
    manager, adapter = Mock(), Mock()
    manager.resolve_ordered_output_files.return_value = originals
    adapter.build_may_be_active.return_value = False
    renderer = []
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    adapter.open_workspace.return_value = workspace
    adapter.operation = "render-curated"

    def stage(root, member, path, **kwargs):
        target = root / member
        target.parent.mkdir(exist_ok=True)
        if not target.exists():
            shutil.copyfile(path, target)
        assert sha256_file(target) == kwargs["expected_sha256"]

    def json_file(root, member, value):
        (root / member).write_bytes(canonical_json_bytes(value) + b"\n")

    class SimulatedManagerExit(BaseException):
        pass

    def run(_workspace, *_arguments):
        subprocess.run(
            [
                builder_python,
                "-B",
                "-m",
                "eom_hwpx_builder.cli",
                "render-curated",
                "--request",
                str(workspace / "request.json"),
                "--result",
                str(workspace / "result.json"),
            ],
            check=True,
            timeout=60,
            capture_output=True,
        )
        renderer.append(
            parse_mixed_render_result(json.loads((workspace / "result.json").read_bytes()))
        )
        raise SimulatedManagerExit

    adapter.stage_file.side_effect = stage
    adapter.write_json.side_effect = json_file
    adapter.run.side_effect = run
    nas, staging = tmp_path / "nas", tmp_path / "staging"
    for directory in (nas, staging):
        directory.mkdir()
    service = VariationMergeDelivery(engine, manager)
    service.settings = HwpxSettings(nas_artifact_root=nas)
    service.adapter = adapter
    service.artifacts = CatalogArtifactService(
        engine, CatalogSettings(staging_root=staging, nas_artifact_root=nas)
    )
    service._authorize = Mock()

    job = service.request(order)
    assert service.request(order) == job
    with pytest.raises(HwpxManagerError) as conflict:
        service.request(order.model_copy(update={"sources": order.sources[::-1]}))
    assert conflict.value.code is HwpxManagerErrorCode.HWPX_RESULT_INVALID
    assert service._authorize.call_count == 3
    with pytest.raises(SimulatedManagerExit):
        service.process_next()
    pending = service.queue.read(job, owner=owner, run_id=order.run_id)
    assert pending.status == "CREATED" and renderer[0].status == "SUCCEEDED", renderer[0]
    record = service.process_next()
    assert record is not None and record.state == "SUCCEEDED"
    assert adapter.run.call_count == 1 and service.process_next() is None
    assert renderer[0].section_source_positions == (1, 2)
    assert renderer[0].binary_count == 2
    assert renderer[0].native_equation_count > 0
    assert renderer[0].native_table_count > 0
    assert service.queue.read(job, owner=other, run_id=order.run_id) is None
    request = VariationHwpxDownloadRequest(
        operator_id=owner,
        run_id=order.run_id,
        build_id=record.build_id,
    )
    with pytest.raises(HwpxManagerError):
        service.secure_download(request.model_copy(update={"operator_id": other}))
    download = service.secure_download(request)
    content = b"".join(download.iter_chunks())
    assert content == (workspace / "output/assembled.hwpx").read_bytes()
    with ZipFile(workspace / "output/assembled.hwpx") as package:
        assert len(package.namelist()) > 4
    assert b"".join(service.secure_download(request).iter_chunks()) == content
