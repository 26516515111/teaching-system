"""Idempotent local MVP data seed."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import TypedDict

from sqlalchemy import select

import teaching_learning.memory.models  # noqa: F401
from teaching_learning.approvals.models import ContentVersion  # noqa: F401
from teaching_learning.config import get_settings
from teaching_learning.courses.models import (
    Course,
    CourseMembership,
    MembershipStatus,
)
from teaching_learning.courses.service import invite_digest
from teaching_learning.db import get_sessionmaker, utc_now
from teaching_learning.identity.models import User, UserRole
from teaching_learning.identity.security import hash_password
from teaching_learning.knowledge.models import Document, DocumentChunk, DocumentState
from teaching_learning.providers.runtime import embedding_provider, object_storage

SEED_TEACHER_PASSWORD = "TeacherMvp!2026"
SEED_STUDENT_PASSWORD = "StudentMvp!2026"
SEED_INVITE_CODE = "TEACHING-MVP-2026"
SEED_DOCUMENT_TEXT = (
    "Photosynthesis converts light energy into chemical energy. "
    "Plants use carbon dioxide and water to produce glucose and oxygen."
)


class AccountCredential(TypedDict):
    username: str
    password: str


class SeedCredentials(TypedDict):
    teacher: AccountCredential
    student: AccountCredential
    invite_code: str


class SeedResult(SeedCredentials):
    course_id: str
    document_id: str


def seed_credentials() -> SeedCredentials:
    return {
        "teacher": {
            "username": "mvp_teacher",
            "password": SEED_TEACHER_PASSWORD,
        },
        "student": {
            "username": "mvp_student",
            "password": SEED_STUDENT_PASSWORD,
        },
        "invite_code": SEED_INVITE_CODE,
    }


async def _user(*, username: str, role: UserRole) -> User:
    async with get_sessionmaker()() as session:
        existing = await session.scalar(select(User).where(User.username == username))
        if existing is not None:
            return existing
        teacher = role is UserRole.TEACHER
        user = User(
            email=f"{username}@example.invalid",
            username=username,
            password_digest=hash_password(
                SEED_TEACHER_PASSWORD if teacher else SEED_STUDENT_PASSWORD
            ),
            role=role,
            display_name="MVP Teacher" if teacher else "MVP Student",
            grade=None if teacher else "Grade 8",
            learning_level=None if teacher else "developing",
            subject="Science" if teacher else None,
            teaching_grade="Grade 8" if teacher else None,
            teaching_style="clear and practical" if teacher else None,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


async def seed() -> SeedResult:
    settings = get_settings()
    if settings.app_environment == "production":
        raise RuntimeError("seed_is_disabled_in_production")
    teacher = await _user(username="mvp_teacher", role=UserRole.TEACHER)
    student = await _user(username="mvp_student", role=UserRole.STUDENT)
    async with get_sessionmaker()() as session:
        course = await session.scalar(
            select(Course).where(
                Course.teacher_id == teacher.id, Course.name == "MVP Science"
            )
        )
        if course is None:
            course = Course(
                teacher_id=teacher.id,
                name="MVP Science",
                subject="Science",
                grade="Grade 8",
                invite_digest=invite_digest(SEED_INVITE_CODE),
                invite_rotated_at=utc_now(),
            )
            session.add(course)
            await session.flush()
        else:
            course.invite_digest = invite_digest(SEED_INVITE_CODE)
        membership = await session.scalar(
            select(CourseMembership).where(
                CourseMembership.course_id == course.id,
                CourseMembership.student_id == student.id,
            )
        )
        if membership is None:
            session.add(
                CourseMembership(
                    course_id=course.id,
                    student_id=student.id,
                    status=MembershipStatus.ACTIVE,
                )
            )
        else:
            membership.status = MembershipStatus.ACTIVE

        document = await session.scalar(
            select(Document).where(
                Document.course_id == course.id,
                Document.original_filename == "mvp-photosynthesis.txt",
            )
        )
        data = SEED_DOCUMENT_TEXT.encode("utf-8")
        storage = object_storage(settings)
        embedder = embedding_provider(settings)
        key = storage.put_bytes("mvp-photosynthesis.txt", data)
        if document is None:
            document = Document(
                course_id=course.id,
                uploader_id=teacher.id,
                original_filename="mvp-photosynthesis.txt",
                mime_type="text/plain",
                content_hash=hashlib.sha256(data).hexdigest(),
                storage_key=key,
                state=DocumentState.READY,
                error_summary=None,
                ingestion_fingerprint=f"seed-{embedder.model_key}",
            )
            session.add(document)
            await session.flush()
        chunk = await session.scalar(
            select(DocumentChunk).where(
                DocumentChunk.document_id == document.id,
                DocumentChunk.ordinal == 0,
            )
        )
        if chunk is None:
            vector = (await embedder.embed([SEED_DOCUMENT_TEXT]))[0]
            session.add(
                DocumentChunk(
                    document_id=document.id,
                    ordinal=0,
                    text=SEED_DOCUMENT_TEXT,
                    source_location={"kind": "seed", "paragraph": 1},
                    chunk_metadata={"seed": True},
                    content_hash=hashlib.sha256(data).hexdigest(),
                    embedding=vector,
                )
            )
        document.state = DocumentState.READY
        document.error_summary = None
        document.ingestion_fingerprint = f"seed-{embedder.model_key}"
        await session.commit()
        return {
            **seed_credentials(),
            "course_id": str(course.id),
            "document_id": str(document.id),
        }


def main() -> None:
    result = asyncio.run(seed())
    # 启动日志只输出演示数据标识，密码仅由显式的本地配置提供。
    safe_result = {
        "course_id": result["course_id"],
        "document_id": result["document_id"],
        "invite_code": result["invite_code"],
        "teacher_username": result["teacher"]["username"],
        "student_username": result["student"]["username"],
    }
    print(json.dumps(safe_result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
