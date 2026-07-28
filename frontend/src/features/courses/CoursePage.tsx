import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, Copy, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";

import { getCourse, rotateCourseInvite } from "../../api/courses";
import { listTasks } from "../../api/tasks";
import { ApiProblem } from "../../api/client";
import type { AppOutletContext } from "../../app/AppShell";
import { Problem } from "../auth/LoginPage";
import { TaskProgress } from "../tasks/TaskProgress";
import {
  isActionable,
  taskStatusLabel,
  taskTypeLabel,
  terminalStatuses,
} from "../tasks/taskMeta";
import { DocumentPanel } from "./DocumentPanel";
import { TaskCreateDialog } from "../tasks/TaskCreateDialog";

export function CoursePage() {
  const { courseId = "" } = useParams();
  const { user } = useOutletContext<AppOutletContext>();
  const [inviteCode, setInviteCode] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const inviteMutation = useMutation({
    mutationFn: () => rotateCourseInvite(courseId),
    onSuccess: (result) => {
      setInviteCode(result.invite_code);
      setCopied(false);
    },
  });
  const course = useQuery({
    queryKey: ["courses", courseId],
    queryFn: () => getCourse(courseId),
    enabled: Boolean(courseId),
  });
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });

  if (course.isPending) return <p role="status">正在载入课程…</p>;
  if (course.error instanceof ApiProblem && course.error.status === 404) {
    return (
      <section>
        <h1>课程不存在</h1>
        <p>该课程可能已被删除，或链接不正确。</p>
        <Link to="/courses">返回课程列表</Link>
      </section>
    );
  }
  if (course.error) return <Problem error={course.error} />;
  if (!course.data) return <p>课程不存在。</p>;

  const courseTasks = (tasks.data ?? [])
    .filter((task) => task.course_id === courseId)
    .sort((a, b) => {
      const actionableA = isActionable(a, user.role) ? 0 : 1;
      const actionableB = isActionable(b, user.role) ? 0 : 1;
      if (actionableA !== actionableB) return actionableA - actionableB;
      const terminalA = terminalStatuses.has(a.status) ? 1 : 0;
      const terminalB = terminalStatuses.has(b.status) ? 1 : 0;
      return terminalA - terminalB;
    })
    .slice(0, 6);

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
            <Link
              key={task.id}
              className="task-progress-row"
              to={`/tasks/${task.id}`}
            >
              <div className="task-progress-row-main">
                <span className="task-progress-row-title">
                  {taskTypeLabel(task.task_type)} ·{" "}
                  {String(task.input_snapshot?.topic ?? "未命名主题")}
                </span>
                <TaskProgress status={task.status} />
              </div>
              <span className={`task-status task-status-${task.status}`}>
                {taskStatusLabel(task.status)}
              </span>
            </Link>
          ))}
        </div>
      )}
    </section>
  );
}
