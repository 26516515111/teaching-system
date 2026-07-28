import { defineConfig, devices } from "@playwright/test";

/**
 * Playwright E2E config for the TeachingLearning MVP.
 *
 * Specs drive the live Compose stack at http://localhost:8080 through the
 * real frontend, worker, checkpoint, and artifact pipeline using the seeded
 * teacher/student credentials. Run `docker compose up -d` first.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  reporter: "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080",
    trace: "retain-on-failure",
    actionTimeout: 15_000,
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
