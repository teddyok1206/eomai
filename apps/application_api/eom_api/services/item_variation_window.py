"""Choose new and expired claims without reserving any Orchestrator worker slot."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from eom_api_contracts.item_variation_execution import (
    ItemProductionAdmission,
    ItemVariationAdmission,
)

MAX_ACTIVE_VARIATIONS = 3
GenerationState = Literal["QUEUED", "ADMITTING", "GENERATING", "REGISTERED", "FAILED"]
SupportedAdmission = ItemVariationAdmission | ItemProductionAdmission


@dataclass(frozen=True, slots=True)
class VariationWindowEntry:
    admission: SupportedAdmission
    state: GenerationState
    claim_until: datetime | None = None

    def __post_init__(self) -> None:
        if (self.claim_until is not None) != (self.state == "ADMITTING"):
            raise ValueError("only admitting children carry a claim expiration")
        if self.claim_until is not None and self.claim_until.utcoffset() is None:
            raise ValueError("claim expiry must be timezone-aware")


def choose_variation_admissions(
    ordered_entries: Iterable[VariationWindowEntry],
    *,
    now: datetime,
) -> tuple[SupportedAdmission, ...]:
    """Called within the allocator transaction, over one ordered global snapshot.

    Expired admissions already consume capacity: reissue the same command first.
    Registration releases capacity, even if HWPX output or human review is pending.
    """
    if now.utcoffset() is None:
        raise ValueError("observed time must be timezone-aware")
    expired: list[SupportedAdmission] = []
    next_queued: list[SupportedAdmission] = []
    seen: set[tuple[str, int]] = set()
    active = 0
    for entry in ordered_entries:
        child = entry.admission
        key = (child.run_id, child.ordinal)
        if key in seen:
            raise ValueError("duplicate variation child identity")
        seen.add(key)
        if entry.state in {"ADMITTING", "GENERATING"}:
            active += 1
        if entry.claim_until is not None and now >= entry.claim_until:
            expired.append(child)
        elif entry.state == "QUEUED" and len(next_queued) < MAX_ACTIVE_VARIATIONS:
            next_queued.append(child)
    if active > MAX_ACTIVE_VARIATIONS:
        raise ValueError("variation generation capacity invariant broken")
    return (*expired, *next_queued[: MAX_ACTIVE_VARIATIONS - active])
