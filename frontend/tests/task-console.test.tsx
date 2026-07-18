import { act, cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it, vi } from "vitest";

import type { ApprovalView, Task } from "../src/api/tasks";
import { renderApp, studentUser, task, teacherUser } from "./helpers";

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  readonly url: string;
  closed = false;
  listeners = new Map<string, EventListener>();
  constructor(url: string | URL) {
    this.url = String(url);
    FakeEventSource.instances.push(this);
  }
  addEventListener(type: string, listener: EventListener) {
    this.listeners.set(type, listener);
  }
  close() {
    this.closed = true;
  }
  emit(type: string, data: unknown) {
    this.listeners.get(type)?.(
      new MessageEvent(type, { data: JSON.stringify(data) }),
    );
  }
}

const approval: ApprovalView = {
  version: {
    id: "88888888-8888-4888-8888-888888888888",
    task_id: task().id,
    version_number: 1,
    content_type: "student_review",
    content: {
      audience: "student",
      title: "复习提纲",
      sections: [{ heading: "要点", body: "力等于质量乘加速度" }],
    },
    parent_version_id: null,
    created_at: "2026-07-18T08:00:00Z",
  },
  approval: null,
};

describe("workflow console", () => {
  it("keeps a stable three-column shell and shows progress for running tasks", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    renderApp({
      user: studentUser(),
      task: task("running"),
      initialEntries: [`/tasks/${task().id}`],
    });
    expect(await screen.findByLabelText("工作流控制台")).toHaveClass(
      "task-console-grid",
    );
    expect(screen.getByLabelText("工作流时间线")).toBeVisible();
    expect(screen.getByLabelText("版本与结果预览")).toBeVisible();
    expect(screen.getByLabelText("当前操作")).toHaveTextContent("正在生成");
    const css = readFileSync(
      resolve(process.cwd(), "src/app/AppShell.css"),
      "utf8",
    );
    expect(css).toMatch(
      /\.task-console-grid[^}]*grid-template-columns:\s*minmax\(0,\s*[^)]+\)\s+minmax\(0,\s*[^)]+\)\s+minmax\(0,\s*[^)]+\)/s,
    );
    expect(css).toMatch(
      /@media[\s\S]*\.task-console-grid[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/,
    );
  });

  it("updates the cached task from a validated SSE status event and closes on unmount", async () => {
    FakeEventSource.instances = [];
    vi.stubGlobal("EventSource", FakeEventSource);
    const initial = task("running");
    const { queryClient, unmount } = renderApp({
      user: studentUser(),
      task: initial,
      initialEntries: [`/tasks/${initial.id}`],
    });
    await screen.findByText("正在生成");
    const source = FakeEventSource.instances[0];
    expect(source.url).toBe(`/api/tasks/${initial.id}/events`);
    act(() => source.emit("status", { status: "waiting_answer" }));
    await waitFor(() =>
      expect(
        (queryClient.getQueryData(["tasks", initial.id]) as Task).status,
      ).toBe("waiting_answer"),
    );
    act(() => source.emit("status", { status: "not-a-status" }));
    expect(
      (queryClient.getQueryData(["tasks", initial.id]) as Task).status,
    ).toBe("waiting_answer");
    unmount();
    expect(source.closed).toBe(true);
  });

  it("shows approval actions and sends the real approval contract", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const current = task("waiting_approval", {
      owner_role: "teacher",
      owner_id: teacherUser().id,
      task_type: "teacher_prep",
      version_id: approval.version.id,
    });
    const user = userEvent.setup();
    const { fetchMock } = renderApp({
      user: teacherUser(),
      task: current,
      approval,
      initialEntries: [`/tasks/${current.id}`],
    });
    await user.click(await screen.findByRole("button", { name: "批准" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/tasks/${current.id}/approval`,
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            version_id: approval.version.id,
            decision: "approved",
          }),
        }),
      ),
    );
  });

  it("shows completed references, score, weaknesses, and real download links when supplied", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const completed = task("completed", {
      version_id: approval.version.id,
      result: {
        version: approval.version,
        score: {
          total_score: "8",
          total_possible: "10",
          error_rate: "0.2",
          weaknesses: [
            { knowledge_point: "受力分析", remediation: "重做例题" },
          ],
        },
        artifacts: [{ id: "a1", format: "pdf", size_bytes: 1024 }],
      },
    });
    renderApp({
      user: studentUser(),
      task: completed,
      initialEntries: [`/tasks/${completed.id}`],
    });
    expect(await screen.findByText("8 / 10")).toBeVisible();
    expect(screen.getByText("受力分析")).toBeVisible();
    expect(screen.getByRole("link", { name: "下载 PDF" })).toHaveAttribute(
      "href",
      "/api/artifacts/a1/download",
    );
  });

  it("describes an empty completed result without claiming an API is missing", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const completed = task("completed", { result: undefined });
    renderApp({
      user: studentUser(),
      task: completed,
      initialEntries: [`/tasks/${completed.id}`],
    });

    expect(await screen.findByText("尚未生成版本。")).toBeVisible();
    expect(screen.getByText("暂无可下载产物。")).toBeVisible();
    expect(screen.queryByText(/尚未提供.*接口/)).not.toBeInTheDocument();
  });

  it("creates only the task type allowed for the signed-in role", async () => {
    const user = userEvent.setup();
    const course = {
      id: task().course_id!,
      teacher_id: teacherUser().id,
      name: "物理",
      subject: "物理",
      grade: "高一",
    };
    const { fetchMock } = renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      initialEntries: [`/courses/${course.id}`],
    });
    await user.click(
      await screen.findByRole("button", { name: "创建备课任务" }),
    );
    await user.type(screen.getByLabelText("任务主题"), "牛顿定律");
    await user.type(screen.getByLabelText("参考内容"), "力等于质量乘加速度");
    await user.click(screen.getByRole("button", { name: "开始任务" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/tasks",
        expect.objectContaining({
          body: JSON.stringify({
            course_id: course.id,
            task_type: "teacher_prep",
            input: {
              topic: "牛顿定律",
              source_sections: [
                { heading: "牛顿定律", body: "力等于质量乘加速度" },
              ],
            },
          }),
        }),
      ),
    );
    cleanup();
    renderApp({
      user: studentUser(),
      courses: [course],
      course,
      initialEntries: [`/courses/${course.id}`],
    });
    expect(
      await screen.findByRole("button", { name: "创建复习任务" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "创建备课任务" }),
    ).not.toBeInTheDocument();
  });
});
