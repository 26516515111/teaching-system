import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import {
  listCourses,
  listDocuments,
  type DocumentState,
} from "../../api/courses";
import { listTasks, type Task, type TaskStatus } from "../../api/tasks";
import { useOutletContext } from "react-router-dom";
import type { AppOutletContext } from "../../app/AppShell";
import { Problem } from "../auth/LoginPage";
import {
  errorPercent,
  scorePercent,
  taskStatusLabel,
  taskTypeLabel,
  terminalStatuses,
} from "../tasks/taskMeta";

type DocFilter = "all" | "parsing" | "ready" | "failed";

const docFilterLabels: Record<DocFilter, string> = {
  all: "全部",
  parsing: "解析中",
  ready: "就绪",
  failed: "失败",
};

function matchDocFilter(state: DocumentState, filter: DocFilter): boolean {
  if (filter === "all") return true;
  if (filter === "parsing") return state === "pending" || state === "processing";
  if (filter === "ready") return state === "ready";
  return state === "failed";
}

export function TasksPage() {
  return (
    <TaskWorkspace
      heading="任务"
      description="查看当前账号的全部工作流任务。"
    />
  );
}

type HistoryFilter = "all" | "completed" | "failed" | "needs_attention";

const historyFilterLabels: Record<HistoryFilter, string> = {
  all: "全部",
  completed: "已完成",
  failed: "失败",
  needs_attention: "需处理",
};

export function HistoryPage() {
  const { user } = useOutletContext<AppOutletContext>();
  const [filter, setFilter] = useState<HistoryFilter>("all");
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });

  if (tasks.isPending) return <p role="status">正在载入任务…</p>;
  if (tasks.error) return <Problem error={tasks.error} />;

  const terminal = (tasks.data ?? []).filter((task) =>
    terminalStatuses.has(task.status),
  );
  const rows = terminal.filter((task) =>
    filter === "all" ? true : task.status === filter,
  );
  const countOf = (status: HistoryFilter) =>
    status === "all"
      ? terminal.length
      : terminal.filter((task) => task.status === status).length;

  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1>历史</h1>
          <p>
            {user.role === "student"
              ? "已结束的任务与测验成绩。"
              : "已结束的工作流任务。"}
          </p>
        </div>
      </header>

      <div className="filter-chips" role="group" aria-label="按结果筛选">
        {(Object.keys(historyFilterLabels) as HistoryFilter[]).map((key) => (
          <button
            key={key}
            type="button"
            className={`f-chip${filter === key ? " f-chip-on" : ""}`}
            onClick={() => setFilter(key)}
          >
            {historyFilterLabels[key]}
            <span className="f-chip-count">{countOf(key)}</span>
          </button>
        ))}
      </div>

      {rows.length === 0 ? (
        <p>暂无已结束任务。</p>
      ) : (
        <ul className="workspace-list">
          {rows.map((task) => (
            <li key={task.id} className="workspace-row">
              <Link to={`/tasks/${task.id}`}>
                <strong>{taskTypeLabel(task.task_type)}</strong>
                <span className="muted">任务 {task.id.slice(0, 8)}</span>
              </Link>
              {user.role === "student" && task.result?.score ? (
                <span className="history-score">
                  <span className="score-value">
                    {task.result.score.total_score} /{" "}
                    {task.result.score.total_possible}
                  </span>
                  <span
                    className="progress-track progress-track-sm score-track"
                    aria-label={`错误率 ${errorPercent(task.result.score)}%`}
                    role="img"
                  >
                    <span
                      className={`progress-fill ${
                        scorePercent(task.result.score) >= 80
                          ? "lvl-high"
                          : scorePercent(task.result.score) >= 60
                            ? "lvl-mid"
                            : "lvl-low"
                      }`}
                      style={{
                        transform: `scaleX(${scorePercent(task.result.score) / 100})`,
                      }}
                    />
                  </span>
                </span>
              ) : (
                <span className={`task-status task-status-${task.status}`}>
                  {taskStatusLabel(task.status)}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function DocumentsPage() {
  const [filter, setFilter] = useState<DocFilter>("all");
  const courses = useQuery({ queryKey: ["courses"], queryFn: listCourses });
  const courseIds = courses.data?.map((course) => course.id) ?? [];
  const documents = useQuery({
    queryKey: ["documents", "workspace", courseIds],
    queryFn: async () =>
      Promise.all(
        (courses.data ?? []).map(async (course) => ({
          course,
          documents: await listDocuments(course.id),
        })),
      ),
    enabled: courses.isSuccess,
  });

  if (courses.isPending || documents.isPending) {
    return <p role="status">正在载入资料…</p>;
  }
  if (courses.error) return <Problem error={courses.error} />;
  if (documents.error) return <Problem error={documents.error} />;

  const rows = documents.data ?? [];
  const allDocs = rows.flatMap((row) => row.documents);
  const countOf = (key: DocFilter) =>
    allDocs.filter((doc) => matchDocFilter(doc.state, key)).length;

  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1>资料</h1>
          <p>按课程查看可访问的上传资料及处理状态。</p>
        </div>
      </header>

      <div className="filter-chips" role="group" aria-label="按处理状态筛选">
        {(Object.keys(docFilterLabels) as DocFilter[]).map((key) => (
          <button
            key={key}
            type="button"
            className={`f-chip${filter === key ? " f-chip-on" : ""}`}
            onClick={() => setFilter(key)}
          >
            {docFilterLabels[key]}
            <span className="f-chip-count">{countOf(key)}</span>
          </button>
        ))}
      </div>

      {rows.length === 0 && <p>暂无课程资料。</p>}
      <div className="workspace-groups">
        {rows.map(({ course, documents: courseDocuments }) => {
          const visible = courseDocuments.filter((doc) =>
            matchDocFilter(doc.state, filter),
          );
          if (filter !== "all" && visible.length === 0) return null;
          const readyCount = courseDocuments.filter(
            (doc) => doc.state === "ready",
          ).length;
          return (
            <section key={course.id} className="workspace-group">
              <div className="group-head">
                <h2>
                  <Link to={`/courses/${course.id}`}>{course.name}</Link>
                </h2>
                <span className="group-agg">
                  {readyCount}/{courseDocuments.length} 就绪
                </span>
              </div>
              {visible.length === 0 ? (
                <p className="muted">暂无资料。</p>
              ) : (
                <ul className="workspace-list">
                  {visible.map((document) => (
                    <li key={document.id} className="workspace-row">
                      <strong>{document.original_filename}</strong>
                      <span className={`doc-status doc-status-${document.state}`}>
                        {documentStateLabel(document.state)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          );
        })}
      </div>
    </section>
  );
}

function TaskWorkspace({
  heading,
  description,
  predicate = () => true,
  emptyMessage = "暂无任务。",
}: {
  heading: string;
  description: string;
  predicate?: (task: Task) => boolean;
  emptyMessage?: string;
}) {
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });
  if (tasks.isPending) return <p role="status">正在载入任务…</p>;
  if (tasks.error) return <Problem error={tasks.error} />;

  const rows = (tasks.data ?? []).filter(predicate);
  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1>{heading}</h1>
          <p>{description}</p>
        </div>
      </header>
      {rows.length === 0 ? (
        <p>{emptyMessage}</p>
      ) : (
        <ul className="workspace-list">
          {rows.map((task) => (
            <li key={task.id} className="workspace-row">
              <Link to={`/tasks/${task.id}`}>
                <strong>{taskTypeLabel(task.task_type)}</strong>
                <span className="muted">任务 {task.id.slice(0, 8)}</span>
              </Link>
              <span className={`task-status task-status-${task.status}`}>
                {taskStatusLabel(task.status)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function documentStateLabel(state: DocumentState) {
  return (
    {
      pending: "等待处理",
      processing: "处理中",
      ready: "已就绪",
      failed: "处理失败",
    } satisfies Record<DocumentState, string>
  )[state];
}

// 保留导出以兼容既有引用
export type { TaskStatus };
