# Approval Interaction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make approval decisions usable from the approval queue and task page, with the current draft visible and no ambiguous blocked state.

**Architecture:** Keep approval API contracts unchanged. Extract the review UI into reusable frontend components: a compact decision form and a review panel that renders the server-provided draft beside the controls. The existing outbox/worker resume route is protected by a PostgreSQL checkpoint regression test for rejection and regeneration.

**Tech Stack:** React 19, TypeScript, TanStack Query, Vitest, FastAPI, LangGraph, pytest.

---

### Task 1: Prove Approval Continuation

**Files:**
- Modify: `backend/tests/integration/test_checkpoint_recovery.py`

- [ ] **Step 1: Add a failing rejection recovery test**

```python
async def test_teacher_rejection_recovers_and_waits_for_a_new_approval() -> None:
    # Invoke a teacher task, resume it with a rejected approval event, and
    # assert a second persisted version and waiting_approval status.
```

- [ ] **Step 2: Run the checkpoint test and observe the missing behavior if it fails**

Run: `.venv\\Scripts\\python.exe -m pytest tests/integration/test_checkpoint_recovery.py -q`

- [ ] **Step 3: Correct only the resume state propagation if the test exposes a defect**

- [ ] **Step 4: Re-run the checkpoint test**

### Task 2: Compact Preset Feedback

**Files:**
- Modify: `frontend/src/features/tasks/ManualReviewForm.tsx`
- Modify: `frontend/src/features/approval/ApprovalForm.tsx`
- Test: `frontend/tests/task-console.test.tsx`

- [ ] **Step 1: Add failing interaction tests**

```tsx
expect(screen.getByLabelText("处理建议")).toHaveValue("regenerate");
expect(screen.queryByLabelText("补充说明")).not.toBeInTheDocument();
```

- [ ] **Step 2: Run the task-console test and verify RED**

Run: `npm test -- --run tests/task-console.test.tsx`

- [ ] **Step 3: Implement preset selection and a two-row custom field**

- [ ] **Step 4: Re-run the task-console test**

### Task 3: Shared Draft Review Surface

**Files:**
- Create: `frontend/src/features/approval/ApprovalReviewPanel.tsx`
- Modify: `frontend/src/features/tasks/TaskConsolePage.tsx`
- Modify: `frontend/src/features/approval/ApprovalsPage.tsx`
- Modify: `frontend/src/app/AppShell.css`
- Test: `frontend/tests/task-console.test.tsx`
- Test: `frontend/tests/navigation.test.tsx`

- [ ] **Step 1: Add failing tests for visible draft and inline queue approval**

```tsx
expect(screen.getByTestId("version-preview")).toHaveTextContent("复习提纲");
await user.click(screen.getByRole("button", { name: "批准" }));
```

- [ ] **Step 2: Run frontend tests and verify RED**

- [ ] **Step 3: Implement the shared draft-plus-decision panel and invalidate task/list queries after submit**

- [ ] **Step 4: Re-run targeted frontend tests**

### Task 4: Final Verification

**Files:**
- Verify: backend and frontend affected files

- [ ] **Step 1: Run backend checkpoint and approval API tests**

Run: `.venv\\Scripts\\python.exe -m pytest tests/integration/test_checkpoint_recovery.py tests/api/test_approvals.py -q`

- [ ] **Step 2: Run frontend tests and production build**

Run: `npm test -- --run && npm run build`

- [ ] **Step 3: Rebuild Docker and inspect approval page in browser**

Run: `docker compose up -d --build api worker frontend`
