# LangGraph 工作流架构改进方案

> 本文从《后续改进计划》原第 7 章独立整理而来，作为教师父图、学生父图与能力子图
> 重构的实施依据。本文先固定已经确认的业务边界，再给出可逐步执行和逐步验收的改造方案。

## 1. 改进目标

当前实现以统一任务父图为入口，通过 `task_type` 路由教师或学生流程。下一步改为两个独立
领域父图：

```text
TeachingLearningWorkflow
├── TeacherParentGraph
│   ├── LessonPlanGraph
│   └── TeacherExerciseGraph
└── StudentParentGraph
    ├── ReviewMaterialGraph
    ├── TeacherHomeworkGraph
    └── SelfExerciseGraph
```

父图负责角色权限、业务模式路由、主状态、人工中断和最终结果；能力子图只负责一个明确
能力，并通过 JSON-safe 的输入输出契约与父图通信。

本次改进需要达到以下目标：

- 教师父图和学生父图分别编译、运行和测试，不再由统一父图混合角色业务。
- 教案生成与教师题目功能互相独立。
- 学生复习资料、教师作业和自主习题互相独立。
- 资料入库、RAG、搜索、审批、评分、错题本和制品导出形成边界明确的能力子图。
- 所有 `interrupt()` 都能使用相同 `thread_id`、版本和幂等事件安全恢复。
- 迁移期间保留旧导入路径和旧父图兼容层，完成验证后再删除。

## 2. 目标代码边界

建议将 `backend/src/teaching_learning/workflows/` 整理为三个部分：

```text
workflows/
├── common/
│   ├── capabilities/
│   │   ├── ingestion_graph.py         资料解析、切分、向量化与持久化
│   │   ├── retrieval_graph.py         课程范围内的 RAG 检索
│   │   ├── understanding_graph.py     课程结构理解
│   │   ├── research_graph.py          联网搜索和来源整理
│   │   ├── approval_graph.py          人工审批 interrupt 与恢复
│   │   └── artifact_graph.py          审批后制品导出
│   ├── contracts/
│   │   ├── context.py                 父图公共上下文契约
│   │   ├── capability.py              能力子图输入输出契约
│   │   └── events.py                  interrupt 恢复事件契约
│   ├── runtime.py                     Provider 和图的依赖注入
│   ├── runner.py                      invoke、resume 和 checkpoint
│   └── jobs.py                        delivery、outbox 和 Worker 适配
├── teacher/
│   ├── teacher_parent_graph.py        教师父图
│   ├── teacher_state.py               教师父图状态
│   ├── lesson_plan_graph.py           教案生成与结构校验
│   ├── teacher_quality_graph.py       教案质量检查
│   ├── human_intervention_graph.py    人工确认和审批意见修订
│   ├── word_artifact_graph.py         生成最终 Word 教案
│   └── exercise_graph.py              教师题目保存或 AI 生成
└── student/
    ├── student_parent_graph.py        学生父图
    ├── student_state.py               学生父图状态
    ├── review_content_graph.py        学生复习资料生成
    ├── teacher_homework_graph.py      完成教师发布的作业
    ├── self_exercise_graph.py         学生自主习题生成与答题
    ├── exercise_guidance_graph.py     自主出题提醒和配置建议
    ├── scoring_graph.py               已持久化评分结果的 JSON-safe 契约
    └── wrong_book_graph.py            学生选择后保存错题
```

依赖方向必须保持单向：

```text
teacher/ ──> common/ <── student/
```

- `common/` 不得导入 `teacher/` 或 `student/`。
- `teacher/` 与 `student/` 不得互相导入。
- 共享题目 Schema、评分工具或校验器可以放入 `common/contracts/` 或现有 assessments
  领域，但不同角色的业务编排仍保留在各自目录。
- 现有 `parent_graph.py` 暂时作为兼容编排层保留。
- 现有 `knowledge/ingestion_graph.py` 迁移时保留旧导入路径适配器。

## 3. 总体 LangGraph 结构

```mermaid
flowchart TD
    ENTRY["API / Celery / Outbox"] --> RUNTIME["common/runtime.py\n按角色取得父图"]
    RUNTIME --> TEACHER["teacher_parent_graph"]
    RUNTIME --> STUDENT["student_parent_graph"]

    TEACHER --> TEACHER_MODE{"教师功能"}
    TEACHER_MODE -->|生成教案| LESSON["lesson_plan_graph"]
    TEACHER_MODE -->|教师题目| TEACHER_EXERCISE["teacher/exercise_graph"]

    STUDENT --> STUDENT_MODE{"学生功能"}
    STUDENT_MODE -->|复习资料| REVIEW["review_material_graph"]
    STUDENT_MODE -->|教师作业| HOMEWORK["teacher_homework_graph"]
    STUDENT_MODE -->|自主习题| SELF_EXERCISE["self_exercise_graph"]

    RUNTIME --> RUNNER["common/runner.py"]
    RUNNER --> CHECKPOINT[("PostgreSQL checkpoint")]
```

## 4. 教师父图方案

### 4.1 教师父图路由

生成教案和教师题目是两个平行功能，不存在先后依赖：

```mermaid
flowchart TD
    START([START]) --> VALIDATE["validate_teacher_context\n校验教师、课程和任务"]
    VALIDATE --> MODE{"教师选择功能"}
    MODE -->|生成教案| LESSON([进入教案子图])
    MODE -->|教师题目| EXERCISE([进入教师题目子图])
    LESSON --> END([END])
    EXERCISE --> END
```

### 4.2 教案子图

是否搜索完全由教师前端是否点击搜索按钮并提交非空内容决定。搜索结果与 RAG chunks 合并，
不能替代课程资料。教案生成后先进行 AI 质量审批，再由教师进行人工确认。

```mermaid
flowchart TD
    START([START]) --> INGEST["ingestion_graph\n检查资料入库状态"]
    INGEST --> RETRIEVE["retrieval_graph\n检索课程 READY 文档 chunks"]
    RETRIEVE --> SEARCH_CHECK{"教师是否点击搜索并输入内容"}
    SEARCH_CHECK -->|否| MERGE["merge_context\n使用课程 chunks"]
    SEARCH_CHECK -->|是| SEARCH["research_graph\n按教师查询内容搜索网页"]
    SEARCH --> MERGE["merge_context\n合并 chunks 与网页来源"]

    MERGE --> GENERATE["lesson_plan_graph\n生成结构化教案"]
    GENERATE --> QUALITY["teacher_quality_graph\n检查目标、章节、引用和内容质量"]
    QUALITY --> QUALITY_RESULT{"质量检查结果"}
    QUALITY_RESULT -->|可重试| GENERATE
    QUALITY_RESULT -->|无法处理| ATTENTION["needs_attention"]
    QUALITY_RESULT -->|通过| APPROVAL["approval_graph\n生成一段审批意见"]

    APPROVAL --> HUMAN["human_intervention_graph\ninterrupt 等待教师确认"]
    HUMAN --> HUMAN_RESULT{"教师人工选择"}
    HUMAN_RESULT -->|无需修改| FINALIZE["finalize_lesson\n确认原教案"]
    HUMAN_RESULT -->|需要修改| REVISE["revise_lesson\n按教师最终确认的意见修改"]
    REVISE --> FINALIZE

    FINALIZE --> ARTIFACT["word_artifact_graph\n生成最终 Word 教案"]
    ARTIFACT --> END([END])
    ATTENTION --> END
```

### 4.3 教师题目子图

教师题目有三种输入形式：

- 上传图片题目：原始图片就是最终题目，不进行 OCR、视觉识别或 AI 改写；教师提供标准答案。
- 输入文字题目：教师文字就是最终题目，系统只做结构整理和校验；教师提供标准答案。
- 选择课程资料：RAG 检索资料后，由 AI 生成题目和标准答案。

```mermaid
flowchart TD
    START([START]) --> SOURCE{"教师选择题目来源"}

    SOURCE -->|上传图片| IMAGE["store_image_question\n直接保存原始题目图片"]
    IMAGE --> IMAGE_META["record_image_metadata"]
    IMAGE_META --> IMAGE_ANSWER["teacher_answer_input\n教师提供标准答案"]
    IMAGE_ANSWER --> IMAGE_VALIDATE["validate_image_question"]

    SOURCE -->|输入文字| TEXT["receive_text_question"]
    TEXT --> TEXT_ANSWER["teacher_answer_input\n教师提供标准答案"]
    TEXT_ANSWER --> TEXT_VALIDATE["validate_text_question"]

    SOURCE -->|选择课程资料| RETRIEVE["retrieval_graph"]
    RETRIEVE --> GENERATE["generate_exercises\nAI 生成题目和答案"]
    GENERATE --> AI_VALIDATE["validate_generated_question"]

    IMAGE_VALIDATE --> RESULT{"校验结果"}
    TEXT_VALIDATE --> RESULT
    AI_VALIDATE --> RESULT
    RESULT -->|通过| PERSIST["persist_question_set"]
    RESULT -->|需要教师修正| ATTENTION["question_input_attention"]

    PERSIST --> DELIVERY{"题目类型"}
    DELIVERY -->|图片| STUDENT_IMAGE["学生端展示原始图片"]
    DELIVERY -->|文字| STUDENT_TEXT["学生端展示文字题目"]
    DELIVERY -->|AI 生成| STUDENT_AI["学生端展示结构化题目"]

    STUDENT_IMAGE --> END([END])
    STUDENT_TEXT --> END
    STUDENT_AI --> END
    ATTENTION --> END
```

图片题目的最小状态：

```python
{
    "question_type": "image",
    "image_uri": "对象存储地址",
    "image_name": "题目图片名称",
    "image_mime_type": "image/png",
    "teacher_answer": "教师提供的标准答案",
    "created_by": "教师用户 ID",
    "student_delivery_mode": "image",
}
```

## 5. 学生父图方案

### 5.1 学生父图路由

复习资料、教师作业和自主习题是三个独立模块：

```mermaid
flowchart TD
    START([START]) --> VALIDATE["validate_student_context\n校验学生、课程和任务"]
    VALIDATE --> MODE{"学生选择功能"}
    MODE -->|生成复习资料| REVIEW["review_material_graph"]
    MODE -->|完成教师作业| HOMEWORK["teacher_homework_graph"]
    MODE -->|自主生成习题| SELF_EXERCISE["self_exercise_graph"]
    REVIEW --> END([END])
    HOMEWORK --> END
    SELF_EXERCISE --> END
```

### 5.2 复习资料子图

复习资料生成并通过系统校验后，必须进入学生人工审批。学生可以通过、提出修改意见或取消；
只有审批通过后才能保存最终资料。

```mermaid
flowchart TD
    START([START]) --> SELECT["select_review_context\n选择资料和知识点"]
    SELECT --> RETRIEVE["retrieval_graph"]
    RETRIEVE --> GENERATE["review_content_graph"]
    GENERATE --> VALIDATE["validate_review_content"]
    VALIDATE --> VALID_RESULT{"系统校验结果"}
    VALID_RESULT -->|可修复| GENERATE
    VALID_RESULT -->|无法处理| ATTENTION["review_attention"]
    VALID_RESULT -->|通过| APPROVAL["student_review_approval\ninterrupt 等待学生审批"]

    APPROVAL --> APPROVAL_RESULT{"学生选择"}
    APPROVAL_RESULT -->|通过| FINALIZE["finalize_review_material"]
    APPROVAL_RESULT -->|修改| FEEDBACK["student_review_feedback"]
    APPROVAL_RESULT -->|取消| CANCEL["cancel_review_material"]
    FEEDBACK --> REVISE["revise_review_material"]
    REVISE --> VALIDATE
    FINALIZE --> PERSIST["persist_review_material"]

    PERSIST --> END([END])
    ATTENTION --> END
    CANCEL --> END
```

### 5.3 教师作业子图

教师作业使用教师已发布的原始题目、标准答案和评分规则，不允许 AI 重写教师题目。答案由
Assessment module 在接口侧完成校验、评分、证据持久化和 outbox 提交；工作流只消费
`attempt_scored` 结果。评分后由学生主动选择是否将全部或部分错题加入错题本。

```mermaid
flowchart TD
    START([START]) --> LOAD["load_published_homework"]
    LOAD --> CHECK{"作业是否可作答"}
    CHECK -->|否| UNAVAILABLE["homework_unavailable"]
    CHECK -->|是| WAIT["wait_for_homework_attempt\ninterrupt 等待答案"]
    WAIT --> SUBMIT["接口接收并评分\nAssessment module"]
    SUBMIT --> RESUME["attempt_scored\noutbox + ResumeEvent"]
    RESUME --> RESULT["工作流消费评分结果"]
    RESULT --> WRONG{"是否有错题"}
    WRONG -->|否| COMPLETE["complete_homework"]
    WRONG -->|是| DECISION{"学生是否加入错题本"}
    DECISION -->|加入全部或部分| BOOK["wrong_book_graph"]
    DECISION -->|暂不加入| COMPLETE
    BOOK --> COMPLETE
    COMPLETE --> END([END])
    UNAVAILABLE --> END
```

### 5.4 自主习题子图

课程资料、知识点和题型都是配置项，不是 LangGraph 来源分支：

- `material_ids` 可为空。
- `knowledge_point_ids` 可为空。
- 两者至少选择一项，也可以同时选择。
- `question_types` 支持多选，例如单项选择、多项选择、判断、填空、简答和问答。
- 题型、难度和题量直接作为 `exercise_graph` 输入参数。

```mermaid
flowchart TD
    START([START]) --> OPTIONS["load_exercise_options\n加载可选资料和知识点"]
    OPTIONS --> SELECT["select_exercise_context\n选择资料和知识点 option"]
    SELECT --> CONTEXT_VALID{"是否至少选择一项"}
    CONTEXT_VALID -->|否| INPUT_ERROR["exercise_context_attention"]
    CONTEXT_VALID -->|是| BUILD["build_exercise_context\n合并资料 chunks 与知识点"]

    BUILD --> GUIDANCE["exercise_guidance_graph\nAI 给出相关提醒"]
    GUIDANCE --> CONFIG["student_exercise_config\n选择题型、难度和题量 option"]
    CONFIG --> GENERATE["exercise_graph\n生成题目和标准答案"]
    GENERATE --> VALIDATE["validate_generated_exercise"]
    VALIDATE --> VALID_RESULT{"题目校验结果"}
    VALID_RESULT -->|可修复| GENERATE
    VALID_RESULT -->|无法处理| ATTENTION["self_exercise_attention"]
    VALID_RESULT -->|通过| PERSIST["persist_self_exercise"]

    PERSIST --> WAIT["wait_for_self_attempt\ninterrupt 等待学生答题"]
    WAIT --> SUBMIT["接口接收并评分\nAssessment module"]
    SUBMIT --> RESUME["attempt_scored\noutbox + ResumeEvent"]
    RESUME --> RESULT["工作流消费评分结果"]
    RESULT --> WRONG{"是否有错题"}
    WRONG -->|否| COMPLETE["complete_self_exercise"]
    WRONG -->|是| WRONG_LIST["present_wrong_questions"]
    WRONG_LIST --> DECISION{"是否加入错题本"}
    DECISION -->|全部| ADD_ALL["wrong_book_graph\n保存全部错题"]
    DECISION -->|部分| SELECT_WRONG["select_wrong_questions"]
    DECISION -->|否| COMPLETE
    SELECT_WRONG --> ADD_SELECTED["wrong_book_graph\n保存选中错题"]
    ADD_ALL --> COMPLETE
    ADD_SELECTED --> COMPLETE

    COMPLETE --> END([END])
    INPUT_ERROR --> END
    ATTENTION --> END
```

自主习题最小配置状态：

```python
{
    "material_ids": [],
    "knowledge_point_ids": [],
    "question_types": ["single_choice", "short_answer"],
    "difficulty": "medium",
    "question_count": 10,
    "ai_guidance": [],
}
```

### 5.5 错题本边界

错题本由教师作业和自主习题共用。系统不得评分后默认保存全部错题，必须由学生主动选择。
错题记录至少包含：

- 原始题目、题型和题目来源。
- 所属课程和关联知识点。
- 学生答案、标准答案、评分结果和解析。
- 错误次数、首次错误时间和最近错误时间。
- 原作业或自主练习的版本 ID，保证后续可追溯。

## 6. 状态与事件契约

### 6.1 父图公共上下文

```python
class WorkflowContext(TypedDict):
    thread_id: str
    task_id: str
    course_id: str
    actor_id: str
    actor_role: Literal["teacher", "student"]
    mode: str
    status: str
    error_code: str | None
    attention_required: bool
```

### 6.2 能力子图结果

```python
class CapabilityResult(TypedDict):
    status: Literal["completed", "waiting", "failed", "needs_attention"]
    output: dict
    error_code: str | None
    retryable: bool
    attention_required: bool
    fingerprint: str | None
```

### 6.3 恢复事件

所有审批和答题恢复事件至少包含：

```python
class ResumeEvent(TypedDict):
    event_id: str
    thread_id: str
    task_id: str
    version_id: str
    event_type: str
    actor_id: str
    payload: dict
```

恢复前必须验证：

- `thread_id` 与 checkpoint 一致。
- `task_id`、`version_id` 与当前等待版本一致。
- `actor_id` 有权操作当前课程和任务。
- `event_id` 尚未处理，重复事件返回幂等成功。
- 已结束、已取消或旧版本工作流不能被旧事件重新唤醒。

## 7. 分阶段实施方案

### 阶段 0：建立重构基线

目标是先记录当前行为，避免目录迁移时无法判断是否产生回归。

- [ ] 固定教师教案、教师题目、学生复习、教师作业和学生自主习题的输入输出样例。
- [ ] 为当前父图、教师图和学生图补充最小纵向测试。
- [ ] 记录现有 `thread_id`、checkpoint、outbox、审批恢复和答题恢复行为。
- [ ] 建立 Feature Flag，例如 `WORKFLOW_ARCHITECTURE_V2=false`。
- [ ] 保存旧图编译入口和任务类型到图入口的映射表。

完成标准：旧流程测试可重复运行，失败时能明确判断是原有问题还是重构回归。

### 阶段 1：建立契约和 common 基础设施

- [ ] 新建 `workflows/common/contracts/`，定义公共上下文、能力输入输出和恢复事件。
- [ ] 将 runner、runtime 和 jobs 的角色无关逻辑迁入 `workflows/common/`。
- [ ] 为 retrieval、research、approval 和 artifact 建立能力适配器。
- [ ] 子图输入输出禁止传递 SQLAlchemy ORM 对象，只传 ID、标量和 JSON-safe 数据。
- [ ] 为每个可重复节点增加 fingerprint、幂等键或版本检查。
- [ ] 旧路径保留 re-export 适配，暂不删除原文件。

完成标准：现有旧父图仍能通过新 common 层运行，API 和 Worker 调用方式不变。

### 阶段 2：实现教师父图

- [ ] 定义 `TeacherParentState` 和教师模式枚举。
- [ ] 抽取 `lesson_plan_graph.py`、`teacher_quality_graph.py` 和
  `human_intervention_graph.py`。
- [ ] 把搜索条件固定为前端显式 `search_enabled` 和非空 `search_query`。
- [ ] 实现课程 chunks 与网页搜索来源的结构化合并。
- [ ] 实现审批意见、教师最终意见和教案修订版本的关联。
- [ ] 实现图片题目原图直存，确认调用链中不存在 OCR 或视觉模型。
- [ ] 实现文字题目直接保存，以及课程资料驱动的 AI 出题。
- [ ] 教师父图在 Feature Flag 下独立编译和运行。

完成标准：教案和题目两个模式分别通过测试，任一模式结束后不会自动进入另一模式。

### 阶段 3：实现学生父图

- [ ] 定义 `StudentParentState` 和学生模式枚举。
- [ ] 实现复习资料子图及学生审批 `interrupt()`。
- [ ] 实现教师作业读取、接口侧 Assessment module 评分结果消费和可选错题本流程。
- [ ] 实现自主习题资料/知识点 option 校验，保证至少选择一项。
- [ ] 实现 AI 出题提醒以及题型、难度、数量 option。
- [ ] 实现自主习题生成、接口侧 Assessment module 评分结果消费和可选错题本流程。
- [ ] 确认三个学生模式没有隐式前后依赖。

完成标准：三个模式可以分别从学生父图启动、暂停、恢复和结束。

### 阶段 4：切换运行时和任务投递

- [ ] `runtime.py` 根据角色构建教师父图或学生父图。
- [ ] `jobs.py::_runtime_graph()` 根据任务角色选择父图，不再先构建统一父图。
- [ ] API、Celery、SSE 和 outbox 继续使用稳定的任务 ID 和 thread ID。
- [ ] 新旧父图在固定输入下进行影子运行或结果比对。
- [ ] Feature Flag 支持按环境或按任务回退旧父图。

完成标准：开启 V2 后全部新任务走新父图，关闭后可立即回到兼容层，历史等待任务仍可恢复。

### 阶段 5：前端交互与接口契约

- [ ] 教师前端将教案和题目作为独立入口。
- [ ] 搜索按钮明确传递 `search_enabled` 和 `search_query`。
- [ ] 教师图片题目上传界面要求同时填写标准答案。
- [ ] 学生端提供复习资料人工审批及修改意见输入。
- [ ] 自主习题页面将资料、知识点、题型、难度和数量显示为 option 配置。
- [ ] 作业和自主习题评分后提供“全部、部分、不加入错题本”操作。
- [ ] SSE 时间线能够展示当前父图、子图、等待原因和恢复结果。

完成标准：前后端契约测试通过，用户可以理解当前是在等待审批、等待答题还是已经完成。

### 阶段 6：移除兼容层

只有新父图在本地、Docker 和服务器预发布全部通过后才能执行：

- [x] 停止创建旧父图任务，但保留历史等待任务恢复能力。
- [ ] 确认数据库中不存在必须由旧版本代码恢复的活动 checkpoint。
- [x] 删除根级兼容 re-export 和过期适配器；旧父图实现隔离至
  `workflows/legacy/`，待历史活动 checkpoint 清零后再删除。
- [x] 更新生产代码与测试导入路径，并增加依赖边界和退休模块防回归测试。
- [ ] 删除 Feature Flag 前先保留至少一个稳定发布周期。

截至 2026-07-28，数据库仍存在 V1/legacy 的 `running`、`waiting_approval` 和
`needs_attention` 任务，因此只退休根级兼容模块，不删除 `workflows/legacy/`。生产代码中仅
`workflows/jobs.py` 可以装配 legacy runtime；V2 的 `common`、`teacher`、`student` 模块不得
依赖 legacy。

## 8. 测试方案

### 8.1 单元测试

- 父图模式路由和角色权限。
- 搜索启用/禁用条件。
- 图片题目不触发 OCR/视觉 Provider。
- 资料与知识点至少选择一项的校验。
- 题型 option 到生成参数的映射。
- 审批和答题事件的版本、权限和幂等校验。
- 错题全部、部分和不保存三种选择。

### 8.2 子图集成测试

- 教案生成、质量检查、审批、人工修改和制品导出。
- 图片题目、文字题目和资料 AI 出题三条路径。
- 复习资料生成、学生修改、再次审批和最终保存。
- 教师作业读取、答题、接口侧评分结果消费和错题本。
- 自主习题配置、提醒、生成、答题、接口侧评分结果消费和错题本。

### 8.3 恢复与可靠性测试

- Worker 在 `interrupt()` 后重启并继续恢复。
- 重复 outbox 事件不重复生成版本、消费评分结果、审批或错题记录。
- 旧 `version_id` 事件被拒绝。
- 已取消或完成的任务不能再次恢复。
- 新旧父图切换后历史等待任务仍由正确版本处理。

### 8.4 端到端测试

- 教师生成不搜索和主动搜索教案。
- 教师审批不修改和按最终意见修改教案。
- 教师上传图片题目并由学生看到原图。
- 学生审批复习资料。
- 学生完成教师作业并选择部分错题加入错题本。
- 学生选择资料或知识点生成多题型自主习题。

## 9. 建议提交顺序

为了便于人工审查和回滚，建议按以下顺序提交，不把整个重构压入一个 commit：

1. `workflow contracts and common runtime`
2. `teacher parent graph and lesson workflow`
3. `teacher exercise workflow`
4. `student parent graph and review approval`
5. `student homework and scoring workflow`
6. `student self exercise and wrong book workflow`
7. `runtime routing and compatibility adapters`
8. `frontend workflow controls and resume events`
9. `remove legacy workflow compatibility layer`

每个提交都应包含对应测试，并在提交说明中标注是否改变 API、状态契约或 checkpoint 行为。

## 10. 风险与回滚

| 风险 | 处理方式 |
| --- | --- |
| 历史 checkpoint 无法由新状态恢复 | 保留旧图编译器和版本化 runtime，根据任务创建版本选择图 |
| outbox 重复投递造成重复评分或错题 | 使用 `event_id`、`version_id` 和业务幂等键联合校验 |
| 文件移动导致 API/Worker 导入失败 | 旧路径提供兼容 re-export，分阶段更新调用方 |
| 教师图片题目被意外送入视觉模型 | 以测试和 Provider 调用断言锁定“原图直存”行为 |
| 子图状态不断膨胀 | checkpoint 只保存 ID、摘要和必要版本，不保存 ORM 对象或大文件正文 |
| 新旧父图结果差异过大 | Feature Flag、固定输入比对和预发影子验证 |

回滚优先切换 Feature Flag，不回滚数据库中的用户内容。新增字段应先采用向后兼容方式发布，
确认旧代码可以忽略新字段后再切换父图。

## 11. 验收标准

- 教师和学生任务分别由对应父图启动。
- 教案和教师题目不存在强制前后关系。
- 学生三个业务模块不存在强制前后关系。
- 图片题目原图直存，学生端收到原始图片。
- 复习资料必须由学生人工审批后完成。
- 自主习题将资料、知识点和题型作为 option，且资料与知识点至少选择一项。
- 错题本只保存学生主动选择的错误题目。
- 所有中断流程在 Worker 重启和重复事件后仍能正确恢复。
- 每个能力子图有单元测试，每个父图有纵向集成测试。
- 新旧父图可以通过 Feature Flag 切换，迁移期间历史任务不丢失。

## 12. 发布审批顺序

该改造属于跨模块工作流重构，必须遵守项目级流程：

```text
本地开发与测试
  -> 本地初步审批
  -> 基于已审批 commit 构建 Docker 镜像
  -> Docker 环境二次验证与审批
  -> 上传同一镜像到服务器预发布
  -> 服务器最终审批
  -> 正式发布与监控
```

当前首先执行本地阶段。只有用户确认本地源码和测试结果后，才进入 Docker 构建；Docker
验证通过后，才允许上传服务器。每个阶段都需要记录 Git commit、镜像 digest、测试结果、
已知风险和回滚条件。

## 13. 节点级 State 与流转设计

### 13.1 设计原则

子图内部 State 与子图对外 Result 不要求完全相同：

```text
节点流入：读取当前节点需要的 State 字段
节点执行：只执行本节点的单一能力
节点流出：返回本节点产生的 State 增量
子图结束：将内部 State 收敛为对外 Result
```

不使用一个包含所有业务字段的超大通用 State。通用部分只保留必要的运行上下文，业务
节点使用独立的 `BaseModel` State，避免教师、学生和不同能力之间发生上下文污染。

### 13.2 通用最小上下文

通用上下文只承载节点执行所需的最小元数据：

```python
class WorkflowContext(BaseModel):
    thread_id: str
    task_id: str
    course_id: str
    actor_id: str
    actor_role: Literal["teacher", "student"]
    version_id: str | None = None
    event_id: str | None = None
```

该模型不保存教案、复习资料、题目、评分证据等业务正文。业务正文属于对应能力节点的
专用 State 或 Result。

### 13.3 子图内部 State

每个能力子图根据实际节点设计独立 State。例如教案流程可以拆分为：

```python
class IngestionState(BaseModel):
    course_id: UUID
    document_ids: list[UUID]
    document_versions: list[str] = []
    ingestion_fingerprint: str | None = None
    status: Literal["pending", "completed", "failed"] = "pending"
    error_code: str | None = None


class RetrievalState(BaseModel):
    course_id: UUID
    material_version_ids: list[UUID] = []
    knowledge_point_ids: list[UUID] = []
    query: str
    top_k: int = 5
    max_total_chars: int = 12_000
    retrieved_chunks: list[dict] = []
    fingerprint: str | None = None
    status: Literal["pending", "completed", "failed"] = "pending"
    error_code: str | None = None


class LessonPlanState(BaseModel):
    course_id: UUID
    source_chunks: list[dict]
    web_sources: list[dict] = []
    merged_context: list[dict] = []
    topic: str
    learning_objectives: list[str] = []
    lesson_plan: dict | None = None
    version_id: UUID | None = None
    generation_attempt: int = 0
    status: Literal["pending", "completed", "failed"] = "pending"
    error_code: str | None = None


class TeacherQualityState(BaseModel):
    lesson_plan: dict
    version_id: UUID
    score: float | None = None
    issues: list[str] = []
    feedback: list[str] = []
    retry_count: int = 0
    status: Literal["pending", "passed", "retryable", "needs_attention"] = "pending"
    error_code: str | None = None


class ApprovalState(BaseModel):
    version_id: UUID
    content_type: Literal["lesson_plan"]
    ai_decision: Literal["approved", "rejected"] | None = None
    ai_feedback: str | None = None
    status: Literal["pending", "approved", "rejected", "waiting"] = "pending"
    approval_event_id: UUID | None = None


class HumanInterventionState(BaseModel):
    version_id: UUID
    original_lesson_plan: dict
    approval_feedback: str
    teacher_action: Literal["approve_without_change", "request_revision"] | None = None
    final_feedback: str | None = None
    resume_event_id: UUID | None = None
    status: Literal["waiting", "completed", "failed"] = "waiting"


class WordArtifactState(BaseModel):
    version_id: UUID
    lesson_plan: dict
    artifact_id: UUID | None = None
    file_name: str | None = None
    storage_uri: str | None = None
    format: Literal["docx"] = "docx"
    status: Literal["pending", "completed", "failed"] = "pending"
    error_code: str | None = None
```

学生复习资料、教师作业和自主习题也分别定义自己的 State，不复用教师教案 State。例如：

```python
class ReviewMaterialState(BaseModel):
    course_id: UUID
    material_ids: list[UUID] = []
    knowledge_point_ids: list[UUID] = []
    context_chunks: list[dict] = []
    review_material: dict | None = None
    student_feedback: str | None = None
    version_id: UUID | None = None
    status: Literal["pending", "waiting", "completed", "failed"] = "pending"


class TeacherHomeworkState(BaseModel):
    homework_id: UUID
    homework_version_id: UUID
    attempt: dict | None = None
    score: dict | None = None
    wrong_question_ids: list[UUID] = []
    selected_wrong_question_ids: list[UUID] = []
    status: Literal["pending", "waiting", "completed", "failed"] = "pending"


class SelfExerciseState(BaseModel):
    material_ids: list[UUID] = []
    knowledge_point_ids: list[UUID] = []
    question_types: list[str] = []
    difficulty: str = "medium"
    question_count: int = 10
    ai_guidance: list[str] = []
    context_chunks: list[dict] = []
    questions: list[dict] = []
    attempt: dict | None = None
    score: dict | None = None
    selected_wrong_question_ids: list[UUID] = []
    version_id: UUID | None = None
    status: Literal["pending", "waiting", "completed", "failed"] = "pending"
```

### 13.4 节点流入和流出

每个节点只读取和写入自己契约中声明的字段：

| 节点 | 流入字段 | 流出字段 |
| --- | --- | --- |
| `ingestion_graph` | `course_id`、`document_ids` | 资料版本、入库状态、fingerprint |
| `retrieval_graph` | `course_id`、资料版本、`query`、检索限制 | `retrieved_chunks`、来源 ID、fingerprint |
| `research_graph` | `search_enabled`、`search_query`、课程上下文 | 网页来源、搜索状态、搜索 fingerprint |
| `lesson_plan_graph` | 课程 chunks、网页来源、主题 | 结构化教案、`version_id` |
| `teacher_quality_graph` | 教案、`version_id` | 质量分数、问题、重试状态 |
| `approval_graph` | 教案版本、质量结果 | AI 审批结果、审批意见、等待状态 |
| `human_intervention_graph` | 教案、审批意见、版本 ID | 教师动作、最终意见、恢复事件 |
| `revise_lesson` | 原教案、教师最终意见 | 新教案、新版本 ID |
| `word_artifact_graph` | 最终教案、版本 ID | Word 制品 ID、文件地址、完成状态 |

节点应返回 State 增量，而不是重新构造完整 State：

```python
def generate_lesson_plan(state: LessonPlanState) -> dict:
    lesson_plan = build_lesson_plan(
        context=state.merged_context,
        topic=state.topic,
    )
    return {
        "lesson_plan": lesson_plan,
        "status": "completed",
    }
```

### 13.5 内部 State 到对外 Result

```python
class CapabilityResult(BaseModel):
    status: Literal["completed", "waiting", "failed", "needs_attention"]
    output: dict = {}
    error_code: str | None = None
    retryable: bool = False
    attention_required: bool = False
    fingerprint: str | None = None
```

字段收敛关系如下：

```text
generate                 -> output
quality                  -> status、error_code、retryable
approval                 -> status = waiting 或 output
version_id               -> output 或事件关联信息
retry_count              -> 内部重试控制，不直接暴露
processed_event_ids      -> 内部幂等控制，不直接暴露
fingerprint              -> 对外保留，用于幂等和缓存判断
```

```mermaid
flowchart LR
    NODE_STATE["节点独立 BaseModel State"] --> SUBGRAPH["子图内部编排"]
    SUBGRAPH --> REDUCE["reduce_capability_result\n收敛稳定结果"]
    REDUCE --> RESULT["CapabilityResult\n返回父图"]
```

## 14. LangGraph 条件边设计

节点只执行单一能力，教师与学生的业务选择、重试、审批和错题处理都由条件边决定下一节点。
节点内部不得根据角色或业务模式决定跨模块路由。

### 14.1 教师功能路由

```python
def route_teacher_mode(
    state: TeacherParentState,
) -> Literal["lesson_plan", "teacher_exercise"]:
    return state.mode
```

```python
builder.add_conditional_edges(
    "validate_teacher_context",
    route_teacher_mode,
    {
        "lesson_plan": "ingestion_graph",
        "teacher_exercise": "teacher_exercise_graph",
    },
)
```

### 14.2 教师搜索路由

```python
def route_search(
    state: LessonParentState,
) -> Literal["search", "merge_context"]:
    if state.search_enabled and state.search_query.strip():
        return "search"
    return "merge_context"
```

`retrieval_graph` 只执行 RAG 检索，不负责判断是否进行网页搜索。

### 14.3 教案质量路由

```python
def route_quality(
    state: TeacherQualityState,
) -> Literal["generate", "approval", "attention"]:
    if state.status == "passed":
        return "approval"
    if state.status == "retryable" and state.retry_count < 3:
        return "generate"
    return "attention"
```

### 14.4 人工审批路由

```python
def route_human_action(
    state: HumanInterventionState,
) -> Literal["finalize", "revise"]:
    if state.teacher_action == "approve_without_change":
        return "finalize"
    return "revise"
```

### 14.5 学生功能路由

```python
def route_student_mode(
    state: StudentParentState,
) -> Literal["review_material", "teacher_homework", "self_exercise"]:
    return state.mode
```

### 14.6 自主习题配置路由

资料、知识点、题型、难度和题量是配置数据，不为每种题型建立独立工作流分支：

```python
class StudentExerciseConfigState(BaseModel):
    material_ids: list[UUID] = []
    knowledge_point_ids: list[UUID] = []
    question_types: list[str] = []
    difficulty: str = "medium"
    question_count: int = 10
```

只使用一个条件边判断是否至少选择了资料或知识点：

```python
def route_exercise_context(
    state: StudentExerciseConfigState,
) -> Literal["build_context", "input_error"]:
    if state.material_ids or state.knowledge_point_ids:
        return "build_context"
    return "input_error"
```

`exercise_graph` 接收题型配置并统一生成题目，不在节点内部按题型编写独立业务路由。

### 14.7 Word 输出固定边

教案最终输出固定为 Word：

```python
builder.add_edge("finalize_lesson", "word_artifact_graph")
builder.add_edge("word_artifact_graph", END)
```

当前不设置以下格式分流：

```text
finalize -> format_router -> Word / PPT / PDF
```

实际流程固定为：

```text
finalize_lesson
  -> word_artifact_graph
  -> Word 文件
  -> END
```

## 15. 代码实现约束

### 15.1 优先使用 LangGraph 和 LangChain 原生能力

编写程序时，优先使用 LangGraph 和 LangChain 已提供的原生函数、节点、Runnable、工具
封装、Retriever、Document、PromptTemplate、checkpoint 和状态机制。

```text
能调用现有库函数解决的问题，不得从零开始重复实现。
```

- 优先使用 LangGraph 原生的 `StateGraph`、条件边、`interrupt()`、checkpoint 和恢复机制。
- 优先使用 LangChain 原生的 Runnable、Tool、Retriever、Document 和 PromptTemplate。
- 工具调用优先复用项目已有 Provider、Repository、Service 和工具适配器。
- 不重复实现已有库已经解决的重试、Runnable 组合、检索器、工具调用或状态持久化逻辑。
- 只有原生能力无法满足项目契约、权限边界或可靠性要求时，才增加自定义封装。
- 自定义封装必须说明解决的具体问题，不能仅为了改变写法而增加抽象层。

### 15.2 简洁优先

用最少的代码解决问题，拒绝冗余实现：

- 不为一次性需求创建抽象层、复杂架构或额外中间层。
- 不盲目增加“未来可能用到”的扩展性和可配置性。
- 优先采用项目已有的简单实现方式。
- 如果代码可以明显精简，应主动重写优化。
- 不为了形式上的模块化拆分出没有独立职责的文件和类。
- 每个 State、Result、节点和子图都必须有明确职责。

校验标准：以资深工程师视角审查代码；如果实现明显复杂于问题本身，应立即简化。

### 15.3 精准修改

仅修改与当前任务直接相关的代码内容：

- 不顺手优化相邻代码、注释或排版格式。
- 不重构原本可以正常运行的代码模块。
- 严格匹配项目现有代码风格，保留原有编码习惯。
- 因本次修改产生的无效导入和废弃变量可以直接删除。
- 不扩大修改范围，不借当前任务处理无关问题。
- 发现项目中原有的死代码、冗余内容或潜在问题时，只做文字提醒，不擅自删除。
- 如果确实需要扩大修改范围，必须在改动说明中明确说明原因。

## 16. 最终约束清单

```text
1. 教案最终只生成 Word。
2. 不在教案流程中设置 PPT 或多格式输出路由。
3. 每个节点优先使用独立 BaseModel State。
4. 节点之间通过明确字段传递，不共享一个超大 State。
5. 内部 State 可以包含 generate、quality、approval、version_id、retry_count、
   processed_event_ids 等执行细节。
6. 对外 Result 只暴露稳定结果，不暴露内部执行过程。
7. 教师和学生的业务选择使用 LangGraph conditional_edges。
8. 节点内部不判断教师/学生模式，也不负责跨模块路由。
9. 题型、难度、题量属于配置参数，不为每种题型建立独立工作流分支。
10. 每个 interrupt 恢复都必须绑定 thread_id、task_id、version_id 和 event_id。
11. 编写程序时优先使用 LangGraph、LangChain 及项目已有库函数，能复用时不得从零实现。
12. 简洁优先，用最少代码解决问题，拒绝无实际职责的冗余抽象和过度扩展性。
13. 精准修改，只修改当前任务直接相关内容，不擅自清理原有死代码或重构正常模块。
```

## 17. 约束优先级

当多个原则同时适用时，按以下顺序判断：

```text
任务正确性
  -> 现有项目兼容性
  -> 简洁实现
  -> 原生库复用
  -> 精准修改
  -> 未来扩展性
```

当前任务不需要的扩展性，不应优先于简单、准确和可维护的实现。
