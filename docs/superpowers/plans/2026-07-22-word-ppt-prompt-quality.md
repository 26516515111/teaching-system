# Word and PPT Prompt Quality Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate Chinese teacher materials whose Word lesson content and PowerPoint slides meet explicit teaching and readability standards.

**Architecture:** Keep the LLM on the existing JSON contract, express document and slide guidance in the teacher prompt, and enforce the machine-checkable subset in `quality_check`. Existing DOCX/PPTX renderers retain ownership of file formatting.

**Tech Stack:** Python 3.12, Pydantic, pytest, python-docx, python-pptx.

---

### Task 1: Specify Prompt Contract

**Files:**
- Modify: `backend/tests/unit/workflows/test_llm_generators.py`
- Modify: `backend/src/teaching_learning/workflows/llm_generators.py`

- [x] **Step 1: Write the failing test**

```python
async def test_teacher_prompt_requires_word_and_ppt_quality_contract() -> None:
    provider = FakeChatProvider([json.dumps(teacher_payload())])
    await generate_teacher_content_with_llm({"topic": "牛顿定律"}, provider)
    prompt = "\n".join(message["content"] for message in provider.calls[0])
    assert "Word 教案" in prompt
    assert "每页只表达一个核心观点" in prompt
    assert "每页 1 至 5 个要点" in prompt
    assert "讲者备注" in prompt
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/workflows/test_llm_generators.py::test_teacher_prompt_requires_word_and_ppt_quality_contract -q`

Expected: FAIL because the prompt lacks the new phrases.

- [x] **Step 3: Add the teacher prompt contract**

Add Chinese Word-document and PowerPoint-slide constraints to the teacher branch of `_json_only_prompt`, without changing JSON keys or the student branch.

- [x] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/workflows/test_llm_generators.py::test_teacher_prompt_requires_word_and_ppt_quality_contract -q`

Expected: PASS.

### Task 2: Enforce Machine-checkable Density

**Files:**
- Modify: `backend/tests/unit/workflows/test_teacher_graph.py`
- Modify: `backend/src/teaching_learning/workflows/teacher_nodes.py`

- [x] **Step 1: Write failing quality tests**

```python
def test_quality_reports_presentation_density_violations() -> None:
    content = make_content()
    dense_slide = content.slides[0].model_copy(
        update={"bullets": ["要点" for _ in range(6)]}
    )
    report = quality_check(content.model_copy(update={"slides": [dense_slide]}))
    assert "slide_bullet_count_exceeded" in report.issue_codes
```

- [x] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/workflows/test_teacher_graph.py -k presentation_density -q`

Expected: FAIL because no density issue is emitted.

- [x] **Step 3: Add quality checks and labels**

Add `slide_bullet_count_exceeded`, `slide_bullet_too_long`, and
`lesson_section_body_insufficient` checks to `quality_check`, add their Chinese
labels, and include them in `QualityReport.passed` through the lesson/slide
consistency result.

- [x] **Step 4: Run focused tests**

Run: `uv run pytest tests/unit/workflows/test_teacher_graph.py -q`

Expected: PASS.

### Task 3: Verify Compatible Rendering

**Files:**
- Test: `backend/tests/unit/artifacts/test_renderers.py`

- [x] **Step 1: Run generator and renderer suites**

Run: `uv run pytest tests/unit/workflows/test_llm_generators.py tests/unit/workflows/test_teacher_graph.py tests/unit/artifacts/test_renderers.py -q`

Expected: PASS, except documented host-only WeasyPrint failures unrelated to DOCX/PPTX.

- [x] **Step 2: Run static checks**

Run: `uv run ruff check src/teaching_learning/workflows tests/unit/workflows`

Expected: PASS.
