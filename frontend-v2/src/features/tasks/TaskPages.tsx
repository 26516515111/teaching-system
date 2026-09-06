import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, Clock3, Download, History, Send, ThumbsDown, ThumbsUp, RotateCcw } from "lucide-react";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { artifactUrl, taskApi, taskEventUrl, type Exercise, type Task } from "../../api";
import { useAppContext } from "../../app/AppShell";
import { Empty, Loading, Problem } from "../../components/AsyncState";
import { isActionable, progressFor, taskStatusLabel, taskTopic, taskTypeLabel } from "../../lib/taskMeta";
import { ContentPreview } from "./ContentPreview";

export function TaskListPage() {
  const { user } = useAppContext(); const tasks = useQuery({ queryKey: ["tasks"], queryFn: taskApi.list });
  if (tasks.isPending) return <Loading>正在载入任务…</Loading>; if (tasks.error) return <Problem error={tasks.error} />;
  const rows = [...(tasks.data ?? [])].sort((a, b) => Number(isActionable(b, user.role)) - Number(isActionable(a, user.role)) || Date.parse(b.updated_at) - Date.parse(a.updated_at));
  return <div className="page"><header className="page-head"><div><p className="eyebrow">LEARNING TASKS</p><h1>任务</h1><p>需要行动的任务排在最前，生成中的内容会自动更新。</p></div></header>{rows.length ? <div className="task-board">{rows.map((task) => <TaskCard key={task.id} task={task} />)}</div> : <Empty title="暂无任务" detail="进入任意课程即可创建学习任务。" action={<Link to="/courses">浏览课程</Link>} />}</div>;
}

function TaskCard({ task }: { task: Task }) {
  return <Link to={`/tasks/${task.id}`}><div className="task-card-head"><span className={`status-dot ${task.status}`} /><span className="pill">{taskStatusLabel(task.status)}</span></div><h2>{taskTopic(task)}</h2><p>{taskTypeLabel(task.task_type)} · 更新于 {new Date(task.updated_at).toLocaleString()}</p><div className="task-progress"><i style={{ width: `${progressFor(task.status)}%` }} /></div><span className="card-link">查看任务 <ArrowRight size={16} /></span></Link>;
}

export function TaskConsolePage() {
  const { taskId = "" } = useParams(); const client = useQueryClient();
  const task = useQuery({ queryKey: ["tasks", taskId], queryFn: () => taskApi.get(taskId), enabled: Boolean(taskId), refetchInterval: (query) => ["queued", "running"].includes(query.state.data?.status ?? "") ? 2500 : false });
  useEffect(() => {
    if (!taskId || typeof EventSource === "undefined") return;
    const source = new EventSource(taskEventUrl(taskId), { withCredentials: true });
    source.onmessage = () => void client.invalidateQueries({ queryKey: ["tasks", taskId] });
    return () => source.close();
  }, [client, taskId]);
  if (task.isPending) return <Loading>正在打开任务…</Loading>; if (task.error || !task.data) return <Problem error={task.error ?? new Error("任务不存在")} />;
  return <div className="page"><Link className="back-link" to={task.data.course_id ? `/courses/${task.data.course_id}` : "/tasks"}><ArrowLeft size={15} /> 返回</Link><header className="task-hero"><div><p className="eyebrow">{taskTypeLabel(task.data.task_type)} · {task.data.id.slice(0, 8)}</p><h1>{taskTopic(task.data)}</h1><p>创建于 {new Date(task.data.created_at).toLocaleString()}</p></div><span className={`large-status ${task.data.status}`}>{taskStatusLabel(task.data.status)}</span></header><ProgressRail task={task.data} /><div className="console-grid"><main><TaskBody task={task.data} /></main><aside><TaskSidebar task={task.data} /></aside></div></div>;
}

function ProgressRail({ task }: { task: Task }) {
  const steps = ["任务创建", "理解资料", "生成内容", task.owner_role === "student" ? "完成作答" : "确认发布"];
  const percent = progressFor(task.status);
  return <section className="progress-rail"><div className="rail-line"><i style={{ width: `${percent}%` }} /></div>{steps.map((step, index) => <div key={step} className={percent >= index * 30 ? "done" : ""}><span>{percent >= (index + 1) * 30 ? <Check size={13} /> : index + 1}</span><small>{step}</small></div>)}</section>;
}

function TaskBody({ task }: { task: Task }) {
  if (["queued", "running", "draft"].includes(task.status)) return <section className="workflow-wait"><span className="orbit"><i /></span><p className="eyebrow">AI WORKFLOW</p><h2>{task.status === "queued" ? "任务已进入队列" : "正在形成可审阅的内容"}</h2><p>你可以离开此页，完成后状态会自动更新。</p></section>;
  if (task.status === "failed") return <FailedPanel task={task} />;
  if (task.status === "needs_attention") return <AttentionPanel task={task} />;
  // 作业/自主练习的题目生成完成后即可作答；提交后由 answer_reviews 驱动结果面板。
  const answerableStudentTask = task.owner_role === "student" &&
    ["teacher_homework", "self_exercise"].includes(task.task_type ?? "") &&
    !task.result?.answer_reviews?.length;
  if (answerableStudentTask && task.result?.exercises?.length) return <ExerciseForm task={task} exercises={task.result.exercises} />;
  if (task.owner_role === "student" && task.status === "waiting_answer") return <section className="workflow-wait"><p className="eyebrow">ASSESSMENT</p><h2>题目正在准备</h2><p>答题内容还在同步，页面会自动更新。</p></section>;
  return <>{task.result?.answer_reviews?.length ? <AnswerReviewPanel task={task} reviews={task.result.answer_reviews} /> : task.result?.version || task.attention?.draft ? <ContentPreview version={task.result?.version} content={task.attention?.draft} /> : task.result?.exercises?.length ? <ExercisePreview exercises={task.result.exercises} /> : <Empty title="内容正在准备" detail="任务状态已经更新，但暂时没有可展示的内容。" />}{task.status === "waiting_approval" && task.version_id ? <ApprovalControls task={task} /> : null}</>;
}

function AnswerReviewPanel({ task, reviews }: { task: Task; reviews: Array<{ exercise_id: string; answer: string; score: string; possible: string; correct: boolean; reference_answer: string | null; reason: string }> }) {
  const byId = new Map((task.result?.exercises ?? []).map((exercise) => [exercise.id, exercise]));
  return <section className="answer-review"><header><p className="eyebrow">RESULT</p><h2>作答结果</h2><strong>{task.result?.score?.total_score ?? "0"}<small> / {task.result?.score?.total_possible ?? "0"} 分</small></strong></header>{reviews.map((review, index) => { const exercise = byId.get(review.exercise_id); return <article key={review.exercise_id}><div className="answer-review-title"><span>{String(index + 1).padStart(2, "0")}</span><b className={review.correct ? "correct" : "incorrect"}>{review.correct ? "正确" : "需订正"}</b></div><h3>{exercise?.prompt ?? "题目"}</h3><p>你的答案：{review.answer}</p><p className="reference-answer">参考答案：{review.reference_answer ?? review.reason}</p></article>; })}</section>;
}

function FailedPanel({ task }: { task: Task }) {
  const client = useQueryClient();
  const retry = useMutation({ mutationFn: () => taskApi.retry(task.id), onSuccess: () => client.invalidateQueries({ queryKey: ["tasks", task.id] }) });
  const providerFailed = task.error?.includes("chat_provider");
  return <section className="failure-panel"><div className="failure-kicker"><span>WORKFLOW / CHECKPOINT</span><span className="failure-mark">!</span></div><h2>这次生成没有完成</h2><p className="failure-lead">{providerFailed ? "内容服务暂时没有响应，资料与任务设置没有丢失。" : "工作流在生成阶段遇到问题，任务设置已经保留。"}</p><div className="failure-next"><strong>从最近进度继续</strong><span>保留当前任务和资料，重新载入同一条 LangGraph 线程后再试一次。</span></div><Problem error={retry.error} /><div className="failure-actions"><button className="primary" onClick={() => retry.mutate()} disabled={retry.isPending}>{retry.isPending ? "正在重新载入…" : "从 checkpoint 重试"}</button><Link className="secondary" to={task.course_id ? `/courses/${task.course_id}` : "/tasks"}>返回课程调整资料</Link></div><p className="failure-code">诊断标识：{task.error ?? "unknown_error"}</p></section>;
}

function AttentionPanel({ task }: { task: Task }) {
  const client = useQueryClient(); const [feedback, setFeedback] = useState("");
  const resume = useMutation({ mutationFn: () => taskApi.resume(task.id, feedback), onSuccess: () => client.invalidateQueries({ queryKey: ["tasks", task.id] }) });
  return <section className="attention-panel"><p className="eyebrow">NEEDS YOUR INPUT</p><h2>{task.attention?.summary ?? "工作流需要你补充信息"}</h2>{task.attention?.quality_issues?.length ? <ul>{task.attention.quality_issues.map((item) => <li key={item}>{item}</li>)}</ul> : null}<label>补充说明<textarea value={feedback} onChange={(event) => setFeedback(event.target.value)} rows={5} required /></label><Problem error={resume.error} /><button className="primary" onClick={() => resume.mutate()} disabled={!feedback.trim() || resume.isPending}><Send size={16} />继续任务</button></section>;
}

function ExerciseForm({ task, exercises }: { task: Task; exercises: Exercise[] }) {
  const client = useQueryClient(); const [answers, setAnswers] = useState<Record<string, string>>({});
  const submit = useMutation({ mutationFn: () => taskApi.attempt(task.id, exercises.map((item) => ({ exercise_id: item.id, answer: answers[item.id] ?? "" }))), onSuccess: () => { void client.invalidateQueries({ queryKey: ["tasks", task.id] }); void client.invalidateQueries({ queryKey: ["tasks"] }); } });
  return <form className="exercise-sheet" onSubmit={(event) => { event.preventDefault(); submit.mutate(); }}><header><p className="eyebrow">ASSESSMENT</p><h2>完成练习</h2><p>{Object.values(answers).filter((answer) => answer.trim()).length} / {exercises.length} 已作答</p></header>{exercises.map((exercise, index) => <fieldset key={exercise.id}><legend><span>{String(index + 1).padStart(2, "0")}</span>{exercise.prompt}<small>{exercise.knowledge_point} · {exercise.max_score} 分</small></legend>{exercise.options?.length ? exercise.options.map((option, optionIndex) => <label className="option" key={option}><input type="radio" name={exercise.id} value={option} onChange={(event) => setAnswers((current) => ({ ...current, [exercise.id]: event.target.value }))} /><b className="option-key">{String.fromCharCode(65 + optionIndex)}</b><span>{optionText(option)}</span></label>) : <textarea aria-label={`第 ${index + 1} 题答案`} rows={4} value={answers[exercise.id] ?? ""} onChange={(event) => setAnswers((current) => ({ ...current, [exercise.id]: event.target.value }))} />}</fieldset>)}<Problem error={submit.error} /><button className="primary wide" disabled={submit.isPending || Object.values(answers).filter((answer) => answer.trim()).length !== exercises.length}>{submit.isPending ? "正在评分…" : "提交并查看得分"}</button></form>;
}

function ExercisePreview({ exercises }: { exercises: Exercise[] }) { return <section className="exercise-preview"><p className="eyebrow">EXERCISE SET</p><h2>习题预览</h2>{exercises.map((exercise, index) => <article key={exercise.id}><span>{index + 1}</span><div><strong>{exercise.prompt}</strong><small>{exercise.knowledge_point} · {exercise.max_score} 分</small>{exercise.options?.length ? <div className="preview-options">{exercise.options.map((item, optionIndex) => <div className="preview-option" key={item}><b className="option-key">{String.fromCharCode(65 + optionIndex)}</b><span>{optionText(item)}</span></div>)}</div> : null}</div></article>)}</section>; }

function optionText(option: string): string {
  return option.replace(/^\s*(?:[A-DＡ-Ｄ]|[1-4])\s*[.、:：)]\s*/, "");
}

function ApprovalControls({ task }: { task: Task }) {
  const client = useQueryClient(); const [feedback, setFeedback] = useState("");
  const decide = useMutation({ mutationFn: (decision: "approved" | "rejected") => taskApi.decide(task.id, task.version_id!, decision, feedback || undefined), onSuccess: () => client.invalidateQueries({ queryKey: ["tasks", task.id] }) });
  return <section className="decision-panel"><div><p className="eyebrow">YOUR DECISION</p><h2>确认这个版本</h2><p>批准后工作流会继续生成产物；退回时请写明需要修改的内容。</p></div><label>修改意见<textarea value={feedback} onChange={(event) => setFeedback(event.target.value)} rows={3} /></label><Problem error={decide.error} /><div className="decision-actions"><button className="secondary danger-text" onClick={() => decide.mutate("rejected")} disabled={decide.isPending || !feedback.trim()}>退回修改</button><button className="primary" onClick={() => decide.mutate("approved")} disabled={decide.isPending}><Check size={16} />批准并继续</button></div></section>;
}

function TaskSidebar({ task }: { task: Task }) {
  const client = useQueryClient(); const [savedRating, setSavedRating] = useState<"positive" | "negative" | null>(null); const history = useQuery({ queryKey: ["tasks", task.id, "history"], queryFn: () => taskApi.history(task.id), enabled: Boolean(task.thread_id) });
  const feedback = useMutation({ mutationFn: (rating: "positive" | "negative") => taskApi.feedback(task.id, rating), onSuccess: (_, rating) => setSavedRating(rating) });
  const publish = useMutation({ mutationFn: () => taskApi.publish(task.id), onSuccess: () => client.invalidateQueries({ queryKey: ["tasks", task.id] }) });
  return <div className="sidebar-stack">{task.result?.score ? <section className="side-card score-card"><p className="eyebrow">SCORE</p><strong>{task.result.score.total_score}<small> / {task.result.score.total_possible}</small></strong><span>错误率 {Math.round(Number(task.result.score.error_rate) * 100)}%</span></section> : null}{task.result?.artifacts?.length ? <section className="side-card"><h3>学习产物</h3>{task.result.artifacts.map((artifact) => <a className="download-row" key={artifact.id} href={artifactUrl(artifact.id)}><Download size={16} /><span>{artifact.format.toUpperCase()}<small>{Math.ceil(artifact.size_bytes / 1024)} KB</small></span></a>)}</section> : null}{task.owner_role === "teacher" && task.task_type === "teacher_exercise" && task.status === "completed" ? <section className="side-card"><h3>发布练习</h3><p>把已完成的练习分配给课程中的学生。</p>{publish.data ? <p className="feedback-success"><Check size={15} />已发布给 {publish.data.assigned_count} 名学生</p> : <button className="primary wide" onClick={() => publish.mutate()} disabled={publish.isPending}>{publish.isPending ? "正在发布…" : "发布给学生"}</button>}<Problem error={publish.error} /></section> : null}{task.status === "completed" && !(task.owner_role === "student" && ["teacher_homework", "self_exercise"].includes(task.task_type ?? "")) ? <section className="side-card feedback-card"><h3>这次结果有帮助吗？</h3><div className="feedback-buttons"><button className={savedRating === "positive" ? "secondary active" : "secondary"} onClick={() => feedback.mutate("positive")} disabled={feedback.isPending}><ThumbsUp size={16} />有帮助</button><button className={savedRating === "negative" ? "secondary active" : "secondary"} onClick={() => feedback.mutate("negative")} disabled={feedback.isPending}><ThumbsDown size={16} />需改进</button></div>{savedRating ? <p className="feedback-success"><Check size={15} />已记录，感谢你的反馈</p> : null}<Problem error={feedback.error} /></section> : null}{history.data?.items.length ? <section className="side-card"><h3><History size={16} />版本历史</h3>{history.data.items.slice(0, 5).map((item) => <HistoryRow key={item.checkpoint_id} taskId={task.id} item={item} />)}</section> : null}</div>;
}

function HistoryRow({ taskId, item }: { taskId: string; item: { checkpoint_id: string; created_at: string; node?: string; restorable: boolean } }) {
  const client = useQueryClient(); const rollback = useMutation({ mutationFn: () => taskApi.rollback(taskId, item.checkpoint_id, "从前端恢复到选定版本"), onSuccess: () => client.invalidateQueries({ queryKey: ["tasks", taskId] }) });
  return <div className="history-row"><div><strong>{item.node ?? "工作流节点"}</strong><small>{new Date(item.created_at).toLocaleString()}</small></div>{item.restorable ? <button className="icon-button" title="恢复到此版本" onClick={() => rollback.mutate()}><RotateCcw size={15} /></button> : <Clock3 size={15} />}</div>;
}
