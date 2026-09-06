import { describe, expect, it } from "vitest";
import type { Task } from "../api";
import { isActionable, progressFor, taskStatusLabel, taskTopic, taskTypeLabel } from "./taskMeta";

function task(overrides: Partial<Task> = {}): Task {
  return { id: "task-1", course_id: "course-1", owner_id: "user-1", owner_role: "teacher", task_type: "lesson_plan", thread_id: null, status: "waiting_approval", input_snapshot: { topic: "二次函数" }, error: null, version_id: null, created_at: "2026-08-15T00:00:00Z", updated_at: "2026-08-15T00:00:00Z", waiting_reason: "approval_required", action_context: null, ...overrides };
}

describe("task metadata", () => {
  it("uses stable Chinese labels and topic", () => {
    expect(taskTypeLabel("lesson_plan")).toBe("教学设计");
    expect(taskStatusLabel("waiting_approval")).toBe("等待审批");
    expect(taskTopic(task())).toBe("二次函数");
  });
  it("recognizes role-specific actions", () => {
    expect(isActionable(task(), "teacher")).toBe(true);
    expect(isActionable(task(), "student")).toBe(false);
    expect(isActionable(task({ owner_role: "student", status: "waiting_answer" }), "student")).toBe(true);
  });
  it("keeps workflow progress monotonic", () => {
    expect(progressFor("queued")).toBeLessThan(progressFor("running"));
    expect(progressFor("running")).toBeLessThan(progressFor("completed"));
  });
});
