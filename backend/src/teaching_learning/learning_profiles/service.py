from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.assessments.models import (
    Answer,
    AssessmentAttempt,
    Exercise,
    Task,
    Weakness,
)
from teaching_learning.courses.models import CourseMembership, MembershipStatus
from teaching_learning.learning_profiles.schemas import (
    KnowledgePointLearningProfile,
    StudentLearningProfile,
)


async def read_student_learning_profile(
    session: AsyncSession,
    *,
    actor_id: UUID,
    course_id: UUID,
    knowledge_points: list[str] | None = None,
) -> StudentLearningProfile:
    member = await session.scalar(
        select(CourseMembership.id).where(
            CourseMembership.course_id == course_id,
            CourseMembership.student_id == actor_id,
            CourseMembership.status == MembershipStatus.ACTIVE,
        )
    )
    if member is None:
        raise PermissionError("course_membership_required")

    statement = (
        select(Answer, Exercise.knowledge_point, AssessmentAttempt.submitted_at)
        .join(Exercise, Exercise.id == Answer.exercise_id)
        .join(AssessmentAttempt, AssessmentAttempt.id == Answer.attempt_id)
        .join(Task, Task.id == AssessmentAttempt.task_id)
        .where(
            AssessmentAttempt.student_id == actor_id,
            Exercise.task_id == AssessmentAttempt.task_id,
            Task.course_id == course_id,
        )
        .order_by(AssessmentAttempt.submitted_at.desc())
    )
    rows = list((await session.execute(statement)).all())
    weakness_rows = list(
        (
            await session.execute(
                select(Weakness.knowledge_point, Weakness.remediation)
                .join(
                    AssessmentAttempt,
                    AssessmentAttempt.id == Weakness.attempt_id,
                )
                .join(Task, Task.id == AssessmentAttempt.task_id)
                .where(
                    AssessmentAttempt.student_id == actor_id,
                    Task.course_id == course_id,
                )
                .order_by(AssessmentAttempt.submitted_at.desc())
            )
        ).all()
    )
    patterns: dict[str, list[str]] = defaultdict(list)
    for point, remediation in weakness_rows:
        if remediation and remediation not in patterns[point]:
            patterns[point].append(remediation)
    selected = set(knowledge_points or [])
    grouped: dict[str, list[tuple[Answer, datetime]]] = defaultdict(list)
    for answer, point, submitted_at in rows:
        if selected and point not in selected:
            continue
        grouped[point].append((answer, submitted_at))

    profiles: list[KnowledgePointLearningProfile] = []
    for point, values in grouped.items():
        earned = sum((item.score for item, _ in values), Decimal("0"))
        possible = sum((item.possible for item, _ in values), Decimal("0"))
        mastery = float(earned / possible) if possible else None
        recent = values[:10]
        recent_errors = sum(1 for item, _ in recent if item.score < item.possible)
        count = len(values)
        last_review_at = max((when for _, when in values), default=None)
        overdue = bool(
            last_review_at
            and datetime.now(timezone.utc) - last_review_at > timedelta(days=14)
        )
        priority = (
            "insufficient_data"
            if count < 3
            else (
                "high"
                if (mastery is not None and mastery < 0.6) or recent_errors >= 3
                else "medium"
                if (mastery is not None and mastery < 0.8) or overdue
                else "low"
            )
        )
        profiles.append(
            KnowledgePointLearningProfile(
                knowledge_point=point,
                attempt_count=count,
                correct_count=sum(
                    1 for item, _ in values if item.score == item.possible
                ),
                mastery_rate=mastery,
                error_rate=(1 - mastery) if mastery is not None else None,
                recent_error_count=recent_errors,
                last_review_at=last_review_at,
                recent_error_patterns=patterns[point][:10],
                priority=priority,
            )
        )
    profiles.sort(key=lambda item: (item.priority != "high", item.knowledge_point))
    return StudentLearningProfile(
        student_id=actor_id,
        course_id=course_id,
        knowledge_points=profiles,
        snapshot_at=datetime.now(timezone.utc),
        snapshot_version="v1",
    )
