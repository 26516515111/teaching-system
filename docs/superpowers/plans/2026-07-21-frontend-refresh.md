# Teaching Workbench Refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refresh the teaching platform UI while preserving existing workflows and tests.

**Architecture:** Establish a shared CSS token and component system in the app shell, then attach semantic layout classes to existing feature components. Keep query, mutation, routing and dialog code unchanged.

**Tech Stack:** React 19, React Router, TanStack Query, CSS, Vitest, Playwright.

---

### Task 1: Establish the workbench system

**Files:**
- Modify: `frontend/src/app/AppShell.tsx`
- Modify: `frontend/src/app/AppShell.css`

- [x] Replace shell inline visual styles with semantic classes.
- [x] Define tokens, typography, control, dialog, focus and responsive styles.
- [x] Verify `npm.cmd --prefix frontend run lint` and `npm.cmd --prefix frontend run typecheck`.

### Task 2: Apply course and document hierarchy

**Files:**
- Modify: `frontend/src/features/courses/CourseListPage.tsx`
- Modify: `frontend/src/features/courses/CoursePage.tsx`
- Modify: `frontend/src/features/courses/DocumentPanel.tsx`
- Modify: `frontend/src/features/tasks/TaskCreateDialog.tsx`

- [x] Add semantic classes without changing user-facing labels or mutations.
- [x] Verify course and dialog tests with Vitest.

### Task 3: Refine task workspace and verification

**Files:**
- Modify: `frontend/src/features/tasks/*.tsx`
- Modify: `frontend/src/features/approval/*.tsx`
- Modify: `frontend/src/features/assessment/*.tsx`
- Modify: `docs/project/日志.md`

- [x] Apply shared workspace classes and workflow state treatment.
- [x] Run formatting, linting, typechecking, tests and production build.
- [x] Record available end-to-end verification preconditions and fresh frontend results in the project log.
