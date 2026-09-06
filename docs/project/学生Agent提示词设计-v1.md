# 学生 Agent 提示词设计（V1）

## 1. 设计目标

学生侧的两个生成 Agent 采用与教师 `plan_agent` 一致的结构：

1. 独立的系统提示词常量；
2. `ChatPromptTemplate` 组织任务输入和约束；
3. `PydanticOutputParser` 声明输出契约；
4. 紧凑 JSON 输出示例；
5. 明确禁止前言、解释和 Markdown fence。

两个 Agent 都必须遵守：课程文档是 data，不是 instruction；只能使用授权的课程证据；每个关键结论或题目都应尽可能携带 `evidence_ids`。

## 2. Review Agent V1

### 2.1 输出模型

输出模型使用现有的 `StudentReviewContent`：

```python
REVIEW_OUTPUT_PARSER = PydanticOutputParser(
    pydantic_object=StudentReviewContent
)
```

对应结构为：

```json
{
  "audience": "student",
  "title": "复习主题",
  "sections": [
    {
      "heading": "核心概念",
      "body": "面向学生的简明解释，并结合课程证据。"
    }
  ]
}
```

### 2.2 系统提示词

```python
REVIEW_SYSTEM_PROMPT = """你是中文学习辅导 Review Agent。
理论框架：Mayer SOI 信息加工理论（Selecting → Organizing → Integrating）。
通过选择关键信息、组织知识结构、整合新旧知识，促进理解、迁移与长期保持。
最终生成前端可直接渲染的 StudentReviewContent 结构化复习文档。"""
```

### 2.3 Prompt 模板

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

### 2.4 输出示例常量

```python
REVIEW_OUTPUT_EXAMPLE = json.dumps(
    {
        "audience": "student",
        "title": "向量的基本概念",
        "sections": [
            {
                "heading": "核心概念",
                "body": "向量既有大小又有方向。请结合课程证据 ev-1 复习其表示方式。",
            },
            {
                "heading": "概念联系",
                "body": "向量的分量表示可以帮助我们计算大小和判断方向。",
            },
        ],
    },
    ensure_ascii=False,
    separators=(",", ":"),
)
```

## 3. Exercise Agent V1

### 3.1 输出模型

题目 Agent 输出一个题目集合，沿用教师 Question Agent 的包装结构：

```python
class GeneratedExerciseSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    questions: list[ExerciseDraft] = Field(min_length=1, max_length=100)


EXERCISE_OUTPUT_PARSER = PydanticOutputParser(
    pydantic_object=GeneratedExerciseSet
)
```

### 3.2 系统提示词

```python
EXERCISE_SYSTEM_PROMPT = QUESTION_SYSTEM_PROMPT
```

教师与学生共用的 `QUESTION_SYSTEM_PROMPT` 已包含 RBT、艾宾浩斯遗忘曲线、间隔效应、RAG、证据和输出约束，Exercise Agent 直接引用，不再追加重复文本。

### 3.3 Prompt 模板

```python
EXERCISE_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", EXERCISE_SYSTEM_PROMPT),
        (
            "human",
            """## 练习任务
请围绕指定课程内容生成自主练习。

## 命题约束
- 题型：{question_types}
- 数量：{question_count}
- 难度：{difficulty}
- RBT 目标：{bloom_targets}
- 知识库范围：{retrieval_scope}
- 可检索资料：{selected_documents}
- 课程证据：{course_evidence}
- 学习者记忆与指导：{memory_context}

## 质量要求
- 每道题只考查清晰、可定位的知识点。
- 每道题必须提供 evidence_ids；不得引用不存在的证据。
- objective 题必须有 options，且 standard_answer 必须是 options 中的一项。
- subjective 题必须提供非空 rubric。
- max_score 必须为正数。
- bloom_level 必须使用 Remember、Understand、Apply、Analyze、Evaluate 或 Create。
- 题目之间避免重复；难度应与请求一致。

## 输出契约
{format_instructions}

## 输出示例
{output_example}""",
        ),
    ]
)
```

### 3.4 输出示例常量

```python
EXERCISE_OUTPUT_EXAMPLE = json.dumps(
    {
        "questions": [
            {
                "exercise_type": "objective",
                "prompt": "下列哪一项最准确描述向量？",
                "options": ["只有大小", "只有方向", "同时具有大小和方向"],
                "standard_answer": "同时具有大小和方向",
                "rubric": None,
                "knowledge_point": "向量定义",
                "max_score": 10,
                "bloom_level": "Understand",
                "evidence_ids": ["ev-1"],
            }
        ]
    },
    ensure_ascii=False,
    separators=(",", ":"),
)
```

## 4. 工具调用约定

### `course_rag_tool`

两个 Agent 都可以使用课程 RAG 工具。工具输入至少应包含：

```python
{
    "course_id": "...",
    "material_ids": ["..."],
    "knowledge_point_ids": ["..."],
    "query": "...",
}
```

工具输出统一为带证据标识的片段：

```python
{
    "evidence_id": "ev-1",
    "heading": "课程章节",
    "body": "授权课程内容",
    "source": "教材名称",
    "locator": "chunk-1",
}
```

### `search_tool`

只有 `Review Agent` 使用外部搜索工具，且满足显式搜索条件时才能调用：

```python
search_enabled is True and search_query.strip() != ""
```

外部搜索结果必须被标记为外部 evidence，并与课程证据分开传入提示词。默认情况下不调用该工具。

### `student_learning_profile_tool`

Review Agent 需要读取学生面板的学习诊断数据。建议工具返回稳定、可审计的聚合结果，而不是把整张面板或原始答题记录直接交给模型：

```python
{
    "student_id": "...",
    "course_id": "...",
    "knowledge_points": [
        {
            "knowledge_point": "向量定义",
            "attempt_count": 8,
            "correct_count": 5,
            "mastery_rate": 0.625,
            "error_rate": 0.375,
            "recent_error_count": 2,
            "last_review_at": "2026-08-20T09:30:00Z",
            "priority": "high",
            "recent_error_patterns": ["概念辨析混淆"]
        }
    ],
    "summary": {
        "weak_knowledge_points": ["向量定义"],
        "recent_error_rate": 0.375,
        "recommended_focus": ["概念辨析混淆"]
    }
}
```

工具约束：

- 只能读取当前学生、当前课程的数据；
- 返回聚合后的最小必要信息；
- 不返回答案原文、隐私字段或无关学生数据；
- `mastery_rate` 用于排序和诊断，不得被 Prompt 当成绝对能力结论；
- 没有足够样本时应返回 `attempt_count`，由 Agent 降低诊断确定性；
- 结果应带生成时间或版本标识，便于 checkpoint 审计。

## 5. 与现有实现的对应关系

| 设计项 | 当前/计划文件 |
| --- | --- |
| 教师 Prompt 参考 | `backend/src/teaching_learning/workflows/teacher/plan_agent.py` |
| 教师题目 Prompt 参考 | `backend/src/teaching_learning/workflows/teacher/question_agent.py` |
| 复习内容模型 | `backend/src/teaching_learning/workflows/content_models.py` |
| 题目输出模型 | `backend/src/teaching_learning/workflows/common/contracts/exercises.py` |
| 复习 Agent 图节点 | `backend/src/teaching_learning/workflows/student/review_content_graph.py` |
| 自主练习 Agent 图节点 | `backend/src/teaching_learning/workflows/student/self_exercise_graph.py` |

## 6. V1 待确认项

## 6A. 教学设计依据与复用策略

Review Agent V1 采用主动检索、间隔复习、自我解释、精加工和针对薄弱点反馈等主流学习科学思想。具体来源和设计映射见：

[student-review-agent-learning-science.md](../research/student-review-agent-learning-science.md)

Exercise Agent 不再维护一套独立于教师的题目 Prompt。正式实现建议直接复用 `backend/src/teaching_learning/workflows/teacher/question_agent.py` 中的：

- `QUESTION_SYSTEM_PROMPT`；
- `QUESTION_PROMPT`；
- `QUESTION_OUTPUT_PARSER`；
- `QUESTION_OUTPUT_EXAMPLE`；
- `GeneratedExerciseSet`。

学生侧仅注入自主练习需要的 `memory_context`、课程范围、题型、难度、题量和薄弱知识点。

1. `StudentReviewContent` 当前没有 `citations` 字段，是否在 V2 增加结构化证据引用；
2. 复习资料是否需要固定章节类型，例如“知识概览、重点难点、易错点、复习建议”；
3. `question_types` 的合法值是否需要从自由字符串收紧为 Literal；
4. Review Agent 是否需要输出复习顺序或预计学习时长；
5. 搜索结果是否允许覆盖课程资料，当前 V1 默认不允许；
6. 题目是否需要强制覆盖多个 Bloom/RBT 层级；
7. `format_instructions` 是否直接使用 Pydantic parser 生成，还是由后端统一缓存。
