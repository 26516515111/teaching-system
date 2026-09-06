import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, Copy, Download, Eye, FileUp, Plus, RefreshCw, Trash2, UserPlus } from "lucide-react";
import { type ChangeEvent, type FormEvent, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { courseApi, documentUrl, taskApi, type Course, type CourseDocument, type Task } from "../../api";
import { useAppContext } from "../../app/AppShell";
import { Empty, Loading, Problem } from "../../components/AsyncState";
import { Modal } from "../../components/Modal";
import { taskStatusLabel, taskTopic, taskTypeLabel } from "../../lib/taskMeta";
import { TaskCreateModal } from "../tasks/TaskCreateModal";

export function CourseListPage() {
  const { user } = useAppContext(); const client = useQueryClient(); const [dialog, setDialog] = useState<"create" | "join" | null>(null); const [createdCode, setCreatedCode] = useState<string | null>(null);
  const courses = useQuery({ queryKey: ["courses"], queryFn: courseApi.list });
  const create = useMutation({ mutationFn: courseApi.create, onSuccess: async (course) => { setCreatedCode(course.invite_code); setDialog(null); await client.invalidateQueries({ queryKey: ["courses"] }); } });
  const join = useMutation({ mutationFn: courseApi.join, onSuccess: async () => { setDialog(null); await client.invalidateQueries({ queryKey: ["courses"] }); } });
  const submitCreate = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); const data = new FormData(event.currentTarget); create.mutate({ name: String(data.get("name")), subject: String(data.get("subject")), grade: String(data.get("grade")) }); };
  const submitJoin = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); join.mutate(String(new FormData(event.currentTarget).get("invite") ?? "")); };
  return <div className="page"><header className="page-head"><div><p className="eyebrow">COURSE LIBRARY</p><h1>课程</h1><p>课程资料、教学任务和学习反馈都从这里汇合。</p></div><button className="primary" onClick={() => setDialog(user.role === "teacher" ? "create" : "join")}>{user.role === "teacher" ? <Plus size={17} /> : <UserPlus size={17} />}{user.role === "teacher" ? "创建课程" : "加入课程"}</button></header>{courses.isPending ? <Loading>正在载入课程…</Loading> : courses.error ? <Problem error={courses.error} /> : courses.data?.length ? <div className="course-library">{courses.data.map((course, index) => <CourseCard course={course} index={index} key={course.id} />)}</div> : <Empty title="课程库还是空的" detail={user.role === "teacher" ? "创建第一门课程后即可上传资料并发起任务。" : "点击右上角，使用邀请码加入教师的课程。"} />}
  <Modal open={dialog === "create"} title="创建课程" onClose={() => setDialog(null)}><form className="form-stack" onSubmit={submitCreate}><label>课程名称<input name="name" required /></label><div className="form-grid"><label>学科<input name="subject" required /></label><label>年级<input name="grade" required /></label></div><Problem error={create.error} /><div className="modal-actions"><button className="secondary" type="button" onClick={() => setDialog(null)}>取消</button><button className="primary">确认创建</button></div></form></Modal>
  <Modal open={dialog === "join"} title="加入课程" onClose={() => setDialog(null)}><form className="form-stack" onSubmit={submitJoin}><label>课程邀请码<input name="invite" minLength={16} required autoFocus /></label><Problem error={join.error} /><div className="modal-actions"><button className="secondary" type="button" onClick={() => setDialog(null)}>取消</button><button className="primary">加入课程</button></div></form></Modal>
  <Modal open={Boolean(createdCode)} title="保存课程邀请码" onClose={() => setCreatedCode(null)}><div className="invite-result"><p>邀请码只在此刻显示，请发送给需要加入课程的学生。</p><code>{createdCode}</code><button className="primary" onClick={() => setCreatedCode(null)}>我已保存</button></div></Modal></div>;
}

function CourseCard({ course, index }: { course: Course; index: number }) {
  return <Link className="course-card-v2" to={`/courses/${course.id}`}><div className={`course-art art-${index % 4}`}><span>{course.subject}</span><i>{String(index + 1).padStart(2, "0")}</i></div><div><small>{course.grade}</small><h2>{course.name}</h2><span>进入课程 <ArrowRight size={15} /></span></div></Link>;
}

export function CourseDetailPage() {
  const { courseId = "" } = useParams(); const { user } = useAppContext(); const client = useQueryClient(); const [invite, setInvite] = useState<string | null>(null); const [copied, setCopied] = useState(false);
  const course = useQuery({ queryKey: ["courses", courseId], queryFn: () => courseApi.get(courseId), enabled: Boolean(courseId) });
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: taskApi.list });
  const rotate = useMutation({ mutationFn: () => courseApi.rotateInvite(courseId), onSuccess: (value) => { setInvite(value.invite_code); setCopied(false); } });
  if (course.isPending) return <Loading>正在打开课程…</Loading>; if (course.error || !course.data) return <Problem error={course.error ?? new Error("课程不存在")} />;
  const courseTasks = (tasks.data ?? []).filter((task) => task.course_id === courseId).slice(0, 8);
  return <div className="page"><Link className="back-link" to="/courses"><ArrowLeft size={15} /> 返回课程库</Link><header className="course-hero"><div><p className="eyebrow">{course.data.subject} · {course.data.grade}</p><h1>{course.data.name}</h1><p>在同一页管理资料、生成内容并回到进行中的学习任务。</p></div><TaskCreateModal courseId={courseId} role={user.role} /></header>{user.role === "teacher" ? <section className="invite-bar"><div><strong>课程邀请码</strong><small>重新生成后旧邀请码会立即失效</small></div>{invite ? <><code>{invite}</code><button className="secondary" onClick={() => { void navigator.clipboard.writeText(invite); setCopied(true); }}>{copied ? <Check size={16} /> : <Copy size={16} />}{copied ? "已复制" : "复制"}</button></> : <button className="secondary" onClick={() => rotate.mutate()} disabled={rotate.isPending}><RefreshCw size={16} />{rotate.isPending ? "生成中…" : "生成邀请码"}</button>}<Problem error={rotate.error} /></section> : null}<DocumentPanel courseId={courseId} canManage={user.role === "teacher"} />{user.role === "student" ? <StudentAssignments tasks={courseTasks} loading={tasks.isPending} error={tasks.error} /> : <section><div className="section-head"><div><p className="eyebrow">WORKFLOW</p><h2>课程任务</h2></div><span>最近 {courseTasks.length} 项</span></div>{tasks.isPending ? <Loading /> : tasks.error ? <Problem error={tasks.error} /> : courseTasks.length ? <div className="task-list">{courseTasks.map((task) => <Link key={task.id} to={`/tasks/${task.id}`}><span className={`status-dot ${task.status}`} /><div><strong>{taskTypeLabel(task.task_type)} · {taskTopic(task)}</strong><small>{new Date(task.updated_at).toLocaleString()}</small></div><span className="pill">{taskStatusLabel(task.status)}</span><ArrowRight /></Link>)}</div> : <Empty title="还没有任务" detail="点击课程标题右侧的按钮创建第一个任务。" />}</section>}</div>;
}

function StudentAssignments({ tasks, loading, error }: { tasks: Task[]; loading: boolean; error: Error | null }) {
  const homework = tasks.filter((task) => task.task_type === "teacher_homework");
  const selfPractice = tasks.filter((task) => task.task_type === "self_exercise");
  return <section className="assignment-zone"><div className="section-head"><div><p className="eyebrow">COURSEWORK</p><h2>课程作业</h2><p>教师发布的作业和你生成的练习分开整理。</p></div><span>{homework.length + selfPractice.length} 项</span></div>{loading ? <Loading /> : error ? <Problem error={error} /> : <div className="assignment-columns"><AssignmentGroup title="教师发布" detail="需要完成并提交给老师的题目" tasks={homework} empty="教师还没有发布作业。" /><AssignmentGroup title="我的练习" detail="你在本课程中生成的练习题" tasks={selfPractice} empty="还没有自主练习，点击上方按钮生成。" /></div>}</section>;
}

function AssignmentGroup({ title, detail, tasks, empty }: { title: string; detail: string; tasks: Task[]; empty: string }) {
  return <section className="assignment-group"><header><h3>{title}</h3><small>{detail}</small></header>{tasks.length ? <div className="task-list">{tasks.map((task) => <Link key={task.id} to={`/tasks/${task.id}`}><span className={`status-dot ${task.status}`} /><div><strong>{taskTopic(task)}</strong><small>{taskStatusLabel(task.status)} · {new Date(task.updated_at).toLocaleDateString()}</small></div><ArrowRight /></Link>)}</div> : <p className="assignment-empty">{empty}</p>}</section>;
}

function DocumentPanel({ courseId, canManage }: { courseId: string; canManage: boolean }) {
  const client = useQueryClient(); const key = ["courses", courseId, "documents"];
  const docs = useQuery({ queryKey: key, queryFn: () => courseApi.documents(courseId) });
  const upload = useMutation({ mutationFn: (file: File) => courseApi.upload(courseId, file), onSuccess: (document) => { client.setQueryData<CourseDocument[]>(key, (current = []) => [...current.filter((item) => item.id !== document.id), document]); } });
  const remove = useMutation({ mutationFn: (id: string) => courseApi.removeDocument(courseId, id), onSuccess: () => client.invalidateQueries({ queryKey: key }) });
  const choose = (event: ChangeEvent<HTMLInputElement>) => { const file = event.target.files?.[0]; if (file) upload.mutate(file); event.target.value = ""; };
  return <section className="document-section"><div className="section-head"><div><p className="eyebrow">KNOWLEDGE BASE</p><h2>课程资料</h2></div>{canManage ? <label className="upload-button"><FileUp size={16} />{upload.isPending ? "正在解析并入库" : "上传资料"}<input type="file" accept=".pdf,.docx,.pptx,.txt,.md" onChange={choose} disabled={upload.isPending} /></label> : null}</div><Problem error={docs.error ?? upload.error ?? remove.error} />{docs.isPending ? <Loading /> : docs.data?.length ? <div className="document-list-v2">{docs.data.map((doc) => <DocumentRow key={doc.id} doc={doc} canManage={canManage} remove={() => remove.mutate(doc.id)} />)}</div> : <Empty title="暂无课程资料" detail={canManage ? "上传 PDF、Word、PPT、文本或 Markdown，系统会自动解析。" : "教师还没有为这门课程上传资料。"} />}</section>;
}

function DocumentRow({ doc, canManage, remove }: { doc: CourseDocument; canManage: boolean; remove: () => void }) {
  const labels = { pending: "等待处理", processing: "解析中", ready: "已就绪", failed: "处理失败" };
  return <article><span className={`file-icon ${doc.state}`}>{doc.original_filename.split(".").pop()?.toUpperCase()}</span><div><strong>{doc.original_filename}</strong><small>{labels[doc.state]} · {new Date(doc.updated_at).toLocaleDateString()}</small></div><span className={`pill ${doc.state}`}>{labels[doc.state]}</span>{doc.state === "ready" ? <span className="document-actions"><a className="icon-button" href={documentUrl(doc.course_id, doc.id, "view")} target="_blank" rel="noreferrer" title="查看资料"><Eye size={16} /></a><a className="icon-button" href={documentUrl(doc.course_id, doc.id, "download")} download={doc.original_filename} title="下载资料"><Download size={16} /></a></span> : null}{canManage ? <button className="icon-button danger" onClick={remove} aria-label={`删除 ${doc.original_filename}`}><Trash2 size={17} /></button> : null}</article>;
}
