"""Owner-scoped draft persistence; no worker or output side effects."""

from collections.abc import Callable

from eom_api_contracts.item_variation_lists import (
    ItemProductionListInput,
    ItemVariationListSummary,
    ItemVariationListView,
    ItemVariationTarget,
    SupportedItemProductionList,
    parse_item_production_list,
)
from eom_identifiers import content_sha256
from eom_orchestrator.database import build_session_factory
from sqlalchemy import Engine, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from eom_api.errors import ApiError
from eom_api.item_variation_list_models import ItemVariationListRecord
from eom_api.services.pagination import CursorCodec, PageResult

_CURSOR_RESOURCE = "item-variation-lists"


def _view(row: ItemVariationListRecord) -> ItemVariationListView:
    return ItemVariationListView(
        list_id=row.list_id,
        version=row.version,
        updated_at=row.updated_at,
        input=parse_item_production_list(row.input_json),
    )


class ItemVariationLists:
    def __init__(
        self,
        engine: Engine,
        fingerprint_key: bytes,
        require_sources: Callable[[tuple[ItemVariationTarget, ...]], None],
    ) -> None:
        self.sessions = build_session_factory(engine)
        self.cursors = CursorCodec(fingerprint_key)
        self.require_sources = require_sources

    @staticmethod
    def _find(
        session: Session, owner: str, list_id: str, *, lock: bool = False
    ) -> ItemVariationListRecord | None:
        statement = select(ItemVariationListRecord).where(
            ItemVariationListRecord.list_id == list_id,
            ItemVariationListRecord.operator_id == owner,
        )
        return session.scalar(statement.with_for_update() if lock else statement)

    @staticmethod
    def _missing() -> ApiError:
        return ApiError(
            404, "ITEM_VARIATION_LIST_NOT_FOUND", "List not found", "No owned list exists."
        )

    def create(
        self, owner: str, key: str, value: SupportedItemProductionList
    ) -> ItemVariationListView:
        list_id = "variationlist_" + content_sha256({"owner": owner, "key": key})[7:39]
        digest = content_sha256(value)
        with self.sessions() as session:
            existing = self._find(session, owner, list_id)
            if existing is not None:
                return self._creation_result(existing, digest)
        if value.targets:
            self.require_sources(value.targets)
        with self.sessions.begin() as session:
            session.execute(
                insert(ItemVariationListRecord)
                .values(
                    list_id=list_id,
                    operator_id=owner,
                    creation_sha256=digest,
                    version=1,
                    input_json=value.model_dump(mode="json"),
                )
                .on_conflict_do_nothing(index_elements=["list_id"])
            )
            row = self._find(session, owner, list_id)
            if row is None:
                raise self._missing()
            return self._creation_result(row, digest)

    @staticmethod
    def _creation_result(row: ItemVariationListRecord, digest: str) -> ItemVariationListView:
        if row.creation_sha256 != digest:
            raise ApiError(
                409,
                "ITEM_VARIATION_LIST_KEY_CONFLICT",
                "List creation differs",
                "This request key already created a list with different inputs.",
            )
        return _view(row)

    def get(self, owner: str, list_id: str) -> ItemVariationListView:
        with self.sessions() as session:
            row = self._find(session, owner, list_id)
            if row is None:
                raise self._missing()
            return _view(row)

    def require_same_version(
        self, session: Session, owner: str, expected: ItemVariationListView
    ) -> None:
        """Fence preparation admission against an edit without locking around remote reads."""
        row = self._find(session, owner, expected.list_id, lock=True)
        if row is None:
            raise self._missing()
        if row.version != expected.version or _view(row).input != expected.input:
            raise self._stale()

    def replace(
        self,
        owner: str,
        list_id: str,
        expected_version: int,
        key: str,
        value: SupportedItemProductionList,
    ) -> ItemVariationListView:
        key_digest = content_sha256(key)
        with self.sessions() as session:
            row = self._find(session, owner, list_id)
            if row is None:
                raise self._missing()
            result = self._replace_result(row, expected_version, key_digest, value)
            if result is not None:
                return result
        if value.targets:
            self.require_sources(value.targets)
        with self.sessions.begin() as session:
            row = self._find(session, owner, list_id, lock=True)
            if row is None:
                raise self._missing()
            result = self._replace_result(row, expected_version, key_digest, value)
            if result is not None:
                return result
            row.version += 1
            row.last_change_key_sha256 = key_digest
            row.input_json = value.model_dump(mode="json")
            session.flush()
            return _view(row)

    @staticmethod
    def _replace_result(
        row: ItemVariationListRecord,
        expected_version: int,
        key_digest: str,
        value: SupportedItemProductionList,
    ) -> ItemVariationListView | None:
        if row.last_change_key_sha256 == key_digest:
            if row.version == expected_version + 1 and _view(row).input == value:
                return _view(row)
            raise ApiError(
                409,
                "ITEM_VARIATION_LIST_KEY_CONFLICT",
                "List update differs",
                "The last request used this key with different inputs.",
            )
        if row.version != expected_version:
            raise ItemVariationLists._stale()
        return None

    @staticmethod
    def _stale() -> ApiError:
        return ApiError(
            412,
            "ITEM_VARIATION_LIST_VERSION_STALE",
            "List has changed",
            "Open the latest list before changing its targets.",
        )

    def recent(
        self, owner: str, *, limit: int, cursor: str | None
    ) -> PageResult[ItemVariationListSummary]:
        resource = f"{_CURSOR_RESOURCE}:{owner}"
        with self.sessions() as session:
            query = select(ItemVariationListRecord).where(
                ItemVariationListRecord.operator_id == owner
            )
            if cursor is not None:
                position = self.cursors.decode(cursor, resource)
                query = query.where(
                    tuple_(ItemVariationListRecord.updated_at, ItemVariationListRecord.list_id)
                    < position
                )
            rows = list(
                session.scalars(
                    query.order_by(
                        ItemVariationListRecord.updated_at.desc(),
                        ItemVariationListRecord.list_id.desc(),
                    ).limit(limit + 1)
                )
            )
            page = rows[:limit]
            more = len(rows) > limit
            next_cursor = (
                self.cursors.encode(resource, page[-1].updated_at, page[-1].list_id)
                if more
                else None
            )
            values = tuple(_view(row) for row in page)
            return PageResult(
                tuple(
                    ItemVariationListSummary(
                        list_id=value.list_id,
                        title=value.input.title,
                        variation_level=(
                            value.input.mode
                            if isinstance(value.input, ItemProductionListInput)
                            else value.input.variation_level
                        ),
                        target_count=len(
                            value.input.entries
                            if isinstance(value.input, ItemProductionListInput)
                            else value.input.targets
                        ),
                        version=value.version,
                        updated_at=value.updated_at,
                    )
                    for value in values
                ),
                next_cursor,
                more,
            )
