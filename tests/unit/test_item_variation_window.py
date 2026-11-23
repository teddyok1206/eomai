"""Shared-capacity selection and whole-document order are entirely deterministic."""

from datetime import UTC, datetime, timedelta

import pytest
from eom_api.services.item_variation_window import (
    VariationWindowEntry,
    choose_variation_admissions,
    ordered_variation_assembly,
)
from eom_api_contracts.item_variation_execution import (
    ItemVariationAdmission,
    ItemVariationIndividualOutput,
    ItemVariationRegistration,
    variation_admission_key,
)
from pydantic import ValidationError

from tests.api.test_item_variation_lists import _target

NOW = datetime(2026, 11, 23, tzinfo=UTC)


def admission(ordinal, run="a"):
    run_id = f"variationrun_{run * 32}"
    return ItemVariationAdmission(
        run_id=run_id,
        ordinal=ordinal,
        target=_target(format(ordinal, "x")),
        variation_level="LEVEL_2",
        admission_key=variation_admission_key(run_id, ordinal),
    )


def output(key):
    return ItemVariationIndividualOutput(
        registration=ItemVariationRegistration(
            workflow_id="workflow_" + key * 32,
            item_id="item_" + key * 32,
            item_revision_id="itemrev_" + key * 32,
            item_manifest_sha256="sha256:" + key * 64,
        ),
        build_id="hwpxbuild_" + key * 32,
        output_sha256="sha256:" + key * 64,
    )


def test_initial_window_fills_up_to_three_even_across_runs():
    work = tuple(
        VariationWindowEntry(value, "QUEUED")
        for value in (
            admission(1),
            admission(2),
            admission(1, "b"),
            admission(2, "b"),
        )
    )
    assert choose_variation_admissions(work, now=NOW) == tuple(row.admission for row in work[:3])


def test_no_available_capacity_cannot_overbook_and_expiry_reuses_the_same_key():
    expired = admission(2)
    work = (
        VariationWindowEntry(admission(1), "GENERATING"),
        VariationWindowEntry(expired, "ADMITTING", NOW),
        VariationWindowEntry(admission(3), "ADMITTING", NOW + timedelta(seconds=60)),
        VariationWindowEntry(admission(4), "QUEUED"),
    )
    assert choose_variation_admissions(work, now=NOW) == (expired,)
    assert choose_variation_admissions(work, now=NOW - timedelta(seconds=1)) == ()


def test_registered_and_failed_children_free_window_capacity():
    work = (
        VariationWindowEntry(admission(1), "REGISTERED"),
        VariationWindowEntry(admission(2), "FAILED"),
        VariationWindowEntry(admission(3), "GENERATING"),
        VariationWindowEntry(admission(4), "QUEUED"),
        VariationWindowEntry(admission(5), "QUEUED"),
        VariationWindowEntry(admission(6), "QUEUED"),
    )
    assert choose_variation_admissions(work, now=NOW) == (admission(4), admission(5))


def test_admission_hash_lineage_and_timezone_fail_closed():
    child = admission(1)
    with pytest.raises(ValidationError, match="admission key differs"):
        ItemVariationAdmission.model_validate(
            child.model_dump(mode="json")
            | {"admission_key": variation_admission_key(child.run_id, 2)}
        )
    with pytest.raises(ValueError, match="duplicate"):
        choose_variation_admissions(
            (VariationWindowEntry(child, "QUEUED"), VariationWindowEntry(child, "GENERATING")),
            now=NOW,
        )
    with pytest.raises(ValueError, match="timezone"):
        choose_variation_admissions((), now=NOW.replace(tzinfo=None))


def test_whole_document_requires_every_validated_output_and_uses_input_order():
    work = (admission(1), admission(2), admission(3))
    first, second, third = output("a"), output("b"), output("c")
    assert ordered_variation_assembly(work, [(2, second), (1, first)]) is None
    assert ordered_variation_assembly(work, [(3, third), (1, first), (2, second)]) == (
        first.registration,
        second.registration,
        third.registration,
    )


@pytest.mark.parametrize("entries", [[(1, "1")], [(3, "a")], [(1, "a"), (2, "a")]])
def test_whole_document_refuses_source_reuse_foreign_ordinal_or_duplicate_build(entries):
    with pytest.raises(ValueError, match="foreign or duplicate"):
        ordered_variation_assembly(
            (admission(1), admission(2)),
            [(pos, output(key)) for pos, key in entries],
        )
