# Real LLM Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make the application use separate third-party OpenAI-compatible Chat and Embedding services when all provider keys are configured in the root `.env`.

**Architecture:** Keep the existing small HTTP Provider boundaries and inject them into the LangGraph runtime. The understanding and research graphs will use runtime providers, while teacher and student generators will call Chat and validate strict Pydantic JSON content before persistence. Storage consumers will use the configured runtime object storage so local and S3 modes remain consistent.

**Tech Stack:** Python, FastAPI, Celery, LangGraph, Pydantic, httpx, pytest, Docker Compose.

---

### Task 1: Add failing tests for runtime graph provider injection

**Files:**
- Modify: `backend/tests/unit/workflows/test_parent_graph.py`
- Test: `backend/tests/unit/workflows/test_parent_graph.py`

- [ ] Write a test that patches `chat_provider` and `search_provider`, calls `_runtime_graph`, and asserts the child graphs receive those provider instances.
- [ ] Run the focused test and verify it fails because `_runtime_graph` currently uses `RunnableLambda` placeholders.
- [ ] Implement runtime provider construction in `jobs.py`.
- [ ] Run the focused test and verify it passes.

### Task 2: Add failing tests for LLM-backed teacher and student generation

**Files:**
- Modify: `backend/tests/unit/workflows/test_teacher_graph.py`
- Modify: `backend/tests/unit/workflows/test_student_graph.py`
- Test: those files

- [ ] Add fake Chat Provider tests asserting teacher and student generators send messages and parse valid JSON into their strict content models.
- [ ] Add invalid JSON tests asserting one bounded retry and a provider failure result.
- [ ] Run focused tests and verify they fail because current generators are deterministic.
- [ ] Implement injected async Chat generators and pass them through the runtime graph.
- [ ] Run focused tests and verify they pass.

### Task 3: Fix configured object storage usage

**Files:**
- Modify: `backend/tests/api/test_artifact_download.py`
- Modify: `backend/tests/unit/workflows/test_parent_graph.py`
- Modify: `backend/src/teaching_learning/artifacts/router.py`
- Modify: `backend/src/teaching_learning/workflows/jobs.py`

- [ ] Add tests proving artifact download and task rendering use the configured `object_storage` Provider.
- [ ] Run focused tests and verify they fail against hard-coded `LocalObjectStorage`.
- [ ] Replace hard-coded storage construction with `object_storage(get_settings())`.
- [ ] Run focused tests and verify they pass.

### Task 4: Document separate third-party Chat and Embedding configuration

**Files:**
- Modify: `docs/guides/LLM配置说明.md`
- Modify: `docs/guides/启动与登录指南.md`
- Modify: `README.md`

- [ ] Document that Chat and Embedding use independent keys, base URLs, model names, and dimensions.
- [ ] Document the exact rebuild, health, log, upload, and task verification commands.
- [ ] Keep production S3 requirements explicit and separate from local real-AI mode.

### Task 5: Verify the integration

**Files:**
- No new production files.

- [ ] Run focused provider and workflow tests.
- [ ] Run backend lint, type, and test checks available in the configured environment.
- [ ] Run `docker compose config` and inspect that Chat and Embedding variables are passed to both API and Worker.
- [ ] Review the diff and report any external-service checks that cannot run without user keys.
