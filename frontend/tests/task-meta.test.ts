import { describe, expect, it } from "vitest";

import { taskTopic } from "../src/features/tasks/taskMeta";
import { task } from "./helpers";

describe("taskTopic", () => {
  it("uses the student review learning goal as the visible topic", () => {
    const review = task("waiting_approval", {
      task_type: "review_material",
      input_snapshot: { learning_goal: "向量复习" },
    });

    expect(taskTopic(review)).toBe("向量复习");
  });
});
