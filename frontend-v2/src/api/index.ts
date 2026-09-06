import { apiBase, apiFetch, idempotencyKey } from "./client";
import type { Approval, ApprovalView, CheckpointPage, Course, CourseAnalytics, CourseDocument, CreatedCourse, ExercisePublication, RegistrationRequest, Task, TaskType, User, UserProfile } from "./types";
export * from "./client";
export * from "./types";

export const authApi = {
  session: () => apiFetch<User>("/auth/me"),
  login: (body: { login: string; password: string }) => apiFetch<void>("/auth/login", { method: "POST", body: JSON.stringify(body) }),
  register: (body: RegistrationRequest) => apiFetch<User>("/auth/register", { method: "POST", body: JSON.stringify(body) }),
  sendVerificationCode: (email: string) => apiFetch<{ detail: string; retry_after_seconds: number }>("/auth/send-verification-code", { method: "POST", body: JSON.stringify({ email }) }),
  logout: () => apiFetch<void>("/auth/logout", { method: "POST" }),
};
export const courseApi = {
  list: () => apiFetch<Course[]>("/courses"),
  get: (id: string) => apiFetch<Course>(`/courses/${id}`),
  create: (body: Pick<Course, "name" | "subject" | "grade">) => apiFetch<CreatedCourse>("/courses", { method: "POST", body: JSON.stringify(body) }),
  join: (invite_code: string) => apiFetch("/courses/join", { method: "POST", body: JSON.stringify({ invite_code }) }),
  rotateInvite: (id: string) => apiFetch<{ invite_code: string }>(`/courses/${id}/invite/rotate`, { method: "POST" }),
  analytics: (id: string) => apiFetch<CourseAnalytics>(`/courses/${id}/analytics`),
  documents: (id: string) => apiFetch<CourseDocument[]>(`/courses/${id}/documents`),
  upload: (id: string, file: File) => { const body = new FormData(); body.append("file", file); return apiFetch<CourseDocument>(`/courses/${id}/documents`, { method: "POST", body }); },
  removeDocument: (courseId: string, documentId: string) => apiFetch<void>(`/courses/${courseId}/documents/${documentId}`, { method: "DELETE" }),
};
export const taskApi = {
  list: () => apiFetch<Task[]>("/tasks"), get: (id: string) => apiFetch<Task>(`/tasks/${id}`),
  retry: (id: string) => apiFetch<Task>(`/tasks/${id}/retry`, { method: "POST" }),
  create: (course_id: string, task_type: TaskType, input: import("./types").TaskCreateInput) => apiFetch<Task>("/tasks", { method: "POST", body: JSON.stringify({ course_id, task_type, input }) }),
  remove: (id: string) => apiFetch(`/tasks/${id}`, { method: "DELETE" }), approval: (id: string) => apiFetch<ApprovalView>(`/tasks/${id}/approval`),
  decide: (id: string, version_id: string, decision: "approved" | "rejected", feedback?: string) => apiFetch<Approval>(`/tasks/${id}/approval`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey() }, body: JSON.stringify({ version_id, decision, feedback }) }),
  attempt: (id: string, answers: Array<{ exercise_id: string; answer: string }>) => apiFetch(`/tasks/${id}/attempts`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey() }, body: JSON.stringify({ answers }) }),
  resume: (id: string, feedback: string) => apiFetch(`/tasks/${id}/resume`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey() }, body: JSON.stringify({ feedback }) }),
  selectWrongBook: (id: string, selection: "all" | "partial" | "none", selected_wrong_question_ids: string[]) => apiFetch(`/tasks/${id}/wrong-book-selection`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey() }, body: JSON.stringify({ selection, selected_wrong_question_ids }) }),
  publish: (id: string) => apiFetch<ExercisePublication>(`/tasks/${id}/publish`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey() } }),
  feedback: (id: string, rating: "positive" | "negative") => apiFetch(`/tasks/${id}/feedback`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey() }, body: JSON.stringify({ rating }) }),
  history: (id: string) => apiFetch<CheckpointPage>(`/memory/tasks/${id}/history`),
  rollback: (id: string, checkpoint_id: string, reason: string) => apiFetch(`/memory/tasks/${id}/rollbacks`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey() }, body: JSON.stringify({ checkpoint_id, mode: "replay", input_patch: {}, reason }) }),
};
export const memoryApi = {
  get: () => apiFetch<UserProfile>("/memory/profile"),
  update: (key: string, body: { value: string; enabled: boolean; pinned: boolean }) => apiFetch(`/memory/profile/${encodeURIComponent(key)}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (key: string) => apiFetch(`/memory/profile/${encodeURIComponent(key)}`, { method: "DELETE" }),
};
export function artifactUrl(id: string) { return `${apiBase}/artifacts/${id}/download`; }
export function documentUrl(courseId: string, documentId: string, mode: "view" | "download" = "view") { return `${apiBase}/courses/${courseId}/documents/${documentId}/${mode}`; }
export function taskEventUrl(id: string) { return `${apiBase}/tasks/${id}/events`; }
