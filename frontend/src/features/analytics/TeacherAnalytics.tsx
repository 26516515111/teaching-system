import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Navigate, useOutletContext } from "react-router-dom";

import {
  getCourseAnalytics,
  listCourses,
  type CourseStudentAnalytics,
} from "../../api/courses";
import type { AppOutletContext } from "../../app/AppShell";
import { Problem } from "../auth/LoginPage";

function percent(value: number) {
  return Math.round(value * 100);
}

function levelClass(value: number) {
  if (value >= 0.8) return "lvl-high";
  if (value >= 0.6) return "lvl-mid";
  return "lvl-low";
}

function scoreClass(value: number) {
  if (value >= 0.8) return "analytics-score-high";
  if (value >= 0.6) return "analytics-score-mid";
  return "analytics-score-low";
}

function submittedLabel(value: string | null) {
  if (!value) return "尚未提交";
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(value));
}

export function TeacherAnalytics() {
  const { user } = useOutletContext<AppOutletContext>();
  const courses = useQuery({ queryKey: ["courses"], queryFn: listCourses });
  const [selectedCourseId, setSelectedCourseId] = useState<string | null>(null);
  const activeCourseId = selectedCourseId ?? courses.data?.[0]?.id ?? null;
  const analytics = useQuery({
    queryKey: ["courses", activeCourseId, "analytics"],
    queryFn: () => getCourseAnalytics(activeCourseId!),
    enabled: activeCourseId !== null,
  });

  if (user.role !== "teacher") return <Navigate to="/learn" replace />;
  if (courses.isPending) return <p role="status">正在载入课程…</p>;
  if (courses.error) return <Problem error={courses.error} />;
  if (courses.data.length === 0) {
    return (
      <section className="workspace-page">
        <header className="workspace-heading">
          <div>
            <h1 className="page-title">学情分析</h1>
            <p className="page-subtitle">按课程聚合的班级作答表现。</p>
          </div>
        </header>
        <div className="empty-state">
          <h2>还没有可分析的课程</h2>
          <p className="muted">创建课程并邀请学生后，这里会展示班级学情。</p>
        </div>
      </section>
    );
  }

  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1 className="page-title">学情分析</h1>
          <p className="page-subtitle">按课程聚合的班级作答表现。</p>
        </div>
      </header>

      <div className="filter-chips" aria-label="选择课程">
        {courses.data.map((course) => (
          <button
            key={course.id}
            className={`f-chip${course.id === activeCourseId ? " f-chip-on" : ""}`}
            type="button"
            aria-pressed={course.id === activeCourseId}
            onClick={() => setSelectedCourseId(course.id)}
          >
            {course.name}
          </button>
        ))}
      </div>

      {analytics.isPending && <p role="status">正在聚合班级学情…</p>}
      {analytics.error && <Problem error={analytics.error} />}
      {analytics.data && (
        <AnalyticsContent
          students={analytics.data.students}
          data={analytics.data}
        />
      )}
    </section>
  );
}

function AnalyticsContent({
  data,
  students,
}: {
  data: Awaited<ReturnType<typeof getCourseAnalytics>>;
  students: CourseStudentAnalytics[];
}) {
  const publishedExercises = data.published_exercises;
  const supportCount = students.filter(
    (student) =>
      student.last_submitted_at !== null && student.average_score_rate < 0.6,
  ).length;

  return (
    <>
      <div className="stat-row">
        <div className="stat">
          <strong>{percent(data.average_score_rate)}%</strong>
          <span>班级平均得分率</span>
        </div>
        <div className="stat">
          <strong>{percent(data.completion_rate)}%</strong>
          <span>测验完成率</span>
        </div>
        <div className={`stat${supportCount > 0 ? " stat-hot" : ""}`}>
          <strong>{supportCount}</strong>
          <span>待帮扶学生</span>
        </div>
      </div>

      <div className="sec-title">
        <h2>班级知识点掌握榜</h2>
        <span>按掌握率升序 · 薄弱项在前</span>
      </div>
      {data.knowledge_points.length === 0 ? (
        <div className="analytics-panel muted">
          暂无可聚合的知识点作答数据。
        </div>
      ) : (
        <div className="analytics-panel">
          <div className="bar-list">
            {data.knowledge_points.map((item) => (
              <div key={item.knowledge_point} className="bar-row">
                <span className="bar-key" title={item.knowledge_point}>
                  {item.knowledge_point}
                </span>
                <span
                  className="progress-track"
                  role="progressbar"
                  aria-label={`${item.knowledge_point} 掌握率`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={percent(item.mastery_rate)}
                >
                  <span
                    className={`progress-fill ${levelClass(item.mastery_rate)}`}
                    style={{ transform: `scaleX(${item.mastery_rate})` }}
                  />
                </span>
                <span className="bar-value">{percent(item.mastery_rate)}%</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="sec-title">
        <h2>已发布题目明细</h2>
        <span>基于每位学生每次作业的最新提交计算</span>
      </div>
      {publishedExercises.length === 0 ? (
        <div className="analytics-panel muted">当前课程暂无已发布题目。</div>
      ) : (
        <div className="analytics-published-list">
          {publishedExercises.map((exercise) => (
            <article
              key={exercise.exercise_id}
              className="analytics-published-item"
            >
              <h3>{exercise.prompt}</h3>
              <p>
                <span>参考答案</span>
                {exercise.standard_answer ?? "暂无参考答案"}
              </p>
              <dl>
                <div>
                  <dt>正确率</dt>
                  <dd className={scoreClass(exercise.correct_rate)}>
                    {percent(exercise.correct_rate)}%
                  </dd>
                </div>
                <div>
                  <dt>作答人数</dt>
                  <dd>{exercise.response_count}</dd>
                </div>
              </dl>
            </article>
          ))}
        </div>
      )}

      <div className="sec-title">
        <h2>学生明细</h2>
        <span>按平均得分率升序 · 需帮扶在前</span>
      </div>
      {students.length === 0 ? (
        <div className="analytics-panel muted">课程中还没有学生。</div>
      ) : (
        <div className="analytics-table-wrap">
          <table className="analytics-table">
            <thead>
              <tr>
                <th scope="col">学生</th>
                <th scope="col">平均得分率</th>
                <th scope="col">错误率</th>
                <th scope="col">薄弱点</th>
                <th scope="col">最近提交</th>
              </tr>
            </thead>
            <tbody>
              {students.map((student) => (
                <tr key={student.student_id}>
                  <td>
                    <strong>{student.display_name}</strong>
                  </td>
                  <td
                    className={`analytics-score ${scoreClass(student.average_score_rate)}`}
                  >
                    {percent(student.average_score_rate)}%
                  </td>
                  <td>
                    <div className="analytics-error-rate">
                      <span
                        className="progress-track progress-track-sm"
                        aria-hidden="true"
                      >
                        <span
                          className={`progress-fill ${levelClass(1 - student.error_rate)}`}
                          style={{ transform: `scaleX(${student.error_rate})` }}
                        />
                      </span>
                      <span>{percent(student.error_rate)}%</span>
                    </div>
                  </td>
                  <td>
                    {student.weaknesses.length > 0 ? (
                      <div className="analytics-weaknesses">
                        {student.weaknesses.map((weakness) => (
                          <span key={weakness}>{weakness}</span>
                        ))}
                      </div>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td className="analytics-date">
                    {submittedLabel(student.last_submitted_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
