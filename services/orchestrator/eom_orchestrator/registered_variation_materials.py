"""Workspace input port; the Registry owns identity, access, and native member reads."""

from dataclasses import dataclass
from typing import Literal, Protocol

from eom_workflow.control_plane import ResolvedExecutionPlanV43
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
