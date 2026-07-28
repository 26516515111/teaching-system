import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApprovalForm } from "../src/features/approval/ApprovalForm";
import { VersionPreview } from "../src/features/approval/VersionPreview";
import "./helpers";

describe("approval", () => {
  it("approves the current version", async () => {
    const decide = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<ApprovalForm versionId="version-1" onDecide={decide} />);
    expect(screen.getByLabelText("修改反馈")).not.toBeRequired();
    await user.click(screen.getByRole("button", { name: "批准" }));
    await waitFor(() =>
      expect(decide).toHaveBeenCalledWith("approved", undefined),
    );
  });

  it("requires feedback before requesting changes", async () => {
    const decide = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<ApprovalForm versionId="version-1" onDecide={decide} />);
    await user.click(screen.getByRole("button", { name: "要求修改" }));
    expect(screen.getByLabelText("修改反馈")).toBeRequired();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "请填写修改反馈",
    );
    expect(decide).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText("修改反馈"), "补充例题");
    await user.click(screen.getByRole("button", { name: "要求修改" }));
    await waitFor(() =>
      expect(decide).toHaveBeenCalledWith("rejected", "补充例题"),
    );
  });

  it("renders version content and citations without nested cards", () => {
    render(
      <VersionPreview
        version={{
          id: "v1",
          task_id: "t1",
          version_number: 2,
          content_type: "teacher_material",
          parent_version_id: null,
          created_at: "2026-07-18T08:00:00Z",
          content: {
            audience: "teacher",
            title: "力学课",
            objectives: ["理解力"],
            lesson: {
              sections: [
                {
                  heading: "导入",
                  body: "观察运动",
                  objectives: [],
                  citations: ["c1"],
                },
              ],
            },
            slides: [],
            citations: [{ id: "c1", source: "教材", locator: "第 2 页" }],
          },
        }}
      />,
    );
    expect(screen.getByRole("heading", { name: "力学课" })).toBeVisible();
    expect(screen.getByText("教材 · 第 2 页")).toBeVisible();
    expect(
      screen.getByTestId("version-preview").querySelector("article"),
    ).toBeNull();
  });
});
