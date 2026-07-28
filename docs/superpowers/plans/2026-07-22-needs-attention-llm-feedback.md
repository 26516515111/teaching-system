# Needs Attention LLM Feedback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make teacher generation produce structured Chinese output, recover cleanly after manual review, and show the last LLM draft plus actionable quality diagnostics.

**Architecture:** Keep generation and validation inside the teacher graph, but persist machine-readable quality issue codes in graph state. Project the latest delivery state into the task API as an attention detail object so the frontend can render progress without reading checkpoints.

**Tech Stack:** Python 3.12, LangGraph, Pydantic, SQLAlchemy, FastAPI, React 19, TypeScript, TanStack Query, Vitest, Pytest.

---

### Task 1: Explainable teacher quality checks

**Files:**
- Modify: `backend/src/teaching_learning/workflows/teacher_nodes.py`
- Modify: `backend/src/teaching_learning/workflows/teacher_state.py`
- Test: `backend/tests/unit/workflows/test_teacher_graph.py`

- [ ] Add failing tests proving multiple slides may reference one lesson section and failed checks expose issue codes.
- [ ] Run the focused tests and confirm the current exact-heading logic fails.
- [ ] Implement issue codes, relaxed one-to-many slide mapping, and a quality error summary.
- [ ] Run the focused tests and confirm they pass.

### Task 2: Chinese structured LLM repair prompts

**Files:**
- Modify: `backend/src/teaching_learning/workflows/llm_generators.py`
- Test: `backend/tests/unit/workflows/test_llm_generators.py`

- [ ] Add failing tests asserting Chinese-only content instructions, formatted JSON, and prior quality issues in regeneration prompts.
- [ ] Run the focused tests and confirm the prompt assertions fail.
- [ ] Implement explicit Chinese schema rules and quality-specific repair guidance.
- [ ] Run the focused tests and confirm they pass.

### Task 3: Clean manual-review recovery and attention API

**Files:**
- Modify: `backend/src/teaching_learning/workflows/jobs.py`
- Modify: `backend/src/teaching_learning/workflows/parent_graph.py`
- Modify: `backend/src/teaching_learning/tasks/schemas.py`
- Modify: `backend/src/teaching_learning/tasks/service.py`
- Test: `backend/tests/integration/test_worker_redelivery.py`
- Test: `backend/tests/api/test_tasks.py`

- [ ] Add failing tests proving manual review resets quality attempts and task detail contains the latest draft, stage, attempts, and reason.
- [ ] Run the focused tests and confirm the response fields are absent.
- [ ] Reset per-run quality state and project the latest delivery diagnostics into `TaskResponse.attention`.
- [ ] Preserve the diagnostic summary in the task error and progress event for `needs_attention`.
- [ ] Run focused API and integration tests.

### Task 4: Needs-attention review interface

**Files:**
- Modify: `frontend/src/api/tasks.ts`
- Modify: `frontend/src/features/tasks/TaskConsolePage.tsx`
- Modify: `frontend/src/features/tasks/TaskActionPanel.tsx`
- Modify: `frontend/src/app/AppShell.css`
- Test: `frontend/tests/task-console.test.tsx`

- [ ] Add a failing UI test for stage, LLM attempt count, quality reasons, and last draft.
- [ ] Run the focused test and confirm the details are not rendered.
- [ ] Add a shared attention detail panel and render the last draft before recovery controls.
- [ ] Run focused frontend tests.

### Task 5: Full verification and runtime delivery

**Files:**
- Verify: backend and frontend suites
- Rebuild: Docker `api`, `worker`, and `frontend`

- [ ] Run backend unit, API, and integration tests.
- [ ] Run Ruff and mypy.
- [ ] Run frontend tests, lint, and production build.
- [ ] Rebuild Docker services and verify health.
- [ ] Create a real Chinese teacher task and verify it reaches approval with a visible draft, or report the exact external-provider failure.
