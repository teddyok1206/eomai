"""Small Studio projections of the Catalog's roster intent and outcome."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, TypeAdapter

from eom_web_gui.contracts import WebModel
from eom_web_gui.kakao_archive_contracts import BindingId, Label
from eom_web_gui.kakao_student_contracts import StudentId, StudentRevisionId

type StaffId = Annotated[str, Field(pattern=r"^operator_[0-9a-f]{32}$")]
type SchoolId = Annotated[str, Field(pattern=r"^kakaoschool_[0-9a-f]{32}$")]
type Version = Annotated[int, Field(strict=True, ge=0, le=2147483647)]


class _Private(WebModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class ChannelQuery(_Private):
    action: Literal["CHANNELS"]


class _Scoped(_Private):
    source_binding_id: BindingId


class SchoolQuery(_Scoped):
    action: Literal["FIND_SCHOOLS"]
    search: str | None = Field(default=None, min_length=1, max_length=128)


class SchoolCreate(_Scoped):
    schema_version: Literal["kakao-school-create/1.0"]
    display_name: Label
    area: str | None = Field(default=None, min_length=1, max_length=96)


class SchoolCommand(_Private):
    action: Literal["ADD_SCHOOL"]
    command: SchoolCreate


class StudentQuery(_Scoped):
    action: Literal["STUDENTS"]
    cursor: StudentId | None = None


class StudentRegister(_Scoped):
    schema_version: Literal["kakao-student-register/1.0"]
    display_name: Label
    school_id: SchoolId
    phone: str = Field(min_length=7, max_length=32, repr=False)


class EnrollCommand(_Private):
    action: Literal["ENROLL"]
    command: StudentRegister = Field(repr=False)


class StaffQuery(_Scoped):
    action: Literal["STAFF"]


class StaffCommand(_Scoped):
    action: Literal["SET_STAFF"]
    operator_id: StaffId
    grant: bool = Field(strict=True)
    expected_resource_version: Version


type RosterQuery = Annotated[
    ChannelQuery | SchoolQuery | StudentQuery | StaffQuery, Field(discriminator="action")
]
type RosterMutation = Annotated[
    SchoolCommand | EnrollCommand | StaffCommand,
    Field(discriminator="action"),
]
type RosterIntent = RosterQuery | RosterMutation


class ChannelInfo(_Scoped):
    display_name: Label
    can_manage_staff: bool = Field(strict=True)


class SchoolInfo(_Private):
    schema_version: Literal["kakao-school/1.0"]
    school_id: SchoolId
    display_name: Label
    area: str | None = Field(min_length=1, max_length=96)


class StudentInfo(_Private):
    schema_version: Literal["kakao-student-roster-entry/1.0"]
    student_id: StudentId
    display_revision_id: StudentRevisionId
    display_name: Label
    school: SchoolInfo
    phone_last4: str = Field(pattern=r"^[0-9]{4}$")


class StaffInfo(_Private):
    operator_id: StaffId
    username: str = Field(min_length=1, max_length=64)
    display_name: Label
    has_qna_role: bool = Field(strict=True)
    granted: bool = Field(strict=True)
    resource_version: Version


class ChannelList(_Private):
    action: Literal["CHANNELS"]
    items: tuple[ChannelInfo, ...] = Field(max_length=100)


class SchoolList(_Scoped):
    action: Literal["FIND_SCHOOLS"]
    items: tuple[SchoolInfo, ...] = Field(max_length=100)


class SchoolAdded(_Scoped):
    action: Literal["ADD_SCHOOL"]
    school: SchoolInfo


class StudentList(_Scoped):
    action: Literal["STUDENTS"]
    items: tuple[StudentInfo, ...] = Field(max_length=100)
    next_cursor: StudentId | None


class StudentEnrolled(_Scoped):
    action: Literal["ENROLL"]
    student: StudentInfo


class StaffList(_Scoped):
    action: Literal["STAFF"]
    items: tuple[StaffInfo, ...] = Field(max_length=100)


class StaffSet(_Scoped):
    action: Literal["SET_STAFF"]
    operator_id: StaffId
    granted: bool = Field(strict=True)
    resource_version: Version


type RosterOutcome = Annotated[
    ChannelList | SchoolList | SchoolAdded | StudentList | StudentEnrolled | StaffList | StaffSet,
    Field(discriminator="action"),
]
_OUTCOME: TypeAdapter[RosterOutcome] = TypeAdapter(RosterOutcome)


def roster_outcome(intent: RosterIntent, value: object) -> RosterOutcome:
    result = _OUTCOME.validate_python(value)
    if result.action != intent.action:
        raise ValueError("different roster action")
    requested = intent.command if isinstance(intent, (SchoolCommand, EnrollCommand)) else intent
    if isinstance(requested, _Scoped) and (
        not isinstance(result, _Scoped) or result.source_binding_id != requested.source_binding_id
    ):
        raise ValueError("different roster channel")
    if isinstance(intent, EnrollCommand) and (
        not isinstance(result, StudentEnrolled)
        or result.student.school.school_id != intent.command.school_id
    ):
        raise ValueError("different student school")
    if isinstance(intent, StaffCommand) and (
        not isinstance(result, StaffSet)
        or result.operator_id != intent.operator_id
        or result.granted != intent.grant
    ):
        raise ValueError("different roster staff")
    return result
