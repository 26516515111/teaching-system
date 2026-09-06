import { apiFetch } from "./client";

export type TaskStatus =
  | "draft"
  | "queued"
  | "running"
  | "waiting_answer"
  | "waiting_approval"
  | "completed"
  | "failed"
  | "needs_attention";
export type TaskType =
  | "student_review"
  | "teacher_prep"
  | "lesson_plan"
  | "teacher_exercise"
  | "review_material"
  | "teacher_homework"
  | "self_exercise";
export type WaitingReason =
  | "answer_required"
  | "homework_attempt_required"
  | "self_exercise_attempt_required"
  | "approval_required"
  | "review_approval_required"
  | "teacher_confirmation_required"
  | "wrong_book_selection_required";
export type ArtifactFormat = "markdown" | "pdf" | "docx";
export type KnowledgeScope = {
  mode: "all_documents" | "selected_documents";
  selected_document_ids?: string[];
};
export type GenerationOptions = {
  length: "concise" | "standard" | "detailed";
  style: "lecture" | "interactive" | "inquiry" | "project_based";
};
export type TaskCreateInput = Record<string, unknown> & {
  plan_prompt?: string;
  knowledge_scope?: KnowledgeScope;
  generation_options?: GenerationOptions;
};

export interface Exercise {
  id: string;
  exercise_type: "objective" | "subjective";
  prompt: string;
  options: string[] | null;
  knowledge_point: string;
  max_score: string;
}
export interface Weakness {
  knowledge_point: string;
  remediation: string;
}
export interface Artifact {
  id: string;
  format: ArtifactFormat;
  size_bytes: number;
}
export interface Score {
  total_score: string;
  total_possible: string;
  error_rate: string;
  weaknesses?: Weakness[];
}
export type RoleContent =
  | {
      audience: "student";
      title: string;
      sections: Array<{ heading: string; body: string }>;
    }
  | {
      audience: "teacher";
      title: string;
      objectives: string[];
      lesson: {
        sections: Array<{
          heading: string;
          body: string;
          objectives: string[];
          citations: string[];
        }>;
      };
      slides: Array<{
        title: string;
        bullets: string[];
        speaker_notes: string;
        lesson_section: string;
        citations: string[];
      }>;
      citations: Array<{ id: string; source: string; locator: string }>;
    };
export interface ContentVersion {
  id: string;
  task_id: string;
  version_number: number;
  content_type: "student_review" | "teacher_material";
  content: RoleContent;
  parent_version_id: string | null;
  created_at: string;
}
export interface TaskResult {
  exercises?: Exercise[];
  version?: ContentVersion;
  score?: Score;
  artifacts?: Artifact[];
}
export interface TaskAttention {
  stage: string;
  llm_invoked: boolean;
  llm_attempts: number;
  quality_issues: string[];
  summary: string;
  draft: RoleContent | null;
}

export interface Task {
  id: string;
  course_id: string | null;
  owner_id: string;
  owner_role: "student" | "teacher";
  task_type: TaskType | null;
  thread_id: string | null;
  status: TaskStatus;
  input_snapshot: Record<string, unknown> | null;
  error: string | null;
  version_id: string | null;
  created_at: string;
  updated_at: string;
  waiting_reason: WaitingReason | null;
  action_context: { wrong_question_ids: string[] } | null;
  result?: TaskResult | null;
  attention?: TaskAttention | null;
}
export interface ApprovalView {
  version: ContentVersion;
  approval: Approval | null;
}
export interface Approval {
  id: string;
  task_id: string;
  content_version_id: string;
  reviewer_id: string;
  decision: "approved" | "rejected";
  feedback: string | null;
  decided_at: string;
  audit_event_id: string;
  outbox_event_id: string;
}
export interface Attempt {
  id: string;
  task_id: string;
  student_id: string;
  round_number: number;
  submitted_at: string;
  total_score: string;
  total_possible: string;
  error_rate: string;
}
export interface ManualReviewResume {
  id: string;
  task_id: string;
  actor_id: string;
  feedback: string;
  status: "pending" | "published";
  created_at: string;
}
export interface WrongBookSelection {
  id: string;
  task_id: string;
  actor_id: string;
  version_id: string;
  selected_wrong_question_ids: string[];
  status: "pending" | "published";
  created_at: string;
}
export interface TaskDeletion {
  task_id: string;
  course_id: string | null;
  task_type: TaskType | null;
  topic: string | null;
  prior_status: TaskStatus;
  deleted_at: string;
  deleted_by_id: string;
}

export interface LessonPlanSuggestion {
  topic: string;
  reference_content: string;
}

export interface ExercisePublication {
  task_id: string;
  version_id: string;
  assigned_count: number;
  student_task_ids: string[];
  published_at: string;
}

export interface TaskFeedback {
  id: string;
  task_id: string;
  branch_id: string;
  rating: "positive" | "negative";
  profile_update_status: "not_requested" | "pending" | "applied" | "noop" | "failed";
  created_at: string;
}

export interface CheckpointReviewItem {
  checkpoint_id: string;
  created_at: string;
  node?: string;
  state_changes: Array<{ field: string; before?: unknown; after?: unknown }>;
  messages_added: Array<Record<string, unknown>>;
  restorable: boolean;
  non_restorable_reason?: string;
}

export interface CheckpointReviewPage { items: CheckpointReviewItem[] }

export interface UserProfileView {
  revision: number;
  labels: Array<{
    semantic_key: string;
    value: string;
    origin: "user_explicit" | "inferred";
    status: "active" | "disabled";
    pinned: boolean;
    preference_weight: number;
    last_confirmed_at?: string | null;
  }>;
  content_hash: string;
}

export function createTask(
  courseId: string,
  taskType: TaskType,
  input: TaskCreateInput,
) {
  return apiFetch<Task>("/tasks", {
    method: "POST",
    body: JSON.stringify({ course_id: courseId, task_type: taskType, input }),
  });
}
export function getTask(taskId: string) {
  return apiFetch<Task>(`/tasks/${taskId}`);
}
export function listTasks() {
  return apiFetch<Task[]>("/tasks");
}
export function deleteTask(taskId: string) {
  return apiFetch<TaskDeletion>(`/tasks/${taskId}`, { method: "DELETE" });
}
export function listTaskDeletions(courseId: string) {
  return apiFetch<TaskDeletion[]>(
    `/tasks/deletions?course_id=${encodeURIComponent(courseId)}`,
  );
}
export function getApproval(taskId: string) {
  return apiFetch<ApprovalView>(`/tasks/${taskId}/approval`);
}
export function submitTaskFeedback(
  taskId: string,
  rating: "positive" | "negative",
  idempotencyKey: string,
) {
  return apiFetch<TaskFeedback>(`/tasks/${taskId}/feedback`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ rating }),
  });
}
export function getTaskHistory(taskId: string) {
  return apiFetch<CheckpointReviewPage>(`/memory/tasks/${taskId}/history`);
}
export function requestRollback(
  taskId: string,
  request: { checkpoint_id: string; mode: "replay" | "patch"; input_patch: Record<string, unknown>; reason: string },
  idempotencyKey: string,
) {
  return apiFetch(`/memory/tasks/${taskId}/rollbacks`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(request),
  });
}

export function getMemoryProfile() {
  return apiFetch<UserProfileView>("/memory/profile");
}

export function updateMemoryProfile(
  semanticKey: string,
  edit: { value: string; enabled: boolean; pinned: boolean },
) {
  return apiFetch(`/memory/profile/${encodeURIComponent(semanticKey)}`, {
    method: "PATCH",
    body: JSON.stringify(edit),
  });
}

export function deleteMemoryProfile(semanticKey: string) {
  return apiFetch(`/memory/profile/${encodeURIComponent(semanticKey)}`, {
    method: "DELETE",
  });
}
export function publishTeacherExercise(
  taskId: string,
  idempotencyKey: string,
) {
  return apiFetch<ExercisePublication>(`/tasks/${taskId}/publish`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
  });
}
export function submitAttempt(
  taskId: string,
  answers: Array<{ exercise_id: string; answer: string }>,
  idempotencyKey: string,
) {
  return apiFetch<Attempt>(`/tasks/${taskId}/attempts`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ answers }),
  });
}
export function decideApproval(
  taskId: string,
  versionId: string,
  decision: "approved" | "rejected",
  feedback: string | undefined,
  idempotencyKey: string,
) {
  return apiFetch<Approval>(`/tasks/${taskId}/approval`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({
      version_id: versionId,
      decision,
      ...(feedback ? { feedback } : {}),
    }),
  });
}

export function resumeTask(
  taskId: string,
  feedback: string,
  idempotencyKey: string,
) {
  return apiFetch<ManualReviewResume>(`/tasks/${taskId}/resume`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ feedback }),
  });
}

export function suggestLessonPlan(
  courseId: string,
  materialIds: string[],
  topic: string,
  referenceContent: string,
) {
  return apiFetch<LessonPlanSuggestion>("/tasks/lesson-plan-suggestion", {
    method: "POST",
    body: JSON.stringify({
      course_id: courseId,
      material_ids: materialIds,
      topic,
      reference_content: referenceContent,
    }),
  });
}

export function submitWrongBookSelection(
  taskId: string,
  selection: "all" | "partial" | "none",
  selectedIds: string[],
  idempotencyKey: string,
) {
  return apiFetch<WrongBookSelection>(`/tasks/${taskId}/wrong-book-selection`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({
      selection,
      selected_wrong_question_ids: selection === "partial" ? selectedIds : [],
    }),
  });
}

export function newIdempotencyKey(): string {
  return (
    globalThis.crypto?.randomUUID?.() ??
    `${Date.now()}-${Math.random().toString(16).slice(2)}`
  );
}
