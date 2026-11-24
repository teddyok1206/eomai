"""Shared-capacity selection stays deterministic across orders and retries."""

from datetime import UTC, datetime, timedelta

import pytest
from eom_api.services.item_variation_window import (
    VariationWindowEntry,
    choose_variation_admissions,
)
from eom_api_contracts.item_variation_execution import (
    ItemVariationAdmission,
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
        variation_level="DEEP",
        admission_key=variation_admission_key(run_id, ordinal),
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
