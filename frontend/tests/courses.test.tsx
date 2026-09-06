import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import {
  act,
  cleanup,
  fireEvent,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Course, CourseDocument } from "../src/api/courses";
import { renderApp, studentUser, task, teacherUser } from "./helpers";

const course: Course = {
  id: "55555555-5555-4555-8555-555555555555",
  teacher_id: teacherUser().id,
  name: "高中物理",
  subject: "物理",
  grade: "高一",
};

const document: CourseDocument = {
  id: "66666666-6666-4666-8666-666666666666",
  course_id: course.id,
  uploader_id: teacherUser().id,
  original_filename: "第一章.md",
  mime_type: "text/markdown",
  content_hash: "abc123",
  state: "ready",
  error_summary: null,
  created_at: "2026-07-15T08:00:00Z",
  updated_at: "2026-07-15T08:00:00Z",
};

describe("course workspace", () => {
  it("shows create course for teachers and join course for students", async () => {
    renderApp({ user: teacherUser(), courses: [] });
    expect(
      await screen.findByRole("button", { name: "创建课程" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "加入课程" }),
    ).not.toBeInTheDocument();

    cleanup();
    renderApp({ user: studentUser(), courses: [] });
    expect(
      await screen.findByRole("button", { name: "加入课程" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "创建课程" }),
    ).not.toBeInTheDocument();
  });

  it("keeps shell, course, and document icon actions labeled with tooltips", async () => {
    renderApp({ user: teacherUser(), courses: [] });

    const shellActions = [
      await screen.findByRole("link", { name: "课程" }),
      screen.getByRole("link", { name: "工作台" }),
      screen.getByRole("link", { name: "审批" }),
      screen.getByRole("link", { name: "资料" }),
      screen.getByRole("link", { name: "历史" }),
      screen.getByRole("button", { name: "退出登录" }),
      screen.getByRole("button", { name: "创建课程" }),
    ];
    for (const action of shellActions) {
      expect(action).toHaveAttribute("title", action.textContent);
      expect(action.querySelector("svg.lucide")).toHaveAttribute(
        "aria-hidden",
        "true",
      );
    }

    cleanup();
    renderApp({ user: studentUser(), courses: [] });
    const join = await screen.findByRole("button", { name: "加入课程" });
    expect(join).toHaveAttribute("title", "加入课程");
    expect(join.querySelector("svg.lucide")).toHaveAttribute(
      "aria-hidden",
      "true",
    );

    cleanup();
    renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      documents: [document],
      initialEntries: [`/courses/${course.id}`],
    });
    const upload = await screen.findByText("上传课程资料");
    const remove = await screen.findByRole("button", {
      name: "删除 第一章.md",
    });
    expect(upload).toHaveAttribute("title", "上传课程资料");
    expect(upload.querySelector("svg.lucide")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
    expect(remove).toHaveAttribute("title", "删除 第一章.md");
    expect(remove.querySelector("svg.lucide")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
  });

  it("creates a course from an accessible dialog", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderApp({ user: teacherUser(), courses: [] });

    await user.click(await screen.findByRole("button", { name: "创建课程" }));
    const dialog = screen.getByRole("dialog", { name: "创建课程" });
    expect(dialog).toBeVisible();
    await user.type(screen.getByLabelText("课程名称"), "力学基础");
    await user.type(screen.getByLabelText("学科"), "物理");
    await user.type(screen.getByLabelText("年级"), "高一");
    await user.click(screen.getByRole("button", { name: "确认创建" }));

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/courses",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            name: "力学基础",
            subject: "物理",
            grade: "高一",
          }),
        }),
      ),
    );
    expect(await screen.findByText("invite-code-123456")).toBeVisible();
  });

  it("closes a course dialog on cancel and restores trigger focus", async () => {
    const user = userEvent.setup();
    renderApp({ user: teacherUser(), courses: [] });
    const trigger = await screen.findByRole("button", { name: "创建课程" });

    await user.click(trigger);
    const dialog = await screen.findByRole("dialog", { name: "创建课程" });
    expect(screen.getByLabelText("课程名称")).toHaveFocus();

    fireEvent(dialog, new Event("cancel", { cancelable: true }));

    await waitFor(() => expect(dialog).not.toHaveAttribute("open"));
    expect(trigger).toHaveFocus();
  });

  it("joins a course with the invite code entered by a student", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderApp({ user: studentUser(), courses: [] });

    await user.click(await screen.findByRole("button", { name: "加入课程" }));
    await user.type(screen.getByLabelText("邀请码"), "invite-code-123456");
    await user.click(screen.getByRole("button", { name: "确认加入" }));

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/courses/join",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ invite_code: "invite-code-123456" }),
        }),
      ),
    );
  });

  it("returns to login when joining reports an expired session", async () => {
    const user = userEvent.setup();
    const { queryClient } = renderApp({
      user: studentUser(),
      courses: [],
      joinStatus: 401,
    });
    queryClient.setQueryData(
      ["courses", "old-course", "documents"],
      [document],
    );

    await user.click(await screen.findByRole("button", { name: "加入课程" }));
    await user.type(screen.getByLabelText("邀请码"), "invite-code-123456");
    await user.click(screen.getByRole("button", { name: "确认加入" }));

    expect(await screen.findByRole("heading", { name: "登录" })).toBeVisible();
    expect(
      queryClient.getQueryData(["courses", "old-course", "documents"]),
    ).toBeUndefined();
  });

  it("shows document controls only to teachers", async () => {
    renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      documents: [document],
      initialEntries: [`/courses/${course.id}`],
    });

    expect(
      await screen.findByRole("heading", { name: "高中物理" }),
    ).toBeVisible();
    expect(screen.getByLabelText("上传课程资料")).toBeVisible();
    expect(
      await screen.findByRole("button", { name: "删除 第一章.md" }),
    ).toBeVisible();

    cleanup();
    renderApp({
      user: studentUser(),
      courses: [course],
      course,
      documents: [document],
      initialEntries: [`/courses/${course.id}`],
    });

    expect(await screen.findByText("第一章.md")).toBeVisible();
    expect(screen.getByText("已就绪")).toBeVisible();
    expect(screen.queryByLabelText("上传课程资料")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "删除 第一章.md" }),
    ).not.toBeInTheDocument();
  });

  it("uploads documents as FormData without a JSON content type", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      documents: [document],
      initialEntries: [`/courses/${course.id}`],
    });
    const file = new File(["# Lesson"], "lesson.md", {
      type: "text/markdown",
    });

    await user.upload(await screen.findByLabelText("上传课程资料"), file);

    await waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([url, init]) =>
          url === `/api/courses/${course.id}/documents` &&
          init?.method === "POST",
      );
      expect(call).toBeDefined();
      expect(call?.[1]?.body).toBeInstanceOf(FormData);
      expect(new Headers(call?.[1]?.headers).has("Content-Type")).toBe(false);
    });
    expect(await screen.findByText("lesson.md")).toBeVisible();
  });

  it("deletes a document with CSRF protection", async () => {
    vi.spyOn(Document.prototype, "cookie", "get").mockReturnValue(
      "csrf_token=csrf-123",
    );
    const user = userEvent.setup();
    const { fetchMock } = renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      documents: [document],
      initialEntries: [`/courses/${course.id}`],
    });

    await user.click(
      await screen.findByRole("button", { name: "删除 第一章.md" }),
    );

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/courses/${course.id}/documents/${document.id}`,
        expect.objectContaining({
          method: "DELETE",
          headers: expect.objectContaining({}),
        }),
      ),
    );
    const deleteCall = fetchMock.mock.calls.find(
      ([url, init]) =>
        url === `/api/courses/${course.id}/documents/${document.id}` &&
        init?.method === "DELETE",
    );
    expect(new Headers(deleteCall?.[1]?.headers).get("X-CSRF-Token")).toBe(
      "csrf-123",
    );
    await waitFor(() =>
      expect(screen.queryByText("第一章.md")).not.toBeInTheDocument(),
    );
  });

  it("confirms and soft-deletes an eligible preparation task", async () => {
    vi.spyOn(Document.prototype, "cookie", "get").mockReturnValue(
      "csrf_token=csrf-123",
    );
    const user = userEvent.setup();
    const preparation = task("completed", {
      owner_id: teacherUser().id,
      owner_role: "teacher",
      task_type: "teacher_prep",
      input_snapshot: { topic: "牛顿定律备课" },
    });
    const { fetchMock } = renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      task: preparation,
      initialEntries: [`/courses/${course.id}`],
    });

    const trigger = await screen.findByRole("button", {
      name: "删除 牛顿定律备课",
    });
    await user.click(trigger);
    expect(
      screen.getByRole("dialog", { name: "删除备课任务？" }),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "取消" }));
    expect(
      fetchMock.mock.calls.some(([, init]) => init?.method === "DELETE"),
    ).toBe(false);

    await user.click(trigger);
    await user.click(screen.getByRole("button", { name: "确认删除" }));

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/tasks/${preparation.id}`,
        expect.objectContaining({ method: "DELETE" }),
      ),
    );
    const deleteCall = fetchMock.mock.calls.find(
      ([url, init]) =>
        url === `/api/tasks/${preparation.id}` && init?.method === "DELETE",
    );
    expect(new Headers(deleteCall?.[1]?.headers).get("X-CSRF-Token")).toBe(
      "csrf-123",
    );
    await waitFor(() =>
      expect(screen.queryByText("牛顿定律备课")).not.toBeInTheDocument(),
    );
    expect(await screen.findByText(/原状态 已完成/)).toBeVisible();
  });

  it("keeps the delete confirmation open when the backend rejects it", async () => {
    const user = userEvent.setup();
    const preparation = task("failed", {
      owner_id: teacherUser().id,
      owner_role: "teacher",
      task_type: "lesson_plan",
      input_snapshot: { topic: "失败教案" },
    });
    renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      task: preparation,
      deleteTaskStatus: 409,
      initialEntries: [`/courses/${course.id}`],
    });

    await user.click(
      await screen.findByRole("button", { name: "删除 失败教案" }),
    );
    await user.click(screen.getByRole("button", { name: "确认删除" }));

    expect(await screen.findByRole("alert")).toBeVisible();
    expect(
      screen.getByRole("dialog", { name: "删除备课任务？" }),
    ).toBeVisible();
  });

  it("polls non-terminal documents until they become ready and then stops", async () => {
    vi.useFakeTimers();
    const pendingDocument = { ...document, state: "pending" as const };
    const readyDocument = { ...document, state: "ready" as const };
    const { fetchMock } = renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      documentSnapshots: [[pendingDocument], [readyDocument]],
      initialEntries: [`/courses/${course.id}`],
    });

    await vi.waitFor(() => {
      expect(screen.getByText("等待处理")).toBeVisible();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(screen.getByText("已就绪")).toBeVisible();
    const requestsAfterReady = fetchMock.mock.calls.filter(
      ([url, init]) =>
        url === `/api/courses/${course.id}/documents` &&
        (init?.method ?? "GET") === "GET",
    ).length;

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(
      fetchMock.mock.calls.filter(
        ([url, init]) =>
          url === `/api/courses/${course.id}/documents` &&
          (init?.method ?? "GET") === "GET",
      ),
    ).toHaveLength(requestsAfterReady);
    vi.useRealTimers();
  });

  it("uses responsive classes and a narrow-screen shell layout", async () => {
    renderApp({ user: teacherUser(), courses: [course] });

    expect(await screen.findByLabelText("主导航")).toHaveClass(
      "app-navigation",
    );
    expect(screen.getByLabelText("上下文面板")).toHaveClass("app-context");
    expect(
      screen.getByRole("heading", { name: "课程" }).parentElement
        ?.parentElement,
    ).toHaveClass("course-heading");
    expect(
      (await screen.findByRole("link", { name: course.name })).closest("li"),
    ).toHaveClass("course-card");

    cleanup();
    const longFilename = `${"超长文件名".repeat(20)}.md`;
    renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      documents: [{ ...document, original_filename: longFilename }],
      initialEntries: [`/courses/${course.id}`],
    });
    expect(
      (await screen.findByRole("heading", { name: "课程资料" })).parentElement,
    ).toHaveClass("document-heading");
    expect(screen.getByLabelText("上传课程资料")).toHaveClass(
      "document-file-input",
    );
    const filename = await screen.findByText(longFilename);
    expect(filename).toHaveClass("document-filename");
    expect(filename.closest("li")).toHaveClass("document-row");

    const css = readFileSync(
      resolve(process.cwd(), "src/app/AppShell.css"),
      "utf8",
    );
    expect(css).toMatch(/@media\s*\(max-width:/);
    expect(css).toMatch(/grid-template-columns:\s*minmax\(0,\s*1fr\)/);
    expect(css).toMatch(/\.course-heading[^}]*flex-wrap:\s*wrap/s);
    expect(css).toMatch(/\.course-card[^}]*min-width:\s*0/s);
    expect(css).toMatch(/\.document-heading[^}]*flex-wrap:\s*wrap/s);
    expect(css).toMatch(/\.document-file-input[^}]*max-width:\s*100%/s);
    expect(css).toMatch(/\.document-file-input[^}]*box-sizing:\s*border-box/s);
    expect(css).toMatch(/\.document-row[^}]*minmax\(0,\s*1fr\)/s);
    expect(css).toMatch(/\.document-filename[^}]*overflow-wrap:\s*anywhere/s);
  });

  it("shows a clear not-found page when a course does not exist", async () => {
    renderApp({
      user: teacherUser(),
      course,
      courseStatus: 404,
      initialEntries: [`/courses/${course.id}`],
    });

    expect(
      await screen.findByRole("heading", { name: "课程不存在" }),
    ).toBeVisible();
  });

  it("returns to login when a business query reports an expired session", async () => {
    const { queryClient } = renderApp({
      user: teacherUser(),
      coursesStatus: 401,
    });
    queryClient.setQueryData(
      ["courses", "old-course", "documents"],
      [document],
    );

    expect(await screen.findByRole("heading", { name: "登录" })).toBeVisible();
    expect(
      queryClient.getQueryData(["courses", "old-course", "documents"]),
    ).toBeUndefined();
  });
});

describe("teacher analytics", () => {
  it("shows published exercises with answers and response aggregates", async () => {
    renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      analytics: {
        average_score_rate: 0.7,
        completion_rate: 0.5,
        knowledge_points: [],
        students: [],
        published_exercises: [
          {
            exercise_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            prompt: "Published question",
            standard_answer: "B",
            correct_rate: 0.8,
            response_count: 2,
          },
          {
            exercise_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
            prompt: "Open question",
            standard_answer: null,
            correct_rate: 0,
            response_count: 0,
          },
        ],
      },
      initialEntries: ["/analytics"],
    });

    expect(
      await screen.findByRole("heading", { name: "已发布题目明细" }),
    ).toBeVisible();
    expect(screen.getByText("Published question")).toBeVisible();
    expect(screen.getByText("Open question")).toBeVisible();
    expect(screen.getByText("暂无参考答案")).toBeVisible();
    expect(screen.getByText("80%")).toBeVisible();
    expect(screen.getAllByText("作答人数")).toHaveLength(2);
  });
});
