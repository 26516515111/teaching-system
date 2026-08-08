import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Course, CourseAnalytics } from "../src/api/courses";
import { renderApp, teacherUser } from "./helpers";

const course: Course = {
  id: "55555555-5555-4555-8555-555555555555",
  teacher_id: teacherUser().id,
  name: "高中物理",
  subject: "物理",
  grade: "高一",
};

const analytics: CourseAnalytics = {
  average_score_rate: 0.74,
  completion_rate: 0.89,
  knowledge_points: [
    { knowledge_point: "受力分析", mastery_rate: 0.42 },
    { knowledge_point: "牛顿第一定律", mastery_rate: 0.77 },
  ],
  students: [
    {
      student_id: "22222222-2222-4222-8222-222222222222",
      display_name: "陈晓",
      average_score_rate: 0.48,
      error_rate: 0.52,
      weaknesses: ["受力分析", "摩擦力方向判断"],
      last_submitted_at: "2026-07-22T06:00:00Z",
    },
    {
      student_id: "33333333-3333-4333-8333-333333333333",
      display_name: "周雨",
      average_score_rate: 0.92,
      error_rate: 0.08,
      weaknesses: [],
      last_submitted_at: "2026-07-21T08:00:00Z",
    },
  ],
  published_exercises: [],
};

describe("teacher analytics", () => {
  it("renders course metrics, mastery ranking, and student support signals", async () => {
    renderApp({
      user: teacherUser(),
      courses: [course],
      course,
      analytics,
      initialEntries: ["/analytics"],
    });

    expect(
      await screen.findByRole("heading", { name: "学情分析" }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "学情" })).toBeVisible();
    expect(screen.getByText("74%")).toBeVisible();
    expect(screen.getByText("89%")).toBeVisible();
    expect(screen.getByText("1", { selector: ".stat strong" })).toBeVisible();
    expect(screen.getAllByText("受力分析")).toHaveLength(2);
    expect(screen.getByText("牛顿第一定律")).toBeVisible();
    expect(screen.getByRole("cell", { name: "陈晓" })).toBeVisible();
    expect(screen.getByText("摩擦力方向判断")).toBeVisible();
  });
});
