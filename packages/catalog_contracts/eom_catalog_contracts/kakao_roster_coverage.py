"""Private, immutable operator approval of a verified provider list driver."""

from typing import Literal, Self

from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId
from .kakao_collection import KakaoCapabilityRevisionId
from .kakao_manual import KakaoProfileId
from .kakao_room_intake import ProviderKey
from .models import FrozenModel, Sha256, UtcDatetime
from .validation import validate_contract

ROSTER_COVERAGE_APPROVAL_REF = "eom://schemas/kakao-archive/roster-coverage-approval/1.0"
ROSTER_COVERAGE_APPROVAL_ARTIFACT = "control_kakao_roster_coverage"


class KakaoRosterCoverageApproval(FrozenModel):
    schema_version: Literal["kakao-roster-coverage-approval/1.0"] = (
        "kakao-roster-coverage-approval/1.0"
    )
    approved_by: str = Field(pattern=r"^operator_[0-9a-f]{32}$")
    source_binding_id: KakaoBindingId
    profile_id: KakaoProfileId
    space_key: ProviderKey = Field(repr=False)
    channel_key: ProviderKey = Field(repr=False)
    capability_revision_id: KakaoCapabilityRevisionId
    adapter_release_sha256: Sha256
    capability_sha256: Sha256
    approved_at: UtcDatetime

    @model_validator(mode="after")
    def validate_schema(self) -> Self:
        validate_contract("kakao-roster-coverage-approval-v1", self.model_dump(mode="json"))
        return self
