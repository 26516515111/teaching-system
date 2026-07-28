import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Play } from "lucide-react";
import { Link, useOutletContext } from "react-router-dom";

import type { AppOutletContext } from "../../app/AppShell";
import { listCourses } from "../../api/courses";
import { listTasks } from "../../api/tasks";
import { Problem } from "../auth/LoginPage";
import {
  collectWeaknesses,
  isActionable,
  scorePercent,
  taskTypeLabel,
} from "../tasks/taskMeta";

export function StudentHome() {
  const { user } = useOutletContext<AppOutletContext>();
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });
  const courses = useQuery({ queryKey: ["courses"], queryFn: listCourses });

  if (tasks.isPending || courses.isPending) {
    return <p role="status">正在载入学习首页…</p>;
  }
  if (tasks.error) return <Problem error={tasks.error} />;
  if (courses.error) return <Problem error={courses.error} />;

  const rows = tasks.data ?? [];
  const nextTask = rows.find((task) => isActionable(task, "student"));
  const weaknesses = collectWeaknesses(rows).slice(0, 8);
  const scored = rows
    .filter((task) => task.status === "completed" && task.result?.score)
    .slice(0, 3);
  const courseRows = courses.data ?? [];

  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1 className="page-title">学习</h1>
          <p className="page-subtitle">
            {user.display_name}，今天继续加油。
          </p>
        </div>
      </header>

      {nextTask ? (
        <div className="hero-action">
          <div className="hero-action-text">
            <small>继续学习</small>
            <h2>
              {taskTypeLabel(nextTask.task_type)} ·{" "}
              {String(nextTask.input_snapshot?.topic ?? "未命名主题")}
            </h2>
            <p>任务 {nextTask.id.slice(0, 8)} · 等待你作答</p>
          </div>
          <Link className="hero-cta" to={`/tasks/${nextTask.id}`}>
            <Play size={16} aria-hidden="true" />
            开始作答
          </Link>
        </div>
      ) : (
        <div className="hero-quiet">
          <p>
            暂无待作答的任务。到课程页创建一个复习任务，或先查看资料巩固。
          </p>
          <Link to="/courses">
            去课程页 <ArrowRight size={14} aria-hidden="true" />
          </Link>
        </div>
      )}

      {weaknesses.length > 0 && (
        <>
          <div className="sec-title">
            <h2>我的薄弱点</h2>
            <span>来自最近的测验</span>
          </div>
          <div className="chips">
            {weaknesses.map((weakness) => (
              <span key={weakness.knowledge_point} className="chip">
                {weakness.knowledge_point}
              </span>
            ))}
          </div>
        </>
      )}

      {scored.length > 0 && (
        <>
          <div className="sec-title">
            <h2>最近成绩</h2>
            <Link to="/me/analytics">查看完整分析</Link>
          </div>
          <div className="queue">
            {scored.map((task) => {
              const percent = scorePercent(task.result!.score!);
              return (
                <Link
                  key={task.id}
                  className="score-row"
                  to={`/tasks/${task.id}`}
                >
                  <span className="score-value">
                    {task.result!.score!.total_score} /{" "}
                    {task.result!.score!.total_possible}
                  </span>
                  <span className="score-topic">
                    {String(task.input_snapshot?.topic ?? "复习任务")}
                  </span>
                  <span
                    className="progress-track progress-track-sm score-track"
                    aria-hidden="true"
                  >
                    <span
                      className={`progress-fill ${
                        percent >= 80
                          ? "lvl-high"
                          : percent >= 60
                            ? "lvl-mid"
                            : "lvl-low"
                      }`}
                      style={{ transform: `scaleX(${percent / 100})` }}
                    />
                  </span>
                </Link>
              );
            })}
          </div>
        </>
      )}

      <div className="sec-title">
        <h2>我的课程</h2>
        <span>{courseRows.length} 门</span>
      </div>
      {courseRows.length === 0 ? (
        <p className="muted">
          还没有加入课程。到<Link to="/courses">课程页</Link>用邀请码加入。
        </p>
      ) : (
        <div className="queue">
          {courseRows.map((course) => (
            <Link
              key={course.id}
              className="course-line"
              to={`/courses/${course.id}`}
            >
              <strong>{course.name}</strong>
              <span className="muted">
                {course.subject} · {course.grade}
              </span>
              <ArrowRight size={15} aria-hidden="true" />
            </Link>
          ))}
        </div>
      )}
    </section>
  );
}
