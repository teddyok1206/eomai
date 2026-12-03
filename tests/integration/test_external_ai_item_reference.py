"""Five-digit allocation under concurrent transactions on a private Unix-socket DB."""

import os
import re
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from eom_catalog_service.external_item_models import ExternalItemSourceRecord
from eom_catalog_service.item_human_reference import next_item_human_reference
from eom_catalog_service.models import ItemRecord
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

pytestmark = pytest.mark.integration


def test_external_ai_allocator_skips_existing_codes_and_allocates_once_per_concurrent_item():
    location = os.environ.get("EOM_EXTERNAL_AI_TEST_DATABASE_URL")
    if not location:
        pytest.skip("Requires a separately created disposable Unix-socket DB")
    url = make_url(location)
    socket = Path(str(url.query.get("host", "")))
    assert (
        url.host is None
        and socket.is_absolute()
        and socket.is_dir()
        and socket.stat().st_uid == os.geteuid()
        and stat.S_IMODE(socket.stat().st_mode) == 0o700
        and socket.parent.name.startswith("eom-external-ai-pg.")
        and url.database == "eom_external_ai_checks"
    )
    engine = create_engine(url)
    actor = "external-ai-fixture"
    started = Barrier(8)

    def allocate(_):
        with Session(engine) as session, session.begin():
            started.wait(timeout=15)
            code = next_item_human_reference(session)
            session.add(
                ItemRecord(
                    item_id="item_" + uuid4().hex,
                    human_reference_code=code,
                    intake_channel="EXTERNAL_AI",
                    lifecycle_state="ACTIVE",
                    created_by=actor,
                )
            )
            return code

    try:
        with Session(engine) as session, session.begin():
            assert session.scalar(text("select current_database()")) == url.database
            assert (
                session.scalar(text("select version_num from alembic_version")) == "20261203_0113"
            )
            session.add(
                ItemRecord(
                    item_id="item_" + uuid4().hex,
                    human_reference_code="99999",
                    lifecycle_state="ACTIVE",
                    created_by=actor,
                )
            )
            session.add(
                ExternalItemSourceRecord(
                    source_id="extitem_" + uuid4().hex,
                    source_namespace="fixture",
                    external_number="99998",
                    created_by=actor,
                )
            )
        with ThreadPoolExecutor(max_workers=8) as pool:
            values = list(pool.map(allocate, range(8)))
        assert set(values) == {str(n) for n in range(99990, 99998)}
        assert all(re.fullmatch(r"[0-9]{5}", code) for code in values)
        with Session(engine) as session:
            query = select(ItemRecord.human_reference_code).where(
                ItemRecord.intake_channel == "EXTERNAL_AI", ItemRecord.created_by == actor
            )
            assert set(session.scalars(query)) == set(values)
            session.execute(text("SET LOCAL enable_seqscan = off"))
            query_plan = "\n".join(
                session.scalars(
                    text(
                        "EXPLAIN SELECT item_revision_id FROM item_revisions "
                        "WHERE item_type_key = 'uploaded-material-item' "
                        "AND metadata_json ->> 'external_number' = '99999'"
                    )
                )
            )
            assert "ix_native_material_original_number" in query_plan
    finally:
        engine.dispose()
