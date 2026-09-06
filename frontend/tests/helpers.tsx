import "@testing-library/jest-dom/vitest";

import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render } from "@testing-library/react";
import { RouterProvider } from "react-router-dom";
import { afterEach, vi } from "vitest";

import type { User } from "../src/api/auth";
import type {
  Course,
  CourseAnalytics,
  CourseDocument,
} from "../src/api/courses";
import type { Task, TaskStatus } from "../src/api/tasks";
import { createAppRouter } from "../src/app/router";
import { createQueryClient } from "../src/app/queryClient";

interface RenderAppOptions {
  user?: User | null;
  logoutStatus?: number;
  courses?: Course[];
  coursesStatus?: number;
  joinStatus?: number;
  course?: Course;
  courseStatus?: number;
  analytics?: CourseAnalytics;
  analyticsStatus?: number;
  documents?: CourseDocument[];
  documentSnapshots?: CourseDocument[][];
  documentsStatus?: number;
  lessonSuggestion?: { topic: string; reference_content: string };
  initialEntries?: string[];
  task?: Task;
  tasks?: Task[];
  taskStatus?: number;
  memoryHistoryDisabled?: boolean;
  approval?: unknown;
  publication?: unknown;
  attempt?: unknown;
  taskDeletions?: unknown[];
  deleteTaskStatus?: number;
}

export function task(
  status: TaskStatus = "queued",
  overrides: Partial<Task> = {},
): Task {
  return {
    id: "77777777-7777-4777-8777-777777777777",
    course_id: "55555555-5555-4555-8555-555555555555",
    owner_id: studentUser().id,
    owner_role: "student",
    task_type: "student_review",
    thread_id: "task-thread-1",
    status,
    input_snapshot: { topic: "牛顿第二定律" },
    error: null,
    version_id: null,
    created_at: "2026-07-18T08:00:00Z",
    updated_at: "2026-07-18T08:01:00Z",
    waiting_reason:
      status === "waiting_answer"
        ? "answer_required"
        : status === "waiting_approval"
          ? "approval_required"
          : null,
    action_context: null,
    ...overrides,
  };
}

export function teacherUser(overrides: Partial<User> = {}): User {
  return {
    id: "11111111-1111-4111-8111-111111111111",
    email: "teacher@example.test",
    username: "physics_teacher",
    role: "teacher",
    display_name: "王老师",
    grade: null,
    learning_level: null,
    subject: "物理",
    teaching_grade: "高一",
    teaching_style: "探究式",
    ...overrides,
  };
}

export function studentUser(overrides: Partial<User> = {}): User {
  return {
    id: "22222222-2222-4222-8222-222222222222",
    email: "student@example.test",
    username: "student_one",
    role: "student",
    display_name: "小林",
    grade: "高一",
    learning_level: "基础",
    subject: null,
    teaching_grade: null,
    teaching_style: null,
    ...overrides,
  };
}

export function renderApp({
  user = teacherUser(),
  logoutStatus = 204,
  courses = [],
  coursesStatus = 200,
  joinStatus = 201,
  course,
  courseStatus = 200,
  analytics,
  analyticsStatus = 200,
  documents = [],
  documentSnapshots,
  documentsStatus = 200,
  lessonSuggestion = {
    topic: "AI 建议主题",
    reference_content: "AI 建议参考内容",
  },
  initialEntries = ["/courses"],
  task: currentTask,
  tasks = currentTask ? [currentTask] : [],
  taskStatus = 200,
  memoryHistoryDisabled = false,
  approval,
  publication,
  attempt,
  taskDeletions = [],
  deleteTaskStatus = 200,
}: RenderAppOptions = {}) {
  let currentDocuments = [...documents];
  let currentTaskDeletions = [...taskDeletions];
  let documentListRequests = 0;
  const queryClient = createQueryClient();
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url === "/api/auth/me") {
        return jsonResponse(
          user ?? { type: "about:blank", title: "Unauthorized", status: 401 },
          user ? 200 : 401,
        );
      }
      if (url === "/api/auth/login" && method === "POST") {
        return new Response(null, { status: 204 });
      }
      if (url === "/api/auth/register" && method === "POST") {
        return jsonResponse(user ?? studentUser(), 201);
      }
      if (url === "/api/auth/logout" && method === "POST") {
        if (logoutStatus !== 204) return problemResponse(logoutStatus);
        return new Response(null, { status: 204 });
      }
      if (url === "/api/courses" && method === "GET") {
        if (coursesStatus !== 200) return problemResponse(coursesStatus);
        return jsonResponse(courses);
      }
      if (url === "/api/courses" && method === "POST") {
        return jsonResponse(
          {
            id: "33333333-3333-4333-8333-333333333333",
            teacher_id: teacherUser().id,
            name: "新课程",
            subject: "物理",
            grade: "高一",
            invite_code: "invite-code-123456",
          },
          201,
        );
      }
      if (url === "/api/courses/join" && method === "POST") {
        if (joinStatus !== 201) return problemResponse(joinStatus);
        return jsonResponse(
          {
            id: "44444444-4444-4444-8444-444444444444",
            course_id: course?.id ?? courses[0]?.id,
            student_id: studentUser().id,
            status: "active",
          },
          joinStatus,
        );
      }
      if (url === "/api/tasks" && method === "POST") {
        return jsonResponse(currentTask ?? task("queued"), 202);
      }
      if (url === "/api/tasks/lesson-plan-suggestion" && method === "POST") {
        return jsonResponse(lessonSuggestion);
      }
      if (url === "/api/tasks" && method === "GET") {
        return jsonResponse(tasks);
      }
      if (url.startsWith("/api/tasks/deletions?") && method === "GET") {
        return jsonResponse(currentTaskDeletions);
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}` &&
        method === "DELETE"
      ) {
        if (deleteTaskStatus !== 200) return problemResponse(deleteTaskStatus);
        const deleted = {
          task_id: currentTask.id,
          course_id: currentTask.course_id,
          task_type: currentTask.task_type,
          topic: currentTask.input_snapshot?.topic ?? null,
          prior_status: currentTask.status,
          deleted_at: "2026-08-04T08:00:00Z",
          deleted_by_id: user?.id ?? teacherUser().id,
        };
        currentTaskDeletions = [deleted, ...currentTaskDeletions];
        return jsonResponse(deleted);
      }
      if (currentTask && url === `/api/tasks/${currentTask.id}`) {
        if (taskStatus !== 200) return problemResponse(taskStatus);
        // Reflect the latest cached status so an SSE-driven refetch does not
        // clobber a status the server has already advanced to.
        const cached = queryClient.getQueryData<Task>([
          "tasks",
          currentTask.id,
        ]);
        return jsonResponse(
          cached ? { ...currentTask, status: cached.status } : currentTask,
        );
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}/approval` &&
        method === "GET"
      ) {
        return jsonResponse(approval ?? {}, 200);
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}/approval` &&
        method === "POST"
      ) {
        return jsonResponse(approval ?? {}, 202);
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}/publish` &&
        method === "POST"
      ) {
        return jsonResponse(
          publication ?? {
            task_id: currentTask.id,
            version_id: currentTask.version_id,
            assigned_count: 1,
            student_task_ids: ["aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"],
            published_at: "2026-08-06T08:00:00Z",
          },
          201,
        );
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}/attempts` &&
        method === "POST"
      ) {
        return jsonResponse(attempt ?? {}, 202);
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}/resume` &&
        method === "POST"
      ) {
        queryClient.setQueryData<Task>(["tasks", currentTask.id], {
          ...currentTask,
          status: "queued",
        });
        return jsonResponse(
          {
            id: "99999999-9999-4999-8999-999999999999",
            task_id: currentTask.id,
            feedback: JSON.parse(String(init?.body)).feedback,
            status: "pending",
            created_at: "2026-07-18T08:02:00Z",
          },
          202,
        );
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}/wrong-book-selection` &&
        method === "POST"
      ) {
        const body = JSON.parse(String(init?.body)) as {
          selection: "all" | "partial" | "none";
          selected_wrong_question_ids: string[];
        };
        return jsonResponse(
          {
            id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            task_id: currentTask.id,
            actor_id: currentTask.owner_id,
            version_id: currentTask.version_id,
            selected_wrong_question_ids:
              body.selection === "all"
                ? currentTask.action_context?.wrong_question_ids
                : body.selected_wrong_question_ids,
            status: "pending",
            created_at: "2026-07-18T08:03:00Z",
          },
          202,
        );
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}/history` &&
        method === "GET"
      ) {
        return jsonResponse({ items: [] });
      }
      if (
        currentTask &&
        url === `/api/memory/tasks/${currentTask.id}/history` &&
        method === "GET"
      ) {
        if (memoryHistoryDisabled) {
          return jsonResponse({ detail: "agent_memory_disabled" }, 503);
        }
        return jsonResponse({ items: [] });
      }
      if (
        currentTask &&
        url === `/api/tasks/${currentTask.id}/feedback` &&
        method === "POST"
      ) {
        return jsonResponse({
          id: "feedback-1",
          task_id: currentTask.id,
          branch_id: "branch-1",
          rating: JSON.parse(String(init?.body)).rating,
          profile_update_status: "pending",
          created_at: "2026-08-01T08:00:00Z",
        }, 201);
      }
      if (url === "/api/memory/profile" && method === "GET") {
        return jsonResponse({ revision: 1, labels: [], content_hash: "empty" });
      }
      if (url.startsWith("/api/memory/profile/") && method === "PATCH") {
        return jsonResponse({});
      }
      if (url.startsWith("/api/memory/profile/") && method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      if (
        course &&
        url === `/api/courses/${course.id}/analytics` &&
        method === "GET"
      ) {
        if (analyticsStatus !== 200) return problemResponse(analyticsStatus);
        return jsonResponse(
          analytics ?? {
            average_score_rate: 0,
            completion_rate: 0,
            knowledge_points: [],
            students: [],
          },
        );
      }
      if (course && url === `/api/courses/${course.id}`) {
        if (courseStatus !== 200) return problemResponse(courseStatus);
        return jsonResponse(course);
      }
      if (
        course &&
        url === `/api/courses/${course.id}/documents` &&
        method === "GET"
      ) {
        if (documentsStatus !== 200) return problemResponse(documentsStatus);
        if (documentSnapshots?.length) {
          currentDocuments = [
            ...documentSnapshots[
              Math.min(documentListRequests, documentSnapshots.length - 1)
            ],
          ];
        }
        documentListRequests += 1;
        return jsonResponse(currentDocuments);
      }
      if (
        course &&
        url === `/api/courses/${course.id}/documents` &&
        method === "POST"
      ) {
        const body = init?.body as FormData;
        const file = body.get("file") as File;
        const uploaded: CourseDocument = {
          id: `uploaded-${currentDocuments.length + 1}`,
          course_id: course.id,
          uploader_id: user?.id ?? teacherUser().id,
          original_filename: file.name,
          mime_type: file.type,
          content_hash: `hash-${currentDocuments.length + 1}`,
          state: "pending",
          error_summary: null,
          created_at: "2026-07-15T09:00:00Z",
          updated_at: "2026-07-15T09:00:00Z",
        };
        currentDocuments.push(uploaded);
        return jsonResponse(uploaded, 201);
      }
      if (
        course &&
        url.startsWith(`/api/courses/${course.id}/documents/`) &&
        method === "DELETE"
      ) {
        const documentId = url.slice(url.lastIndexOf("/") + 1);
        currentDocuments = currentDocuments.filter(
          (item) => item.id !== documentId,
        );
        return new Response(null, { status: 204 });
      }

      return jsonResponse(
        { type: "about:blank", title: "Not found", status: 404 },
        404,
      );
    },
  );
  vi.stubGlobal("fetch", fetchMock);

  const router = createAppRouter({ queryClient, initialEntries });
  const result = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { ...result, fetchMock, queryClient, router };
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function problemResponse(status: number) {
  return jsonResponse(
    {
      type: "about:blank",
      title: status === 401 ? "Unauthorized" : "Not found",
      status,
      detail: status === 401 ? "authentication required" : "course not found",
    },
    status,
  );
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

if (!HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function showModal() {
    this.setAttribute("open", "");
  };
}

if (!HTMLDialogElement.prototype.close) {
  HTMLDialogElement.prototype.close = function close() {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
}
