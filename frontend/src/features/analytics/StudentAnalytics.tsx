import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";

import { listTasks } from "../../api/tasks";
import { getStudentLearningProfile } from "../../api/courses";
import { Problem } from "../auth/LoginPage";
import { collectWeaknesses, scorePercent } from "../tasks/taskMeta";

export function StudentAnalytics() {
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });
  const courseId = tasks.data?.find((task) => task.course_id)?.course_id ?? null;
  const profile = useQuery({
    queryKey: ["student-learning-profile", courseId],
    queryFn: () => getStudentLearningProfile(courseId!),
    enabled: Boolean(courseId),
  });

  if (tasks.isPending) return <p role="status">正在载入分析…</p>;
  if (tasks.error) return <Problem error={tasks.error} />;

  const rows = tasks.data ?? [];
  const attempts = rows
    .filter((task) => task.status === "completed" && task.result?.score)
    .sort((a, b) => a.updated_at.localeCompare(b.updated_at))
    .slice(-10);
  const percents = attempts.map((task) => scorePercent(task.result!.score!));
  const average = percents.length
    ? Math.round(percents.reduce((sum, value) => sum + value, 0) / percents.length)
    : 0;
  const weaknesses = collectWeaknesses(rows);

  if (attempts.length === 0) {
    return (
      <section className="workspace-page">
        <header className="workspace-heading">
          <div>
            <h1 className="page-title">我的分析</h1>
            <p className="page-subtitle">成绩趋势与知识点掌握情况。</p>
          </div>
        </header>
        <p className="muted">
          完成第一次复习测验后，这里会出现你的成绩趋势与薄弱点分析。
        </p>
      </section>
    );
  }

  // 趋势折线：viewBox 640x180，绘图区 y∈[20,150]
  const points = percents.map((percent, index) => {
    const x = percents.length === 1 ? 330 : 40 + (index * 560) / (percents.length - 1);
    const y = 150 - (percent / 100) * 130;
    return { x: Math.round(x), y: Math.round(y), percent };
  });
  const polyline = points.map((point) => `${point.x},${point.y}`).join(" ");
  const avgY = Math.round(150 - (average / 100) * 130);

  const mastery = (profile.data?.knowledge_points ?? [])
    .filter((item) => item.mastery_rate !== null)
    .map((item) => ({
      knowledge_point: item.knowledge_point,
      percent: Math.round((item.mastery_rate ?? 0) * 100),
      remediation: item.priority === "high" ? "优先复习并再次练习" : "继续保持并间隔复习",
      courseId,
    }))
    .sort((a, b) => a.percent - b.percent);

  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1 className="page-title">我的分析</h1>
          <p className="page-subtitle">
            近 {attempts.length} 次测验的表现与知识点掌握情况。
          </p>
        </div>
      </header>

      <div className="stat-row">
        <div className="stat">
          <strong>{average}%</strong>
          <span>平均得分率</span>
        </div>
        <div className="stat">
          <strong>{attempts.length}</strong>
          <span>累计测验</span>
        </div>
        <div className={`stat${weaknesses.length > 0 ? " stat-hot" : ""}`}>
          <strong>{weaknesses.length}</strong>
          <span>薄弱知识点</span>
        </div>
      </div>

      <div className="sec-title">
        <h2>成绩趋势</h2>
        <span>虚线为均值</span>
      </div>
      <div className="trend-box">
        <svg
          viewBox="0 0 640 180"
          role="img"
          aria-label={`成绩趋势：平均得分率 ${average}%`}
        >
          <line x1="40" y1="20" x2="40" y2="150" className="axis" />
          <line x1="40" y1="150" x2="620" y2="150" className="axis" />
          <line x1="40" y1={avgY} x2="620" y2={avgY} className="avg-line" />
          <text x="608" y={avgY - 6} textAnchor="end" className="avg-label">
            均值 {average}%
          </text>
          <polyline points={polyline} className="trend-line" />
          {points.map((point, index) => (
            <circle
              key={index}
              cx={point.x}
              cy={point.y}
              r="3.5"
              className="trend-dot"
            />
          ))}
        </svg>
      </div>

      {profile.isPending && <p className="muted">正在载入知识点画像…</p>}
      {profile.error && <p className="muted">知识点画像暂时不可用。</p>}
      {!profile.isPending && !profile.error && mastery.length === 0 && (
        <p className="muted">暂无足够数据生成知识点掌握度。</p>
      )}
      {mastery.length > 0 && (
        <>
          <div className="sec-title">
            <h2>知识点掌握度</h2>
            <span>升序 · 最该补的在顶部</span>
          </div>
          <div className="bar-list">
            {mastery.map((item) => (
              <div key={item.knowledge_point} className="bar-row">
                <span className="bar-key">{item.knowledge_point}</span>
                <span
                  className="progress-track"
                  role="img"
                  aria-label={`${item.knowledge_point} 掌握度约 ${item.percent}%`}
                >
                  <span
                    className={`progress-fill ${
                      item.percent >= 80
                        ? "lvl-high"
                        : item.percent >= 60
                          ? "lvl-mid"
                          : "lvl-low"
                    }`}
                    style={{ transform: `scaleX(${item.percent / 100})` }}
                  />
                </span>
                <span className="bar-value">{item.percent}%</span>
              </div>
            ))}
          </div>

          <div className="sec-title">
            <h2>薄弱点明细</h2>
          </div>
          <div className="course-grid">
            {mastery.slice(0, 6).map((item) => (
              <div key={item.knowledge_point} className="weak-card">
                <strong>{item.knowledge_point}</strong>
                <p className="muted">{item.remediation}</p>
                {item.courseId && (
                  <Link className="weak-card-link" to={`/courses/${item.courseId}`}>
                    生成针对性复习 <ArrowRight size={14} aria-hidden="true" />
                  </Link>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
