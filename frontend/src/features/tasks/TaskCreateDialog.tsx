import { Plus, Sparkles, X } from "lucide-react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import type { UserRole } from "../../api/auth";
import { listDocuments, type CourseDocument } from "../../api/courses";
import {
  createTask,
  suggestLessonPlan,
  type TaskType,
} from "../../api/tasks";
import { Problem } from "../auth/LoginPage";

const modes: Record<UserRole, Array<{ value: TaskType; label: string }>> = {
  teacher: [
    { value: "lesson_plan", label: "生成教案" },
    { value: "teacher_exercise", label: "创建题目" },
  ],
  student: [
    { value: "review_material", label: "生成复习资料" },
    { value: "teacher_homework", label: "完成教师作业" },
    { value: "self_exercise", label: "自主生成习题" },
  ],
};

type TeacherExerciseSource = "image" | "text" | "course_material";

function MaterialSelector({
  label,
  documents,
  selectedIds,
  onChange,
  loading,
}: {
  label: string;
  documents: CourseDocument[];
  selectedIds: string[];
  onChange: (ids: string[]) => void;
  loading: boolean;
}) {
  const selected = documents.filter((item) => selectedIds.includes(item.id));
  const available = documents.filter((item) => !selectedIds.includes(item.id));
  return (
    <div className="field-label material-selector">
      <label>
        {label}
        <select
          aria-label={label}
          value=""
          disabled={loading || documents.length === 0}
          onChange={(event) => {
            if (event.target.value) {
              onChange([...selectedIds, event.target.value]);
            }
          }}
        >
          <option value="">
            {loading
              ? "正在载入资料…"
              : documents.length === 0
                ? "暂无已就绪资料"
                : "选择课程资料"}
          </option>
          {available.map((document) => (
            <option key={document.id} value={document.id}>
              {document.original_filename} ({document.id})
            </option>
          ))}
        </select>
      </label>
      {selected.length > 0 && (
        <ul className="selected-materials" aria-label={`已选${label}`}>
          {selected.map((document) => (
            <li key={document.id}>
              <span>
                {document.original_filename}
                <small>{document.id}</small>
              </span>
              <button
                type="button"
                title={`移除 ${document.original_filename}`}
                aria-label={`移除 ${document.original_filename}`}
                onClick={() =>
                  onChange(selectedIds.filter((id) => id !== document.id))
                }
              >
                <X size={16} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function csv(value: FormDataEntryValue | null) {
  return String(value ?? "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

async function imageDataUrl(file: File | null) {
  if (!file || file.size === 0) return undefined;
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  bytes.forEach((byte) => (binary += String.fromCharCode(byte)));
  return `data:${file.type};base64,${btoa(binary)}`;
}

export function TaskCreateDialog({
  courseId,
  role,
}: {
  courseId: string;
  role: UserRole;
}) {
  const [open, setOpen] = useState(false);
  const [taskType, setTaskType] = useState<TaskType>(modes[role][0].value);
  const [exerciseSource, setExerciseSource] =
    useState<TeacherExerciseSource>("text");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [materialIds, setMaterialIds] = useState<string[]>([]);
  const [topic, setTopic] = useState("");
  const [source, setSource] = useState("");
  const [scopeMode, setScopeMode] = useState<"all_documents" | "selected_documents">("all_documents");
  const [planLength, setPlanLength] = useState<"concise" | "standard" | "detailed">("standard");
  const [planStyle, setPlanStyle] = useState<"lecture" | "interactive" | "inquiry" | "project_based">("lecture");
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const navigate = useNavigate();
  const label = role === "teacher" ? "创建备课任务" : "创建复习任务";
  const documents = useQuery({
    queryKey: ["courses", courseId, "documents"],
    queryFn: () => listDocuments(courseId),
    enabled: open,
  });
  const readyDocuments = (documents.data ?? []).filter(
    (document) => document.state === "ready",
  );
  const mutation = useMutation({
    mutationFn: ({
      type,
      input,
    }: {
      type: TaskType;
      input: Record<string, unknown>;
    }) => createTask(courseId, type, input),
    onSuccess: (task) => void navigate(`/tasks/${task.id}`),
  });
  const suggestion = useMutation({
    mutationFn: () => suggestLessonPlan(courseId, materialIds, topic, source),
    onSuccess: (result) => {
      setTopic(result.topic);
      setSource(result.reference_content);
    },
  });
  useEffect(() => {
    if (open && dialog.current && !dialog.current.open) {
      dialog.current.showModal();
      dialog.current
        .querySelector<HTMLInputElement | HTMLSelectElement>("input, select")
        ?.focus();
    }
  }, [open]);
  function close() {
    dialog.current?.close();
    setOpen(false);
    setValidationError(null);
    trigger.current?.focus();
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const submittedTopic = String(data.get("topic") ?? "").trim();
    const submittedSource = String(data.get("source") ?? "").trim();
    const knowledgePointIds = csv(data.get("knowledge_point_ids"));
    const questionTypes = data
      .getAll("question_types")
      .map(String)
      .filter(Boolean);
    if (
      taskType === "review_material" &&
      materialIds.length === 0 &&
      knowledgePointIds.length === 0 &&
      !submittedSource
    ) {
      setValidationError("请选择资料或知识点，或填写参考内容。");
      return;
    }
    if (
      taskType === "self_exercise" &&
      materialIds.length === 0 &&
      knowledgePointIds.length === 0
    ) {
      setValidationError("资料和知识点至少选择一项。");
      return;
    }
    if (taskType === "self_exercise" && questionTypes.length === 0) {
      setValidationError("请至少选择一种题型。");
      return;
    }
    if (scopeMode === "selected_documents" && materialIds.length === 0 && (taskType === "lesson_plan" || (taskType === "teacher_exercise" && exerciseSource === "course_material"))) {
      setValidationError("请选择用于生成题目的课程资料。");
      return;
    }
    setValidationError(null);
    let input: Record<string, unknown>;
    if (taskType === "lesson_plan")
      input = {
        topic: submittedTopic,
        material_ids: materialIds,
        source_sections: submittedSource
          ? [{ heading: submittedTopic, body: submittedSource }]
          : [],
        search_enabled: data.get("search_enabled") === "on",
        search_query: String(data.get("search_query") ?? "").trim(),
        plan_prompt: submittedTopic,
        knowledge_scope: { mode: scopeMode, selected_document_ids: scopeMode === "selected_documents" ? materialIds : [] },
        generation_options: { length: planLength, style: planStyle },
      };
    else if (taskType === "teacher_exercise") {
      const file =
        data.get("image") instanceof File ? (data.get("image") as File) : null;
      input = {
        source_type: String(data.get("source_type") ?? "text"),
        question_text: exerciseSource === "text" ? submittedTopic : undefined,
        teacher_answer: String(data.get("teacher_answer") ?? "").trim(),
        material_ids: materialIds,
        knowledge_scope: { mode: scopeMode, selected_document_ids: scopeMode === "selected_documents" ? materialIds : [] },
        question_types: questionTypes,
        difficulty: String(data.get("difficulty") ?? "medium"),
        question_count: Number(data.get("question_count") ?? 1),
        image_uri: await imageDataUrl(file),
        image_name: file?.name,
        image_mime_type: file?.type,
      };
    } else if (taskType === "teacher_homework")
      input = { homework_id: String(data.get("homework_id") ?? "").trim() };
    else if (taskType === "self_exercise")
      input = {
        material_ids: materialIds,
        knowledge_point_ids: knowledgePointIds,
        question_types: questionTypes,
        difficulty: String(data.get("difficulty") ?? "medium"),
        question_count: Number(data.get("question_count") ?? 10),
      };
    else
      input = {
        learning_goal: submittedTopic,
        material_ids: materialIds,
        knowledge_point_ids: knowledgePointIds,
        source_sections: submittedSource
          ? [{ heading: submittedTopic, body: submittedSource }]
          : [],
      };
    mutation.mutate({ type: taskType, input });
  }
  const exercise = taskType === "teacher_exercise";
  const selfExercise = taskType === "self_exercise";
  const review = taskType === "review_material";
  return (
    <>
      <button
        ref={trigger}
        className="icon-label"
        type="button"
        title={label}
        onClick={() => setOpen(true)}
      >
        <Plus size={16} aria-hidden="true" />
        {label}
      </button>
      {open && (
        <dialog
          ref={dialog}
          aria-labelledby="create-task-title"
          onCancel={(event) => {
            event.preventDefault();
            close();
          }}
        >
          <h2 id="create-task-title">{label}</h2>
          <form onSubmit={(event) => void submit(event)}>
            <label className="field-label">
              功能
              <select
                aria-label="任务功能"
                value={taskType}
                onChange={(event) => {
                  setTaskType(event.target.value as TaskType);
                  setExerciseSource("text");
                  setMaterialIds([]);
                }}
              >
                {modes[role].map((mode) => (
                  <option key={mode.value} value={mode.value}>
                    {mode.label}
                  </option>
                ))}
              </select>
            </label>
            {(taskType === "lesson_plan" ||
              review ||
              (exercise && exerciseSource === "text")) && (
              <label className="field-label">
                {exercise ? "题目文字" : "主题"}
                <input
                  name="topic"
                  aria-label="任务主题"
                  required
                  maxLength={500}
                  value={topic}
                  onChange={(event) => setTopic(event.target.value)}
                />
              </label>
            )}
            {(taskType === "lesson_plan" || review) && (
              <label className="field-label">
                参考内容
                <textarea
                  name="source"
                  aria-label="参考内容"
                  maxLength={20000}
                  rows={5}
                  value={source}
                  onChange={(event) => setSource(event.target.value)}
                />
              </label>
            )}
            {taskType === "lesson_plan" && (
              <>
                <MaterialSelector
                  label="教案资料"
                  documents={readyDocuments}
                  selectedIds={materialIds}
                  onChange={setMaterialIds}
                  loading={documents.isPending}
                />
                <label className="field-label">知识范围<select value={scopeMode} onChange={(event) => setScopeMode(event.target.value as typeof scopeMode)}><option value="all_documents">课程全部文档</option><option value="selected_documents">指定文件</option></select></label>
                <label className="field-label">教案长度<select value={planLength} onChange={(event) => setPlanLength(event.target.value as typeof planLength)}><option value="concise">精简</option><option value="standard">标准</option><option value="detailed">详细</option></select></label>
                <label className="field-label">教案风格<select value={planStyle} onChange={(event) => setPlanStyle(event.target.value as typeof planStyle)}><option value="lecture">讲授</option><option value="interactive">互动</option><option value="inquiry">探究</option><option value="project_based">项目式</option></select></label>
                <button
                  type="button"
                  className="icon-label ai-suggestion-button"
                  disabled={suggestion.isPending}
                  onClick={() => suggestion.mutate()}
                >
                  <Sparkles size={16} aria-hidden="true" />
                  {suggestion.isPending ? "正在生成提示…" : "生成 AI 提示"}
                </button>
                <label>
                  <input type="checkbox" name="search_enabled" />
                  启用联网搜索
                </label>
                <label className="field-label">
                  搜索内容
                  <input name="search_query" />
                </label>
              </>
            )}
            {exercise && (
              <>
                <label className="field-label">
                  题目来源
                  <select
                    name="source_type"
                    value={exerciseSource}
                    onChange={(event) =>
                      setExerciseSource(
                        event.target.value as TeacherExerciseSource,
                      )
                    }
                  >
                    <option value="text">文字</option>
                    <option value="image">图片</option>
                    <option value="course_material">课程资料</option>
                  </select>
                </label>
                {exerciseSource === "image" && (
                  <label className="field-label">
                    题目图片
                    <input type="file" name="image" accept="image/*" required />
                  </label>
                )}
                {exerciseSource !== "course_material" && (
                  <label className="field-label">
                    标准答案
                    <textarea name="teacher_answer" required />
                  </label>
                )}
              </>
            )}
            {(review ||
              selfExercise ||
              (exercise && exerciseSource === "course_material")) && (
              <MaterialSelector
                label={exercise ? "出题资料" : "课程资料"}
                documents={readyDocuments}
                selectedIds={materialIds}
                onChange={setMaterialIds}
                loading={documents.isPending}
              />
            )}
            {(review || selfExercise) && (
              <label className="field-label">
                知识点 ID（逗号分隔）
                <input name="knowledge_point_ids" />
              </label>
            )}
            {taskType === "teacher_homework" && (
              <label className="field-label">
                作业 ID
                <input name="homework_id" required />
              </label>
            )}
            {(selfExercise ||
              (exercise && exerciseSource === "course_material")) && (
              <>
                <fieldset className="choice-fieldset">
                  <legend>题型</legend>
                  <label>
                    <input
                      type="checkbox"
                      name="question_types"
                      value="objective"
                      defaultChecked
                    />
                    客观题
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      name="question_types"
                      value="subjective"
                    />
                    主观题
                  </label>
                </fieldset>
                <label className="field-label">
                  难度
                  <select name="difficulty" defaultValue="medium">
                    <option value="easy">简单</option>
                    <option value="medium">中等</option>
                    <option value="hard">困难</option>
                  </select>
                </label>
                <label className="field-label">
                  题量
                  <input
                    type="number"
                    name="question_count"
                    min={1}
                    max={100}
                    defaultValue={selfExercise ? 10 : 5}
                  />
                </label>
              </>
            )}
            {validationError && <p role="alert">{validationError}</p>}
            <Problem error={mutation.error ?? suggestion.error ?? documents.error} />
            <div className="action-row">
              <button type="button" onClick={close}>
                取消
              </button>
              <button type="submit" disabled={mutation.isPending}>
                {mutation.isPending ? "正在创建…" : "开始任务"}
              </button>
            </div>
          </form>
        </dialog>
      )}
    </>
  );
}
