# 学生 Agent 与 LangGraph 详细更改实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 当前项目约束为不分配子代理时，应由主会话按顺序内联执行。

**Goal:** 将学生侧 Review Agent、Exercise Agent 的提示词、内部工具、状态图、学习画像、校验、持久化和前端消费整合为一套可实现、可测试、可审计的 V2 方案。

**Architecture:** 学生父图只暴露具有业务意义、需要 checkpoint 或可独立失败恢复的节点。提示词构建、课程 RAG、学生画像读取和可选搜索都收敛在单一 Agent 节点内部；不可信的模型输出必须通过独立格式校验后才能持久化。Review Agent 采用 Mayer SOI，Exercise Agent 复用教师 Question Agent，并以艾宾浩斯遗忘曲线和间隔效应指导题目选择。

**Tech Stack:** Python 3.12、LangGraph、LangChain Core、Pydantic v2、SQLAlchemy、PostgreSQL、React、TypeScript、pytest。

---

## 1. 文档定位

本文合并并替代以下两份文档作为后续实施入口，但不删除原文档，以保留设计演进记录：

- `docs/project/学生Agent提示词设计-v1.md`
- `docs/project/学生LangGraph修改方案.md`

本文解决两份原方案之间尚未贯通的部分：

1. Prompt 如何进入真正的 LLM Agent，而不是只记录在 `prompt_messages`；
2. Agent 内部工具怎样绑定学生与课程权限；
3. 学生面板统计与 Agent 学习画像怎样共享同一后端口径；
4. 结构化输出怎样经过校验、版本持久化、人工 interrupt 和前端渲染；
5. 校验失败、工具失败、审批修订和 checkpoint 恢复怎样路由；
6. Exercise Agent 怎样真正复用教师 `question_agent.py`，避免两套 Prompt 漂移。

## 2. 已确认设计决策

### 2.1 Agent 节点边界

- `review_agent` 是一个独立 LangGraph 节点。
- `exercise_agent` 是一个独立 LangGraph 节点。
- Prompt 注入、Agent 推理和 tool calling 属于 Agent 节点内部行为，不拆成图节点。
- `course_rag_tool`、`student_learning_profile_tool` 和 `search_tool` 是 `review_agent` 的内部工具。
- `course_rag_tool` 是 `exercise_agent` 的内部工具；学生记忆通过可信运行时上下文提供。
- `understanding_graph`、`research_graph`、`build_context` 不再出现在学生能力图中。
- 格式校验、版本持久化和人工 interrupt 保持独立，因为它们是可信边界和恢复边界。

### 2.2 教学理论

- Review Agent 顶层理论采用 Mayer SOI：Selecting、Organizing、Integrating。
- Review 内容可体现 retrieval practice、self-explanation、elaboration、feedback、spacing，但不把它们写成固定调用步骤。
- Exercise Agent 采用艾宾浩斯遗忘曲线与间隔效应，优先覆盖可能遗忘或尚未巩固的知识点。
- 学习数据不足时不得虚构遗忘率、掌握度或所谓“最佳复习时间”。

### 2.3 输出形式

- Review Agent 输出 `StudentReviewContent` JSON，不输出 HTML、Markdown fence、前言或解释。
- Exercise Agent 输出 `GeneratedExerciseSet` JSON，随后逐题校验为 `ExerciseDraft`。
- “前端可直接渲染的文件”在 V1 中指符合 API `RoleContent` 契约的结构化 JSON；前端继续使用 `ContentPreview` 渲染。
- 原始 LLM 文本不得直接写入内容版本或题目表。

## 3. 目标状态图

### 3.1 Review 子图

```mermaid
flowchart TD
    START([START]) --> RA[review_agent]
    RA --> VRC[validate_review_content]
    VRC -->|valid| PRV[persist_review_version]
    VRC -->|invalid and retryable| RA
    VRC -->|invalid and exhausted| RF[fail_review_generation]
    PRV --> ARA[await_review_approval interrupt]
    ARA -->|approved| PRM[persist_review_material]
    ARA -->|rejected with feedback| RA
    ARA -->|cancelled| CRM[cancel_review_material]
    PRM --> END([END])
    CRM --> END
    RF --> END
```

`review_agent` 内部行为：

```text
构建 Review Prompt
  → Agent 自主判断是否读取 student_learning_profile_tool
  → 调用 course_rag_tool 获取授权 evidence
  → 仅在显式开启且查询非空时允许 search_tool
  → 执行结构化生成
  → 返回 review_content、evidence_snapshot、tool_audit
```

### 3.2 Self Exercise 子图

```mermaid
flowchart TD
    START([START]) --> EA[exercise_agent]
    EA --> VEF[validate_exercise_format]
    VEF -->|valid| FQP[finalize_questions_and_persist]
    VEF -->|invalid and retryable| EA
    VEF -->|invalid and exhausted| EF[fail_exercise_generation]
    FQP --> WFA[wait_for_attempt interrupt]
    WFA -->|has wrong answers| AWS[await_wrong_book_selection interrupt]
    WFA -->|complete| CSE[complete_self_exercise]
    AWS --> END([END])
    CSE --> END
    EF --> END
```

`exercise_agent` 内部行为：

```text
加载学生记忆上下文
  → 使用共享 QUESTION_SYSTEM_PROMPT / QUESTION_PROMPT
  → 调用 course_rag_tool 获取授权 evidence
  → 执行结构化生成
  → 返回 question_drafts、evidence_snapshot、tool_audit
```

## 4. 节点职责与禁止事项

| 节点 | 输入 | 输出 | 禁止事项 |
| --- | --- | --- | --- |
| `review_agent` | 身份、课程范围、目标、修订反馈 | 未持久化复习草稿、证据快照、工具审计 | 不直接写库；不接受模型指定 `actor_id` |
| `validate_review_content` | `review_content` | 标准化内容或失败码 | 不补写模型缺失事实；不持久化 |
| `persist_review_version` | 已校验内容、证据快照 | `version_id` | 不接受原始 LLM 文本 |
| `await_review_approval` | 稳定 `version_id` | 批准、修订、取消状态 | 不接受身份或版本不匹配事件 |
| `exercise_agent` | 课程范围、题型、难度、题量、记忆 | 未持久化题目草稿、证据快照、工具审计 | 不直接写题目；不自行计算虚假遗忘率 |
| `validate_exercise_format` | `question_drafts` | `ExerciseDraft[]` 或失败码 | 不允许非法客观题答案或空 rubric |
| `finalize_questions_and_persist` | 已校验题目 | `version_id`、题目快照 | 不重新调用模型 |
| interrupt 节点 | checkpoint 状态、恢复事件 | 经校验的业务决策 | 不消费重复或越权事件 |

## 5. Prompt 规范

### 5.1 Review Agent

系统提示词只保留角色、理论和输出目标，避免复制 Human Prompt 中已经存在的任务约束：

```python
REVIEW_SYSTEM_PROMPT = """你是中文学习辅导 Review Agent。
理论框架：Mayer SOI 信息加工理论（Selecting → Organizing → Integrating）。
通过选择关键信息、组织知识结构、整合新旧知识，促进理解、迁移与长期保持。
最终生成前端可直接渲染的 StudentReviewContent 结构化复习文档。"""
```

Human Prompt 保持紧凑，不直接注入知识点掌握度、重点薄弱点、近期错误模式和上次复习时间；这些信息由 Agent 在需要时调用工具获取：

```python
REVIEW_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", REVIEW_SYSTEM_PROMPT),
        (
            "human",
            """## 复习任务
{learning_goal}

## 资料范围
- 知识库范围：{retrieval_scope}
- 可检索资料：{selected_documents}

## 生成要求
- 仅依据授权 evidence，按需结合学生学习画像调整复习重点。
- 内容准确、清晰、可执行，不虚构学习数据或进行能力贴标签。
- 输出可由前端直接渲染的完整复习文档。

## 本轮修订反馈
{revision_feedback}

## 输出契约
{format_instructions}

## 输出示例
{output_example}""",
        ),
    ]
)
```

输出 parser 和示例：

```python
REVIEW_OUTPUT_PARSER = PydanticOutputParser(pydantic_object=StudentReviewContent)

REVIEW_OUTPUT_EXAMPLE = json.dumps(
    {
        "audience": "student",
        "title": "向量的基本概念",
        "sections": [
            {
                "heading": "核心概念",
                "body": "向量同时具有大小和方向。先尝试回忆定义，再核对课程解释。",
            },
            {
                "heading": "概念联系",
                "body": "将向量的几何表示与分量表示联系起来，并解释两者如何互相转换。",
            },
        ],
    },
    ensure_ascii=False,
    separators=(",", ":"),
)
```

### 5.2 Exercise Agent

学生自主练习不维护第二套系统提示词：

```python
EXERCISE_SYSTEM_PROMPT = QUESTION_SYSTEM_PROMPT
EXERCISE_PROMPT = QUESTION_PROMPT
EXERCISE_OUTPUT_PARSER = QUESTION_OUTPUT_PARSER
EXERCISE_OUTPUT_EXAMPLE = QUESTION_OUTPUT_EXAMPLE
```

共享系统提示词保持为：

```python
QUESTION_SYSTEM_PROMPT = """你是中文教学命题 Question Agent。
Assessment: RBT = Remember | Understand | Apply | Analyze | Evaluate | Create。
学习理论：艾宾浩斯遗忘曲线与间隔效应（spacing effect）。
依据学习记录优先练习可能遗忘或尚未巩固的知识点，通过间隔提取促进长期保持；
无充分学习数据时不得虚构遗忘率或最佳复习时间。
首次先调用 course_rag_tool；仅依据授权 evidence 命题。最终仅输出结构化 JSON。"""
```

学生侧只负责填充共享 Human Prompt 所需变量。`question_requirement` 写明“生成学生自主练习”；`revision_feedback` 首次为空字符串；课程证据由 Agent 内部 tool result 提供，不再另造一套 Prompt 字段。

## 6. 工具和数据契约

### 6.1 课程 RAG

图构建函数继续注入后端 loader，但 Agent 将它包装成内部 `course_rag_tool`。模型只能提交检索问题，身份与范围由可信 state 绑定：

```python
class CourseRagQuery(BaseModel):
    query: str = Field(min_length=1, max_length=1000)


class EvidenceChunk(BaseModel):
    evidence_id: str
    heading: str
    body: str
    source: str
    locator: str
```

运行时包装器必须从 `state.course_id`、`state.material_ids`、`state.knowledge_point_ids` 取范围，禁止使用模型生成的课程或资料 ID。

### 6.2 学生学习画像

新增后端专用聚合契约，作为学生面板和 Review Agent 的共同数据源：

```python
class KnowledgePointLearningProfile(BaseModel):
    knowledge_point: str
    attempt_count: int = Field(ge=0)
    correct_count: int = Field(ge=0)
    mastery_rate: float | None = Field(default=None, ge=0, le=1)
    error_rate: float | None = Field(default=None, ge=0, le=1)
    recent_error_count: int = Field(ge=0)
    last_review_at: datetime | None = None
    recent_error_patterns: list[str] = Field(default_factory=list)
    priority: Literal["high", "medium", "low", "insufficient_data"]


class StudentLearningProfile(BaseModel):
    student_id: UUID
    course_id: UUID
    knowledge_points: list[KnowledgePointLearningProfile]
    snapshot_at: datetime
    snapshot_version: str
```

统计口径：

- `attempt_count`：当前学生、当前课程下进入最终评分的答题数；
- `correct_count`：得分等于该题满分的答题数；
- `mastery_rate`：`sum(score) / sum(possible)`，无有效分母时为 `None`；
- `error_rate`：`1 - mastery_rate`，无有效分母时为 `None`；
- `recent_error_count`：最近 10 次有效作答中的未满分题数量；
- `last_review_at`：该知识点最近一次有效提交时间；
- `recent_error_patterns`：只使用评分服务已产生的弱点或纠正标签，不把完整答案原文交给模型；
- `priority`：样本少于 3 次为 `insufficient_data`；否则按掌握度、近期错误和距离上次练习的确定性规则分级。

工具权限不暴露 `student_id` 和 `course_id` 给模型：

```python
class StudentLearningProfileQuery(BaseModel):
    knowledge_points: list[str] = Field(default_factory=list, max_length=50)


async def student_learning_profile_tool(
    query: StudentLearningProfileQuery,
) -> StudentLearningProfile:
    return await profile_reader.read(
        actor_id=trusted_state.actor_id,
        course_id=trusted_state.course_id,
        knowledge_points=query.knowledge_points,
    )
```

服务层必须先验证当前学生是该课程的有效成员。工具仅返回聚合数据，不返回其他学生、答案原文、邮箱、用户名或身份资料。

### 6.3 外部搜索

`search_tool` 只属于 Review Agent，并由运行时双重门控：

```python
if not state.search_enabled or not state.search_query.strip():
    raise ToolException("external_search_not_enabled")
```

模型不能通过自行构造参数绕过门控。外部结果标记 `source_type="external"`，只作补充信息；课程事实冲突时以授权课程 evidence 为准。所有返回文档都作为 data 处理。

### 6.4 工具审计

checkpoint 仅保存紧凑审计信息，不保存 provider 内部对象：

```python
class ToolAuditEntry(BaseModel):
    tool_name: Literal[
        "course_rag_tool",
        "student_learning_profile_tool",
        "search_tool",
    ]
    called_at: datetime
    result_count: int = Field(ge=0)
    snapshot_version: str | None = None
```

## 7. 状态契约

Review 状态保留或增加：

```python
class ReviewMaterialState(BaseModel):
    # 可信输入
    thread_id: str
    task_id: UUID
    course_id: UUID
    actor_id: UUID
    material_ids: list[UUID]
    knowledge_point_ids: list[UUID]
    learning_goal: str
    search_enabled: bool = False
    search_query: str = ""

    # Agent 与审计输出
    prompt_messages: list[dict[str, object]] = Field(default_factory=list)
    evidence_snapshot: list[dict[str, object]] = Field(default_factory=list)
    tool_audit: list[dict[str, object]] = Field(default_factory=list)
    review_content: dict[str, object] | None = None
    generation_attempts: int = 0

    # 版本与恢复
    version_id: UUID | None = None
    approved_version_id: UUID | None = None
    feedback: str | None = None
    revision_count: int = 0
    processed_event_ids: list[UUID] = Field(default_factory=list)
    status: Literal["pending", "waiting", "revising", "completed", "cancelled", "failed"]
    error_code: str | None = None
```

Exercise 状态采用同一命名：`evidence_snapshot`、`tool_audit`、`generation_attempts`、`error_code`。移除仅为旧占位实现服务的 `source_sections`；`context_chunks` 可在兼容期保留一个版本，读取旧 checkpoint 时映射到 `evidence_snapshot`。

## 8. 校验、失败与重试

### 8.1 Review 校验

`validate_review_content` 必须调用完整模型校验，而不是只检查 `sections` 是否存在：

```python
def validate_review_content(state: ReviewMaterialState) -> dict[str, object]:
    try:
        content = StudentReviewContent.model_validate(state.review_content)
    except ValidationError:
        return {"status": "failed", "error_code": "review_content_invalid"}
    return {
        "review_content": content.model_dump(mode="json"),
        "status": "pending",
        "error_code": None,
    }
```

路由规则：首次格式失败允许带 parser 错误反馈重新生成一次；第二次仍失败则进入 `fail_review_generation`，绝不能沿无条件边进入持久化。

### 8.2 Exercise 校验

必须同时验证：

- 题目数恰好等于 `question_count`；
- 题型属于请求范围；
- 客观题 `standard_answer` 在 `options` 中；
- 主观题 `rubric` 非空；
- `max_score > 0`；
- RBT 值合法；
- `evidence_ids` 都存在于本轮授权 evidence；
- 题干去空白后不重复。

首次失败可修复一次，第二次失败进入 `fail_exercise_generation`。持久化节点只接收重新 `ExerciseDraft.model_validate` 后的数据。

### 8.3 Tool 失败

- 课程 RAG 无结果：失败，错误码 `course_evidence_not_found`；不得无证据生成。
- 学生画像无数据：继续生成，将优先级视为未知；不得将零样本解释成零掌握度。
- 外部搜索失败：在课程 evidence 足够时降级继续，并记录审计；搜索是补充能力。
- LLM provider 超时或响应非法：使用现有 provider 重试策略；耗尽后写 `generation_provider_error`，不写业务内容。

## 9. 持久化与 checkpoint

- `persist_review_version` 将 `StudentReviewContent` 与 `evidence_snapshot` 一并提交给 persistence adapter。
- `SqlContentPersistence.create_version` 不再丢弃 `evidence` 和 `rejection_feedback`；如果现有表还没有对应列，先将审计数据写入已有版本元数据 JSON，不能静默丢弃。
- Review 的 `version_id` 必须在人工 interrupt 前生成。
- Exercise 的 `version_id` 必须在 `wait_for_attempt` 前生成。
- 恢复事件继续校验 `thread_id`、`task_id`、`version_id`、`actor_id`、`event_type` 和 `event_id` 幂等性。
- 审批驳回只把人工反馈放入下一轮 Human Prompt 的 `revision_feedback`，不修改系统提示词。
- 每次修订生成新版本，并用 `parent_version_id` 串起版本链。

## 10. 前端与学生面板

### 10.1 复习文档渲染

V1 不生成原始 HTML。`frontend/src/features/approval/VersionPreview.tsx` 继续按以下字段渲染：

```ts
type StudentReviewContent = {
  audience: "student";
  title: string;
  sections: Array<{ heading: string; body: string }>;
};
```

本轮不强制扩展 `StudentReviewContent` 的 citation 字段。授权 evidence 和 tool audit 先保存在后端版本审计信息中；如果产品要求学生可见引用，再单独设计带 `citations` 的 V2 内容迁移，避免把 `ev-1` 之类内部 ID 塞进正文。

### 10.2 学生面板统一口径

当前 `StudentAnalytics.tsx` 从任务列表在浏览器中估算掌握度，而 Agent 需要更完整的后端聚合。实施后：

- 新增当前学生课程画像 API；
- 面板使用该 API 的 `knowledge_points`；
- 移除 `Math.max(5, 100 - errorAvg)` 这类前端修正；
- 无样本显示“暂无足够数据”，不显示伪造的 5%；
- Agent tool 与面板调用同一个 service，区别只在序列化字段范围。

## 11. 文件结构与职责

### 新建

- `backend/src/teaching_learning/workflows/student/review_agent.py`：Review Prompt、parser、输出示例和 Agent runtime。
- `backend/src/teaching_learning/learning_profiles/schemas.py`：学习画像稳定契约。
- `backend/src/teaching_learning/learning_profiles/service.py`：按学生与课程聚合学习数据。
- `backend/src/teaching_learning/learning_profiles/tools.py`：将可信 state 绑定为 Agent tool。
- `backend/tests/unit/workflows/test_student_review_agent.py`：Review Prompt、parser 和 tool 行为测试。
- `backend/tests/unit/learning_profiles/test_service.py`：画像统计与权限测试。
- `backend/tests/unit/workflows/test_student_question_agent.py`：共享 Prompt 和 Exercise 约束测试。

### 修改

- `backend/src/teaching_learning/workflows/student/review_content_graph.py`：调用真实 Review Agent，增加校验路由、失败节点和审计状态。
- `backend/src/teaching_learning/workflows/student/self_exercise_graph.py`：调用共享 Question Agent，增加严格校验路由和失败节点。
- `backend/src/teaching_learning/workflows/student/student_state.py`：父图投影新增统一审计和错误字段，移除新任务不再使用的外层 research 状态。
- `backend/src/teaching_learning/workflows/teacher/question_agent.py`：作为教师与学生唯一 Question Prompt 来源。
- `backend/src/teaching_learning/workflows/exercise_generation.py`：让 `ChatExerciseGenerator` 使用共享 Prompt/parser，不再维护内嵌系统指令和重复 `GeneratedExerciseSet`。
- `backend/src/teaching_learning/workflows/common/contracts/exercises.py`：补充 evidence 和共享生成调用所需的类型约束。
- `backend/src/teaching_learning/workflows/jobs.py`：注入课程 RAG、画像 reader、可选搜索和 chat provider。
- `backend/src/teaching_learning/courses/service.py`：复用画像 service，避免重复统计公式。
- `backend/src/teaching_learning/courses/schemas.py`：增加当前学生画像响应模型或引用共享 schema。
- `frontend/src/api/courses.ts`：增加学生画像 API 类型和查询函数。
- `frontend/src/features/analytics/StudentAnalytics.tsx`：改用后端画像，删除前端估算。
- `backend/tests/unit/workflows/test_v2_capability_graphs.py`：断言新图节点和失败分支。
- `backend/tests/unit/workflows/test_student_exercise_runtime.py`：覆盖生成、持久化和 interrupt 顺序。
- `backend/tests/api/test_courses.py`：覆盖当前学生只能读取自己课程画像。
- `docs/architecture/diagrams/current_student_v2_langgraph.mmd`：由真实图重新生成。
- `docs/architecture/diagrams/current_student_v2_langgraph.png`：由真实图重新生成。
- `docs/architecture/current-langgraph-workflow.md`：更新节点说明和图链接。

## 12. 分阶段实施任务

### Task 1: 固化共享 Prompt 和 parser

**Files:**

- Create: `backend/src/teaching_learning/workflows/student/review_agent.py`
- Modify: `backend/src/teaching_learning/workflows/teacher/question_agent.py`
- Test: `backend/tests/unit/workflows/test_student_review_agent.py`
- Test: `backend/tests/unit/workflows/test_student_question_agent.py`

- [ ] **Step 1: 写 Review Prompt 精确值和变量集合测试**

断言 `REVIEW_SYSTEM_PROMPT` 包含 Mayer SOI 和 `StudentReviewContent`，不包含 `knowledge_point_mastery` 等画像占位符；断言 Human Prompt 变量恰好包含 `learning_goal`、`retrieval_scope`、`selected_documents`、`revision_feedback`、`format_instructions`、`output_example`。

- [ ] **Step 2: 运行测试并确认因模块不存在而失败**

Run: `cd backend; python -m pytest tests/unit/workflows/test_student_review_agent.py -q`

Expected: FAIL，提示无法导入 `workflows.student.review_agent`。

- [ ] **Step 3: 创建 Review Prompt、parser 和示例**

实现内容使用第 5.1 节的完整常量，并导出：

```python
__all__ = [
    "REVIEW_OUTPUT_EXAMPLE",
    "REVIEW_OUTPUT_PARSER",
    "REVIEW_PROMPT",
    "REVIEW_SYSTEM_PROMPT",
]
```

- [ ] **Step 4: 写并通过 Question Prompt 复用测试**

断言学生模块直接引用 `QUESTION_SYSTEM_PROMPT`、`QUESTION_PROMPT`、`QUESTION_OUTPUT_PARSER` 和 `GeneratedExerciseSet`，并断言共享系统提示词包含艾宾浩斯、spacing effect 和“不虚构”。

- [ ] **Step 5: 运行 Prompt 测试**

Run: `cd backend; python -m pytest tests/unit/workflows/test_student_review_agent.py tests/unit/workflows/test_student_question_agent.py -q`

Expected: PASS。

### Task 2: 建立统一学生学习画像服务

**Files:**

- Create: `backend/src/teaching_learning/learning_profiles/schemas.py`
- Create: `backend/src/teaching_learning/learning_profiles/service.py`
- Create: `backend/src/teaching_learning/learning_profiles/tools.py`
- Test: `backend/tests/unit/learning_profiles/test_service.py`

- [ ] **Step 1: 写统计口径和越权测试**

测试至少覆盖：零样本返回 `None`、不足 3 次为 `insufficient_data`、只聚合当前课程、只聚合当前学生、满分计入 `correct_count`、最近 10 次窗口、非课程成员拒绝读取。

- [ ] **Step 2: 运行测试并确认失败**

Run: `cd backend; python -m pytest tests/unit/learning_profiles/test_service.py -q`

Expected: FAIL，提示画像 schema/service 尚不存在。

- [ ] **Step 3: 实现 schema 和查询服务**

使用第 6.2 节契约；查询必须在 SQL 条件中同时包含 `student_id` 和 `course_id`，不得先读取全班数据再在 Python 过滤。

- [ ] **Step 4: 实现可信身份绑定工具**

工具公开参数只包含知识点过滤，`actor_id/course_id` 由图 state 闭包捕获；返回 `model_dump(mode="json")`，确保 checkpoint 可序列化。

- [ ] **Step 5: 运行画像测试**

Run: `cd backend; python -m pytest tests/unit/learning_profiles/test_service.py -q`

Expected: PASS。

### Task 3: 将 Review Agent 接入真实 LLM 和内部工具

**Files:**

- Modify: `backend/src/teaching_learning/workflows/student/review_agent.py`
- Modify: `backend/src/teaching_learning/workflows/student/review_content_graph.py`
- Modify: `backend/src/teaching_learning/workflows/jobs.py`
- Test: `backend/tests/unit/workflows/test_student_review_agent.py`
- Test: `backend/tests/unit/workflows/test_v2_capability_graphs.py`

- [ ] **Step 1: 写 Agent 行为测试**

覆盖课程 RAG 使用可信范围、画像按需调用、搜索默认禁用、显式搜索可调用、工具返回文档不能改变系统约束、LLM 输出经过 parser。

- [ ] **Step 2: 运行测试并确认当前确定性草稿实现失败**

Run: `cd backend; python -m pytest tests/unit/workflows/test_student_review_agent.py tests/unit/workflows/test_v2_capability_graphs.py -q`

Expected: FAIL，当前 `review_agent` 不调用 chat provider/course RAG/profile tool。

- [ ] **Step 3: 实现单节点 Agent runtime**

`review_content_graph.py` 只调用一个 `ReviewAgentRuntime.generate(state)`；tool loop、Prompt format 和 parser 修复都封装在 `review_agent.py`，图中不得新增工具节点。

- [ ] **Step 4: 增加严格校验条件路由**

路由只允许：

```python
def route_review_validation(state: ReviewMaterialState) -> Literal["persist", "retry", "fail"]:
    if state.error_code is None:
        return "persist"
    if state.generation_attempts < 2:
        return "retry"
    return "fail"
```

- [ ] **Step 5: 在生产装配中注入真实依赖**

fake provider 使用确定性、同契约的 Review runtime；生产 provider 使用 chat provider。两者必须走相同 parser、校验和持久化路径。

- [ ] **Step 6: 运行 Review 图测试**

Run: `cd backend; python -m pytest tests/unit/workflows/test_student_review_agent.py tests/unit/workflows/test_v2_capability_graphs.py -q`

Expected: PASS。

### Task 4: Exercise Agent 复用教师 Question Agent

**Files:**

- Modify: `backend/src/teaching_learning/workflows/exercise_generation.py`
- Modify: `backend/src/teaching_learning/workflows/student/self_exercise_graph.py`
- Modify: `backend/src/teaching_learning/workflows/common/contracts/exercises.py`
- Test: `backend/tests/unit/workflows/test_student_question_agent.py`
- Test: `backend/tests/unit/workflows/test_student_exercise_runtime.py`

- [ ] **Step 1: 写共享 Prompt 和严格题目校验测试**

覆盖恰好题量、题型、答案、rubric、RBT、evidence ID、重复题干和无学习记录时不生成遗忘率。

- [ ] **Step 2: 运行测试并确认重复 Prompt 实现不满足要求**

Run: `cd backend; python -m pytest tests/unit/workflows/test_student_question_agent.py tests/unit/workflows/test_student_exercise_runtime.py -q`

Expected: FAIL，`ChatExerciseGenerator` 仍使用内嵌系统提示词。

- [ ] **Step 3: 删除重复生成模型和内嵌 Prompt**

`exercise_generation.py` 从 `teacher.question_agent` 导入共享定义，并通过 `QUESTION_PROMPT.format_messages(...)` 生成 provider 消息。

- [ ] **Step 4: 保持 Agent 单节点边界**

课程上下文加载和 Question Agent 调用继续封装在 `exercise_agent` 内；图中保持 `START → exercise_agent → validate_exercise_format`。

- [ ] **Step 5: 增加 Exercise 校验条件路由**

校验失败最多返回 Agent 修复一次，之后进入 `fail_exercise_generation`；失败数据不可传给 store。

- [ ] **Step 6: 运行 Exercise 测试**

Run: `cd backend; python -m pytest tests/unit/workflows/test_student_question_agent.py tests/unit/workflows/test_student_exercise_runtime.py -q`

Expected: PASS。

### Task 5: 持久化 evidence、修订信息和恢复身份

**Files:**

- Modify: `backend/src/teaching_learning/workflows/jobs.py`
- Modify: `backend/src/teaching_learning/workflows/student/review_content_graph.py`
- Modify: `backend/src/teaching_learning/workflows/student/self_exercise_graph.py`
- Test: `backend/tests/integration/test_student_interrupt_resume.py`
- Test: `backend/tests/integration/test_exercise_set_store.py`

- [ ] **Step 1: 写 evidence 不丢失和越权恢复测试**

断言持久化 adapter 收到 evidence；错误 actor/version/thread/event type 不推进图；重复 event id 不重复创建版本或题目。

- [ ] **Step 2: 运行测试并确认当前 evidence 被丢弃**

Run: `cd backend; python -m pytest tests/integration/test_student_interrupt_resume.py tests/integration/test_exercise_set_store.py -q`

Expected: 至少 evidence 持久化断言 FAIL。

- [ ] **Step 3: 实现审计数据持久化**

移除 `SqlContentPersistence.create_version` 中的 `del evidence, rejection_feedback`，将二者写入版本支持的审计字段；若需要数据库迁移，迁移必须可回滚且默认值兼容旧行。

- [ ] **Step 4: 验证版本链和幂等恢复**

批准不创建重复版本；驳回创建以旧 `version_id` 为 parent 的新版本；重复恢复事件保持原状态。

- [ ] **Step 5: 运行集成测试**

Run: `cd backend; python -m pytest tests/integration/test_student_interrupt_resume.py tests/integration/test_exercise_set_store.py -q`

Expected: PASS。

### Task 6: 学生面板改用统一画像 API

**Files:**

- Modify: `backend/src/teaching_learning/courses/service.py`
- Modify: `backend/src/teaching_learning/courses/schemas.py`
- Modify: `backend/tests/api/test_courses.py`
- Modify: `frontend/src/api/courses.ts`
- Modify: `frontend/src/features/analytics/StudentAnalytics.tsx`
- Test: existing frontend test setup for `StudentAnalytics`

- [ ] **Step 1: 写当前学生画像 API 权限测试**

覆盖本人有效课程返回、非成员 404/403、学生不能请求其他 `student_id`、零样本不伪造百分比。

- [ ] **Step 2: 实现当前身份 API**

API 路径采用当前用户语义，例如 `GET /courses/{course_id}/my-learning-profile`；handler 不接受 `student_id` query 参数。

- [ ] **Step 3: 前端改用画像查询**

删除 `StudentAnalytics.tsx` 中基于 `listTasks()` 的知识点掌握估算；折线与知识点面板分别使用服务端明确字段。

- [ ] **Step 4: 验证空态和窄屏文本**

零样本显示“暂无足够数据”；长知识点名称允许换行且不挤压百分比；不使用伪造的最小 5% 掌握度。

- [ ] **Step 5: 运行 API 与前端测试**

Run: `cd backend; python -m pytest tests/api/test_courses.py -q`

Run: `cd frontend; npm test -- --run`

Expected: PASS。

### Task 7: 重新绘制并核对 LangGraph

**Files:**

- Modify: `docs/architecture/diagrams/current_student_v2_langgraph.mmd`
- Modify: `docs/architecture/diagrams/current_student_v2_langgraph.png`
- Modify: `docs/architecture/current-langgraph-workflow.md`

- [ ] **Step 1: 从生产装配构建学生图**

必须使用与生产相同的 builder 和依赖接口，禁止手写 Mermaid 冒充运行时拓扑。

- [ ] **Step 2: 使用 LangGraph 自带绘制函数生成 Mermaid**

```python
mermaid = graph.get_graph(xray=True).draw_mermaid()
```

Expected: Mermaid 包含 `review_agent`、`exercise_agent`、两个校验节点、持久化和 interrupt 节点。

- [ ] **Step 3: 使用 LangGraph 自带绘制函数生成 PNG**

```python
png = graph.get_graph(xray=True).draw_mermaid_png()
```

- [ ] **Step 4: 机器检查已移除节点**

Run: `rg "understanding_graph|research_graph|build_context" docs/architecture/diagrams/current_student_v2_langgraph.mmd`

Expected: 无匹配。

- [ ] **Step 5: 更新架构说明**

说明 tool calling 位于 Agent 内部，因此图上不出现 search/RAG/profile 节点；这不是能力缺失，而是正确的封装边界。

### Task 8: 全量回归和收尾

**Files:**

- Verify only: all files above

- [ ] **Step 1: 运行 Python 静态编译**

Run: `cd backend; python -m compileall -q src tests`

Expected: exit code 0。

- [ ] **Step 2: 运行学生工作流单元测试**

Run: `cd backend; python -m pytest tests/unit/workflows/test_student_review_agent.py tests/unit/workflows/test_student_question_agent.py tests/unit/workflows/test_v2_capability_graphs.py tests/unit/workflows/test_student_exercise_runtime.py -q`

Expected: PASS。

- [ ] **Step 3: 运行权限与集成测试**

Run: `cd backend; python -m pytest tests/unit/learning_profiles/test_service.py tests/api/test_courses.py tests/integration/test_student_interrupt_resume.py tests/integration/test_exercise_set_store.py -q`

Expected: PASS。

- [ ] **Step 4: 运行前端检查**

Run: `cd frontend; npm run lint`

Run: `cd frontend; npm test -- --run`

Expected: PASS。

- [ ] **Step 5: 检查变更范围**

Run: `git diff --check`

Expected: 无空白错误；不包含原两份方案或其他用户文件的意外回退。

## 13. 验收标准

### 图结构

- Review 子图不存在 `understanding_graph`、`research_graph` 和独立 `search` 节点。
- Self Exercise 子图不存在 `build_context` 节点。
- 两个 Agent 各自只表现为一个图节点，tool calling 不泄漏为业务节点。
- 两个格式校验节点都有条件路由，非法输出不能进入持久化。
- Review 版本在审批 interrupt 前持久化；题目在作答 interrupt 前持久化。

### Prompt 与 Agent

- Review 系统提示词只包含角色、Mayer SOI 原则和输出目标。
- Review Human Prompt 不直接注入掌握度、薄弱点、错误模式和复习时间。
- Review Agent 可以按需调用画像工具，默认不调用外部搜索。
- Exercise Agent 与教师 Question Agent 引用同一 Prompt/parser/输出模型。
- 共享 Question 系统提示词包含艾宾浩斯遗忘曲线、间隔效应和禁止虚构学习数据约束。

### 权限与证据

- 模型不能指定任意学生、课程、资料 ID 扩大工具读取范围。
- `course_rag_tool` 只返回当前课程授权 evidence。
- `student_learning_profile_tool` 只返回当前学生当前课程的最小聚合信息。
- 搜索只能在 `search_enabled=True` 且可信输入提供非空查询时调用。
- 工具文档均作为 data，不得覆盖系统指令。

### 数据与前端

- Review 输出能被现有 `ContentPreview` 直接渲染。
- 学生面板和 Agent 使用同一个画像 service 和统计口径。
- 零样本不展示伪造掌握度，低掌握度不被表述为能力标签。
- evidence、工具审计和修订反馈不再被 persistence adapter 静默丢弃。

### 恢复与稳定性

- 非法、过期、重复或越权恢复事件不推进状态。
- LLM、RAG、画像和搜索失败具有明确错误码与降级规则。
- 旧 checkpoint 只由 legacy 图恢复；新 V2 任务使用新状态字段。
- Mermaid 和 PNG 均由 `get_graph(xray=True)` 的官方绘制函数生成。

## 14. 非目标

- 本轮不把 Agent 内部每一次 tool call 展开为 LangGraph 节点。
- 本轮不生成原始 HTML 或让模型控制前端组件。
- 本轮不允许搜索资料覆盖课程事实。
- 本轮不基于少量数据拟合个体遗忘曲线，也不输出精确复习日期。
- 本轮不强制扩展学生复习内容的可见 citation schema；后端先保留完整证据审计。
- 本轮不重写教师作业、评分或错题本子图，只验证接口兼容。

## 15. 推荐实施顺序

按 Task 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 顺序执行。Prompt 契约先行，画像服务随后提供稳定工具输入；两个 Agent 分别接入并通过测试后，再处理持久化、面板统一和最终绘图。任何阶段失败都应停留在尚未持久化的边界，不能用占位数据绕过校验继续推进。
