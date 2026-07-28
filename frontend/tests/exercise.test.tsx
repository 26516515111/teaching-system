import userEvent from "@testing-library/user-event";
import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ExerciseForm } from "../src/features/assessment/ExerciseForm";
import { render } from "@testing-library/react";
import "./helpers";

describe("online exercise", () => {
  it("submits every answer once and disables repeat submission", async () => {
    const submit = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(
      <ExerciseForm
        exercises={[
          {
            id: "e1",
            exercise_type: "objective",
            prompt: "2 + 2 = ?",
            options: ["3", "4"],
            knowledge_point: "加法",
            max_score: "10",
          },
          {
            id: "e2",
            exercise_type: "subjective",
            prompt: "解释惯性",
            options: null,
            knowledge_point: "惯性",
            max_score: "10",
          },
        ]}
        onSubmit={submit}
      />,
    );

    await user.click(screen.getByLabelText("4"));
    await user.type(
      screen.getByLabelText("解释惯性"),
      "物体保持运动状态的性质",
    );
    const button = screen.getByRole("button", { name: "提交答案" });
    await user.click(button);
    await user.click(button);

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit).toHaveBeenCalledWith([
      { exercise_id: "e1", answer: "4" },
      { exercise_id: "e2", answer: "物体保持运动状态的性质" },
    ]);
    expect(button).toBeDisabled();
  });
});
