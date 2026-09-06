# 当前 LangGraph 工作流（V2）

本文以当前生产装配代码为准。图不是手工临摹，而是对编译后的 LangGraph 调用
`get_graph(xray=True).draw_mermaid()` 和 `draw_mermaid_png()` 生成。

## 1. 运行入口与架构选择

新任务在创建时写入 `workflow_architecture_version = 2`，默认配置也启用
`workflow_architecture_v2`。生产运行时同时编译教师图、学生图和 legacy 图：

1. API 创建任务并写入 Task Dispatch Outbox。
2. Celery 消费 outbox，调用 `run_delivery`。
3. `PostgresWorkflowRunner` 按任务保存的架构版本和用户角色选择图。
4. 首次执行使用 `graph.ainvoke(state, {"configurable": {"thread_id": ...}})`。
5. 人工输入恢复时，使用同一个 `thread_id` 调用
   `graph.ainvoke(Command(resume=payload), ...)`。
6. `AsyncPostgresSaver` 保存 checkpoint；前端 SSE 来自任务进度事件，不是
   LangGraph `stream/astream`。

因此，当前主路径是两个按角色隔离的父图：

```mermaid
flowchart TD
    A[创建任务] --> B[Celery run_delivery]
    B --> C{workflow_architecture_version}
    C -->|2 + teacher| T[教师 V2 父图]
    C -->|2 + student| S[学生 V2 父图]
    C -->|旧任务或 V2 开关关闭| L[Legacy 父图]
    T --> P[(PostgreSQL Checkpoint)]
    S --> P
    L --> P
    P -->|Command resume| T
    P -->|Command resume| S
    P -->|Command resume| L
```

## 2. 教师 V2 图

![教师 V2 LangGraph](./diagrams/current_teacher_v2_langgraph.png)

父图先执行 `validate_teacher_context`，再按 `task_type` 选择且只选择一个能力：

- `teacher_prep`、`lesson_plan` → `lesson_plan`
- `teacher_exercise` → `teacher_exercise`

`lesson_plan` 会加载指定课程资料，执行理解，然后根据
`search_enabled && search_query.strip()` 决定是否先研究。内部备课图执行
`generate → quality`；质量不通过可重试或进入 `needs_attention`，通过后
`persist → approval`；审批可以通过、要求修改后重生成，或进入人工关注。

`teacher_exercise` 按题目来源分三路：图片题直接保存、文本题直接保存、课程资料题
先检索资料再由题目生成器生成并保存。三路都会返回同一个父图的 `final_output`。

原始 Mermaid：[current_teacher_v2_langgraph.mmd](./diagrams/current_teacher_v2_langgraph.mmd)

## 3. 学生 V2 图

![学生 V2 LangGraph](./diagrams/current_student_v2_langgraph.png)

父图先执行 `validate_student_context`，再按 `task_type` 选择能力：

- `student_review`、`review_material` → `review_material`
- `teacher_homework` → `teacher_homework`
- `self_exercise` → `self_exercise`

三条能力路径分别为：

- 复习资料：理解 → 可选研究 → 生成 → 校验 → 保存版本 → 等待审批；审批可完成、
  取消，或修改后回到生成节点。
- 教师作业：加载已发布作业 → 等待已评分作答；无错题直接完成，有错题则等待学生
  选择后写入错题本；作业不存在时进入 `homework_unavailable`。
- 自主练习：构建课程上下文 → 生成并保存题目 → 等待已评分作答；无错题直接完成，
  有错题则等待选择并写入错题本。

`await_review_approval`、`wait_for_homework_attempt`、`wait_for_attempt` 和错题选择节点
使用 LangGraph `interrupt()`。恢复事件经过 thread、task、version、actor 和 event id
校验后才会继续执行。

原始 Mermaid：[current_student_v2_langgraph.mmd](./diagrams/current_student_v2_langgraph.mmd)

## 4. 文档入库图

文档入库是独立执行的 LangGraph，不经过教师/学生父图：

![文档入库 LangGraph](./diagrams/current_ingestion_langgraph.png)

主路径是 `processing → parse → chunk → embed → persist`。任意阶段出现
`error_summary` 都进入统一的 `failed` 节点；如果 `processing` 判断同一指纹已经完成，
则通过 `done` 分支幂等结束。

原始 Mermaid：[current_ingestion_langgraph.mmd](./diagrams/current_ingestion_langgraph.mmd)

## 5. 当前实现的关键边界

- 生产执行统一使用 `ainvoke`，没有直接使用 LangGraph 的流式执行 API。
- 恢复只使用 `Command(resume=...)`；当前没有 `Command(goto=...)` 或 `Send` 动态分发。
- `understanding_graph`、`research_graph` 在 V2 生产装配中目前注入为
  `RunnableLambda`，所以在展开图中表现为单节点；仓库虽有更完整的 capability graph，
  但当前角色父图没有装配它们。
- legacy 图仍保留，用于旧任务 checkpoint 的兼容恢复；新建任务走 V2。
