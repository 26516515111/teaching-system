import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "react-router-dom";

import { getCourse, listCourses, listDocuments } from "../api/courses";
import {
  getTask,
  listTasks,
} from "../api/tasks";
import { TaskProgress } from "../features/tasks/TaskProgress";
import {
  taskStatusLabel,
  taskTypeLabel,
  terminalStatuses,
} from "../features/tasks/taskMeta";

/**
 * 路由感知的上下文面板：
 * - /tasks/:id   → 当前任务的实时进度
 * - /courses/:id → 课程概况、资料解析进度、最近任务
 * - 其余页面     → 工作台概览（进行中的任务）
 */
export function ContextPanel() {
  const { pathname } = useLocation();
  const taskId = pathname.match(/^\/tasks\/([^/]+)/)?.[1];
  const courseId = pathname.match(/^\/courses\/([^/]+)/)?.[1];

  if (taskId) return <TaskContext taskId={taskId} />;
  if (courseId) return <CourseContext courseId={courseId} />;
  return <OverviewContext />;
}

function TaskContext({ taskId }: { taskId: string }) {
  const task = useQuery({
    queryKey: ["tasks", taskId],
    queryFn: () => getTask(taskId),
  });

  if (task.isPending) return <p className="muted">正在载入任务上下文…</p>;
  if (task.error || !task.data) {
    return <p className="muted">暂时无法载入任务信息。</p>;
  }
  const data = task.data;
  return (
    <>
      <p className="context-kicker">CURRENT TASK</p>
      <h2>当前任务</h2>
      <div className="context-card">
        <div className="context-card-heading">
          <strong>{taskTypeLabel(data.task_type)}</strong>
          <span className={`task-status task-status-${data.status}`}>
            {taskStatusLabel(data.status)}
          </span>
        </div>
        <TaskProgress status={data.status} />
        <p className="muted context-meta">任务 {data.id.slice(0, 8)}</p>
        {data.status === "failed" && data.error && (
          <p className="context-error">{data.error}</p>
        )}
        {data.status === "completed" && (
          <p className="muted context-meta">
            {data.result?.artifacts?.length
              ? `可下载产物 ${data.result.artifacts.length} 个`
              : "任务已完成，暂无可下载产物。"}
          </p>
        )}
      </div>
      {data.course_id && (
        <p className="context-foot">
          <Link to={`/courses/${data.course_id}`}>返回所属课程</Link>
        </p>
      )}
    </>
  );
}

function CourseContext({ courseId }: { courseId: string }) {
  const course = useQuery({
    queryKey: ["courses", courseId],
    queryFn: () => getCourse(courseId),
  });
  const documents = useQuery({
    queryKey: ["courses", courseId, "documents"],
    queryFn: () => listDocuments(courseId),
  });
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });

  if (course.isPending) return <p className="muted">正在载入课程上下文…</p>;
  if (course.error || !course.data) {
    return <p className="muted">暂时无法载入课程信息。</p>;
  }

  const docs = documents.data ?? [];
  const readyCount = docs.filter((doc) => doc.state === "ready").length;
  const parsingCount = docs.filter(
    (doc) => doc.state === "pending" || doc.state === "processing",
  ).length;
  const docPercent = docs.length
    ? Math.round((readyCount / docs.length) * 100)
    : 0;
  const courseTasks = (tasks.data ?? [])
    .filter((task) => task.course_id === courseId)
    .slice(0, 3);

  return (
    <>
      <p className="context-kicker">COURSE</p>
      <h2>当前课程</h2>
      <div className="context-card">
        <div className="context-card-heading">
          <strong>{course.data.name}</strong>
        </div>
        <p className="muted context-meta">
          {course.data.subject} · {course.data.grade}
        </p>
      </div>

      <div className="context-card">
        <div className="context-card-heading">
          <strong>资料解析</strong>
          <span className="muted context-meta">
            {docs.length ? `${readyCount}/${docs.length} 就绪` : "暂无资料"}
          </span>
        </div>
        {docs.length > 0 && (
          <>
            <div
              className={`progress-track ${
                parsingCount > 0 ? "doc-progress-processing" : ""
              }`}
              role="progressbar"
              aria-label="资料解析进度"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={docPercent}
            >
              <div
                className="progress-fill"
                style={{ transform: `scaleX(${docPercent / 100})` }}
              />
              {parsingCount > 0 && <div className="progress-shimmer" />}
            </div>
            <p className="muted context-meta">
              {parsingCount > 0
                ? `${parsingCount} 份解析中，页面会自动刷新。`
                : "全部资料已就绪。"}
            </p>
          </>
        )}
      </div>

      <div className="context-card">
        <div className="context-card-heading">
          <strong>最近任务</strong>
        </div>
        {courseTasks.length === 0 ? (
          <p className="muted context-meta">该课程还没有任务。</p>
        ) : (
          <ul className="context-list">
            {courseTasks.map((task) => (
              <li key={task.id}>
                <Link to={`/tasks/${task.id}`}>
                  {taskTypeLabel(task.task_type)}
                  <span className="muted"> {task.id.slice(0, 8)}</span>
                </Link>
                <span className={`task-status task-status-${task.status}`}>
                  {taskStatusLabel(task.status)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

function OverviewContext() {
  const tasks = useQuery({
    queryKey: ["tasks"],
    queryFn: listTasks,
    refetchInterval: (query) =>
      query.state.data?.some((task) => !terminalStatuses.has(task.status))
        ? 4_000
        : false,
  });
  const courses = useQuery({ queryKey: ["courses"], queryFn: listCourses });

  const rows = tasks.data ?? [];
  const active = rows.filter((task) => !terminalStatuses.has(task.status));

  return (
    <>
      <p className="context-kicker">WORKSPACE</p>
      <h2>工作台</h2>
      <div className="context-stats">
        <div className="context-stat">
          <strong>{active.length}</strong>
          <span className="muted">进行中</span>
        </div>
        <div className="context-stat">
          <strong>{courses.data?.length ?? "—"}</strong>
          <span className="muted">课程</span>
        </div>
      </div>
      {active.length === 0 ? (
        <p className="muted context-meta">
          暂无进行中的任务。创建备课或复习任务后，进度会显示在这里。
        </p>
      ) : (
        <ul className="context-list">
          {active.slice(0, 4).map((task) => (
            <li key={task.id}>
              <Link to={`/tasks/${task.id}`}>
                {taskTypeLabel(task.task_type)}
                <span className="muted"> {task.id.slice(0, 8)}</span>
              </Link>
              <span className={`task-status task-status-${task.status}`}>
                  {taskStatusLabel(task.status)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
