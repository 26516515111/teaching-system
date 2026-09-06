export type UserRole = "teacher" | "student";

export interface User {
  id: string;
  email: string;
  username: string;
  role: UserRole;
  display_name: string;
  grade: string | null;
  learning_level: string | null;
  subject: string | null;
  teaching_grade: string | null;
  teaching_style: string | null;
}

export interface RegistrationRequest {
  email: string;
  username: string;
  password: string;
  role: UserRole;
  display_name: string;
  grade?: string;
  learning_level?: string;
  subject?: string;
  teaching_grade?: string;
  teaching_style?: string;
  verification_code: string;
}

export interface Course { id: string; teacher_id: string; name: string; subject: string; grade: string }
export interface CreatedCourse extends Course { invite_code: string }
export type DocumentState = "pending" | "processing" | "ready" | "failed";
export interface CourseDocument {
  id: string; course_id: string; uploader_id: string; original_filename: string;
  mime_type: string; state: DocumentState; error_summary: string | null;
  created_at: string; updated_at: string;
}

export interface CourseAnalytics {
  average_score_rate: number;
  completion_rate: number;
  knowledge_points: Array<{ knowledge_point: string; mastery_rate: number }>;
  students: Array<{
    student_id: string; display_name: string; average_score_rate: number;
    error_rate: number; weaknesses: string[]; last_submitted_at: string | null;
  }>;
  published_exercises: Array<{
    exercise_id: string; prompt: string; standard_answer: string | null;
    correct_rate: number; response_count: number;
  }>;
}

export type TaskStatus = "draft" | "queued" | "running" | "waiting_answer" | "waiting_approval" | "completed" | "failed" | "needs_attention";
export type TaskType = "student_review" | "teacher_prep" | "lesson_plan" | "teacher_exercise" | "review_material" | "teacher_homework" | "self_exercise";
export type KnowledgeScope = {
  mode: "all_documents" | "selected_documents";
  selected_document_ids: string[];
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
export interface Exercise { id: string; exercise_type: "objective" | "subjective"; prompt: string; options: string[] | null; knowledge_point: string; max_score: string }
export interface Artifact { id: string; format: "markdown" | "pdf" | "docx"; size_bytes: number }
export interface Weakness { knowledge_point: string; remediation: string }
export interface Score { total_score: string; total_possible: string; error_rate: string; weaknesses?: Weakness[] }
export interface AnswerReview { exercise_id: string; answer: string; score: string; possible: string; correct: boolean; reference_answer: string | null; reason: string }

export type RoleContent = {
  audience: "student"; title: string; sections: Array<{ heading: string; body: string }>;
} | {
  audience: "teacher"; title: string; objectives: string[];
  lesson: { sections: Array<{ heading: string; body: string; objectives: string[]; citations: string[] }> };
  slides: Array<{ title: string; bullets: string[]; speaker_notes: string; lesson_section: string; citations: string[] }>;
  citations: Array<{ id: string; source: string; locator: string }>;
};

export interface ContentVersion {
  id: string; task_id: string; version_number: number;
  content_type: "student_review" | "teacher_material"; content: RoleContent;
  parent_version_id: string | null; created_at: string;
}
export interface Task {
  id: string; course_id: string | null; owner_id: string; owner_role: UserRole;
  task_type: TaskType | null; thread_id: string | null; status: TaskStatus;
  input_snapshot: Record<string, unknown> | null; error: string | null;
  version_id: string | null; created_at: string; updated_at: string;
  waiting_reason: string | null; action_context: { wrong_question_ids: string[] } | null;
  result?: { exercises?: Exercise[]; version?: ContentVersion; score?: Score; artifacts?: Artifact[]; answer_reviews?: AnswerReview[] } | null;
  attention?: { stage: string; summary: string; quality_issues: string[]; draft: RoleContent | null } | null;
}
export interface Approval { id: string; task_id: string; content_version_id: string; decision: "approved" | "rejected"; feedback: string | null; decided_at: string }
export interface ApprovalView { version: ContentVersion; approval: Approval | null }
export interface ExercisePublication { task_id: string; version_id: string; assigned_count: number; student_task_ids: string[]; published_at: string }
export interface CheckpointPage { items: Array<{ checkpoint_id: string; created_at: string; node?: string; state_changes: Array<{ field: string; before?: unknown; after?: unknown }>; restorable: boolean; non_restorable_reason?: string }> }
export interface UserProfile {
  revision: number; content_hash: string;
  labels: Array<{ semantic_key: string; value: string; origin: "user_explicit" | "inferred"; status: "active" | "disabled"; pinned: boolean; preference_weight: number }>;
}
