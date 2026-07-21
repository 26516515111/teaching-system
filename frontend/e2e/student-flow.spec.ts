import { test, expect } from "@playwright/test";

import {
  approveTask,
  expectArtifactDownload,
  login,
  openFirstCourse,
  waitForStatus,
} from "./helpers";

test("student answers, approves review, and downloads Markdown/PDF artifacts", async ({
  page,
}) => {
  await login(page, { login: "mvp_student", password: "StudentMvp!2026" });
  await openFirstCourse(page);

  await page.getByRole("button", { name: "创建复习任务" }).click();
  await page.getByLabel("任务主题").fill("Vectors E2E");
  await page
    .getByLabel("参考内容")
    .fill("Vectors describe magnitude and direction.");
  await page.getByRole("button", { name: "开始任务" }).click();

  await page.waitForURL("**/tasks/**");
  await waitForStatus(page, "等待作答");

  await page.locator("input[type=radio]").first().check();
  await page.getByRole("button", { name: "提交答案" }).click();
  await page.getByText("答案已提交，正在评分。").waitFor({ state: "visible" });

  await waitForStatus(page, "等待审批");
  await approveTask(page);
  await waitForStatus(page, "已完成");

  await expect(page.getByRole("link", { name: "下载 Markdown" })).toBeVisible();
  await expect(page.getByRole("link", { name: "下载 PDF" })).toBeVisible();
  await expectArtifactDownload(page, "下载 Markdown", "md");
  await expectArtifactDownload(page, "下载 PDF", "pdf");
});
