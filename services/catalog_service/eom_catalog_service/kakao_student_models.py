"""Private student directory: small identity/display revisions, no message content."""

from datetime import datetime

from eom_orchestrator.models import Base
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column


class KakaoStudentRecord(Base):
    __tablename__ = "kakao_students"
    __table_args__ = (
        CheckConstraint("student_id ~ '^kakaostudent_[0-9a-f]{32}$'", name="ck_kakao_student_id"),
        CheckConstraint("resource_version >= 1", name="ck_kakao_student_version"),
        CheckConstraint("state IN ('ACTIVE','RETIRED')", name="ck_kakao_student_state"),
        UniqueConstraint("owner_operator_id", "student_id", name="uq_kakao_student_owner"),
        ForeignKeyConstraint(
            ["student_id", "current_display_revision_id"],
            [
                "kakao_student_display_revisions.student_id",
                "kakao_student_display_revisions.display_revision_id",
            ],
            name="fk_kakao_student_current",
            ondelete="RESTRICT",
            use_alter=True,
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    student_id: Mapped[str] = mapped_column(String(45), primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(
        String(41), ForeignKey("operators.operator_id", ondelete="RESTRICT"), nullable=False
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    resource_version: Mapped[int] = mapped_column(Integer, nullable=False)
    current_display_revision_id: Mapped[str] = mapped_column(String(48), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KakaoStudentDisplayRevisionRecord(Base):
    __tablename__ = "kakao_student_display_revisions"
    __table_args__ = (
        CheckConstraint(
            "display_revision_id ~ '^kakaostudentrev_[0-9a-f]{32}$'",
            name="ck_kakao_student_display_id",
        ),
        CheckConstraint("sha256 ~ '^sha256:[0-9a-f]{64}$'", name="ck_kakao_student_display_hash"),
        CheckConstraint("state IN ('ACTIVE','RETIRED')", name="ck_kakao_student_display_state"),
        CheckConstraint(
            "length(btrim(display_name)) > 0 AND display_name !~ '[[:cntrl:]]'",
            name="ck_kakao_student_display_name",
        ),
        CheckConstraint(
            "(revision_number = 1 AND previous_revision_id IS NULL) OR "
            "(revision_number > 1 AND previous_revision_id IS NOT NULL "
            "AND previous_revision_id <> display_revision_id)",
            name="ck_kakao_student_display_lineage",
        ),
        UniqueConstraint(
            "student_id", "display_revision_id", name="uq_kakao_student_display_parent"
        ),
        UniqueConstraint("student_id", "revision_number", name="uq_kakao_student_display_number"),
        ForeignKeyConstraint(
            ["student_id", "previous_revision_id"],
            [
                "kakao_student_display_revisions.student_id",
                "kakao_student_display_revisions.display_revision_id",
            ],
            name="fk_kakao_student_display_previous",
            ondelete="RESTRICT",
        ),
    )
    display_revision_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    student_id: Mapped[str] = mapped_column(
        String(45), ForeignKey("kakao_students.student_id", ondelete="RESTRICT"), nullable=False
    )
    previous_revision_id: Mapped[str | None] = mapped_column(String(48))
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(41), ForeignKey("operators.operator_id", ondelete="RESTRICT"), nullable=False
    )


class KakaoStudentCommandRecord(Base):
    __tablename__ = "kakao_student_commands"
    __table_args__ = (
        CheckConstraint(
            "command_id ~ '^kakaocommand_[0-9a-f]{32}$'", name="ck_kakao_student_command_id"
        ),
        CheckConstraint(
            "action IN ('CREATE','RENAME','RETIRE')", name="ck_kakao_student_command_action"
        ),
        CheckConstraint(
            "request_sha256 ~ '^sha256:[0-9a-f]{64}$' AND idempotency_key ~ '^[!-~]{16,128}$'",
            name="ck_kakao_student_command_request",
        ),
        UniqueConstraint(
            "owner_operator_id",
            "idempotency_scope",
            "idempotency_key",
            name="uq_kakao_student_command_replay",
        ),
        UniqueConstraint(
            "student_id", "result_display_revision_id", name="uq_kakao_student_command_result"
        ),
        ForeignKeyConstraint(
            ["owner_operator_id", "student_id"],
            ["kakao_students.owner_operator_id", "kakao_students.student_id"],
            name="fk_kakao_student_command_owner",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["student_id", "result_display_revision_id"],
            [
                "kakao_student_display_revisions.student_id",
                "kakao_student_display_revisions.display_revision_id",
            ],
            name="fk_kakao_student_command_result",
            ondelete="RESTRICT",
        ),
    )
    command_id: Mapped[str] = mapped_column(String(45), primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    student_id: Mapped[str] = mapped_column(String(45), nullable=False)
    idempotency_scope: Mapped[str] = mapped_column(String(96), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(71), nullable=False)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    result_display_revision_id: Mapped[str] = mapped_column(String(48), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KakaoRosterSchoolRecord(Base):
    __tablename__ = "kakao_roster_schools"
    __table_args__ = (
        CheckConstraint(
            "school_id ~ '^kakaoschool_[0-9a-f]{32}$'", name="ck_kakao_roster_school_id"
        ),
        CheckConstraint(
            "length(btrim(display_name)) > 0 AND display_name !~ '[[:cntrl:]]' AND "
            "(area IS NULL OR (length(btrim(area)) > 0 AND area !~ '[[:cntrl:]]'))",
            name="ck_kakao_roster_school_label",
        ),
        CheckConstraint(
            "length(normalized_name) > 0 AND ((area IS NULL) = (normalized_area = ''))",
            name="ck_kakao_roster_school_key",
        ),
        UniqueConstraint("owner_operator_id", "school_id", name="uq_kakao_roster_school_owner"),
        UniqueConstraint(
            "owner_operator_id",
            "normalized_name",
            "normalized_area",
            name="uq_kakao_roster_school_key",
        ),
    )

    school_id: Mapped[str] = mapped_column(String(44), primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(
        String(41), ForeignKey("operators.operator_id", ondelete="RESTRICT"), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    area: Mapped[str | None] = mapped_column(String(96))
    normalized_name: Mapped[str] = mapped_column(String(256), nullable=False)
    normalized_area: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(41), ForeignKey("operators.operator_id", ondelete="RESTRICT"), nullable=False
    )


class KakaoRosterStaffGrantRecord(Base):
    """This grants registration/roster access only, never Kakao collection or source reads."""

    __tablename__ = "kakao_roster_staff_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_roster_grant_binding",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "owner_operator_id <> staff_operator_id AND resource_version >= 1 AND "
            "(revoked_at IS NULL OR revoked_at >= granted_at)",
            name="ck_kakao_roster_grant_state",
        ),
        Index(
            "ix_kakao_roster_grants_active_staff",
            "staff_operator_id",
            "source_binding_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    source_binding_id: Mapped[str] = mapped_column(String(45), primary_key=True)
    staff_operator_id: Mapped[str] = mapped_column(
        String(41), ForeignKey("operators.operator_id", ondelete="RESTRICT"), primary_key=True
    )
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    resource_version: Mapped[int] = mapped_column(Integer, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KakaoStudentRosterProfileRecord(Base):
    """One current encrypted number, detached from display revisions and all source artifacts."""

    __tablename__ = "kakao_student_roster_profiles"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_operator_id", "student_id"],
            ["kakao_students.owner_operator_id", "kakao_students.student_id"],
            name="fk_kakao_roster_profile_student",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["owner_operator_id", "source_binding_id"],
            [
                "kakao_channel_bindings.owner_operator_id",
                "kakao_channel_bindings.source_binding_id",
            ],
            name="fk_kakao_roster_profile_binding",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["owner_operator_id", "school_id"],
            ["kakao_roster_schools.owner_operator_id", "kakao_roster_schools.school_id"],
            name="fk_kakao_roster_profile_school",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "resource_version >= 1 AND updated_at >= created_at",
            name="ck_kakao_roster_profile_revision",
        ),
        CheckConstraint(
            "phone_last4 ~ '^[0-9]{4}$' AND seal_key_id ~ '^[A-Za-z0-9_-]{1,32}$' AND "
            "octet_length(sealed_phone) BETWEEN 32 AND 128",
            name="ck_kakao_roster_phone_envelope",
        ),
        Index("ix_kakao_roster_profiles_binding_student", "source_binding_id", "student_id"),
    )

    student_id: Mapped[str] = mapped_column(String(45), primary_key=True)
    owner_operator_id: Mapped[str] = mapped_column(String(41), nullable=False)
    source_binding_id: Mapped[str] = mapped_column(String(45), nullable=False)
    school_id: Mapped[str] = mapped_column(String(44), nullable=False)
    sealed_phone: Mapped[bytes] = mapped_column(LargeBinary(), nullable=False)
    seal_key_id: Mapped[str] = mapped_column(String(32), nullable=False)
    phone_last4: Mapped[str] = mapped_column(String(4), nullable=False)
    resource_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(41), ForeignKey("operators.operator_id", ondelete="RESTRICT"), nullable=False
    )
    updated_by: Mapped[str] = mapped_column(
        String(41), ForeignKey("operators.operator_id", ondelete="RESTRICT"), nullable=False
    )
