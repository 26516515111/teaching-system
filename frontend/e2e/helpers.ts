import { expect, type Page } from "@playwright/test";

/** Download an artifact through the browser and confirm it contains data. */
export async function expectArtifactDownload(
  page: Page,
  linkName: string,
  extension: string,
) {
  const link = page.getByRole("link", { name: linkName });
  await expect(link).toBeVisible();

  const downloadPromise = page.waitForEvent("download");
  await link.click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(
    new RegExp(`\\.${extension}$`, "i"),
  );

  const stream = await download.createReadStream();
  expect(stream).not.toBeNull();
  let size = 0;
  for await (const chunk of stream!) {
    size += chunk.length;
  }
  expect(size).toBeGreaterThan(0);
}

/** Approve content and wait for the accepted API response, not transient UI text. */
export async function approveTask(page: Page) {
  const taskUrl = new URL(page.url());
  const taskId = taskUrl.pathname.match(/^\/tasks\/([^/]+)$/)?.[1];
  if (!taskId) {
    throw new Error(`Expected a task detail URL, received ${page.url()}`);
  }

  await page.getByRole("link", { name: "前往审批" }).click();
  await page.waitForURL("**/approvals");

  const queueItem = page.locator(".approval-queue-item", {
    hasText: `任务 ${taskId.slice(0, 8)}`,
  });
  await expect(queueItem).toBeVisible();

  const responsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().includes("/approval") &&
      response.status() === 202,
  );
  await queueItem.getByRole("button", { name: "批准" }).click();
  await responsePromise;

  await page.goto(taskUrl.pathname);
}

export const TEACHER = { login: "mvp_teacher", password: "TeacherMvp!2026" };
export const STUDENT = { login: "mvp_student", password: "StudentMvp!2026" };

/** Log in through the real UI and land on the role-specific workspace. */
export async function login(
  page: Page,
  creds: { login: string; password: string },
) {
  await page.goto("/login");
  await page.getByLabel("用户名或邮箱").fill(creds.login);
  await page.getByLabel("密码").fill(creds.password);
  await page.getByRole("button", { name: "登录" }).click();
  await page.waitForURL(
    creds.login === TEACHER.login ? "**/workspace" : "**/learn",
  );
}

/** Navigate into the first seeded course. */
export async function openFirstCourse(page: Page) {
  await page.locator('a[href^="/courses/"]').first().click();
  await page.waitForURL("**/courses/**");
}

/**
 * Wait until the task console shows the wanted Chinese status label.
 * The console polls the task via SSE, so we just wait for the text.
 */
export async function waitForStatus(page: Page, label: string) {
  await page
    .locator(".task-status", { hasText: label })
    .first()
    .waitFor({ state: "visible" });
}

/** Click the approve button in the approval panel. */
export async function approve(page: Page) {
  await page.getByRole("button", { name: "批准" }).click();
  await page.getByText("审批已提交。").waitFor({ state: "visible" });
}
