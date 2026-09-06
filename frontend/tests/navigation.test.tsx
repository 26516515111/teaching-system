import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Course, CourseDocument } from "../src/api/courses";
import { renderApp, studentUser, task, teacherUser } from "./helpers";
import type { ApprovalView, Task } from "../src/api/tasks";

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
    expect(within(screen.getByRole("main")).getByText("排队中")).toBeVisible();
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
    const { fetchMock, queryClient } = renderApp({
      user: teacherUser(),
      tasks: [pending],
      task: pending,
      approval: queueApproval,
      initialEntries: ["/approvals"],
    });

    expect(await screen.findByTestId("version-preview")).toHaveTextContent(
      "牛顿定律备课草稿",
    );
    expect(screen.getByLabelText("质量校验")).toHaveTextContent(
      "已完成校验，等待审批",
    );
    expect(screen.getByRole("heading", { name: "引用与来源" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "批准" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/tasks/${pending.id}/approval`,
        expect.objectContaining({ method: "POST" }),
      ),
    );
    expect(
      await screen.findByText("已提交，工作流继续生成/完成。"),
    ).toBeVisible();
    expect(screen.queryByTestId("version-preview")).not.toBeInTheDocument();
    expect(queryClient.getQueryData<Task[]>(["tasks"])?.[0]).toMatchObject({
      id: pending.id,
      status: "queued",
      waiting_reason: null,
    });
  });

  it("shows student approval cards with quality and a source empty state", async () => {
    const studentApproval: ApprovalView = {
      version: {
        ...queueApproval.version,
        content_type: "student_review",
        content: {
          audience: "student",
          title: "复习提纲",
          sections: [{ heading: "要点", body: "复习力与运动" }],
        },
      },
      approval: null,
    };
    const pending = task("waiting_approval", {
      version_id: studentApproval.version.id,
      waiting_reason: "review_approval_required",
    });
    renderApp({
      user: studentUser(),
      tasks: [pending],
      task: pending,
      approval: studentApproval,
      initialEntries: ["/approvals"],
    });

    expect(await screen.findByTestId("version-preview")).toHaveTextContent(
      "复习提纲",
    );
    expect(screen.getByLabelText("质量校验")).toHaveTextContent(
      "已完成校验，等待审批",
    );
    expect(screen.getByText("未提供引用来源。")).toBeVisible();
  });

  it("lets teachers preview and publish generated exercises", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const pending = task("waiting_approval", {
      owner_id: teacherUser().id,
      owner_role: "teacher",
      task_type: "teacher_exercise",
      waiting_reason: "teacher_confirmation_required",
      input_snapshot: { topic: "牛顿第二定律练习" },
      version_id: "99999999-9999-4999-8999-999999999999",
      result: {
        exercises: [
          {
            id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            exercise_type: "objective",
            prompt: "合力不变时，质量增大，加速度如何变化？",
            options: ["增大", "减小"],
            knowledge_point: "牛顿第二定律",
            max_score: "2",
          },
        ],
      },
    });
    const { fetchMock, queryClient } = renderApp({
      user: teacherUser(),
      tasks: [pending],
      task: pending,
      initialEntries: ["/approvals"],
    });

    expect(await screen.findByText("合力不变时，质量增大，加速度如何变化？")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "发布给学生" }));

    expect(window.confirm).toHaveBeenCalledWith(
      "确认将“牛顿第二定律练习”发布给课程中的所有学生吗？",
    );
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        `/api/tasks/${pending.id}/publish`,
        expect.objectContaining({ method: "POST" }),
      ),
    );
    expect(await screen.findByText("题目已发布给 1 名学生。")).toBeVisible();
    expect(screen.queryByRole("button", { name: "发布给学生" })).not.toBeInTheDocument();
    expect(queryClient.getQueryData<Task[]>(["tasks"])?.[0]).toMatchObject({
      id: pending.id,
      status: "completed",
      waiting_reason: null,
    });
  });

  it("gives students the shared approval navigation entry", async () => {
    renderApp({ user: studentUser(), courses: [navigationCourse] });

    const navigation = await screen.findByRole("navigation");
    expect(
      within(navigation).getByRole("link", { name: "审批" }),
    ).toHaveAttribute("href", "/approvals");
  });
});
