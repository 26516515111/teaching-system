import type {
  Score,
  Task,
  TaskStatus,
  TaskType,
  WaitingReason,
} from "../../api/tasks";

export const terminalStatuses = new Set<TaskStatus>([
  "completed",
  "failed",
  "needs_attention",
]);

export function taskStatusLabel(status: TaskStatus): string {
  return (
    {
      draft: "草稿",
      queued: "排队中",
      running: "生成中",
      waiting_answer: "等待作答",
      waiting_approval: "等待审批",
      completed: "已完成",
      failed: "失败",
      needs_attention: "需要处理",
    } satisfies Record<TaskStatus, string>
  )[status];
}

export function taskTypeLabel(taskType: Task["task_type"]): string {
  if (!taskType) return "任务";
  return (
    {
      teacher_prep: "备课任务",
      lesson_plan: "教案生成",
      teacher_exercise: "教师题目",
      student_review: "复习任务",
      review_material: "复习资料",
      teacher_homework: "教师作业",
      self_exercise: "自主习题",
    } satisfies Record<TaskType, string>
  )[taskType];
}

export function taskWorkflowTitle(taskType: Task["task_type"]): string {
  return `${taskTypeLabel(taskType)}工作流`;
}

export function taskTopic(task: Task, fallback = "未命名主题"): string {
  const snapshot = task.input_snapshot;
  for (const key of ["topic", "learning_goal", "question_text"] as const) {
    const value = snapshot?.[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return fallback;
}

const actionLabels: Record<WaitingReason, string> = {
  answer_required: "完成练习作答",
  homework_attempt_required: "提交教师作业",
  self_exercise_attempt_required: "完成自主习题",
  approval_required: "审批生成内容",
  review_approval_required: "确认复习资料",
  teacher_confirmation_required: "确认教师题目",
  wrong_book_selection_required: "选择要保存的错题",
};

export function currentActionLabel(task: Task): string | null {
  return task.waiting_reason ? actionLabels[task.waiting_reason] : null;
}

export function requiresContentApproval(task: Task): boolean {
  return (
    task.waiting_reason === "approval_required" ||
    task.waiting_reason === "review_approval_required" ||
    task.waiting_reason === "teacher_confirmation_required"
  );
}

export function requiresAnswers(task: Task): boolean {
  return (
    task.waiting_reason === "answer_required" ||
    task.waiting_reason === "homework_attempt_required" ||
    task.waiting_reason === "self_exercise_attempt_required"
  );
}

/** 得分率 0-100，取整 */
export function scorePercent(score: Score): number {
  const total = Number(score.total_possible);
  if (!total) return 0;
  return Math.round((Number(score.total_score) / total) * 100);
}

/** 错误率 0-100，取整 */
export function errorPercent(score: Score): number {
  return Math.round(Number(score.error_rate) * 100);
}

/** 需要当前角色行动的任务 */
export function isActionable(task: Task, role: "teacher" | "student"): boolean {
  return task.owner_role === role && currentActionLabel(task) !== null;
}

/** 聚合全部已完成任务的薄弱知识点（去重，保留 remediation 首见值） */
export function collectWeaknesses(tasks: Task[]) {
  const map = new Map<
    string,
    { knowledge_point: string; remediation: string; courseId: string | null }
  >();
  for (const task of tasks) {
    for (const weakness of task.result?.score?.weaknesses ?? []) {
      if (!map.has(weakness.knowledge_point)) {
        map.set(weakness.knowledge_point, {
          knowledge_point: weakness.knowledge_point,
          remediation: weakness.remediation,
          courseId: task.course_id,
        });
      }
    }
  }
  return [...map.values()];
}
