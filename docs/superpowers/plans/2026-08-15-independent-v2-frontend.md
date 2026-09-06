# Independent v2 Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the v2 theme wrapper with a completely independent React frontend that preserves the current backend workflows and can be built as its own Docker image.

**Architecture:** `frontend-v2` owns every runtime source file and communicates with the existing backend only through `/api`. A typed API module is the sole transport boundary; feature pages consume React Query hooks through a role-aware router and app shell. Nginx serves the production bundle, proxies API/SSE traffic, and provides SPA fallback.

**Tech Stack:** React 19, TypeScript, React Router, TanStack Query, Lucide, Vite, Vitest, Testing Library, Nginx, Docker

---

### Task 1: Independent application foundation

**Files:**
- Create: `frontend-v2/src/api/types.ts`
- Create: `frontend-v2/src/api/client.ts`
- Create: `frontend-v2/src/api/index.ts`
- Create: `frontend-v2/src/app/query.ts`
- Modify: `frontend-v2/src/main.tsx`
- Test: `frontend-v2/src/api/client.test.ts`

- [ ] **Step 1: Write transport tests** covering JSON bodies, problem responses, credentials, and `204` responses with a mocked `fetch`.
- [ ] **Step 2: Run `npm test -- --run src/api/client.test.ts`** and confirm failure because the independent transport does not exist.
- [ ] **Step 3: Implement `ApiProblem`, `apiFetch`, domain types, and endpoint functions** for auth, courses, documents, tasks, approvals, attempts, analytics, artifacts, task history, and memory profile.
- [ ] **Step 4: Run the transport tests** and expect all cases to pass.

### Task 2: Authentication, router, and application shell

**Files:**
- Create: `frontend-v2/src/app/App.tsx`
- Create: `frontend-v2/src/app/AppShell.tsx`
- Create: `frontend-v2/src/app/routes.tsx`
- Create: `frontend-v2/src/components/AsyncState.tsx`
- Create: `frontend-v2/src/features/auth/AuthPages.tsx`
- Test: `frontend-v2/src/app/routes.test.tsx`

- [ ] **Step 1: Write route tests** for unauthenticated redirect and teacher/student default destinations.
- [ ] **Step 2: Run the route tests** and confirm they fail with missing routes.
- [ ] **Step 3: Implement login, registration, session loading, logout, role navigation, pending/error states, and route protection.**
- [ ] **Step 4: Run the route tests** and confirm the navigation contract passes.

### Task 3: Home, courses, and documents

**Files:**
- Create: `frontend-v2/src/features/home/HomePages.tsx`
- Create: `frontend-v2/src/features/courses/CoursePages.tsx`
- Create: `frontend-v2/src/components/Modal.tsx`
- Create: `frontend-v2/src/lib/taskMeta.ts`
- Test: `frontend-v2/src/lib/taskMeta.test.ts`

- [ ] **Step 1: Write metadata tests** for status labels, task titles, progress, and actionable-role rules.
- [ ] **Step 2: Run metadata tests** and confirm failure before implementation.
- [ ] **Step 3: Implement teacher/student dashboards, course track, course creation/joining, invite rotation, document upload/deletion, and task summaries.**
- [ ] **Step 4: Run metadata tests** and exercise production type checking.

### Task 4: Tasks, approvals, and assessments

**Files:**
- Create: `frontend-v2/src/features/tasks/TaskPages.tsx`
- Create: `frontend-v2/src/features/tasks/TaskCreateModal.tsx`
- Create: `frontend-v2/src/features/tasks/ContentPreview.tsx`
- Create: `frontend-v2/src/features/approvals/ApprovalPages.tsx`

- [ ] **Step 1: Implement course-aware task creation** for teacher preparation, lesson plans, exercises, student review, and self exercise.
- [ ] **Step 2: Implement task console states** for progress, SSE/poll refresh, approvals, answers, manual review, wrong-book selection, publishing, downloads, feedback, and rollback history.
- [ ] **Step 3: Implement the approval queue** with version preview and approve/reject controls.
- [ ] **Step 4: Run type checking** and fix all union-state rendering errors.

### Task 5: Analytics, workspaces, and memory preferences

**Files:**
- Create: `frontend-v2/src/features/analytics/AnalyticsPages.tsx`
- Create: `frontend-v2/src/features/workspaces/WorkspacePages.tsx`
- Create: `frontend-v2/src/features/memory/MemoryPage.tsx`

- [ ] **Step 1: Implement teacher course analytics** with course filtering, mastery bars, student table, and published exercise metrics.
- [ ] **Step 2: Implement student analytics** using completed task scores and weakness extraction.
- [ ] **Step 3: Implement task/document/history workspaces** with useful empty and failure states.
- [ ] **Step 4: Implement memory preference editing, pinning, enabling, and deletion.**

### Task 6: Visual system and responsive behavior

**Files:**
- Replace: `frontend-v2/src/v2.css`

- [ ] **Step 1: Remove every selector that depends on v1 markup.**
- [ ] **Step 2: Implement tokens, top navigation, course track, dashboard, tables, task console, forms, modal, mobile navigation, focus visibility, and reduced-motion behavior for v2-owned class names.**
- [ ] **Step 3: Render login and authenticated fixtures at desktop and 390px widths, then correct overflow, hierarchy, and touch targets.**

### Task 7: Independent tests and Docker image

**Files:**
- Modify: `frontend-v2/package.json`
- Modify: `frontend-v2/vite.config.ts`
- Create: `frontend-v2/src/test/setup.ts`
- Create: `frontend-v2/nginx.conf`
- Create: `frontend-v2/Dockerfile`
- Create: `frontend-v2/.dockerignore`
- Modify: `frontend-v2/README.md`

- [ ] **Step 1: Add Vitest and Testing Library configuration and scripts.**
- [ ] **Step 2: Add a multi-stage Dockerfile** that installs only from `frontend-v2/package-lock.json`, builds local v2 source, and copies `dist` into Nginx.
- [ ] **Step 3: Add Nginx SPA fallback and `/api`, `/metrics`, and SSE proxy settings.**
- [ ] **Step 4: Run `rg "frontend/src|\.\./\.\./frontend" frontend-v2`** and expect no runtime imports or Docker build context dependencies.
- [ ] **Step 5: Run `npm test -- --run`, `npm run build`, and `docker build -t teaching-learning-frontend-v2 frontend-v2` when Docker is available.**

### Self-review

- Spec coverage: all v1 route families and backend workflows are assigned to Tasks 2–5; independent packaging is assigned to Task 7.
- Placeholder scan: the plan contains no deferred product behavior; each page and mutation is named explicitly.
- Type consistency: transport functions consume the domain contracts declared in Task 1, and every later task imports only from the v2 API boundary.
