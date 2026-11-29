"""One immutable room-collection window plan, not a worker task or authority."""

from typing import Annotated, Literal, Self

from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId
from .kakao_archive_binding import KakaoPolicyRevisionId
from .kakao_collection import KakaoCapabilityRevisionId, KakaoRoomCollectionCreate
from .models import FrozenModel, Sha256
from .validation import validate_contract

PERIODIC_PLAN_REF = "eom://schemas/kakao-archive/periodic-plan-v1/1.0"


class KakaoPeriodicPlan(FrozenModel):
    schema_version: Literal["kakao-periodic-plan/1.0"] = "kakao-periodic-plan/1.0"
    window_key: Sha256
    source_binding_id: KakaoBindingId
    inventory_revision_id: Annotated[str, Field(pattern=r"^kakaoinventoryrev_[0-9a-f]{32}$")]
    inventory: ArtifactMemberPointer
    coverage_capability_revision_id: KakaoCapabilityRevisionId
    policy_revision_id: KakaoPolicyRevisionId
    policy_sha256: Sha256
    rooms: tuple[KakaoRoomCollectionCreate, ...] = Field(max_length=10000)

    @model_validator(mode="after")
    def immutable_room_order(self) -> Self:
        if (
            len({row.room_id for row in self.rooms}) != len(self.rooms)
            or len({row.expected_binding_version for row in self.rooms}) > 1
            or any(
                (row.source_binding_id, row.expected_policy_revision_id)
                != (self.source_binding_id, self.policy_revision_id)
                for row in self.rooms
            )
        ):
            raise ValueError("KAKAO_PERIODIC_ROOM_SCOPE_MISMATCH")
        validate_contract("kakao-periodic-plan-v1", self.model_dump(mode="json"))
        return self
