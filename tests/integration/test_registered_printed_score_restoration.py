"""Real Registry, exact version/Artifact read, replay and historic evidence on a disposable DB."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from eom_catalog_contracts import AssessmentItemContent
from eom_catalog_service.item_content_import import StructuredItemContentImportService
from eom_catalog_service.models import ItemComponentRecord, ItemRecord, ItemRevisionRecord
from eom_catalog_service.registered_score_restoration import (
    SCORE_RESTORATION,
    PrintedScoreRestoration,
    current_printed_score_successors,
    printed_score_predecessors,
)
from eom_identifiers import content_sha256
from eom_item_registry import RegistryError
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.integration.test_material_coverage_registration_storage import (
    controls as controls,
)
from tests.integration.test_material_coverage_registration_storage import (
    coverage_registration as coverage_registration,
)
from tests.integration.test_material_coverage_registration_storage import (
    guarded_engine as guarded_engine,
)
from tests.integration.test_material_coverage_registration_storage import (
    material_intake as material_intake,
)
from tests.integration.test_material_coverage_registration_storage import (
    registration_case as registration_case,
)
from tests.integration.test_material_native_registration_storage import (
    native_registration_case as native_registration_case,
)

pytestmark = [pytest.mark.integration, pytest.mark.api_integration]


@pytest.mark.parametrize(("printed", "stored"), [("2", 2), ("1.5", "1.5")])
def test_score_successor_is_current_and_exact_but_earlier_content_remains(
    creative_engine, native_registration_case, printed, stored
):
    create, source, _ = native_registration_case
    registration = create()
    item = registration.register_completed(task_id=source.task_id, operator_id=source.operator_id)
    service = StructuredItemContentImportService(creative_engine, registration.settings)
    initial = service.registry.load_item_content(item.item_revision_id)
    assert isinstance(initial, AssessmentItemContent)
    value = initial.model_dump(mode="json")
    value["body"].append(
        dict(
            type="paragraph",
            block_id="block_printed_points",
            purpose="prompt",
            text=f"설명에 맞는 것을 고르시오. [{printed}점]",
        )
    )
    value["score"]["points"] = 20
    with Session(creative_engine) as session:
        original_version = session.get(ItemRevisionRecord, item.item_revision_id).lock_version
    base = service.import_reviewed(
        item.item_revision_id,
        AssessmentItemContent.model_validate(value),
        reviewed_by=source.operator_id,
        review_reason="Disposable fixture for the historical extraction mismatch.",
        expected_version=original_version,
    )
    base_meta = service.registry.inspect_revision(base.item_revision_id)
    corrected = {**value, "score": {"points": stored}}
    if isinstance(stored, str):
        corrected["schema_version"] = "1.1"
    proof = PrintedScoreRestoration(
        base_revision_id=base.item_revision_id,
        base_manifest_sha256=base_meta["manifest_sha256"],
        prior_content_sha256=base.content_sha256,
        old_points=20,
        printed_points=stored,
        corrected_content_sha256=content_sha256(corrected),
    )
    with pytest.raises(ValueError, match="EVIDENCE_CHANGED"):
        service.restore_printed_score(
            proof.model_copy(update={"printed_points": 3}),
            reviewed_by=source.operator_id,
            expected_version=base.resource_version,
        )
    with pytest.raises(RegistryError, match="stale"):
        service.restore_printed_score(proof, reviewed_by=source.operator_id, expected_version=999)
    barrier = Barrier(2)

    def restore():
        barrier.wait(timeout=3)
        return service.restore_printed_score(
            proof, reviewed_by=source.operator_id, expected_version=base.resource_version
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        a, b = (executor.submit(restore) for _ in range(2))
        result = a.result(timeout=15)
        assert result == b.result(timeout=15)
    with Session(creative_engine) as session:
        original = session.get(ItemRevisionRecord, base.item_revision_id)
        current = session.get(ItemRecord, result.item_id)
        assert original.revision_state == "SUPERSEDED"
        assert current.current_revision_id == result.item_revision_id
        assert current_printed_score_successors(session, [base.item_revision_id]) == {
            base.item_revision_id: result.item_revision_id
        }
        assert printed_score_predecessors(session, [result.item_revision_id]) == {
            result.item_revision_id: base.item_revision_id
        }
        assert printed_score_predecessors(session, [base.item_revision_id]) == {}
        component = session.scalar(
            select(ItemComponentRecord).where(
                ItemComponentRecord.item_revision_id == result.item_revision_id,
                ItemComponentRecord.component_type == "ITEM_CONTENT",
            )
        )
        assert component.metadata_json[SCORE_RESTORATION] == proof.model_dump(mode="json")
        # A non-score historical revision is never reinterpreted as a protected origin.
        assert current_printed_score_successors(session, [item.item_revision_id]) == {}
    assert (
        service.registry.load_item_content(base.item_revision_id).model_dump(mode="json") == value
    )
    assert (
        service.registry.load_item_content(result.item_revision_id).model_dump(mode="json")
        == corrected
    )
    assert Decimal(str(stored)) != Decimal(20)
