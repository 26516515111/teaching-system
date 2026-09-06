import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, Clock3, Play, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";

import { courseApi, taskApi } from "../../api";
import { useAppContext } from "../../app/AppShell";
import { Empty, Loading, Problem } from "../../components/AsyncState";
import { isActionable, scorePercent, taskStatusLabel, taskTopic, taskTypeLabel, terminalStatuses } from "../../lib/taskMeta";

function useDashboardData() {
  const courses = useQuery({ queryKey: ["courses"], queryFn: courseApi.list });
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: taskApi.list });
  return { courses, tasks };
}

function CourseTrack({ courses }: { courses: Awaited<ReturnType<typeof courseApi.list>> }) {
  return <div className="course-track" aria-label="课程轨道">{courses.map((course, index) => <Link className="track-card" key={course.id} to={`/courses/${course.id}`}><span className="track-index">{String(index + 1).padStart(2, "0")}</span><div className="track-cover"><span>{course.subject}</span></div><strong>{course.name}</strong><small>{course.grade} · 进入课程</small><ArrowRight size={18} /></Link>)}</div>;
}

export function TeacherHome() {
  const { user } = useAppContext(); const { courses, tasks } = useDashboardData();
  if (courses.isPending || tasks.isPending) return <Loading>正在整理今日工作台…</Loading>;
  if (courses.error || tasks.error) return <Problem error={courses.error ?? tasks.error} />;
  const rows = tasks.data ?? []; const waiting = rows.filter((task) => isActionable(task, "teacher")); const active = rows.filter((task) => !terminalStatuses.has(task.status));
  return <div className="page dashboard"><header className="page-head dashboard-head"><div><p className="eyebrow">TEACHER STUDIO · {new Date().toLocaleDateString("zh-CN", { month: "long", day: "numeric" })}</p><h1>{user.display_name}，今天从哪里开始？</h1><p>审批、生成和课程资料都已排在同一条路径上。</p></div><Link className="primary button-link" to="/courses">打开课程库 <ArrowRight size={17} /></Link></header><section className="metric-strip"><article><span className="metric-icon orange"><CheckCircle2 /></span><div><strong>{waiting.length}</strong><small>待你审批</small></div></article><article><span className="metric-icon blue"><Sparkles /></span><div><strong>{active.length}</strong><small>进行中任务</small></div></article><article><span className="metric-icon green"><BookGlyph /></span><div><strong>{courses.data?.length ?? 0}</strong><small>正在教授</small></div></article></section>{waiting.length ? <section><div className="section-head"><div><p className="eyebrow">NEXT ACTION</p><h2>等待你的决定</h2></div><Link to="/approvals">查看全部</Link></div><div className="action-list">{waiting.slice(0, 3).map((task) => <Link key={task.id} to={`/tasks/${task.id}`}><span className="status-dot urgent" /><div><strong>{taskTypeLabel(task.task_type)} · {taskTopic(task)}</strong><small>任务 {task.id.slice(0, 8)}</small></div><span className="pill orange">{taskStatusLabel(task.status)}</span><ArrowRight /></Link>)}</div></section> : null}<section><div className="section-head"><div><p className="eyebrow">COURSE PATH</p><h2>我的课程轨道</h2></div><span>{courses.data?.length ?? 0} 门课程</span></div>{courses.data?.length ? <CourseTrack courses={courses.data} /> : <Empty title="还没有课程" detail="创建第一门课程，资料和教学任务会从这里开始。" action={<Link to="/courses">创建课程</Link>} />}</section></div>;
}

function BookGlyph() { return <span aria-hidden="true">课</span>; }

export function StudentHome() {
  const { user } = useAppContext(); const { courses, tasks } = useDashboardData();
  if (courses.isPending || tasks.isPending) return <Loading>正在整理今日学习路径…</Loading>;
  if (courses.error || tasks.error) return <Problem error={courses.error ?? tasks.error} />;
  const rows = tasks.data ?? []; const next = rows.find((task) => isActionable(task, "student")); const scored = rows.filter((task) => task.result?.score).slice(0, 3); const weaknesses = [...new Set(rows.flatMap((task) => task.result?.score?.weaknesses?.map((item) => item.knowledge_point) ?? []))].slice(0, 6);
  return <div className="page dashboard"><header className="learning-hero"><div><p className="eyebrow">TODAY'S PATH · 为 {user.display_name} 准备</p>{next ? <><h1>{taskTopic(next, "继续今天的练习")}</h1><p>{taskTypeLabel(next.task_type)}已准备好，完成后会更新你的薄弱点与学习建议。</p><Link className="hero-button" to={`/tasks/${next.id}`}><Play size={17} /> 开始作答</Link></> : <><h1>今天的任务已经清空</h1><p>可以进入课程发起自主练习，或回看最近的学习资料。</p><Link className="hero-button" to="/courses">浏览课程</Link></>}</div><div className="path-illustration" aria-hidden="true"><span>起</span><i /><span>学</span><i /><span>会</span></div></header><section className="study-grid"><article className="panel"><div className="section-head"><div><p className="eyebrow">RECENT SCORES</p><h2>最近成绩</h2></div><Link to="/me/analytics">完整分析</Link></div>{scored.length ? <div className="score-list">{scored.map((task) => <Link key={task.id} to={`/tasks/${task.id}`}><strong>{scorePercent(task)}<small>%</small></strong><div><span>{taskTopic(task)}</span><div className="meter"><i style={{ width: `${scorePercent(task)}%` }} /></div></div></Link>)}</div> : <Empty title="还没有成绩" detail="完成一次练习后，成绩会显示在这里。" />}</article><article className="panel"><div className="section-head"><div><p className="eyebrow">FOCUS</p><h2>需要巩固</h2></div></div>{weaknesses.length ? <div className="focus-cloud">{weaknesses.map((item) => <span key={item}>{item}</span>)}</div> : <Empty title="暂未发现薄弱点" detail="多完成几次练习，系统会逐步形成建议。" />}</article></section><section><div className="section-head"><div><p className="eyebrow">COURSE PATH</p><h2>我的课程轨道</h2></div><span>{courses.data?.length ?? 0} 门课程</span></div>{courses.data?.length ? <CourseTrack courses={courses.data} /> : <Empty title="还没有加入课程" detail="使用教师分享的邀请码加入课程。" action={<Link to="/courses">加入课程</Link>} />}</section></div>;
}
