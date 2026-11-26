"""Private received-source review DTOs; no provider paths, original content or authority."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId, KakaoRoomId
from .kakao_manual import KakaoManualLeaseId
from .kakao_source import SourceRevisionId
from .kakao_supervised_source import SupervisedSourceOperationId
from .models import FrozenModel, Sha256, UtcDatetime

MAX_SUPERVISED_SOURCE_HISTORY = 32
SourceVersion = Annotated[int, Field(strict=True, ge=1, le=2147483647)]


class SupervisedSourceScope(FrozenModel):
    source_binding_id: KakaoBindingId
    room_id: KakaoRoomId


class SupervisedSourceHead(FrozenModel):
    source_revision_id: SourceRevisionId | None
    resource_version: int = Field(strict=True, ge=0, le=2147483647)

    @model_validator(mode="after")
    def empty_or_exact(self) -> Self:
        if (self.source_revision_id is None) != (self.resource_version == 0):
            raise ValueError("KAKAO_ARCHIVE_SOURCE_PRECONDITION_INVALID")
        return self


class SupervisedSourceEvidencePin(FrozenModel):
    operation_id: SupervisedSourceOperationId
    manual_lease_id: KakaoManualLeaseId
    handoff_sha256: Sha256

    @property
    def idempotency_key(self) -> str:
        return f"kakao:supervised-source:{self.operation_id}"


class SupervisedSourceCandidate(FrozenModel):
    pin: SupervisedSourceEvidencePin
    observed_at: UtcDatetime
    terminal_state: Literal["FILES_RECEIVED", "FAILED", "STOPPED"]
    received_photos: int = Field(strict=True, ge=0, le=6)


class SupervisedSourceReceipt(FrozenModel):
    operation_id: SupervisedSourceOperationId
    source_revision_id: SourceRevisionId
    resource_version: SourceVersion
    observed_at: UtcDatetime
    row_count: int = Field(strict=True, ge=0, le=100000)


class SupervisedSourcePage(FrozenModel):
    scope: SupervisedSourceScope
    head: SupervisedSourceHead
    ready: tuple[SupervisedSourceCandidate, ...] = Field(max_length=MAX_SUPERVISED_SOURCE_HISTORY)
    registered: tuple[SupervisedSourceReceipt, ...] = Field(
        max_length=MAX_SUPERVISED_SOURCE_HISTORY
    )
    truncated: bool = Field(strict=True)

    @model_validator(mode="after")
    def unique_current_history(self) -> Self:
        ids = {v.operation_id for v in self.registered} | {v.pin.operation_id for v in self.ready}
        versions = tuple(v.resource_version for v in self.registered)
        if (
            len(ids) != len(self.ready) + len(self.registered)
            or versions != tuple(sorted(set(versions), reverse=True))
            or (versions and versions[0] > self.head.resource_version)
        ):
            raise ValueError("KAKAO_ARCHIVE_RESULT_INVALID")
        return self


class AdoptSupervisedSource(FrozenModel):
    scope: SupervisedSourceScope
    pin: SupervisedSourceEvidencePin
    expected_head: SupervisedSourceHead

    @model_validator(mode="after")
    def version_can_advance(self) -> Self:
        if self.expected_head.resource_version >= 2147483647:
            raise ValueError("KAKAO_ARCHIVE_SOURCE_PRECONDITION_INVALID")
        return self


class AdoptSupervisedSourceResult(FrozenModel):
    scope: SupervisedSourceScope
    receipt: SupervisedSourceReceipt
    replayed: bool = Field(strict=True)
