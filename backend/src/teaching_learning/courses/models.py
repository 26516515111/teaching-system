"""Persisted courses and student memberships."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from teaching_learning.db import Base, UUIDTimestampMixin
from teaching_learning.identity.models import User


class MembershipStatus(StrEnum):
    ACTIVE = "active"
    REMOVED = "removed"


class Course(UUIDTimestampMixin, Base):
    """A course with exactly one teacher owner and one active invite digest."""

    __tablename__ = "courses"

    teacher_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    subject: Mapped[str] = mapped_column(String(100), nullable=False)
    grade: Mapped[str] = mapped_column(String(100), nullable=False)
    invite_digest: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invite_rotated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    teacher: Mapped[User] = relationship()
    memberships: Mapped[list[CourseMembership]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )


class CourseMembership(UUIDTimestampMixin, Base):
    """A student's unique enrollment in a course."""

    __tablename__ = "course_memberships"
    __table_args__ = (
        UniqueConstraint(
            "course_id", "student_id", name="uq_course_memberships_course_student"
        ),
        Index("ix_course_memberships_student_status", "student_id", "status"),
    )

    course_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[MembershipStatus] = mapped_column(
        Enum(
            MembershipStatus,
            name="course_membership_status",
            values_callable=lambda enum_type: [member.value for member in enum_type],
        ),
        default=MembershipStatus.ACTIVE,
        nullable=False,
    )

    course: Mapped[Course] = relationship(back_populates="memberships")
    student: Mapped[User] = relationship()
