"""Disposable, Unix-socket-only PostgreSQL checks for list revision semantics."""

import importlib
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from eom_api.errors import ApiError
from eom_api.services.item_variation_lists import ItemVariationLists
from eom_api_contracts.item_variation_lists import ItemVariationListInput
from eom_identity_service.models import OperatorRecord
from sqlalchemy import URL, create_engine, inspect
from sqlalchemy.orm import Session

from tests.api.test_item_variation_lists import _payload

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
                migration.downgrade()
                assert not inspect(connection).has_table("item_variation_lists")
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
