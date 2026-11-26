"""Private student registration commands and a contact-minimized read projection."""

import re
import unicodedata
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator

from .kakao_archive import KakaoBindingId, validate_kakao_display_name
from .kakao_students import KakaoStudentId, KakaoStudentRevisionId
from .models import FrozenModel
from .validation import validate_contract

type KakaoSchoolId = Annotated[str, Field(pattern=r"^kakaoschool_[0-9a-f]{32}$")]
_WRITTEN_PHONE = re.compile(r"\+?[0-9 ()-]{7,32}")
_INTERNATIONAL_PHONE = re.compile(r"\+[1-9][0-9]{7,14}")


def normalize_kakao_roster_phone(value: str) -> str:
    """Accept spaces/hyphens, domestic numbers with 0, or explicit international format."""
    if not 7 <= len(value) <= 32:
        raise ValueError("KAKAO_ROSTER_PHONE_INVALID")
    written = unicodedata.normalize("NFKC", value).strip(" ")
    if not _WRITTEN_PHONE.fullmatch(written):
        raise ValueError("KAKAO_ROSTER_PHONE_INVALID")
    compact = re.sub(r"[ ()-]", "", written)
    if compact.startswith("0"):
        if not 9 <= len(compact) <= 11 or compact.startswith("00"):
            raise ValueError("KAKAO_ROSTER_PHONE_INVALID")
        compact = "+82" + compact[1:]
    if not _INTERNATIONAL_PHONE.fullmatch(compact):
        raise ValueError("KAKAO_ROSTER_PHONE_INVALID")
    return compact


def _display_label(value: str) -> str:
    compact = unicodedata.normalize("NFC", validate_kakao_display_name(value)).strip()
    if not compact:
        raise ValueError("KAKAO_ROSTER_LABEL_INVALID")
    return compact


def kakao_roster_school_key(name: str, area: str | None) -> tuple[str, str]:
    """An owner-scoped uniqueness key; never an identity for an individual student."""

    def fold(text: str) -> str:
        return " ".join(unicodedata.normalize("NFKC", _display_label(text)).casefold().split())

    return fold(name), "" if area is None else fold(area)


class _RosterMessage(FrozenModel):
    # FastAPI still maps validation failures to the existing content-free error boundary.
    model_config = ConfigDict(hide_input_in_errors=True)

    @model_validator(mode="after")
    def contract(self) -> Self:
        validate_contract("kakao-student-roster-v1", self.model_dump(mode="json"))
        return self


class _SchoolLabel(_RosterMessage):
    display_name: str = Field(min_length=1, max_length=128)
    area: str | None = Field(default=None, min_length=1, max_length=96)

    _name = field_validator("display_name")(_display_label)

    @field_validator("area")
    @classmethod
    def normalized_optional_area(cls, value: str | None) -> str | None:
        return None if value is None else _display_label(value)


class KakaoRosterSchoolCreate(_SchoolLabel):
    schema_version: Literal["kakao-school-create/1.0"] = "kakao-school-create/1.0"
    source_binding_id: KakaoBindingId


class KakaoRosterSchool(_SchoolLabel):
    schema_version: Literal["kakao-school/1.0"] = "kakao-school/1.0"
    school_id: KakaoSchoolId


class KakaoRosterRegisterStudent(_RosterMessage):
    """Contains a sensitive field. Pass it only to the dedicated Catalog intake boundary."""

    schema_version: Literal["kakao-student-register/1.0"] = "kakao-student-register/1.0"
    source_binding_id: KakaoBindingId
    display_name: str = Field(min_length=1, max_length=128)
    school_id: KakaoSchoolId
    phone: str = Field(repr=False)

    _name = field_validator("display_name")(_display_label)
    _phone = field_validator("phone")(normalize_kakao_roster_phone)


class KakaoRosterStudent(_RosterMessage):
    schema_version: Literal["kakao-student-roster-entry/1.0"] = "kakao-student-roster-entry/1.0"
    student_id: KakaoStudentId
    display_revision_id: KakaoStudentRevisionId
    display_name: str = Field(min_length=1, max_length=128)
    school: KakaoRosterSchool
    phone_last4: str = Field(pattern=r"^[0-9]{4}$")

    _name = field_validator("display_name")(_display_label)
