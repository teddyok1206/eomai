"""An administrator's explicit recovery request, never a provider-login assertion."""

from typing import Literal, Self

from pydantic import Field, model_validator

from .kakao_archive import KakaoBindingId
from .models import FrozenModel, Sha256
from .validation import validate_contract


class KakaoPeriodicResume(FrozenModel):
    schema_version: Literal["kakao-periodic-resume/1.0"] = "kakao-periodic-resume/1.0"
    source_binding_id: KakaoBindingId
    window_key: Sha256
    expected_window_version: int = Field(strict=True, ge=1, le=2147483646)
    confirmation_idempotency_key: str = Field(pattern=r"^[!-~]{16,128}$", repr=False)

    @model_validator(mode="after")
    def closed_request(self) -> Self:
        validate_contract("kakao-periodic-resume-v1", self.model_dump(mode="json"))
        return self
