"""学生角色父图的能力声明。"""

from __future__ import annotations

from typing import Any

from teaching_learning.workflows.common.role_parent import build_role_parent_graph
from teaching_learning.workflows.student.student_state import StudentParentState


def build_student_parent_graph(
    *,
    review_material_graph: Any,
    teacher_homework_graph: Any,
    self_exercise_graph: Any,
    checkpointer: Any | None = None,
) -> Any:
    """输入学生能力图，输出只允许学生任务路由的已编译父图。"""

    return build_role_parent_graph(
        state_schema=StudentParentState,
        role="student",
        mode_by_task={
            "student_review": "review_material",
            "review_material": "review_material",
            "teacher_homework": "teacher_homework",
            "self_exercise": "self_exercise",
        },
        capability_graphs={
            "review_material": review_material_graph,
            "teacher_homework": teacher_homework_graph,
            "self_exercise": self_exercise_graph,
        },
        output_keys=(
            "task_id",
            "task_type",
            "status",
            "version_id",
            "approved_version_id",
            "attention_summary",
        ),
        checkpointer=checkpointer,
    )
