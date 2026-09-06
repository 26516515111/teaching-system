import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";

import { ApiProblem } from "../../api/client";
import { getCourse, rotateCourseInvite } from "../../api/courses";
import {
  deleteTask,
  listTaskDeletions,
  listTasks,
  type Task,
} from "../../api/tasks";
import type { AppOutletContext } from "../../app/AppShell";
import { Problem } from "../auth/LoginPage";
import { TaskCreateDialog } from "../tasks/TaskCreateDialog";
import {
  isActionable,
  taskStatusLabel,
  taskTopic,
  taskTypeLabel,
  terminalStatuses,
} from "../tasks/taskMeta";
import { TaskProgress } from "../tasks/TaskProgress";
import { DocumentPanel } from "./DocumentPanel";

export function CoursePage() {
  const { courseId = "" } = useParams();
  const { user } = useOutletContext<AppOutletContext>();
  const client = useQueryClient();
  const [inviteCode, setInviteCode] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [taskToDelete, setTaskToDelete] = useState<Task | null>(null);
  const inviteMutation = useMutation({
    mutationFn: () => rotateCourseInvite(courseId),
    onSuccess: (result) => {
      setInviteCode(result.invite_code);
      setCopied(false);
    },
  });
  const deleteMutation = useMutation({
    mutationFn: (taskId: string) => deleteTask(taskId),
    onSuccess: async (_deleted, taskId) => {
      client.setQueryData<Task[]>(["tasks"], (rows) =>
        rows?.filter((task) => task.id !== taskId),
      );
      client.removeQueries({ queryKey: ["tasks", taskId] });
      client.removeQueries({ queryKey: ["tasks", taskId, "approval"] });
      setTaskToDelete(null);
      await client.invalidateQueries({ queryKey: ["tasks"] });
      await client.invalidateQueries({
        queryKey: ["task-deletions", courseId],
      });
    },
  });
  const course = useQuery({
    queryKey: ["courses", courseId],
    queryFn: () => getCourse(courseId),
    enabled: Boolean(courseId),
  });
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });
  const deletions = useQuery({
    queryKey: ["task-deletions", courseId],
    queryFn: () => listTaskDeletions(courseId),
    enabled: user.role === "teacher" && Boolean(courseId),
  });
  if (course.isPending) return <p role="status">正在载入课程…</p>;
  if (course.error instanceof ApiProblem && course.error.status === 404)
    return (
      <section>
        <h1>课程不存在</h1>
        <p>该课程可能已被删除，或链接不正确。</p>
        <Link to="/courses">返回课程列表</Link>
      </section>
    );
  if (course.error) return <Problem error={course.error} />;
  if (!course.data) return <p>课程不存在。</p>;
  const courseTasks = (tasks.data ?? [])
    .filter((task) => task.course_id === courseId)
    .sort((a, b) => {
      const actionableA = isActionable(a, user.role) ? 0 : 1;
      const actionableB = isActionable(b, user.role) ? 0 : 1;
      if (actionableA !== actionableB) return actionableA - actionableB;
      return (
        (terminalStatuses.has(a.status) ? 1 : 0) -
        (terminalStatuses.has(b.status) ? 1 : 0)
      );
    })
    .slice(0, 6);
  const canDelete = (task: Task) =>
    user.role === "teacher" &&
    task.owner_id === user.id &&
    ["teacher_prep", "lesson_plan"].includes(task.task_type ?? "") &&
    ["draft", "failed", "completed"].includes(task.status);
  return (
    <section>
      <Link to="/courses">返回课程</Link>
      <div className="course-heading">
        <div>
          <h1 className="page-title">{course.data.name}</h1>
          <p className="page-subtitle">
            {course.data.subject} · {course.data.grade}
          </p>
        </div>
        <TaskCreateDialog courseId={courseId} role={user.role} />
      </div>
      {user.role === "teacher" && (
        <section
          className="invite-panel"
          aria-labelledby="course-invite-heading"
        >
          <div>
            <h2 id="course-invite-heading">课程邀请码</h2>
            <p className="muted">
              生成后发给学生；再次生成会立即使旧邀请码失效。
            </p>
          </div>
          {inviteCode ? (
            <div className="invite-code-row">
              <code>{inviteCode}</code>
              <button
                type="button"
                className="icon-label"
                title="复制邀请码"
                onClick={() => {
                  void navigator.clipboard?.writeText(inviteCode);
                  setCopied(true);
                }}
              >
                {copied ? (
                  <Check size={16} aria-hidden="true" />
                ) : (
                  <Copy size={16} aria-hidden="true" />
                )}
                {copied ? "已复制" : "复制"}
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="icon-label"
              title="生成新邀请码"
              onClick={() => inviteMutation.mutate()}
              disabled={inviteMutation.isPending}
            >
              <RefreshCw size={16} aria-hidden="true" />
              {inviteMutation.isPending ? "正在生成…" : "生成新邀请码"}
            </button>
          )}
          <Problem error={inviteMutation.error} />
        </section>
      )}
      <DocumentPanel courseId={courseId} canManage={user.role === "teacher"} />
      <div className="sec-title">
        <h2>任务</h2>
        <span>需要行动的排在最前</span>
      </div>
      {courseTasks.length === 0 ? (
        <p className="muted">该课程还没有任务，点击右上角创建一个。</p>
      ) : (
        <div className="queue">
          {courseTasks.map((task) => (
            <div key={task.id} className="task-progress-row">
              <Link className="task-progress-row-main" to={`/tasks/${task.id}`}>
                <span className="task-progress-row-title">
                  {taskTypeLabel(task.task_type)} ·{" "}
                  {taskTopic(task)}
                </span>
                <TaskProgress status={task.status} />
              </Link>
              <span className={`task-status task-status-${task.status}`}>
                {taskStatusLabel(task.status)}
              </span>
              {canDelete(task) && (
                <button
                  type="button"
                  className="icon-button"
                  title="删除备课任务"
                  aria-label={`删除 ${taskTopic(task, "备课任务")}`}
                  onClick={() => {
                    deleteMutation.reset();
                    setTaskToDelete(task);
                  }}
                >
                  <Trash2 size={16} aria-hidden="true" />
                </button>
              )}
            </div>
          ))}
        </div>
      )}
      {user.role === "teacher" && (
        <section aria-labelledby="deleted-tasks-heading">
          <h2 id="deleted-tasks-heading">最近删除</h2>
          {deletions.isPending ? (
            <p role="status">正在载入删除记录…</p>
          ) : deletions.data?.length ? (
            <ul>
              {deletions.data.map((item) => (
                <li key={item.task_id}>
                  {taskTypeLabel(item.task_type)} · {item.topic ?? "未命名主题"}{" "}
                  · 原状态 {taskStatusLabel(item.prior_status)} ·{" "}
                  {new Date(item.deleted_at).toLocaleString()}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">暂无删除记录。</p>
          )}
        </section>
      )}
      <dialog
        open={taskToDelete !== null}
        aria-labelledby="delete-task-heading"
        onClose={() => !deleteMutation.isPending && setTaskToDelete(null)}
      >
        <h2 id="delete-task-heading">删除备课任务？</h2>
        <p>该操作会从任务列表中隐藏任务，但保留其关联记录和审计信息。</p>
        <Problem error={deleteMutation.error} />
        <div className="action-row">
          <button
            type="button"
            onClick={() => setTaskToDelete(null)}
            disabled={deleteMutation.isPending}
          >
            取消
          </button>
          <button
            type="button"
            onClick={() =>
              taskToDelete && deleteMutation.mutate(taskToDelete.id)
            }
            disabled={deleteMutation.isPending}
          >
            {deleteMutation.isPending ? "正在删除…" : "确认删除"}
          </button>
        </div>
      </dialog>
    </section>
  );
}
