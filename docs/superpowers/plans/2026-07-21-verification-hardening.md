# Verification Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make browser artifact verification and the documented verification entry points reproducible on clean Windows and Linux environments.

**Architecture:** The Playwright journeys will click each generated artifact link and assert the browser download metadata. The Makefile will use the npm script environment contract instead of shell-specific assignment syntax and will install Chromium before invoking E2E. CI will upload retained Playwright diagnostics only when a journey fails.

**Tech Stack:** Playwright, npm, GNU Make, GitHub Actions.

---

### Task 1: Browser Download Assertions

**Files:**
- Modify: `frontend/e2e/teacher-flow.spec.ts`
- Modify: `frontend/e2e/student-flow.spec.ts`

- [x] Replace visibility-only artifact assertions with `page.waitForEvent("download")` around each link click.
- [x] Assert each suggested filename has the expected extension and downloaded content is non-empty.
- [x] Run `npm.cmd --prefix frontend run e2e` against the live Compose stack.

### Task 2: Reproducible Makefile E2E

**Files:**
- Modify: `Makefile`

- [x] Install the Playwright Chromium browser in `verify-e2e` before running the journeys.
- [x] Export `E2E_BASE_URL` through Make so Windows and POSIX shell recipes share the same environment contract.
- [x] Run the E2E command on the current Windows host.

### Task 3: CI Failure Diagnostics

**Files:**
- Modify: `.github/workflows/ci.yml`

- [x] Upload `frontend/test-results` and `frontend/playwright-report` as an artifact when the E2E job fails.
- [x] Verify the local E2E test command.

### Task 4: Full Verification And Log

**Files:**
- Modify: `docs/project/日志.md`

- [x] Run the backend, frontend, artifact, smoke, and Playwright matrices.
- [x] Record fresh results and remaining external CI validation in the project log.
