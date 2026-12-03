"""Issue registry-owned five-digit references without reusing current legacy aliases."""

from sqlalchemy import Sequence, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from eom_catalog_service.external_item_models import ExternalItemSourceRecord
from eom_catalog_service.models import ItemRecord, ItemRevisionRecord

_REFERENCE_NUMBER = Sequence("item_human_reference_number_seq")


def next_item_human_reference(session: Session) -> str:
    """Concurrent calls obtain different candidates; the Item unique key is authoritative."""
    while True:
        try:
            number = session.execute(select(_REFERENCE_NUMBER.next_value())).scalar_one()
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) == "2200H":
                raise ValueError("ITEM_HUMAN_REFERENCE_NUMBERS_EXHAUSTED") from exc
            raise
        candidate = f"{number:05d}"
        used = session.scalar(
            select(
                or_(
                    select(ItemRecord.item_id)
                    .where(ItemRecord.human_reference_code == candidate)
                    .exists(),
                    select(ExternalItemSourceRecord.source_id)
                    .where(ExternalItemSourceRecord.external_number == candidate)
                    .exists(),
                    select(ItemRevisionRecord.item_revision_id)
                    .where(
                        ItemRevisionRecord.item_type_key == "uploaded-material-item",
                        ItemRevisionRecord.metadata_json["external_number"].astext == candidate,
                    )
                    .exists(),
                )
            )
        )
        if not used:
            return candidate
