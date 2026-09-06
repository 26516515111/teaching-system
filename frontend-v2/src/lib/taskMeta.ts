import type { Task, TaskStatus, TaskType, UserRole } from "../api";

export const taskStatusLabels: Record<TaskStatus, string> = {
  draft: "草稿", queued: "排队中", running: "生成中", waiting_answer: "等待作答",
  waiting_approval: "等待审批", completed: "已完成", failed: "失败", needs_attention: "需要处理",
};
export const taskTypeLabels: Record<TaskType, string> = {
  student_review: "复习资料", teacher_prep: "教师备课", lesson_plan: "教学设计",
  teacher_exercise: "课堂练习", review_material: "复习材料", teacher_homework: "课后作业", self_exercise: "自主练习",
};
export const terminalStatuses = new Set<TaskStatus>(["completed", "failed"]);
export function taskTypeLabel(type: TaskType | null) { return type ? taskTypeLabels[type] : "学习任务"; }
export function taskStatusLabel(status: TaskStatus) { return taskStatusLabels[status]; }
export function taskTopic(task: Task, fallback = "未命名主题") {
  const value = task.input_snapshot?.topic ?? task.input_snapshot?.title;
  return typeof value === "string" && value.trim() ? value : fallback;
}
export function isActionable(task: Task, role: UserRole) {
  if (task.owner_role !== role) return false;
  if (role === "student") return task.status === "waiting_answer" || task.waiting_reason === "wrong_book_selection_required";
  return task.status === "waiting_approval" || task.status === "needs_attention";
}
export function progressFor(status: TaskStatus) {
  return ({ draft: 8, queued: 18, running: 56, waiting_answer: 72, waiting_approval: 82, completed: 100, failed: 100, needs_attention: 72 })[status];
}
export function scorePercent(task: Task) {
  const score = task.result?.score;
  if (!score || Number(score.total_possible) === 0) return 0;
  return Math.round(Number(score.total_score) / Number(score.total_possible) * 100);
}
