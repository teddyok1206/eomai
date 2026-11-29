"""Internal selection evidence from one accepted roster, not a manual-room proof."""

from typing import Literal, Self

from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId, KakaoRoomId
from .kakao_room_intake import ProviderKey
from .kakao_source import CAPTURE_REF
from .models import FrozenModel, Sha256, UtcDatetime
from .validation import validate_contract

ROSTER_ROOM_CAPABILITY_REF = "eom://schemas/kakao-archive/roster-room-capability/1.0"
ROSTER_SELECTED_SCOPE = "ROSTER_SELECTED_ROOM"


class KakaoRosterRoomCapabilityVerification(FrozenModel):
    schema_version: Literal["kakao-roster-room-capability/1.0"] = "kakao-roster-room-capability/1.0"
    source_binding_id: KakaoBindingId
    room_id: KakaoRoomId
    owner_operator_id: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    capability_revision_id: str = Field(pattern=r"^kakaocapabilityrev_[0-9a-f]{32}$")
    adapter_release_sha256: Sha256
    inventory_revision_id: str = Field(pattern=r"^kakaoinventoryrev_[0-9a-f]{32}$")
    inventory: ArtifactMemberPointer
    observed_at: UtcDatetime
    space_key: ProviderKey = Field(repr=False)
    channel_key: ProviderKey = Field(repr=False)
    room_key: ProviderKey = Field(repr=False)
    capability_sha256: Sha256

    @model_validator(mode="after")
    def closed_verification(self) -> Self:
        if (self.inventory.member_path, self.inventory.schema_ref, self.inventory.media_type) != (
            "inventory.json",
            CAPTURE_REF,
            "application/json",
        ):
            raise ValueError("KAKAO_ARCHIVE_ROSTER_CAPABILITY_INVALID")
        validate_contract("kakao-roster-room-capability-v1", self.model_dump(mode="json"))
        return self
