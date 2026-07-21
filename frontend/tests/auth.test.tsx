import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderApp, studentUser, teacherUser } from "./helpers";

describe("authentication", () => {
  it("bootstraps the session and redirects unauthenticated users to login", async () => {
    renderApp({ user: null });

    expect(await screen.findByRole("heading", { name: "登录" })).toBeVisible();
    expect(screen.getByRole("link", { name: "创建账号" })).toHaveAttribute(
      "href",
      "/register",
    );
  });

  it("logs in with username or email and opens the course workspace", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderApp({
      user: studentUser(),
      initialEntries: ["/login"],
    });

    await user.type(screen.getByLabelText("用户名或邮箱"), "student_one");
    await user.type(screen.getByLabelText("密码"), "Correct-Horse-42");
    await user.click(screen.getByRole("button", { name: "登录" }));

    expect(await screen.findByRole("heading", { name: "课程" })).toBeVisible();
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/auth/login",
        expect.objectContaining({
          method: "POST",
          credentials: "include",
          body: JSON.stringify({
            login: "student_one",
            password: "Correct-Horse-42",
          }),
        }),
      ),
    );
  });

  it("forces a fresh session and clears cached data when another user logs in", async () => {
    const user = userEvent.setup();
    const nextUser = studentUser();
    const { fetchMock, queryClient } = renderApp({
      user: nextUser,
      initialEntries: ["/login"],
    });
    queryClient.setQueryData(["session"], teacherUser());
    queryClient.setQueryData(["courses"], [{ id: "old-course" }]);
    queryClient.setQueryData(
      ["courses", "old-course", "documents"],
      [{ id: "old-document" }],
    );

    await user.type(screen.getByLabelText("用户名或邮箱"), "student_one");
    await user.type(screen.getByLabelText("密码"), "Correct-Horse-42");
    await user.click(screen.getByRole("button", { name: "登录" }));

    expect(await screen.findByText(nextUser.display_name)).toBeVisible();
    expect(
      fetchMock.mock.calls.filter(([url]) => url === "/api/auth/me"),
    ).toHaveLength(1);
    expect(queryClient.getQueryData(["session"])).toEqual(nextUser);
    expect(
      queryClient.getQueryData(["courses", "old-course", "documents"]),
    ).toBeUndefined();
  });

  it("registers a student with role-specific profile fields", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderApp({
      user: studentUser(),
      initialEntries: ["/register"],
    });

    await user.type(screen.getByLabelText("邮箱"), "student@example.test");
    await user.type(screen.getByLabelText("用户名"), "student_one");
    await user.type(screen.getByLabelText("显示名"), "小林");
    await user.type(screen.getByLabelText("密码"), "Correct-Horse-42");
    await user.selectOptions(screen.getByLabelText("角色"), "student");
    await user.type(screen.getByLabelText("年级"), "高一");
    await user.type(screen.getByLabelText("学习水平"), "基础");
    await user.click(screen.getByRole("button", { name: "注册" }));

    expect(await screen.findByRole("heading", { name: "登录" })).toBeVisible();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/register",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        body: JSON.stringify({
          email: "student@example.test",
          username: "student_one",
          password: "Correct-Horse-42",
          role: "student",
          display_name: "小林",
          grade: "高一",
          learning_level: "基础",
        }),
      }),
    );
  });

  it("shows a safe error and restores logout after the request fails", async () => {
    const user = userEvent.setup();
    renderApp({ user: studentUser(), logoutStatus: 403 });

    const logout = await screen.findByRole("button", { name: "退出登录" });
    await user.click(logout);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "退出失败，请稍后重试。",
    );
    expect(logout).toBeEnabled();
  });
});
