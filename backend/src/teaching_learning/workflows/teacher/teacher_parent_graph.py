"""教师角色父图的能力声明。"""

from __future__ import annotations

from typing import Any

from teaching_learning.workflows.common.role_parent import build_role_parent_graph
from teaching_learning.workflows.teacher.teacher_state import TeacherParentState


def build_teacher_parent_graph(
    *,
    lesson_plan_graph: Any,
    teacher_exercise_graph: Any,
    checkpointer: Any | None = None,
) -> Any:
    """输入教师能力图，输出只允许教师任务路由的已编译父图。"""

    return build_role_parent_graph(
        state_schema=TeacherParentState,
        role="teacher",
        mode_by_task={
            "teacher_prep": "lesson_plan",
            "lesson_plan": "lesson_plan",
            "teacher_exercise": "teacher_exercise",
        },
        capability_graphs={
            "lesson_plan": lesson_plan_graph,
            "teacher_exercise": teacher_exercise_graph,
        },
        output_keys=(
            "task_id",
            "task_type",
            "status",
            "waiting_reason",
            "version_id",
            "approved_version_id",
            "attention_summary",
            "draft_content",
        ),
        checkpointer=checkpointer,
    )
