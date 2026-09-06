import { useQueries, useQuery } from "@tanstack/react-query";
import { ArrowRight, Download, Eye, FileText } from "lucide-react";
import { Link } from "react-router-dom";

import { courseApi, documentUrl, taskApi } from "../../api";
import { Empty, Loading, Problem } from "../../components/AsyncState";
import { scorePercent, taskStatusLabel, taskTopic, taskTypeLabel } from "../../lib/taskMeta";
import { TaskListPage } from "../tasks/TaskPages";

export { TaskListPage as TasksPage };

export function DocumentsPage() {
  const courses = useQuery({ queryKey: ["courses"], queryFn: courseApi.list });
  const documents = useQueries({ queries: (courses.data ?? []).map((course) => ({ queryKey: ["courses", course.id, "documents"], queryFn: () => courseApi.documents(course.id), staleTime: 15_000 })) });
  if (courses.isPending) return <Loading>正在载入资料库…</Loading>; if (courses.error) return <Problem error={courses.error} />;
  const rows = (courses.data ?? []).flatMap((course, index) => (documents[index]?.data ?? []).map((document) => ({ course, document })));
  return <div className="page"><header className="page-head"><div><p className="eyebrow">KNOWLEDGE LIBRARY</p><h1>资料</h1><p>跨课程查看已上传的教学文件及解析状态。</p></div></header>{documents.some((query) => query.isPending) ? <Loading>正在汇总课程资料…</Loading> : rows.length ? <div className="document-catalog">{rows.map(({ course, document }) => <div className="document-catalog-row" key={document.id}><Link to={`/courses/${course.id}`} className="document-catalog-main"><span className={`file-icon ${document.state}`}><FileText /></span><div><strong>{document.original_filename}</strong><small>{course.name} · {course.subject}</small></div><span className={`pill ${document.state}`}>{document.state === "ready" ? "已就绪" : document.state === "processing" ? "解析中" : document.state === "failed" ? "失败" : "等待处理"}</span><ArrowRight /></Link>{document.state === "ready" ? <span className="document-actions"><a className="icon-button" href={documentUrl(course.id, document.id, "view")} target="_blank" rel="noreferrer" title="查看资料"><Eye size={16} /></a><a className="icon-button" href={documentUrl(course.id, document.id, "download")} title="下载资料"><Download size={16} /></a></span> : null}</div>)}</div> : <Empty title="资料库还是空的" detail="进入课程上传 PDF、Word、PPT、文本或 Markdown。" action={<Link to="/courses">打开课程</Link>} />}</div>;
}

export function HistoryPage() {
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: taskApi.list });
  if (tasks.isPending) return <Loading>正在载入历史记录…</Loading>; if (tasks.error) return <Problem error={tasks.error} />;
  const groups = Object.entries([...(tasks.data ?? [])]
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))
    .reduce<Record<string, typeof tasks.data>>((result, task) => {
      const label = new Date(task.updated_at).toLocaleDateString("zh-CN", { year: "numeric", month: "long" });
      (result[label] ??= []).push(task);
      return result;
    }, {}));
  return <div className="page"><header className="page-head"><div><p className="eyebrow">ACTIVITY ARCHIVE</p><h1>历史</h1><p>按月份回看生成、练习与审批记录。</p></div></header>{groups.length ? <div className="history-groups">{groups.map(([label, rows]) => <section key={label}><h2>{label}<span>{rows?.length ?? 0}</span></h2><div>{rows?.map((task) => <Link key={task.id} to={`/tasks/${task.id}`}><time>{new Date(task.updated_at).toLocaleDateString("zh-CN", { day: "2-digit" })}</time><div><strong>{taskTopic(task)}</strong><small>{taskTypeLabel(task.task_type)} · {new Date(task.updated_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}</small></div>{task.result?.score ? <span className="history-score">{scorePercent(task)}%</span> : <span className="pill">{taskStatusLabel(task.status)}</span>}<ArrowRight /></Link>)}</div></section>)}</div> : <Empty title="暂无历史记录" detail="创建任务后，活动记录会按时间归档。" />}</div>;
}
