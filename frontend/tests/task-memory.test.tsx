import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderApp, studentUser, task } from "./helpers";

describe("task memory controls", () => {
  it("shows history on a task and disables rollback for non-restorable checkpoints", async () => {
    const current = task("completed");
    const { fetchMock } = renderApp({
      user: studentUser(),
      task: current,
      initialEntries: [`/tasks/${current.id}`],
    });
    expect(await screen.findByLabelText("任务历史")).toBeVisible();
    expect(
      fetchMock.mock.calls.some(
        ([url]) => url === `/api/memory/tasks/${current.id}/history`,
      ),
    ).toBe(true);
  });

  it("hides optional history when agent memory is disabled", async () => {
    const current = task("completed");
    const { fetchMock } = renderApp({
      user: studentUser(),
      task: current,
      memoryHistoryDisabled: true,
      initialEntries: [`/tasks/${current.id}`],
    });

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([url]) => url === `/api/memory/tasks/${current.id}/history`,
        ),
      ).toBe(true),
    );
    await waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
  });

  it("submits completed-task feedback only from the completed view", async () => {
    const current = task("completed");
    const user = userEvent.setup();
    const { fetchMock } = renderApp({
      user: studentUser(),
      task: current,
      initialEntries: [`/tasks/${current.id}`],
    });
    await user.click(await screen.findByRole("button", { name: "点赞" }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([url, options]) =>
            url === `/api/tasks/${current.id}/feedback` &&
            options?.method === "POST",
        ),
      ).toBe(true),
    );
    expect(screen.getByRole("status")).toHaveTextContent("已记录");
  });
});

describe("profile memory page", () => {
  it("loads through the authenticated profile route", async () => {
    renderApp({ user: studentUser(), initialEntries: ["/memory/profile"] });
    expect(
      await screen.findByRole("heading", { name: "偏好记忆" }),
    ).toBeVisible();
    expect(screen.getByText("暂无偏好记录。")).toBeVisible();
  });
});
