import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";

import { listCourses } from "../../api/courses";
import { listTasks } from "../../api/tasks";
import { Problem } from "../auth/LoginPage";
import { TaskProgress } from "../tasks/TaskProgress";
import {
  isActionable,
  taskStatusLabel,
  taskTypeLabel,
  terminalStatuses,
} from "../tasks/taskMeta";

export function TeacherWorkspace() {
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });
  const courses = useQuery({ queryKey: ["courses"], queryFn: listCourses });

  if (tasks.isPending || courses.isPending) {
    return <p role="status">正在载入工作台…</p>;
  }
  if (tasks.error) return <Problem error={tasks.error} />;
  if (courses.error) return <Problem error={courses.error} />;

  const rows = tasks.data ?? [];
  const approvals = rows.filter((task) => isActionable(task, "teacher"));
  const generating = rows.filter(
    (task) => task.status === "queued" || task.status === "running",
  );
  const active = rows.filter((task) => !terminalStatuses.has(task.status));
  const courseRows = courses.data ?? [];

  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1 className="page-title">工作台</h1>
          <p className="page-subtitle">
            {approvals.length > 0
              ? `有 ${approvals.length} 个版本等待你审批。`
              : "当前没有等待审批的版本。"}
          </p>
        </div>
      </header>

      <div className="stat-row">
        <div className={`stat${approvals.length > 0 ? " stat-hot" : ""}`}>
          <strong>{approvals.length}</strong>
          <span>待审批</span>
        </div>
        <div className="stat">
          <strong>{generating.length}</strong>
          <span>生成中</span>
        </div>
        <div className="stat">
          <strong>{courseRows.length}</strong>
          <span>课程</span>
        </div>
      </div>

      {approvals.length > 0 && (
        <>
          <div className="sec-title">
            <h2>待审批</h2>
            <span>需要你的决定才能继续</span>
          </div>
          <div className="queue">
            {approvals.map((task) => (
              <div key={task.id} className="q-card">
                <div className="q-card-meta">
                  <strong>
                    {taskTypeLabel(task.task_type)} ·{" "}
                    {String(task.input_snapshot?.topic ?? "未命名主题")}
                  </strong>
                  <span>任务 {task.id.slice(0, 8)}</span>
                </div>
                <span className={`task-status task-status-${task.status}`}>
                  {taskStatusLabel(task.status)}
                </span>
                <Link className="btn-link" to={`/tasks/${task.id}`}>
                  审阅
                  <ArrowRight size={15} aria-hidden="true" />
                </Link>
              </div>
            ))}
          </div>
        </>
      )}

      {active.filter((task) => !isActionable(task, "teacher")).length > 0 && (
        <>
          <div className="sec-title">
            <h2>进行中</h2>
          </div>
          <div className="queue">
            {active
              .filter((task) => !isActionable(task, "teacher"))
              .map((task) => (
                <Link
                  key={task.id}
                  className="task-progress-row"
                  to={`/tasks/${task.id}`}
                >
                  <TaskProgress status={task.status} />
                  <span className={`task-status task-status-${task.status}`}>
                    {taskStatusLabel(task.status)}
                  </span>
                </Link>
              ))}
          </div>
        </>
      )}

      <div className="sec-title">
        <h2>我的课程</h2>
        <span>{courseRows.length} 门</span>
      </div>
      {courseRows.length === 0 ? (
        <p className="muted">
          还没有课程。到<Link to="/courses">课程页</Link>创建第一门课程。
        </p>
      ) : (
        <div className="course-grid">
          {courseRows.map((course) => (
            <Link
              key={course.id}
              className="course-tile"
              to={`/courses/${course.id}`}
            >
              <strong>{course.name}</strong>
              <span className="muted">
                {course.subject} · {course.grade}
              </span>
            </Link>
          ))}
        </div>
      )}
    </section>
  );
}
