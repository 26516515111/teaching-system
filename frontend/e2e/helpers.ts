import type { Page } from "@playwright/test";

export const TEACHER = { login: "mvp_teacher", password: "TeacherMvp!2026" };
export const STUDENT = { login: "mvp_student", password: "StudentMvp!2026" };

/** Log in through the real UI and land on the courses page. */
export async function login(
  page: Page,
  creds: { login: string; password: string },
) {
  await page.goto("/login");
  await page.getByLabel("用户名或邮箱").fill(creds.login);
  await page.getByLabel("密码").fill(creds.password);
  await page.getByRole("button", { name: "登录" }).click();
  await page.waitForURL("**/courses");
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
