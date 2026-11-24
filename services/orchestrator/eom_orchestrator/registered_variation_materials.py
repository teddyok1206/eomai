"""Workspace input port; the Registry owns identity, access, and native member reads."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal, Protocol

from eom_workflow.control_plane import ResolvedExecutionPlanV43
from eom_workflow.item_production_settings import ItemProductionSettingsWork
from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class RegisteredVariationImage:
    source_ordinal: int
    media_type: Literal["image/png", "image/jpeg"]
    payload: bytes


@dataclass(frozen=True, slots=True)
class RegisteredVariationWorkspaceInputs:
    content: bytes
    images: tuple[RegisteredVariationImage, ...]


class RegisteredVariationWorkspaceReader(Protocol):
    def read(
        self, session: Session, *, plan: ResolvedExecutionPlanV43, maximum_bytes: int
    ) -> RegisteredVariationWorkspaceInputs: ...

    def authorize_settings(
        self, session: Session, *, workflow_id: str, work: ItemProductionSettingsWork
    ) -> None: ...

    def iter_settings_originals(
        self,
        session: Session,
        *,
        work: ItemProductionSettingsWork,
        maximum_bytes: int,
    ) -> Iterator[tuple[int, bytes]]: ...
