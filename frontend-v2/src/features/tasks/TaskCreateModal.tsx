import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Check, FileText, Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";

import { courseApi, taskApi, type TaskCreateInput, type TaskType, type UserRole } from "../../api";
import { Loading, Problem } from "../../components/AsyncState";
import { Modal } from "../../components/Modal";

const options: Record<UserRole, Array<{ value: TaskType; label: string; detail: string }>> = {
  teacher: [
    { value: "lesson_plan", label: "教学设计", detail: "生成教学目标、课堂结构与活动安排" },
    { value: "teacher_exercise", label: "课堂练习", detail: "设置题型、难度和题量，生成后可发布" },
    { value: "teacher_prep", label: "完整备课", detail: "整合讲解、课件卡片与教学材料" },
  ],
  student: [
    { value: "student_review", label: "复习资料", detail: "从选定资料提炼知识卡片与复习重点" },
    { value: "self_exercise", label: "自主练习", detail: "从选定资料生成指定题型的即时练习" },
  ],
};

export function TaskCreateModal({ courseId, role }: { courseId: string; role: UserRole }) {
  const [open, setOpen] = useState(false);
  const [type, setType] = useState<TaskType>(options[role][0].value);
  const [scopeMode, setScopeMode] = useState<"all_documents" | "selected_documents">("all_documents");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const navigate = useNavigate();
  const client = useQueryClient();
  const documents = useQuery({ queryKey: ["courses", courseId, "documents"], queryFn: () => courseApi.documents(courseId), enabled: open });
  const readyDocuments = (documents.data ?? []).filter((document) => document.state === "ready");
  const requiresSelection = role === "student" || scopeMode === "selected_documents";
  const mutation = useMutation({ mutationFn: (input: TaskCreateInput) => taskApi.create(courseId, type, input), onSuccess: async (task) => { await client.invalidateQueries({ queryKey: ["tasks"] }); setOpen(false); void navigate(`/tasks/${task.id}`); } });

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const value = (name: string) => String(data.get(name) ?? "").trim();
    const topic = value("topic");
    // V2 graphs need concrete material IDs even when the teacher chooses the
    // course-wide scope; the scope still tells retrieval it may use all of them.
    const materialIds = requiresSelection ? selectedIds : readyDocuments.map((document) => document.id);
    const knowledge_scope = { mode: requiresSelection ? "selected_documents" as const : "all_documents" as const, selected_document_ids: materialIds };
    let input: TaskCreateInput;
    if (type === "lesson_plan" || type === "teacher_prep") input = { topic, plan_prompt: value("plan_prompt") || topic, reference_content: value("reference_content"), knowledge_scope, generation_options: { length: value("length") as "concise" | "standard" | "detailed", style: value("style") as "lecture" | "interactive" | "inquiry" | "project_based" } };
    else if (type === "teacher_exercise") input = { topic, source_type: "course_material", knowledge_scope, material_ids: materialIds, question_types: data.getAll("question_types").map(String), difficulty: value("difficulty"), question_count: Number(value("question_count")) };
    else if (type === "self_exercise") input = { topic, material_ids: materialIds, question_types: data.getAll("question_types").map(String), difficulty: value("difficulty"), question_count: Number(value("question_count")) };
    else input = { topic, material_ids: materialIds, reference_content: value("reference_content") };
    mutation.mutate(input);
  };

  const toggleDocument = (id: string) => setSelectedIds((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  return <><button className="primary" type="button" onClick={() => setOpen(true)}><Plus size={17} />创建任务</button><Modal open={open} title="创建学习任务" onClose={() => setOpen(false)}><form className="form-stack task-create-form" onSubmit={submit}>
    <fieldset className="choice-grid"><legend>选择任务类型</legend>{options[role].map((option) => <label key={option.value}><input type="radio" name="task_type" value={option.value} checked={type === option.value} onChange={() => setType(option.value)} /><span><strong>{option.label}</strong><small>{option.detail}</small></span></label>)}</fieldset>
    <TaskFields type={type} />
    {role === "teacher" ? <label>知识范围<select value={scopeMode} onChange={(event) => setScopeMode(event.target.value as typeof scopeMode)}><option value="all_documents">课程全部资料</option><option value="selected_documents">选择指定资料</option></select></label> : null}
    {requiresSelection ? <fieldset className="document-picker"><legend><FileText size={16} />选择知识库资料 <small>已选 {selectedIds.length} 项</small></legend>{documents.isPending ? <Loading>正在读取课程资料…</Loading> : readyDocuments.length ? readyDocuments.map((document) => <label key={document.id}><input type="checkbox" checked={selectedIds.includes(document.id)} onChange={() => toggleDocument(document.id)} /><span><FileText size={17} /><span><strong>{document.original_filename}</strong><small>已解析，可用于生成</small></span>{selectedIds.includes(document.id) ? <Check size={16} /> : null}</span></label>) : <p className="picker-empty"><BookOpen size={18} />课程中还没有可用资料，请先上传并等待解析完成。</p>}</fieldset> : null}
    <Problem error={mutation.error} /><div className="modal-actions"><button type="button" className="secondary" onClick={() => setOpen(false)}>取消</button><button className="primary" disabled={mutation.isPending || (requiresSelection && selectedIds.length === 0) || (type === "teacher_exercise" && readyDocuments.length === 0)}>{mutation.isPending ? "正在创建…" : "创建并开始"}</button></div>
  </form></Modal></>;
}

function TaskFields({ type }: { type: TaskType }) {
  if (type === "teacher_exercise" || type === "self_exercise") return <><label>练习主题<input name="topic" required placeholder="例如：二次函数图像与性质" /></label><fieldset className="inline-options"><legend>题型</legend><label><input type="checkbox" name="question_types" value="objective" defaultChecked />客观题</label><label><input type="checkbox" name="question_types" value="subjective" />主观题</label></fieldset><div className="form-grid"><label>难度<select name="difficulty" defaultValue="medium"><option value="easy">基础</option><option value="medium">适中</option><option value="hard">挑战</option></select></label><label>题目数量<input name="question_count" type="number" min="1" max="100" defaultValue="5" required /></label></div></>;
  if (type === "lesson_plan" || type === "teacher_prep") return <><label>教学主题<input name="topic" required placeholder="例如：光合作用的过程与意义" /></label><label>教学目标与重点<textarea name="plan_prompt" rows={3} required placeholder="说明本节课希望学生掌握什么，以及需要重点突破的内容" /></label><label>补充教学要求<textarea name="reference_content" rows={3} placeholder="可选：课时、课堂活动、评价方式等" /></label><div className="form-grid"><label>内容长度<select name="length" defaultValue="standard"><option value="concise">精简</option><option value="standard">标准</option><option value="detailed">详细</option></select></label><label>教学风格<select name="style" defaultValue="lecture"><option value="lecture">讲授</option><option value="interactive">互动</option><option value="inquiry">探究</option><option value="project_based">项目式</option></select></label></div></>;
  return <><label>复习主题<input name="topic" required placeholder="例如：软件工程开发模型" /></label><label>复习侧重点<textarea name="reference_content" rows={3} placeholder="可选：需要重点总结、对比或记忆的内容" /></label></>;
}
