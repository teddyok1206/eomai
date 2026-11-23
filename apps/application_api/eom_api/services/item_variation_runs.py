"""Persist immutable variation orders and reserve a bounded window for the dispatcher."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast
from uuid import uuid4

from eom_api_contracts.item_variation_execution import (
    ItemVariationAdmission,
    ItemVariationRegistration,
    variation_admission_key,
)
from eom_api_contracts.item_variation_lists import (
    ItemVariationListInput,
    ItemVariationTarget,
    VariationLevel,
)
from eom_identifiers import content_sha256
from eom_orchestrator.database import build_session_factory
from sqlalchemy import Engine, Result, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from eom_api.errors import ApiError
from eom_api.item_variation_list_models import ItemVariationListRecord
from eom_api.item_variation_run_models import ItemVariationChildRecord, ItemVariationRunRecord
from eom_api.services.item_variation_window import (
    MAX_ACTIVE_VARIATIONS,
    GenerationState,
    VariationWindowEntry,
    choose_variation_admissions,
)

_ALLOCATOR_FENCE = int(content_sha256("item-variation-generation-window/1")[-15:], 16)
_ACTIVE = ("ADMITTING", "GENERATING")
_WORKFLOW_ID = re.compile(r"workflow_[0-9a-f]{32}")
_ERROR_CODE = re.compile(r"[A-Z][A-Z0-9_]{1,127}")


@dataclass(frozen=True, slots=True)
class VariationClaim:
    operator_id: str
    token: str
    expires_at: datetime
    admission: ItemVariationAdmission


def _admission(
    child: ItemVariationChildRecord, run: ItemVariationRunRecord
) -> ItemVariationAdmission:
    return ItemVariationAdmission(
        run_id=run.run_id,
        ordinal=child.ordinal,
        target=ItemVariationTarget.model_validate(child.target_json),
        variation_level=cast(VariationLevel, run.variation_level),
        admission_key=variation_admission_key(run.run_id, child.ordinal),
    )


class ItemVariationRuns:
    def __init__(self, engine: Engine) -> None:
        self.sessions = build_session_factory(engine)

    def enqueue(self, owner: str, key: str, list_id: str, *, version: int) -> str:
        """Freeze the requested saved version before any child preparation can start."""
        run_id = "variationrun_" + content_sha256({"owner": owner, "key": key})[7:39]
        intent = content_sha256({"list_id": list_id, "version": version})
        with self.sessions.begin() as session:
            saved = session.scalar(
                select(ItemVariationListRecord)
                .where(
                    ItemVariationListRecord.list_id == list_id,
                    ItemVariationListRecord.operator_id == owner,
                )
                .with_for_update()
            )
            if saved is None:
                raise ApiError(
                    404, "ITEM_VARIATION_LIST_NOT_FOUND", "List not found", "No owned list exists."
                )
            # The list lock covers version choice. A concurrent same key for a different
            # list still contends on the run identity; the DB constraint is authoritative.
            existing = session.get(ItemVariationRunRecord, run_id)
            if existing is not None:
                return self._replay(existing, owner, intent)
            if saved.version != version:
                raise ApiError(
                    412,
                    "ITEM_VARIATION_LIST_VERSION_STALE",
                    "List has changed",
                    "Open the saved variation list and check its targets before starting.",
                )
            value = ItemVariationListInput.model_validate(saved.input_json)
            inserted = session.scalar(
                insert(ItemVariationRunRecord)
                .values(
                    run_id=run_id,
                    operator_id=owner,
                    list_id=list_id,
                    list_version=version,
                    title=value.title,
                    variation_level=value.variation_level,
                    target_count=len(value.targets),
                    intent_sha256=intent,
                )
                .on_conflict_do_nothing(index_elements=["run_id"])
                .returning(ItemVariationRunRecord.run_id)
            )
            if inserted is None:
                observed = session.get(ItemVariationRunRecord, run_id)
                if observed is None:
                    raise RuntimeError("variation run vanished during submission")
                return self._replay(observed, owner, intent)
            session.add_all(
                ItemVariationChildRecord(
                    run_id=run_id,
                    ordinal=ordinal,
                    target_json=target.model_dump(mode="json"),
                    state="QUEUED",
                )
                for ordinal, target in enumerate(value.targets, start=1)
            )
        return run_id

    @staticmethod
    def _replay(row: ItemVariationRunRecord, owner: str, intent: str) -> str:
        if row.operator_id != owner or row.intent_sha256 != intent:
            raise ApiError(
                409,
                "ITEM_VARIATION_RUN_KEY_CONFLICT",
                "Run differs",
                "This request key was already used with a different list or version.",
            )
        return row.run_id

    def reserve(self, now: datetime, *, lease: timedelta) -> tuple[VariationClaim, ...]:
        if now.utcoffset() is None or not timedelta(seconds=1) <= lease <= timedelta(minutes=10):
            raise ValueError("invalid variation claim horizon")
        with self.sessions.begin() as session:
            session.execute(select(func.pg_advisory_xact_lock(_ALLOCATOR_FENCE)))
            active = tuple(self._queue_rows(session, _ACTIVE, limit=MAX_ACTIVE_VARIATIONS + 1))
            queued = tuple(self._queue_rows(session, ("QUEUED",), limit=MAX_ACTIVE_VARIATIONS))
            rows = {
                (child.run_id, child.ordinal): (child, run) for child, run in (*active, *queued)
            }
            next_targets = choose_variation_admissions(
                (
                    VariationWindowEntry(
                        _admission(child, run),
                        cast(GenerationState, child.state),
                        child.claim_until,
                    )
                    for child, run in rows.values()
                ),
                now=now,
            )
            claims = []
            for admission in next_targets:
                child, run = rows[(admission.run_id, admission.ordinal)]
                token = uuid4().hex
                child.state, child.claim_token, child.claim_until = "ADMITTING", token, now + lease
                claims.append(VariationClaim(run.operator_id, token, now + lease, admission))
            return tuple(claims)

    @staticmethod
    def _queue_rows(
        session: Session, states: tuple[str, ...], *, limit: int
    ) -> Result[tuple[ItemVariationChildRecord, ItemVariationRunRecord]]:
        return session.execute(
            select(ItemVariationChildRecord, ItemVariationRunRecord)
            .join(
                ItemVariationRunRecord,
                ItemVariationRunRecord.run_id == ItemVariationChildRecord.run_id,
            )
            .where(ItemVariationChildRecord.state.in_(states))
            .order_by(
                ItemVariationChildRecord.queued_at,
                ItemVariationChildRecord.run_id,
                ItemVariationChildRecord.ordinal,
            )
            .limit(limit)
            .with_for_update(of=ItemVariationChildRecord)
        )

    def record_admission(self, claim: VariationClaim, *, workflow_id: str) -> bool:
        """An expired holder can never overwrite the winner's accepted Workflow."""
        if not _WORKFLOW_ID.fullmatch(workflow_id):
            raise ValueError("workflow identity is invalid")
        return self._finish_admission(claim, workflow_id=workflow_id, error_code=None)

    def record_admission_refusal(self, claim: VariationClaim, *, error_code: str) -> bool:
        """Admission contract rejections are terminal; timeouts and disconnects are not."""
        if not _ERROR_CODE.fullmatch(error_code):
            raise ValueError("admission error code is invalid")
        return self._finish_admission(claim, workflow_id=None, error_code=error_code)

    def _finish_admission(
        self, claim: VariationClaim, *, workflow_id: str | None, error_code: str | None
    ) -> bool:
        child = ItemVariationChildRecord
        with self.sessions.begin() as session:
            return (
                session.scalar(
                    update(child)
                    .where(
                        child.run_id == claim.admission.run_id,
                        child.ordinal == claim.admission.ordinal,
                        child.state == "ADMITTING",
                        child.claim_token == claim.token,
                        child.claim_until == claim.expires_at,
                        child.claim_until > func.clock_timestamp(),
                    )
                    .values(
                        state="FAILED" if error_code is not None else "GENERATING",
                        workflow_id=workflow_id,
                        error_code=error_code,
                        claim_token=None,
                        claim_until=None,
                    )
                    .returning(child.ordinal)
                )
                is not None
            )

    def record_registration(self, result: ItemVariationRegistration) -> bool:
        child = ItemVariationChildRecord
        with self.sessions.begin() as session:
            row = session.scalar(
                select(child).where(child.workflow_id == result.workflow_id).with_for_update()
            )
            if row is None:
                return False
            if row.state == "REGISTERED":
                if ItemVariationRegistration.model_validate(row.registration_json) != result:
                    raise ValueError("variation Workflow has a conflicting registration")
                return True
            if row.state != "GENERATING":
                return False
            if ItemVariationTarget.model_validate(row.target_json).item_id == result.item_id:
                raise ValueError("variation Workflow must register a distinct Item")
            row.state, row.registration_json = "REGISTERED", result.model_dump(mode="json")
            return True

    def record_workflow_failure(self, workflow_id: str, error_code: str) -> bool:
        """Only an authoritative terminal Workflow observation releases the window."""
        if not _WORKFLOW_ID.fullmatch(workflow_id) or not _ERROR_CODE.fullmatch(error_code):
            raise ValueError("invalid terminal Workflow evidence")
        child = ItemVariationChildRecord
        with self.sessions.begin() as session:
            row = session.scalar(
                select(child).where(child.workflow_id == workflow_id).with_for_update()
            )
            if row is None:
                return False
            if row.state == "FAILED":
                if row.error_code != error_code:
                    raise ValueError("variation Workflow has conflicting failure evidence")
                return True
            if row.state != "GENERATING":
                return False
            row.state, row.error_code = "FAILED", error_code
            return True
