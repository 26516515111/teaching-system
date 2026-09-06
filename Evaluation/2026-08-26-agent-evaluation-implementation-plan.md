# Agent Performance Evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `Evaluation` 目录提供一套无需网络、可重复执行的 Agent 结构质量与运行性能基线评测，并生成机器可读和人工可读报告。

**Architecture:** 评测脚本直接调用项目已有的学生 Review Agent 生成器、教师教案校验器和命题校验器，使用固定 JSON 数据集记录输入与预期结果。脚本统一采集正确率、契约通过率、证据覆盖率、确定性和延迟，并通过阈值决定进程退出码。

**Tech Stack:** Python 3.12、项目现有 Pydantic/LangChain 依赖、标准库 `argparse`/`asyncio`/`statistics`/`time`、JSON、Markdown。

---

### Task 1: 固化评测数据和阈值

**Files:**
- Create: `Evaluation/cases.json`

- [x] **Step 1: 添加学生复习、教师 5E 和 RBT 命题用例**

```json
{
  "thresholds": {"minimum_pass_rate": 1.0, "maximum_p95_ms": 100.0},
  "student_review_cases": [
    {
      "id": "review-grounded",
      "learning_goal": "复习向量基本概念",
      "evidence": [{"evidence_id": "ev-1", "heading": "向量定义", "body": "向量同时具有大小和方向。"}],
      "expected_section_count": 1
    }
  ]
}
```

- [x] **Step 2: 校验 JSON 可解析**

Run: `conda run -n Teach python -m json.tool Evaluation/cases.json`

Expected: 输出格式化 JSON，退出码为 0。

### Task 2: 实现离线评测运行器

**Files:**
- Create: `Evaluation/evaluate_agents.py`

- [x] **Step 1: 实现单用例计时和指标聚合**

```python
@dataclass(frozen=True)
class CaseResult:
    suite: str
    case_id: str
    passed: bool
    latency_ms: float
    metrics: dict[str, float]
    issues: tuple[str, ...] = ()
```

- [x] **Step 2: 评测学生 Review Agent 的结构、证据覆盖和确定性**

```python
first = await deterministic_review_generator(**payload)
second = await deterministic_review_generator(**payload)
passed = first == second and len(first.sections) == expected_section_count
```

- [x] **Step 3: 评测教师 5E 教案和命题 RBT 约束**

```python
report = LessonPlanValidator().validate(plan, evidence=evidence)
question_report = QuestionSetValidator().validate(
    question_set,
    question_count=expected_count,
    question_types=question_types,
    difficulty=difficulty,
    evidence=evidence,
)
```

- [x] **Step 4: 输出 JSON/Markdown 报告并按阈值返回退出码**

```python
report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
return 0 if report["summary"]["thresholds_met"] else 1
```

### Task 3: 添加评测说明和可复现命令

**Files:**
- Create: `Evaluation/README.md`

- [x] **Step 1: 记录指标边界、命令和报告解释**

```powershell
conda run -n Teach python Evaluation/evaluate_agents.py
```

- [x] **Step 2: 明确离线基线不代表真实 LLM 语义质量、成本或线上吞吐**

Expected: README 区分“当前覆盖”和“未覆盖”，不把确定性 Provider 结果描述为真实模型能力。

### Task 4: 执行和验收

**Files:**
- Create: `Evaluation/results/latest.json`
- Create: `Evaluation/results/latest.md`

- [x] **Step 1: 运行评测**

Run: `conda run -n Teach python Evaluation/evaluate_agents.py`

Expected: 所有固定用例通过，生成两份报告，命令退出码为 0。

- [x] **Step 2: 检查脚本静态质量**

Run: `conda run -n Teach ruff check Evaluation/evaluate_agents.py`

Expected: `All checks passed!`

- [x] **Step 3: 检查帮助命令**

Run: `conda run -n Teach python Evaluation/evaluate_agents.py --help`

Expected: 展示数据集、报告目录和重复次数参数，退出码为 0。
