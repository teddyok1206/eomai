"""Persist immutable variation orders and reserve a bounded window for the dispatcher."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast
from uuid import uuid4

from eom_api_contracts.item_variation_execution import (
    CONFIGURED_ITEM_PRODUCTION_RUN_SCHEMAS,
    DirectItemProductionRunInput,
    ItemProductionAdmission,
    ItemProductionRunInput,
    ItemVariationAdmission,
    ItemVariationRegistration,
    ItemVariationRunChildView,
    ItemVariationRunControls,
    ItemVariationRunInput,
    ItemVariationRunView,
    SupportedItemProductionRun,
    VariationRunChildState,
    variation_admission_key,
)
from eom_api_contracts.item_variation_lists import (
    ItemAuthoringSettings,
    ItemProductionEntry,
    ItemProductionListInput,
    ItemProductionMode,
    ItemVariationTarget,
    VariationLevel,
    parse_item_production_list,
)
from eom_identifiers import content_sha256
from eom_orchestrator.database import build_session_factory
from sqlalchemy import Engine, Result, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from eom_api.errors import ApiError
from eom_api.item_variation_list_models import ItemVariationListRecord
from eom_api.item_variation_run_models import ItemVariationChildRecord, ItemVariationRunRecord
from eom_api.services.item_variation_generation_request import item_production_preset_key
from eom_api.services.item_variation_window import (
    MAX_ACTIVE_VARIATIONS,
    GenerationState,
    VariationWindowEntry,
    choose_variation_admissions,
)

_ALLOCATOR_FENCE = int(content_sha256("item-variation-generation-window/1")[-15:], 16)
_ACTIVE = ("ADMITTING", "GENERATING")
_WORKFLOW_ID = re.compile(r"workflow_[0-9a-f]{32}")
_HWPX_ID = re.compile(r"hwpxbuild_[0-9a-f]{32}")
_JOB_ID = re.compile(r"job_[0-9a-f]{32}")
_ERROR_CODE = re.compile(r"[A-Z][A-Z0-9_]{1,127}")
MAX_ADMISSION_ATTEMPTS = 3


@dataclass(frozen=True, slots=True)
class VariationClaim:
    operator_id: str
    token: str
    expires_at: datetime
    admission: ItemVariationAdmission | ItemProductionAdmission
    controls: ItemVariationRunControls
    attempt: int = 1


@dataclass(frozen=True, slots=True)
class VariationOutputOrder:
    operator_id: str
    run_id: str
    ordinal: int
    registration: ItemVariationRegistration

    @property
    def key(self) -> str:
        return f"variation:{self.run_id.removeprefix('variationrun_')}:{self.ordinal}:hwpx"


def _saved_entry(
    child: ItemVariationChildRecord, run: ItemVariationRunRecord
) -> ItemVariationTarget | ItemProductionEntry:
    if run.controls_json["input"]["schema_version"] in CONFIGURED_ITEM_PRODUCTION_RUN_SCHEMAS:
        return ItemProductionEntry.model_validate(child.target_json)
    return ItemVariationTarget.model_validate(child.target_json)


def _admission(
    child: ItemVariationChildRecord, run: ItemVariationRunRecord
) -> ItemVariationAdmission | ItemProductionAdmission:
    key = variation_admission_key(run.run_id, child.ordinal)
    entry = _saved_entry(child, run)
    if isinstance(entry, ItemProductionEntry):
        if entry.settings is None:
            raise ValueError("configured Item production has lost its immutable settings")
        return ItemProductionAdmission(
            run_id=run.run_id,
            ordinal=child.ordinal,
            mode=cast(ItemProductionMode, run.variation_level),
            source=entry.source,
            settings=entry.settings,
            admission_key=key,
        )
    return ItemVariationAdmission(
        run_id=run.run_id,
        ordinal=child.ordinal,
        target=entry,
        variation_level=cast(VariationLevel, run.variation_level),
        admission_key=key,
    )


def _child_view(
    child: ItemVariationChildRecord, run: ItemVariationRunRecord
) -> ItemVariationRunChildView:
    entry = _saved_entry(child, run)
    return ItemVariationRunChildView(
        ordinal=child.ordinal,
        source_label=entry.label,
        state=cast(VariationRunChildState, child.state),
        registration=(
            ItemVariationRegistration.model_validate(child.registration_json)
            if child.registration_json is not None
            else None
        ),
        error_code=child.error_code,
        hwpx_build_id=child.hwpx_build_id,
        hwpx_error_code=child.hwpx_error_code,
        settings=entry.settings if isinstance(entry, ItemProductionEntry) else None,
        preparation_error_code=child.admission_error_code,
    )


class ItemVariationRuns:
    def __init__(self, engine: Engine) -> None:
        self.sessions = build_session_factory(engine)

    @staticmethod
    def _run_identity(
        owner: str, key: str, list_id: str, value: SupportedItemProductionRun
    ) -> tuple[str, str]:
        run_id = "variationrun_" + content_sha256({"owner": owner, "key": key})[7:39]
        return run_id, content_sha256({"list_id": list_id, "input": value.model_dump(mode="json")})

    def replay(
        self, owner: str, key: str, list_id: str, value: SupportedItemProductionRun
    ) -> str | None:
        run_id, intent = self._run_identity(owner, key, list_id, value)
        with self.sessions() as session:
            row = session.get(ItemVariationRunRecord, run_id)
            return self._replay(row, owner, intent) if row is not None else None

    def enqueue(
        self,
        owner: str,
        key: str,
        list_id: str,
        *,
        controls: ItemVariationRunControls,
        prepared_settings: tuple[ItemAuthoringSettings, ...] = (),
    ) -> str:
        """Freeze the requested saved version before any child preparation can start."""
        version = controls.input.list_version
        run_id, intent = self._run_identity(owner, key, list_id, controls.input)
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
            value = parse_item_production_list(saved.input_json)
            entries: tuple[ItemVariationTarget | ItemProductionEntry, ...]
            if isinstance(controls.input, DirectItemProductionRunInput):
                if (
                    not isinstance(value, ItemProductionListInput)
                    or value.direct_new_settings() is None
                ):
                    raise ApiError(
                        422,
                        "ITEM_PRODUCTION_SETTINGS_REQUIRED",
                        "Settings required",
                        "Save all direct settings for a new-Item list.",
                    )
                mode, entries = value.mode, value.entries
            elif isinstance(value, ItemProductionListInput):
                if (
                    not isinstance(controls.input, ItemProductionRunInput)
                    or controls.preparation is None
                    or len(value.entries) != len(prepared_settings)
                ):
                    raise ApiError(
                        422,
                        "ITEM_PRODUCTION_SETTINGS_REQUIRED",
                        "Settings required",
                        "Configure every Item before starting.",
                    )
                mode, entries = (
                    value.mode,
                    tuple(
                        ItemProductionEntry(source=entry.source, settings=settings)
                        for entry, settings in zip(value.entries, prepared_settings, strict=True)
                    ),
                )
            else:
                if not isinstance(controls.input, ItemVariationRunInput):
                    raise ApiError(
                        422,
                        "ITEM_PRODUCTION_SETTINGS_REQUIRED",
                        "Settings required",
                        "Save a configured list before starting.",
                    )
                mode, entries = value.variation_level, value.targets
            if controls.expected_resolution.execution_preset_key != item_production_preset_key(
                mode
            ):
                raise ValueError("production run preset differs from the saved mode")
            inserted = session.scalar(
                insert(ItemVariationRunRecord)
                .values(
                    run_id=run_id,
                    operator_id=owner,
                    list_id=list_id,
                    list_version=version,
                    title=value.title,
                    variation_level=mode,
                    target_count=len(entries),
                    controls_json=controls.model_dump(mode="json"),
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
                for ordinal, target in enumerate(entries, start=1)
            )
        return run_id

    def get(self, owner: str, run_id: str) -> ItemVariationRunView:
        with self.sessions() as session:
            run = session.get(ItemVariationRunRecord, run_id)
            if run is None or run.operator_id != owner:
                raise ApiError(
                    404, "ITEM_VARIATION_RUN_NOT_FOUND", "Run not found", "No owned run exists."
                )
            rows = tuple(
                session.scalars(
                    select(ItemVariationChildRecord)
                    .where(ItemVariationChildRecord.run_id == run_id)
                    .order_by(ItemVariationChildRecord.ordinal)
                )
            )
            if len(rows) != run.target_count:
                raise ValueError("variation run order is incomplete")
            return ItemVariationRunView(
                run_id=run_id,
                list_id=run.list_id,
                list_version=run.list_version,
                title=run.title,
                created_at=run.created_at,
                variation_level=cast(ItemProductionMode, run.variation_level),
                children=tuple(_child_view(child, run) for child in rows),
            )

    def latest(self, owner: str, list_id: str) -> ItemVariationRunView:
        with self.sessions() as session:
            run_id = session.scalar(
                select(ItemVariationRunRecord.run_id)
                .where(
                    ItemVariationRunRecord.operator_id == owner,
                    ItemVariationRunRecord.list_id == list_id,
                )
                .order_by(
                    ItemVariationRunRecord.created_at.desc(), ItemVariationRunRecord.run_id.desc()
                )
                .limit(1)
            )
        if run_id is None:
            raise ApiError(
                404, "ITEM_VARIATION_RUN_NOT_FOUND", "Run not found", "No owned run exists."
            )
        return self.get(owner, run_id)

    def ready_for_merge(self) -> tuple[tuple[str, str], ...]:
        r, c = ItemVariationRunRecord, ItemVariationChildRecord
        with self.sessions() as session:
            return tuple(
                (run_id, owner)
                for run_id, owner in session.execute(
                    select(r.run_id, r.operator_id)
                    .where(
                        r.merge_job_id.is_(None),
                        r.merge_error_code.is_(None),
                        ~select(c.run_id)
                        .where(c.run_id == r.run_id, c.hwpx_build_id.is_(None))
                        .exists(),
                    )
                    .order_by(r.created_at, r.run_id)
                    .limit(MAX_ACTIVE_VARIATIONS)
                )
            )

    def merge_pointer(self, owner: str, run_id: str) -> tuple[str | None, str | None]:
        with self.sessions() as session:
            row = session.get(ItemVariationRunRecord, run_id)
            if row is None or row.operator_id != owner:
                raise ApiError(
                    404, "ITEM_VARIATION_RUN_NOT_FOUND", "Run not found", "No owned run exists."
                )
            return row.merge_job_id, row.merge_error_code

    def record_merge(
        self, owner: str, run_id: str, *, job_id: str | None = None, error_code: str | None = None
    ) -> bool:
        if (
            (job_id is None) == (error_code is None)
            or (job_id is not None and not _JOB_ID.fullmatch(job_id))
            or (error_code is not None and not _ERROR_CODE.fullmatch(error_code))
        ):
            raise ValueError("invalid variation merge acknowledgement")
        row = ItemVariationRunRecord
        with self.sessions.begin() as session:
            return (
                session.scalar(
                    update(row)
                    .where(
                        row.run_id == run_id,
                        row.operator_id == owner,
                        row.merge_job_id.is_(None),
                        row.merge_error_code.is_(None),
                    )
                    .values(merge_job_id=job_id, merge_error_code=error_code)
                    .returning(row.run_id)
                )
                is not None
            )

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
                child.admission_attempts += 1
                claims.append(
                    VariationClaim(
                        run.operator_id,
                        token,
                        now + lease,
                        admission,
                        ItemVariationRunControls.model_validate(run.controls_json),
                        child.admission_attempts,
                    )
                )
            return tuple(claims)

    def generating(self) -> tuple[str, ...]:
        with self.sessions() as session:
            return tuple(
                workflow_id
                for workflow_id in session.scalars(
                    select(ItemVariationChildRecord.workflow_id)
                    .where(
                        ItemVariationChildRecord.state == "GENERATING",
                        ItemVariationChildRecord.workflow_id.is_not(None),
                    )
                    .limit(MAX_ACTIVE_VARIATIONS)
                )
                if workflow_id is not None
            )

    def ready_for_output(self) -> tuple[VariationOutputOrder, ...]:
        child = ItemVariationChildRecord
        with self.sessions() as session:
            rows = session.execute(
                select(child, ItemVariationRunRecord.operator_id)
                .join(ItemVariationRunRecord, child.run_id == ItemVariationRunRecord.run_id)
                .where(
                    child.state == "REGISTERED",
                    child.hwpx_build_id.is_(None),
                    child.hwpx_error_code.is_(None),
                )
                .order_by(child.queued_at, child.run_id, child.ordinal)
                .limit(MAX_ACTIVE_VARIATIONS)
            )
            return tuple(
                VariationOutputOrder(
                    owner,
                    row.run_id,
                    row.ordinal,
                    ItemVariationRegistration.model_validate(row.registration_json),
                )
                for row, owner in rows
            )

    def record_output(
        self,
        order: VariationOutputOrder,
        *,
        build_id: str | None = None,
        error_code: str | None = None,
    ) -> bool:
        if (
            (build_id is None) == (error_code is None)
            or (build_id is not None and not _HWPX_ID.fullmatch(build_id))
            or (error_code is not None and not _ERROR_CODE.fullmatch(error_code))
        ):
            raise ValueError("invalid variation output acknowledgement")
        child = ItemVariationChildRecord
        with self.sessions.begin() as session:
            return (
                session.scalar(
                    update(child)
                    .where(
                        child.run_id == order.run_id,
                        child.ordinal == order.ordinal,
                        child.state == "REGISTERED",
                        child.workflow_id == order.registration.workflow_id,
                        child.hwpx_build_id.is_(None),
                        child.hwpx_error_code.is_(None),
                    )
                    .values(hwpx_build_id=build_id, hwpx_error_code=error_code)
                    .returning(child.ordinal)
                )
                is not None
            )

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

    def record_admission_retry(self, claim: VariationClaim, *, error_code: str) -> bool:
        """Reclaim the same idempotency key after a bounded, visible delay."""
        if not _ERROR_CODE.fullmatch(error_code):
            raise ValueError("admission error code is invalid")
        if claim.attempt >= MAX_ADMISSION_ATTEMPTS:
            return self.record_admission_refusal(claim, error_code=error_code)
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
                        claim_until=func.least(
                            child.claim_until, func.clock_timestamp() + timedelta(seconds=15)
                        ),
                        admission_error_code=error_code,
                    )
                    .returning(child.ordinal)
                )
                is not None
            )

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
                        admission_error_code=None,
                        claim_token=None,
                        claim_until=None,
                    )
                    .returning(child.ordinal)
                )
                is not None
            )

    def record_registration(self, result: ItemVariationRegistration) -> bool:
        child, run = ItemVariationChildRecord, ItemVariationRunRecord
        with self.sessions.begin() as session:
            saved = session.execute(
                select(child, run)
                .join(run, run.run_id == child.run_id)
                .where(child.workflow_id == result.workflow_id)
                .with_for_update(of=child)
            ).one_or_none()
            if saved is None:
                return False
            row, parent = saved
            if row.state == "REGISTERED":
                if ItemVariationRegistration.model_validate(row.registration_json) != result:
                    raise ValueError("variation Workflow has a conflicting registration")
                return True
            if row.state != "GENERATING":
                return False
            entry = _saved_entry(row, parent)
            source = entry.source if isinstance(entry, ItemProductionEntry) else entry
            if source is not None and source.item_id == result.item_id:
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
