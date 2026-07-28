# LangGraph 工作流架构改造调查报告

## 1. 调查结论

调查日期：2026-07-28。

本次已按照《LangGraph工作流架构改进方案》要求，将工作流实现重构到
`workflows/common`、`workflows/teacher`、`workflows/student` 三个边界内，并完成以下整改：

- 27 个要求的目标模块全部存在，核心实现位于目标目录，不再以旧顶层模块作为实现源。
- 依赖方向满足 `teacher -> common <- student`。
- `common` 不导入教师或学生模块，教师与学生模块之间不存在交叉导入。
- 根级工作流兼容 re-export 和 `knowledge/ingestion_graph.py` 已退休。
- V1 实现集中隔离在 `workflows/legacy/`，仅供历史任务恢复。
- Worker 的角色父图装配使用 `WorkflowRuntime` 注入，公共 delivery/outbox 逻辑位于
  `common/jobs.py`。
- 新任务按 `workflow_architecture_version=2` 选择教师或学生父图，旧任务继续使用旧图兼容路径。
- 前端五类新任务入口、任务类型和输入字段与后端 `TaskCreateRequest` 一致。
- 教师图片题目、文字题目、课程资料三种来源已增加对应的前后端必填约束。

源码结构、静态检查、工作流单元测试、摄取测试和关键 interrupt 恢复路径已完成本地验证。
PostgreSQL checkpoint 恢复测试有 4 项通过、1 项既有基线失败：教师拒绝后实际进入
`needs_attention`，旧断言仍期望 `waiting_approval`。按用户要求未执行 Docker 验收。

## 2. 目标目录验收

### 2.1 common

| 文件 | 状态 | 实际职责 |
| --- | --- | --- |
| `common/capabilities/ingestion_graph.py` | 完成 | 解析、切分、向量化、重试和持久化 |
| `common/capabilities/retrieval_graph.py` | 完成 | `RetrievalState`、依赖注入、课程范围检索和结果指纹 |
| `common/capabilities/understanding_graph.py` | 完成 | 课程结构理解、缺口判断和搜索需求判断 |
| `common/capabilities/research_graph.py` | 完成 | 有界联网搜索、来源标准化和失败重试 |
| `common/capabilities/approval_graph.py` | 完成 | `interrupt()` 审批、事件匹配和幂等消费 |
| `common/capabilities/artifact_graph.py` | 完成 | 审批后 DOCX 制品导出边界 |
| `common/contracts/context.py` | 完成 | 父图上下文和不可变调用快照 |
| `common/contracts/capability.py` | 完成 | 能力子图统一结果契约 |
| `common/contracts/events.py` | 完成 | 通用恢复事件及共享审批事件契约 |
| `common/runtime.py` | 完成 | 教师、学生父图工厂依赖注入和角色选择 |
| `common/runner.py` | 完成 | invoke、resume、checkpoint 和 PostgreSQL saver 生命周期 |
| `common/jobs.py` | 完成 | 角色无关 delivery 调用和 outbox 批量发布适配 |

### 2.2 teacher

| 文件 | 状态 | 状态类/主要步骤 |
| --- | --- | --- |
| `teacher_parent_graph.py` | 完成 | `TeacherParentState`；校验角色 -> 按模式路由 -> 汇总结果 |
| `teacher_state.py` | 完成 | 教师父图 JSON-safe TypedDict 状态 |
| `lesson_plan_graph.py` | 完成 | `LessonPlanState`；理解 -> 可选搜索 -> 教案生成流程 |
| `teacher_quality_graph.py` | 完成 | `TeacherQualityState`；质量检查 -> 通过/重试/人工关注 |
| `human_intervention_graph.py` | 完成 | `HumanInterventionState`；教师确认、最终意见和事件幂等 |
| `word_artifact_graph.py` | 完成 | `WordArtifactState`；只允许 DOCX 导出 |
| `exercise_graph.py` | 完成 | `TeacherExerciseState`；图片直存、文字直存、资料 AI 生成三路 |

教师父图只接受：

- `teacher_prep`、`lesson_plan` -> `lesson_plan`
- `teacher_exercise` -> `teacher_exercise`

任务输入中的开放 `mode` 不能覆盖 `task_type`，避免跨流程路由。

### 2.3 student

| 文件 | 状态 | 状态类/主要步骤 |
| --- | --- | --- |
| `student_parent_graph.py` | 完成 | `StudentParentState`；校验角色 -> 三模式独立路由 -> 汇总结果 |
| `student_state.py` | 完成 | 学生父图 JSON-safe TypedDict 状态 |
| `review_content_graph.py` | 完成 | `ReviewMaterialState`；生成、校验、审批、修改/取消/完成 |
| `teacher_homework_graph.py` | 完成 | `TeacherHomeworkState`；读取作业、等待答题、评分、错题选择 |
| `self_exercise_graph.py` | 完成 | `SelfExerciseConfig/State`；配置、生成、答题、评分、错题选择 |
| `exercise_guidance_graph.py` | 完成 | `ExerciseGuidanceState`；缺少配置时给出明确建议 |
| `scoring_graph.py` | 完成 | `ScoringState`；答案评分、错误题目和证据整理 |
| `wrong_book_graph.py` | 完成 | `WrongBookState`；全部、部分、不保存三种用户选择 |

学生父图只接受：

- `student_review`、`review_material` -> `review_material`
- `teacher_homework` -> `teacher_homework`
- `self_exercise` -> `self_exercise`

三个模块是父图中的平行路由，不存在强制前后关系。

## 3. 状态与恢复契约

公共 `WorkflowContext` 已包含：

- `thread_id`
- `task_id`
- `course_id`
- `actor_id`
- `actor_role`
- `mode`
- `status`
- `version_id`
- `event_id`
- `error_code`
- `attention_required`

公共 `ResumeEvent` 已包含：

- `event_id`
- `thread_id`
- `task_id`
- `version_id`
- `event_type`
- `actor_id`
- `payload`

审批、复习审批、教师确认、作业答题、自主习题答题和错题选择均校验任务、线程、版本、操作者
和已处理事件 ID。V1 学生/教师流程及其审批 envelope 集中在 `workflows/legacy/`，不会形成
V2 教师、学生或 common 模块之间的反向依赖。

## 4. 运行时和兼容层

生产 Worker 装配路径为：

```text
workflows/jobs.py
  -> common/runtime.py
  -> common/runner.py
  -> teacher/teacher_parent_graph.py 或 student/student_parent_graph.py
```

`common/jobs.py` 提供角色无关的：

- `WorkflowDeliveryRunner`
- `run_workflow_delivery`
- `publish_outbox_batch`

根级 `runner`、能力图、父图、教师/学生旧图与状态、生成器，以及
`knowledge/ingestion_graph.py` 等兼容模块均已删除。调用方已迁移到 canonical 接口。

数据库仍存在需要 V1 恢复语义的活动任务，因此旧实现没有直接删除，而是隔离到
`workflows/legacy/`。生产代码中只有 `workflows/jobs.py` 可以导入该包并装配历史 runtime；
`common`、`teacher`、`student` 三个 V2 包均禁止依赖 legacy。架构测试会同时检查上述依赖边界
以及退休模块不可导入。

## 5. 前后端接口与参数一致性

| 任务类型 | 前端发送字段 | 后端约束 | 结果 |
| --- | --- | --- | --- |
| `lesson_plan` | `topic`、`source_sections`、`search_enabled`、`search_query` | 搜索开启时必须有查询 | 一致 |
| `teacher_exercise/image` | `source_type`、`image_uri`、`image_name`、`image_mime_type`、`teacher_answer` | 必须有原图和教师答案 | 一致 |
| `teacher_exercise/text` | `source_type`、`question_text`、`teacher_answer` | 必须有题干和教师答案 | 一致 |
| `teacher_exercise/course_material` | `source_type`、`material_ids` | 至少选择一份课程资料 | 一致 |
| `review_material` | `learning_goal`、`material_ids`、`knowledge_point_ids`、`source_sections` | 资料、知识点或参考内容至少一项 | 一致 |
| `teacher_homework` | `homework_id` | 必填 | 一致 |
| `self_exercise` | `material_ids`、`knowledge_point_ids`、`question_types`、`difficulty`、`question_count` | 资料/知识点至少一项，题型必填，题量 1-100 | 一致 |

前端教师题目表单已按来源动态显示字段：

- 文字：显示题干和标准答案。
- 图片：显示原图上传和标准答案，原图必填。
- 课程资料：显示资料 ID，不显示人工标准答案。

七组前端请求样例已使用后端 `TaskCreateRequest` 本地验证通过。

## 6. 自动化结构防回归

新增 `tests/unit/workflows/test_architecture_layout.py`，持续检查：

1. 27 个目标模块均可导入。
2. common 不依赖 teacher/student。
3. teacher/student 不互相导入。
4. 已退休的根级兼容模块不可再导入。
5. V2 包不依赖 legacy，且仅 `jobs.py` 可以在 legacy 包外装配 V1。
6. 公共 delivery 和 outbox 适配保持角色无关。

## 7. 本地验证结果

### 7.1 已通过

- 后端核心架构与工作流单元测试：81 项通过。
- 摄取单元/集成测试：16 项通过。
- Ruff：目标工作流、任务输入契约和迁移测试通过。
- mypy：47 个目标及任务接口源文件严格检查通过。
- 目标目录检查：27/27 文件存在。
- 依赖边界扫描：0 个违规导入。
- 旧路径退休断言和 legacy 依赖边界：全部通过。
- 前后端请求样例：7/7 通过后端契约验证。
- 前端 TypeScript typecheck：通过。
- 前端生产构建：通过。
- 前端关键 Vitest：3 个测试文件、26 项测试通过。

### 7.2 未通过或未执行

- PostgreSQL checkpoint 恢复：5 项中 4 项通过；教师拒绝恢复用例存在既有状态断言差异，
  实际 `needs_attention`，期望 `waiting_approval`。
- Docker 与服务器预发布验收：未执行。

## 8. 最终判定

```text
是否完成指定目录格式重构：是
核心实现是否位于 common/teacher/student：是
依赖方向是否满足 teacher -> common <- student：是
根级兼容 re-export 是否已退休：是
V1 实现是否隔离且仍可用于历史恢复：是
教师与学生父图是否独立启动和路由：是
要求的状态类和能力图是否具备实现：是
前端任务类型与传入参数是否与后端一致：是
本地无需数据库的源码验收是否通过：是
数据库恢复集成验收是否完成：部分完成，5 项中 1 项既有基线失败
Docker 验收是否执行：否，按用户要求跳过
```

综合结论：根级兼容模块已经退休，V1 实现已收敛到单一 legacy 边界，历史任务恢复入口仍保留。
由于数据库仍有活动 legacy 任务，当前不能删除 `workflows/legacy/` 或恢复 Feature Flag；同时在
教师拒绝 checkpoint 用例闭合前，不应把“所有恢复可靠性场景”标记为最终验收完成。
