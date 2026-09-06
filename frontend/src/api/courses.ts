import { apiFetch } from "./client";

export interface Course {
  id: string;
  teacher_id: string;
  name: string;
  subject: string;
  grade: string;
}

export interface CourseKnowledgePointAnalytics {
  knowledge_point: string;
  mastery_rate: number;
}

export interface CourseStudentAnalytics {
  student_id: string;
  display_name: string;
  average_score_rate: number;
  error_rate: number;
  weaknesses: string[];
  last_submitted_at: string | null;
}

export interface CoursePublishedExerciseAnalytics {
  exercise_id: string;
  prompt: string;
  standard_answer: string | null;
  correct_rate: number;
  response_count: number;
}

export interface CourseAnalytics {
  average_score_rate: number;
  completion_rate: number;
  knowledge_points: CourseKnowledgePointAnalytics[];
  students: CourseStudentAnalytics[];
  published_exercises: CoursePublishedExerciseAnalytics[];
}

export interface KnowledgePointLearningProfile {
  knowledge_point: string;
  attempt_count: number;
  correct_count: number;
  mastery_rate: number | null;
  error_rate: number | null;
  recent_error_count: number;
  last_review_at: string | null;
  recent_error_patterns: string[];
  priority: "high" | "medium" | "low" | "insufficient_data";
}

export interface StudentLearningProfile {
  student_id: string;
  course_id: string;
  knowledge_points: KnowledgePointLearningProfile[];
  snapshot_at: string;
  snapshot_version: string;
}

export interface CreatedCourse extends Course {
  invite_code: string;
}

export interface CourseCreateRequest {
  name: string;
  subject: string;
  grade: string;
}

export interface Membership {
  id: string;
  course_id: string;
  student_id: string;
  status: "active" | "removed";
}

export type DocumentState = "pending" | "processing" | "ready" | "failed";

export interface CourseDocument {
  id: string;
  course_id: string;
  uploader_id: string;
  original_filename: string;
  mime_type: string;
  content_hash: string;
  state: DocumentState;
  error_summary: string | null;
  created_at: string;
  updated_at: string;
}

export function listCourses(): Promise<Course[]> {
  return apiFetch<Course[]>("/courses");
}

export function getCourse(courseId: string): Promise<Course> {
  return apiFetch<Course>(`/courses/${courseId}`);
}

export function getCourseAnalytics(courseId: string): Promise<CourseAnalytics> {
  return apiFetch<CourseAnalytics>(`/courses/${courseId}/analytics`);
}

export function getStudentLearningProfile(courseId: string): Promise<StudentLearningProfile> {
  return apiFetch<StudentLearningProfile>(`/courses/${courseId}/learning-profile`);
}

export function createCourse(
  request: CourseCreateRequest,
): Promise<CreatedCourse> {
  return apiFetch<CreatedCourse>("/courses", {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export function joinCourse(inviteCode: string): Promise<Membership> {
  return apiFetch<Membership>("/courses/join", {
    method: "POST",
    body: JSON.stringify({ invite_code: inviteCode }),
  });
}

export function rotateCourseInvite(
  courseId: string,
): Promise<{ invite_code: string }> {
  return apiFetch<{ invite_code: string }>(
    `/courses/${courseId}/invite/rotate`,
    {
      method: "POST",
    },
  );
}

export function listDocuments(courseId: string): Promise<CourseDocument[]> {
  return apiFetch<CourseDocument[]>(`/courses/${courseId}/documents`);
}

export function uploadDocument(
  courseId: string,
  file: File,
): Promise<CourseDocument> {
  const body = new FormData();
  body.append("file", file);
  return apiFetch<CourseDocument>(`/courses/${courseId}/documents`, {
    method: "POST",
    body,
  });
}

export function deleteDocument(
  courseId: string,
  documentId: string,
): Promise<void> {
  return apiFetch<void>(`/courses/${courseId}/documents/${documentId}`, {
    method: "DELETE",
  });
}
