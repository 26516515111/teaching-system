import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Course, CourseDocument } from "../src/api/courses";
import { renderApp, studentUser, task, teacherUser } from "./helpers";
import type { ApprovalView } from "../src/api/tasks";

const queueApproval: ApprovalView = {
  version: {
    id: "88888888-8888-4888-8888-888888888888",
    task_id: task().id,
    version_number: 1,
    content_type: "teacher_material",
    content: {
      audience: "teacher",
      title: "牛顿定律备课草稿",
      objectives: ["说明牛顿第二定律"],
      lesson: {
        sections: [
          {
            heading: "核心概念",
            body: "力等于质量乘加速度。",
            objectives: ["说明牛顿第二定律"],
            citations: ["course-1"],
          },
        ],
      },
      slides: [],
      citations: [{ id: "course-1", source: "课程资料", locator: "第 1 页" }],
    },
    parent_version_id: null,
    created_at: "2026-07-22T08:00:00Z",
  },
  approval: null,
};

const navigationCourse: Course = {
  id: "55555555-5555-4555-8555-555555555555",
  teacher_id: teacherUser().id,
  name: "高中物理",
  subject: "物理",
  grade: "高一",
};

const navigationDocument: CourseDocument = {
  id: "66666666-6666-4666-8666-666666666666",
  course_id: navigationCourse.id,
  uploader_id: teacherUser().id,
  original_filename: "第一章.md",
  mime_type: "text/markdown",
  content_hash: "document-hash",
  state: "ready",
  error_summary: null,
  created_at: "2026-07-18T08:00:00Z",
  updated_at: "2026-07-18T08:01:00Z",
};

describe("side navigation", () => {
  it("opens the current user's task workspace", async () => {
    const user = userEvent.setup();
    renderApp({
      user: studentUser(),
      courses: [navigationCourse],
      course: navigationCourse,
      tasks: [task("queued", { task_type: "student_review" })],
    });

    const navigation = await screen.findByRole("navigation");
    await user.click(within(navigation).getByRole("link", { name: "任务" }));

    expect(await screen.findByRole("heading", { name: "任务" })).toBeVisible();
    // 右侧上下文面板也会汇总进行中的任务，断言限定在主内容区。
    expect(
      within(screen.getByRole("main")).getByText("排队中"),
    ).toBeVisible();
  });

  it("opens the document workspace across accessible courses", async () => {
    const user = userEvent.setup();
    renderApp({
      user: teacherUser(),
      courses: [navigationCourse],
      course: navigationCourse,
      documents: [navigationDocument],
    });

    const navigation = await screen.findByRole("navigation");
    await user.click(within(navigation).getByRole("link", { name: "资料" }));

    expect(await screen.findByRole("heading", { name: "资料" })).toBeVisible();
    expect(screen.getByText(navigationCourse.name)).toBeVisible();
    expect(
      screen.getByText(navigationDocument.original_filename),
    ).toBeVisible();
  });

  it("opens history with only terminal tasks", async () => {
    const user = userEvent.setup();
    const completed = task("completed", {
      id: "88888888-8888-4888-8888-888888888888",
    });
    renderApp({
      user: teacherUser(),
      courses: [navigationCourse],
      course: navigationCourse,
      tasks: [task("running"), completed],
    });

    const navigation = await screen.findByRole("navigation");
    await user.click(within(navigation).getByRole("link", { name: "历史" }));

    expect(await screen.findByRole("heading", { name: "历史" })).toBeVisible();
    // 右侧上下文面板与筛选 chip 也会出现状态文案，断言限定在主内容区的状态徽章。
    const main = screen.getByRole("main");
    expect(
      within(main).getByText("已完成", { selector: ".task-status" }),
    ).toBeVisible();
    expect(
      within(main).queryByText("生成中", { selector: ".task-status" }),
    ).not.toBeInTheDocument();
  });

  it("lets teachers review the current draft and approve from the approval queue", async () => {
    const user = userEvent.setup();
    const pending = task("waiting_approval", {
      owner_id: teacherUser().id,
      owner_role: "teacher",
      task_type: "teacher_prep",
      version_id: queueApproval.version.id,
    });
    const { fetchMock } = renderApp({
      user: teacherUser(),
      tasks: [pending],
      task: pending,
      approval: queueApproval,
      initialEntries: ["/approvals"],
    });

    expect(await screen.findByTestId("version-preview")).toHaveTextContent(
      "牛顿定律备课草稿",
    );
    await user.click(screen.getByRole("button", { name: "批准" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/tasks/${pending.id}/approval`,
        expect.objectContaining({ method: "POST" }),
      ),
    );
  });
});
