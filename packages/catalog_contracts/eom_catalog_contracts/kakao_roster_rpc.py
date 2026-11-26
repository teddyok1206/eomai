"""Narrow roster intent and projection transported by the existing Catalog socket."""

from typing import Annotated, Literal, get_args

from pydantic import ConfigDict, Field, TypeAdapter

from .kakao_archive import KakaoBindingId
from .kakao_archive_rpc import IdempotencyKey, RequestId
from .kakao_student_roster import (
    KakaoRosterRegisterStudent,
    KakaoRosterSchool,
    KakaoRosterSchoolCreate,
    KakaoRosterStudent,
    kakao_roster_school_key,
)
from .kakao_students import KakaoStudentId
from .models import FrozenModel, UtcDatetime
from .validation import validate_contract

KAKAO_ROSTER_OPERATION = "KAKAO_ROSTER"
_CONTRACT = "catalog-kakao-roster-v1"
type OperatorId = Annotated[str, Field(pattern=r"^operator_[0-9a-f]{32}$")]
type Version = Annotated[int, Field(strict=True, ge=0, le=2147483647)]
type KakaoRosterErrorCode = Literal[
    "KAKAO_ARCHIVE_REQUEST_INVALID",
    "KAKAO_ARCHIVE_PERMISSION_DENIED",
    "KAKAO_ARCHIVE_PRECONDITION_FAILED",
    "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT",
    "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND",
    "KAKAO_ARCHIVE_STORED_STUDENT_INVALID",
    "KAKAO_ARCHIVE_RESULT_INVALID",
    "KAKAO_ARCHIVE_RESULT_TOO_LARGE",
    "KAKAO_ROSTER_PHONE_PROTECTION_UNAVAILABLE",
    "CATALOG_APPLICATION_UNAVAILABLE",
    "CATALOG_APPLICATION_INTERNAL_ERROR",
]
KAKAO_ROSTER_ERROR_CODES = frozenset(get_args(KakaoRosterErrorCode.__value__))


class _RosterModel(FrozenModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class RosterChannel(_RosterModel):
    source_binding_id: KakaoBindingId
    display_name: str = Field(min_length=1, max_length=128)
    can_manage_staff: bool = Field(strict=True)


class RosterStaffEntry(_RosterModel):
    operator_id: OperatorId
    username: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    has_qna_role: bool = Field(strict=True)
    granted: bool = Field(strict=True)
    resource_version: Version


class _Binding(_RosterModel):
    source_binding_id: KakaoBindingId


class ListRosterChannels(_RosterModel):
    action: Literal["CHANNELS"]


class FindRosterSchools(_Binding):
    action: Literal["FIND_SCHOOLS"]
    search: str | None = Field(default=None, min_length=1, max_length=128)


class AddRosterSchool(_RosterModel):
    action: Literal["ADD_SCHOOL"]
    command: KakaoRosterSchoolCreate


class ListRosterStudents(_Binding):
    action: Literal["STUDENTS"]
    cursor: KakaoStudentId | None = None


class RosterEnrollment(_RosterModel):
    action: Literal["ENROLL"]
    command: KakaoRosterRegisterStudent = Field(repr=False)


class EnrollRosterStudent(RosterEnrollment):
    idempotency_key: IdempotencyKey


class ListRosterStaff(_Binding):
    action: Literal["STAFF"]


class SetRosterStaff(_Binding):
    action: Literal["SET_STAFF"]
    operator_id: OperatorId
    grant: bool = Field(strict=True)
    expected_resource_version: Version


type KakaoRosterQuery = Annotated[
    ListRosterChannels | FindRosterSchools | ListRosterStudents | ListRosterStaff,
    Field(discriminator="action"),
]
type KakaoRosterMutation = Annotated[
    AddRosterSchool | RosterEnrollment | SetRosterStaff, Field(discriminator="action")
]
type KakaoRosterIntent = Annotated[
    ListRosterChannels
    | FindRosterSchools
    | AddRosterSchool
    | ListRosterStudents
    | EnrollRosterStudent
    | ListRosterStaff
    | SetRosterStaff,
    Field(discriminator="action"),
]


class RosterChannels(_RosterModel):
    action: Literal["CHANNELS"] = "CHANNELS"
    items: tuple[RosterChannel, ...] = Field(max_length=100)


class RosterSchools(_Binding):
    action: Literal["FIND_SCHOOLS"] = "FIND_SCHOOLS"
    items: tuple[KakaoRosterSchool, ...] = Field(max_length=100)


class RosterSchoolAdded(_Binding):
    action: Literal["ADD_SCHOOL"] = "ADD_SCHOOL"
    school: KakaoRosterSchool


class RosterStudents(_Binding):
    action: Literal["STUDENTS"] = "STUDENTS"
    items: tuple[KakaoRosterStudent, ...] = Field(max_length=100)
    next_cursor: KakaoStudentId | None


class RosterEnrolled(_Binding):
    action: Literal["ENROLL"] = "ENROLL"
    student: KakaoRosterStudent


class RosterStaff(_Binding):
    action: Literal["STAFF"] = "STAFF"
    items: tuple[RosterStaffEntry, ...] = Field(max_length=100)


class RosterStaffSet(_Binding):
    action: Literal["SET_STAFF"] = "SET_STAFF"
    operator_id: OperatorId
    granted: bool = Field(strict=True)
    resource_version: Version


type KakaoRosterOutcome = Annotated[
    RosterChannels
    | RosterSchools
    | RosterSchoolAdded
    | RosterStudents
    | RosterEnrolled
    | RosterStaff
    | RosterStaffSet,
    Field(discriminator="action"),
]


class KakaoRosterRequest(_RosterModel):
    operation: Literal["KAKAO_ROSTER"] = "KAKAO_ROSTER"
    request_id: RequestId
    actor_id: OperatorId
    session_id: str = Field(pattern=r"^apisession_[0-9a-f]{32}$")
    authentication_time: UtcDatetime
    intent: KakaoRosterIntent = Field(repr=False)


class KakaoRosterSuccess(_RosterModel):
    operation: Literal["KAKAO_ROSTER"] = "KAKAO_ROSTER"
    request_id: RequestId
    status: Literal["OK"] = "OK"
    outcome: KakaoRosterOutcome


class KakaoRosterFailure(_RosterModel):
    operation: Literal["KAKAO_ROSTER"] = "KAKAO_ROSTER"
    request_id: RequestId
    status: Literal["ERROR"] = "ERROR"
    error_code: KakaoRosterErrorCode


type KakaoRosterReply = Annotated[
    KakaoRosterSuccess | KakaoRosterFailure, Field(discriminator="status")
]
_REPLY: TypeAdapter[KakaoRosterReply] = TypeAdapter(KakaoRosterReply)
_OUTCOME: TypeAdapter[KakaoRosterOutcome] = TypeAdapter(KakaoRosterOutcome)


def validate_roster_wire(value: dict[str, object]) -> None:
    validate_contract(_CONTRACT, value)


def parse_roster_request(value: dict[str, object]) -> KakaoRosterRequest:
    validate_roster_wire(value)
    return KakaoRosterRequest.model_validate(value)


def parse_roster_reply(value: dict[str, object]) -> KakaoRosterReply:
    validate_roster_wire(value)
    return _REPLY.validate_python(value)


def parse_roster_outcome(value: dict[str, object]) -> KakaoRosterOutcome:
    validate_roster_wire(value)
    return _OUTCOME.validate_python(value)


def validate_roster_outcome(intent: KakaoRosterIntent, outcome: KakaoRosterOutcome) -> None:
    invalid = "KAKAO_ARCHIVE_RESULT_INVALID"
    if intent.action != outcome.action:
        raise ValueError(invalid)
    if isinstance(intent, ListRosterChannels):
        if not isinstance(outcome, RosterChannels):
            raise ValueError(invalid)
        ids = [channel.source_binding_id for channel in outcome.items]
        if ids != sorted(set(ids)):
            raise ValueError(invalid)
        return
    if not isinstance(outcome, _Binding):
        raise ValueError(invalid)
    command = (
        intent.command if isinstance(intent, (AddRosterSchool, EnrollRosterStudent)) else intent
    )
    if outcome.source_binding_id != command.source_binding_id:
        raise ValueError(invalid)
    if isinstance(intent, EnrollRosterStudent):
        if (
            not isinstance(outcome, RosterEnrolled)
            or outcome.student.school.school_id != intent.command.school_id
            or outcome.student.display_name != intent.command.display_name
            or outcome.student.phone_last4 != intent.command.phone[-4:]
        ):
            raise ValueError(invalid)
    elif isinstance(intent, AddRosterSchool):
        if not isinstance(outcome, RosterSchoolAdded) or kakao_roster_school_key(
            outcome.school.display_name, outcome.school.area
        ) != kakao_roster_school_key(intent.command.display_name, intent.command.area):
            raise ValueError(invalid)
    elif isinstance(intent, ListRosterStudents):
        if not isinstance(outcome, RosterStudents):
            raise ValueError(invalid)
        ids = [entry.student_id for entry in outcome.items]
        if (
            ids != sorted(set(ids))
            or any(intent.cursor is not None and entry <= intent.cursor for entry in ids)
            or (
                outcome.next_cursor is not None
                and (len(ids) != 100 or outcome.next_cursor != ids[-1])
            )
        ):
            raise ValueError(invalid)
    elif isinstance(intent, SetRosterStaff) and (
        not isinstance(outcome, RosterStaffSet)
        or outcome.operator_id != intent.operator_id
        or outcome.granted != intent.grant
        or outcome.resource_version
        not in {intent.expected_resource_version, intent.expected_resource_version + 1}
    ):
        raise ValueError(invalid)
