import { test, expect } from "@playwright/test";

import {
  approveTask,
  expectArtifactDownload,
  login,
  openFirstCourse,
  waitForStatus,
} from "./helpers";

test("teacher approves preparation and downloads DOCX/PPTX artifacts", async ({
  page,
}) => {
  await login(page, { login: "mvp_teacher", password: "TeacherMvp!2026" });
  await openFirstCourse(page);

  await page.getByRole("button", { name: "创建备课任务" }).click();
  await page.getByLabel("任务主题").fill("Photosynthesis E2E");
  await page
    .getByLabel("参考内容")
    .fill("Plants convert light into chemical energy.");
  await page.getByRole("button", { name: "开始任务" }).click();

  await page.waitForURL("**/tasks/**");
  await waitForStatus(page, "等待审批");
  await approveTask(page);
  await waitForStatus(page, "已完成");

  await expect(page.getByRole("link", { name: "下载 DOCX" })).toBeVisible();
  await expect(page.getByRole("link", { name: "下载 PPTX" })).toBeVisible();
  await expectArtifactDownload(page, "下载 DOCX", "docx");
  await expectArtifactDownload(page, "下载 PPTX", "pptx");
});
