import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { WorkflowTimeline } from "../src/features/tasks/WorkflowTimeline";
import { task } from "./helpers";

describe("WorkflowTimeline", () => {
  it.each([
    ["needs_attention", "manual", "人工处理"],
    ["waiting_answer", "answer", "作答"],
    ["waiting_approval", "approval", "审批"],
  ] as const)("keeps distinct stages for %s", (status, branch, activeLabel) => {
    const { container } = render(<WorkflowTimeline task={task(status)} />);

    expect(container.querySelectorAll(".workflow-timeline li")).toHaveLength(6);
    expect(container.querySelector(".workflow-timeline")).toHaveAttribute(
      "data-branch",
      branch,
    );
    expect(screen.getByRole("listitem", { name: activeLabel })).toHaveAttribute(
      "aria-current",
      "step",
    );
  });
});
