"""Validation and response schemas for local identity APIs."""

import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from teaching_learning.identity.models import UserRole

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,32}$")


class RegistrationRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=12, max_length=128)
    role: UserRole
    display_name: str = Field(min_length=1, max_length=100)
    grade: str | None = Field(default=None, max_length=100)
    learning_level: str | None = Field(default=None, max_length=100)
    subject: str | None = Field(default=None, max_length=100)
    teaching_grade: str | None = Field(default=None, max_length=100)
    teaching_style: str | None = Field(default=None, max_length=200)
    verification_code: str = Field(default="000000", min_length=6, max_length=6, pattern=r"^[0-9]{6}$")

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        local, separator, domain = normalized.partition("@")
        if (
            not separator
            or not local
            or not domain
            or "." not in domain
            or any(character.isspace() for character in normalized)
        ):
            raise ValueError("email must be a valid address")
        return normalized

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        normalized = value.strip().lower()
        if USERNAME_PATTERN.fullmatch(normalized) is None:
            raise ValueError(
                "username must contain only letters, numbers, or underscores"
            )
        return normalized

    @field_validator(
        "display_name",
        "grade",
        "learning_level",
        "subject",
        "teaching_grade",
        "teaching_style",
    )
    @classmethod
    def strip_profile_fields(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("profile fields cannot be blank")
        return stripped

    @model_validator(mode="after")
    def reject_fields_for_other_role(self) -> "RegistrationRequest":
        if self.role is UserRole.STUDENT and any(
            value is not None
            for value in (self.subject, self.teaching_grade, self.teaching_style)
        ):
            raise ValueError("student registration cannot set teacher profile fields")
        if self.role is UserRole.TEACHER and any(
            value is not None for value in (self.grade, self.learning_level)
        ):
            raise ValueError("teacher registration cannot set student profile fields")
        return self


class LoginRequest(BaseModel):
    login: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("login")
    @classmethod
    def normalize_login(cls, value: str) -> str:
        return value.strip().lower()


class EmailVerificationRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        local, separator, domain = normalized.partition("@")
        if not separator or not local or not domain or "." not in domain:
            raise ValueError("email must be a valid address")
        return normalized


class EmailVerificationResponse(BaseModel):
    detail: str = "verification_code_sent"
    retry_after_seconds: int


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    username: str
    role: UserRole
    display_name: str
    grade: str | None
    learning_level: str | None
    subject: str | None
    teaching_grade: str | None
    teaching_style: str | None


class MobileLoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserResponse
