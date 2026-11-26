"""User selection and immutable source pins; no execution or role grant."""

from typing import Literal, Self

from eom_kakao_archive_contracts.report_coupling import MAX_REPORT_WINDOWS, KakaoReportPeriod
from eom_protocol.artifact_members import ArtifactMemberPointer
from pydantic import Field, StrictBool, model_validator

from .kakao_archive import KakaoBindingId, KakaoRoomId
from .kakao_source import SOURCE_RESOLUTION_REF, SourceRevisionId
from .kakao_students import KakaoStudentId, KakaoStudentRevisionId
from .models import FrozenModel
from .validation import validate_contract

MAX_REPORT_STUDENTS = 20


class KakaoReportBatchCreate(FrozenModel):
    schema_version: Literal["kakao-report-batch-create/1.0"] = "kakao-report-batch-create/1.0"
    source_binding_id: KakaoBindingId
    student_ids: tuple[KakaoStudentId, ...] = Field(min_length=1, max_length=MAX_REPORT_STUDENTS)
    period: KakaoReportPeriod

    @model_validator(mode="after")
    def exact_selection(self) -> Self:
        if len(set(self.student_ids)) != len(self.student_ids):
            raise ValueError("KAKAO_REPORT_STUDENT_DUPLICATED")
        validate_contract("kakao-report-batch-create-v1", self.model_dump(mode="json"))
        return self


class KakaoReportSourcePin(FrozenModel):
    room_id: KakaoRoomId
    mapping_revision_id: str = Field(pattern=r"^kakaomappingrev_[0-9a-f]{32}$")
    source_revision_id: SourceRevisionId
    resource_version: int = Field(strict=True, ge=1, le=2147483647)
    resolution: ArtifactMemberPointer

    @model_validator(mode="after")
    def exact_resolution(self) -> Self:
        if (
            self.resolution.schema_ref,
            self.resolution.media_type,
            self.resolution.member_path,
        ) != (SOURCE_RESOLUTION_REF, "application/json", "resolution.json"):
            raise ValueError("KAKAO_REPORT_SOURCE_PIN_INVALID")
        return self


class KakaoReportStudentSources(FrozenModel):
    """One bounded student scope projected at acceptance, never passed to the model."""

    source_binding_id: KakaoBindingId
    student_id: KakaoStudentId
    display_revision_id: KakaoStudentRevisionId
    period: KakaoReportPeriod
    sources: tuple[KakaoReportSourcePin, ...] = Field(max_length=MAX_REPORT_WINDOWS)
    limit_exceeded: StrictBool

    @model_validator(mode="after")
    def exact_sources(self) -> Self:
        order = tuple((pin.room_id, pin.resource_version) for pin in self.sources)
        if (
            order != tuple(sorted(set(order)))
            or len({pin.source_revision_id for pin in self.sources}) != len(order)
            or (self.limit_exceeded and self.sources)
        ):
            raise ValueError("KAKAO_REPORT_SOURCE_PIN_INVALID")
        return self
