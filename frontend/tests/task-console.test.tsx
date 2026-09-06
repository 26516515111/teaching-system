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
    expect(await screen.findByLabelText("当前步骤")).toHaveTextContent(
      "正在生成",
    );
    const source = FakeEventSource.instances[0];
    expect(source.url).toBe(`/api/tasks/${initial.id}/events`);
    act(() => source.emit("status", { status: "waiting_answer" }));
    await waitFor(() =>
      expect(
        (queryClient.getQueryData(["tasks", initial.id]) as Task).status,
      ).toBe("waiting_answer"),
    );
    act(() => source.emit("queued", { status: "queued" }));
    await waitFor(() =>
      expect(
        (queryClient.getQueryData(["tasks", initial.id]) as Task).status,
      ).toBe("queued"),
    );
    act(() => source.emit("status", { status: "not-a-status" }));
    expect(
      (queryClient.getQueryData(["tasks", initial.id]) as Task).status,
    ).toBe("queued");
    unmount();
    expect(source.closed).toBe(true);
  });

  it("keeps approval controls out of the task console", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const current = task("waiting_approval", {
      owner_role: "teacher",
      owner_id: teacherUser().id,
      task_type: "teacher_prep",
      version_id: approval.version.id,
    });
    const { fetchMock } = renderApp({
      user: teacherUser(),
      task: current,
      approval,
      initialEntries: [`/tasks/${current.id}`],
    });
    expect(
      await screen.findByRole("link", { name: "前往审批" }),
    ).toHaveAttribute("href", "/approvals");
    expect(
      screen.queryByRole("button", { name: "批准" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "要求修改" }),
    ).not.toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(
        ([url]) => url === `/api/tasks/${current.id}/approval`,
      ),
    ).toBe(false);
  });

  it("renders wrong-book selection without loading the approval interface", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const current = task("waiting_approval", {
      task_type: "self_exercise",
      waiting_reason: "wrong_book_selection_required",
      action_context: { wrong_question_ids: ["wrong-1", "wrong-2"] },
    });
    const user = userEvent.setup();
    const { fetchMock } = renderApp({
      user: studentUser(),
      task: current,
      initialEntries: [`/tasks/${current.id}`],
    });

    expect(
      await screen.findByRole("heading", { name: "自主习题工作流" }),
    ).toBeVisible();
    expect(screen.getAllByText("选择要保存的错题").length).toBeGreaterThan(0);
    expect(screen.getByText(/本次有 2 道错题/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "保存所选错题" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/tasks/${current.id}/wrong-book-selection`,
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            selection: "all",
            selected_wrong_question_ids: [],
          }),
        }),
      ),
    );
    expect(
      fetchMock.mock.calls.some(
        ([url]) => url === `/api/tasks/${current.id}/approval`,
      ),
    ).toBe(false);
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

  it("submits manual review feedback for a needs-attention task", async () => {
    FakeEventSource.instances = [];
    vi.stubGlobal("EventSource", FakeEventSource);
    const current = task("needs_attention", {
      error: "模型输出需要人工检查",
    });
    const user = userEvent.setup();
    const { fetchMock, queryClient } = renderApp({
      user: studentUser(),
      task: current,
      initialEntries: [`/tasks/${current.id}`],
    });

    expect(await screen.findByLabelText("处理建议")).toHaveValue("regenerate");
    expect(screen.queryByLabelText("补充说明")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "提交并恢复任务" }));

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/tasks/${current.id}/resume`,
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ feedback: "请重新生成并修正已发现的问题。" }),
        }),
      ),
    );
    await waitFor(() =>
      expect(
        (queryClient.getQueryData(["tasks", current.id]) as Task).status,
      ).toBe("queued"),
    );
    expect(screen.getByText(/正在重新调用 LLM 生成草稿/)).toBeVisible();

    act(() =>
      FakeEventSource.instances[0].emit("status", {
        status: "needs_attention",
      }),
    );
    await user.click(
      await screen.findByRole("button", { name: "提交并恢复任务" }),
    );
    await waitFor(() => {
      const resumeCalls = fetchMock.mock.calls.filter(
        ([url, options]) =>
          url === `/api/tasks/${current.id}/resume` &&
          options?.method === "POST",
      );
      expect(resumeCalls).toHaveLength(2);
      const firstHeaders = new Headers(resumeCalls[0][1]?.headers);
      const secondHeaders = new Headers(resumeCalls[1][1]?.headers);
      expect(secondHeaders.get("Idempotency-Key")).not.toBe(
        firstHeaders.get("Idempotency-Key"),
      );
    });
  });

  it("shows LLM diagnostics and the latest draft before manual recovery", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const current = {
      ...task("needs_attention", {
        error: "草稿质量检查未通过：部分课程章节没有对应幻灯片。",
      }),
      attention: {
        stage: "草稿质量检查",
        llm_invoked: true,
        llm_attempts: 2,
        quality_issues: ["lesson_section_without_slide"],
        summary: "草稿质量检查未通过：部分课程章节没有对应幻灯片。",
        draft: {
          audience: "teacher" as const,
          title: "牛顿第二定律教学设计",
          objectives: ["解释力、质量与加速度的关系"],
          lesson: {
            sections: [
              {
                heading: "概念讲解",
                body: "结合实例讲解 F=ma。",
                objectives: ["解释力、质量与加速度的关系"],
                citations: ["course-1"],
              },
            ],
          },
          slides: [],
          citations: [
            { id: "course-1", source: "课程资料", locator: "第 2 页" },
          ],
        },
      },
    } as Task;
    renderApp({
      user: teacherUser(),
      task: current,
      initialEntries: [`/tasks/${current.id}`],
    });

    expect(await screen.findByText("当前处理：草稿质量检查")).toBeVisible();
    expect(screen.getByText("已调用 LLM：是")).toBeVisible();
    expect(screen.getByText("草稿生成轮次：2")).toBeVisible();
    expect(screen.getByText("部分课程章节没有对应幻灯片")).toBeVisible();
    expect(screen.getByText("牛顿第二定律教学设计")).toBeVisible();
    expect(screen.getByText("最近一次 LLM 草稿")).toBeVisible();
    expect(screen.queryByRole("heading", { name: "幻灯片" })).toBeNull();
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
            task_type: "lesson_plan",
            input: {
              topic: "牛顿定律",
              material_ids: [],
              source_sections: [
                { heading: "牛顿定律", body: "力等于质量乘加速度" },
              ],
              search_enabled: false,
              search_query: "",
              plan_prompt: "牛顿定律",
              knowledge_scope: {
                mode: "all_documents",
                selected_document_ids: [],
              },
              generation_options: { length: "standard", style: "lecture" },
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

  it("uses selected course documents and AI suggestions for a lesson plan", async () => {
    const user = userEvent.setup();
    const course = {
      id: task().course_id!,
      teacher_id: teacherUser().id,
      name: "物理",
      subject: "物理",
      grade: "高一",
    };
    const readyDocument = {
      id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
      course_id: course.id,
      uploader_id: teacherUser().id,
      original_filename: "牛顿定律讲义.pdf",
      mime_type: "application/pdf",
      content_hash: "a".repeat(64),
      state: "ready" as const,
      error_summary: null,
      created_at: "2026-07-28T08:00:00Z",
      updated_at: "2026-07-28T08:01:00Z",
    };
    const { fetchMock } = renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      documents: [readyDocument],
      lessonSuggestion: {
        topic: "牛顿第二定律的生活应用",
        reference_content: "结合讲义中的受力案例设计探究活动。",
      },
      initialEntries: [`/courses/${course.id}`],
    });

    await user.click(
      await screen.findByRole("button", { name: "创建备课任务" }),
    );
    const materials = await screen.findByLabelText("教案资料");
    expect(materials).toContainHTML("牛顿定律讲义.pdf");
    expect(materials).toContainHTML(readyDocument.id);
    await user.selectOptions(materials, readyDocument.id);
    await user.selectOptions(
      screen.getByLabelText("知识范围"),
      "selected_documents",
    );
    await user.click(screen.getByRole("button", { name: "生成 AI 提示" }));

    expect(await screen.findByLabelText("任务主题")).toHaveValue(
      "牛顿第二定律的生活应用",
    );
    expect(screen.getByLabelText("参考内容")).toHaveValue(
      "结合讲义中的受力案例设计探究活动。",
    );
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/tasks/lesson-plan-suggestion",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          course_id: course.id,
          material_ids: [readyDocument.id],
          topic: "",
          reference_content: "",
        }),
      }),
    );

    await user.click(screen.getByRole("button", { name: "开始任务" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/tasks",
        expect.objectContaining({
          body: JSON.stringify({
            course_id: course.id,
            task_type: "lesson_plan",
            input: {
              topic: "牛顿第二定律的生活应用",
              material_ids: [readyDocument.id],
              source_sections: [
                {
                  heading: "牛顿第二定律的生活应用",
                  body: "结合讲义中的受力案例设计探究活动。",
                },
              ],
              search_enabled: false,
              search_query: "",
              plan_prompt: "牛顿第二定律的生活应用",
              knowledge_scope: {
                mode: "selected_documents",
                selected_document_ids: [readyDocument.id],
              },
              generation_options: { length: "standard", style: "lecture" },
            },
          }),
        }),
      ),
    );
  });

  it("shows only the inputs required by each teacher exercise source", async () => {
    const user = userEvent.setup();
    const course = {
      id: task().course_id!,
      teacher_id: teacherUser().id,
      name: "物理",
      subject: "物理",
      grade: "高一",
    };
    renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      initialEntries: [`/courses/${course.id}`],
    });

    await user.click(
      await screen.findByRole("button", { name: "创建备课任务" }),
    );
    await user.selectOptions(
      screen.getByLabelText("任务功能"),
      "teacher_exercise",
    );

    expect(screen.getByLabelText("标准答案")).toBeRequired();
    expect(screen.queryByLabelText("题目图片")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("出题资料")).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("题目来源"), "image");
    expect(screen.getByLabelText("题目图片")).toBeRequired();
    expect(screen.getByLabelText("标准答案")).toBeRequired();

    await user.selectOptions(
      screen.getByLabelText("题目来源"),
      "course_material",
    );
    expect(screen.queryByLabelText("题目图片")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("标准答案")).not.toBeInTheDocument();
    expect(screen.getByLabelText("出题资料")).toBeVisible();
  });

  it("shows generated questions for a completed teacher exercise", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const current = task("completed", {
      owner_role: "teacher",
      owner_id: teacherUser().id,
      task_type: "teacher_exercise",
      result: {
        exercises: [
          {
            id: "exercise-1",
            exercise_type: "objective",
            prompt: "以下哪项符合牛顿第二定律？",
            options: ["F=ma", "E=mc²"],
            knowledge_point: "牛顿第二定律",
            max_score: "5",
          },
        ],
      },
    });

    renderApp({
      user: teacherUser(),
      task: current,
      initialEntries: [`/tasks/${current.id}`],
    });

    expect(await screen.findByText("以下哪项符合牛顿第二定律？")).toBeVisible();
    expect(screen.queryByText("尚未生成版本。")).not.toBeInTheDocument();
  });
});
