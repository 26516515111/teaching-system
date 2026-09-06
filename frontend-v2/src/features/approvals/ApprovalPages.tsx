import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckSquare } from "lucide-react";
import { Link } from "react-router-dom";

import { taskApi } from "../../api";
import { useAppContext } from "../../app/AppShell";
import { Empty, Loading, Problem } from "../../components/AsyncState";
import { isActionable, taskTopic, taskTypeLabel } from "../../lib/taskMeta";

export function ApprovalsPage() {
  const { user } = useAppContext(); const tasks = useQuery({ queryKey: ["tasks"], queryFn: taskApi.list });
  if (tasks.isPending) return <Loading>正在载入审批队列…</Loading>; if (tasks.error) return <Problem error={tasks.error} />;
  const queue = (tasks.data ?? []).filter((task) => task.status === "waiting_approval" && isActionable(task, user.role));
  return <div className="page"><header className="page-head"><div><p className="eyebrow">REVIEW DESK</p><h1>审批</h1><p>逐个确认生成内容，让工作流知道下一步该做什么。</p></div><span className="head-count"><CheckSquare />{queue.length}<small>待处理</small></span></header>{queue.length ? <div className="approval-list">{queue.map((task, index) => <Link key={task.id} to={`/tasks/${task.id}`}><span className="approval-index">{String(index + 1).padStart(2, "0")}</span><div><small>{taskTypeLabel(task.task_type)}</small><h2>{taskTopic(task)}</h2><p>更新于 {new Date(task.updated_at).toLocaleString()}</p></div><span className="pill orange">等待你的决定</span><ArrowRight /></Link>)}</div> : <Empty title="审批队列已清空" detail="新的内容版本生成后会出现在这里。" />}</div>;
}
