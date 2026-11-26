"""Private intake shape; a directory projection never contains the full phone."""

from importlib.resources import files
from pathlib import Path

import pytest
from eom_catalog_contracts.kakao_student_roster import (
    KakaoRosterRegisterStudent,
    KakaoRosterSchool,
    KakaoRosterSchoolCreate,
    KakaoRosterStudent,
    kakao_roster_school_key,
    normalize_kakao_roster_phone,
)

BINDING = "kakaobinding_" + "1" * 32
SCHOOL = "kakaoschool_" + "2" * 32


@pytest.mark.parametrize(
    "presented",
    [
        "010-0000-0000",
        "010 0000 0000".translate(str.maketrans("01", "\uff10\uff11")),
        "+82 (10) 0000-0000",
    ],
)
def test_registration_accepts_normal_phone_spelling_but_keeps_it_out_of_repr(presented):
    value = KakaoRosterRegisterStudent(
        source_binding_id=BINDING, display_name=" 합성 학생 ", school_id=SCHOOL, phone=presented
    )
    assert value.phone == "+821000000000" and value.display_name == "합성 학생"
    assert value.phone not in repr(value)
    projected = KakaoRosterStudent(
        student_id="kakaostudent_" + "3" * 32,
        display_revision_id="kakaostudentrev_" + "4" * 32,
        display_name=value.display_name,
        school=KakaoRosterSchool(school_id=SCHOOL, display_name="합성고등학교"),
        phone_last4=value.phone[-4:],
    )
    assert value.phone not in projected.model_dump_json() and "phone" not in projected.model_dump()


@pytest.mark.parametrize("invalid", ["", "12345", "010-0000-0000 ext 1", "=01000000000"])
def test_registration_rejects_non_phone_or_extraneous_content(invalid):
    with pytest.raises(ValueError, match="KAKAO_ROSTER_PHONE_INVALID"):
        normalize_kakao_roster_phone(invalid)


def test_school_normalization_is_owner_local_and_does_not_merge_regions():
    school = KakaoRosterSchoolCreate(
        source_binding_id=BINDING, display_name=" 합성   \uff21 고등학교 ", area=" 합성시 "
    )
    key = kakao_roster_school_key(school.display_name, school.area)
    assert key == kakao_roster_school_key("합성 A 고등학교", "합성시")
    assert key != kakao_roster_school_key("합성 A 고등학교", "다른 합성시")
    assert key != kakao_roster_school_key("합성 A 고등학교", None)


def test_roster_wheel_contract_matches_canonical_and_forbids_unexpected_fields():
    file_name = "student-roster-v1.schema.json"
    root = Path(__file__).resolve().parents[2]
    packaged = files("eom_catalog_contracts").joinpath("resources", "kakao-archive", file_name)
    assert packaged.read_bytes() == (root / "schemas" / "kakao-archive" / file_name).read_bytes()
    with pytest.raises(ValueError, match="extra_forbidden"):
        KakaoRosterSchool.model_validate(
            {"school_id": SCHOOL, "display_name": "합성고등학교", "secret": "not allowed"}
        )
