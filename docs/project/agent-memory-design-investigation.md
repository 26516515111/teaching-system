# Agent Memory 设计调查报告

> 调查日期：2026-08-08；范围：当前仓库的源码、配置、测试和仓库内文档（不使用联网或二手资料）。
>
> 基线：`HEAD` 为 `e5a2d24bbb52e71024e85f2691ed2ebf8ecbd749`。调查开始时工作树已包含大量与本报告无关的已修改及未跟踪文件；本报告不修改它们。仓库将同类调查报告放在 `docs/project/`，故遵循该约定。

## 执行摘要

本项目中的“Agent memory”应准确称为**任务级、可恢复的 LangGraph 工作流状态（checkpoint）**，而不是面向用户的聊天记忆或跨会话知识记忆。每个 `Task` 创建唯一的 `thread_id` 与 JSON 输入快照；工作流在 `interrupt()` 处由 LangGraph checkpoint 暂停，恢复时以同一 `thread_id` 和经服务端持久化的事件信封继续执行。[`tasks/service.py:204-258`](../../backend/src/teaching_learning/tasks/service.py#L204) [`workflows/common/runner.py:73-94`](../../backend/src/teaching_learning/workflows/common/runner.py#L73)

生产 checkpoint 后端是依赖提供的 `AsyncPostgresSaver`；项目负责选择连接、编译角色图、传递 `thread_id`、封装事件与业务一致性，并不实现 checkpoint 序列化/表结构本身。[`workflows/common/runner.py:9-10`](../../backend/src/teaching_learning/workflows/common/runner.py#L9) [`workflows/common/runner.py:141-219`](../../backend/src/teaching_learning/workflows/common/runner.py#L141) [`pyproject.toml:16-18`](../../backend/pyproject.toml#L16)

仓库**未发现** `BaseMemory`、`MemorySaver`、LangChain memory、通用 LangGraph Store、对话历史或跨任务/跨用户自动检索的实现。因此不存在项目定义的“短期/长期 Agent memory”分层：可把 checkpoint 视作任务运行期间的短期状态；`Task`、`ContentVersion`、作答、错题本等 PostgreSQL 业务记录可长期保留，但它们是受领域和权限约束的业务数据，并非自动注入 Agent 上下文的长期记忆。[`assessments/models.py:45-140`](../../backend/src/teaching_learning/assessments/models.py#L45) [`approvals/models.py:44-90`](../../backend/src/teaching_learning/approvals/models.py#L44)

## 范围与方法

检查了工作流运行时/状态/能力图、任务与审批/评分服务、Celery/outbox、ORM 与迁移、Compose 配置、依赖声明，以及 checkpoint、角色图和任务 API 测试。检索关键词包括 `memory`、`checkpoint`、`thread_id`、`interrupt`、`resume`、`outbox` 和 `processed_event_ids`；结论只在有路径与行号证据时作出。未读取第三方包源码，因此第三方 checkpoint 的内部 schema、保留策略和事务语义标为待验证。

## 概念边界与架构概览

### 项目职责与框架职责

| 层次 | 项目自有设计 | LangGraph/LangChain 等依赖职责 |
| --- | --- | --- |
| 任务身份与作用域 | `Task.id`、唯一 `Task.thread_id`、所有者/角色/课程、输入快照和公开状态。 | 无。|
| 状态模型 | `TypedDict`/Pydantic 状态的字段、角色路由、恢复事件匹配、版本和去重 ID。 | 无。|
| 图控制 | 项目声明节点/边和 `interrupt` 等待载荷。 | `StateGraph` 编译、`ainvoke`、`Command(resume=...)` 的执行及 checkpoint 写入/读取。|
| 持久化 checkpoint | 项目由数据库 URL 打开 saver，并在每个 runner 生命周期内调用 `setup()`。 | `langgraph-checkpoint-postgres` 的 `AsyncPostgresSaver` 实现、序列化和实际 checkpoint 存储。|
| 业务长期数据 | PostgreSQL 中的任务、内容版本、审批、作答、错题和 outbox。 | 无。|

角色父图将允许的 `task_type` 映射到唯一能力图，且在最终输出阶段只投影白名单字段，避免将整个图状态作为 API 结果暴露。[`workflows/common/role_parent.py:25-91`](../../backend/src/teaching_learning/workflows/common/role_parent.py#L25) 教师和学生可用的模式分别由声明表限定。[`workflows/teacher/teacher_parent_graph.py:19-41`](../../backend/src/teaching_learning/workflows/teacher/teacher_parent_graph.py#L19) [`workflows/student/student_parent_graph.py:20-42`](../../backend/src/teaching_learning/workflows/student/student_parent_graph.py#L20)

```mermaid
flowchart LR
  API[Task API] --> T[(Task: thread_id + input_snapshot)]
  T --> O[(transactional outbox)] --> C[Celery worker]
  C --> R[PostgresWorkflowRunner]
  R --> P[AsyncPostgresSaver\n第三方 checkpoint]
  R --> G[角色 StateGraph]
  G -->|interrupt| P
  U[审批/答题/错题选择] --> E[(业务记录 + resume outbox)]
  E --> C
  C -->|同一 thread_id + Command resume| R
  R --> P
```

## 核心组件

| 组件 | 数据/职责 | 关键证据 |
| --- | --- | --- |
| `Task` | 任务所有权、状态、唯一 `thread_id`、JSON `input_snapshot`、当前版本与软删除元数据。 | [`assessments/models.py:45-125`](../../backend/src/teaching_learning/assessments/models.py#L45) |
| `create_task` | 生成 `task-{UUID}`，将身份、任务类型、版本 2 写入快照，并同事务插入派发 outbox 和首条进度。 | [`tasks/service.py:204-258`](../../backend/src/teaching_learning/tasks/service.py#L204) |
| `WorkflowRunner` | 规范化/拒绝空 `thread_id`；首次 `ainvoke` 与恢复 `Command(resume=...)` 使用同一配置。 | [`workflows/common/runner.py:23-30`](../../backend/src/teaching_learning/workflows/common/runner.py#L23) [`workflows/common/runner.py:67-94`](../../backend/src/teaching_learning/workflows/common/runner.py#L67) |
| `PostgresWorkflowRunner` | 生命周期内创建 `AsyncPostgresSaver`、执行 `setup`、用该 saver 编译图、退出时关闭连接；按架构版本/角色选择图。 | [`workflows/common/runner.py:141-188`](../../backend/src/teaching_learning/workflows/common/runner.py#L141) |
| V2 父状态 | 教师/学生状态均保存任务/线程/版本/内容、路由和 `processed_event_ids` 等 checkpoint-safe 字段。 | [`workflows/teacher/teacher_state.py:13-69`](../../backend/src/teaching_learning/workflows/teacher/teacher_state.py#L13) [`workflows/student/student_state.py:13-68`](../../backend/src/teaching_learning/workflows/student/student_state.py#L13) |
| 恢复信封 | `ResumeEvent` 强制事件、线程、任务、版本、操作者和事件类型完全匹配且不得重复。 | [`workflows/common/contracts/events.py:48-80`](../../backend/src/teaching_learning/workflows/common/contracts/events.py#L48) |
| 业务可靠投递 | dispatch/resume outbox、delivery 与进度事件模型提供唯一约束和可重放记录。 | [`tasks/models.py:25-174`](../../backend/src/teaching_learning/tasks/models.py#L25) |

## 端到端数据流

### 写入路径：首次运行至 checkpoint

1. API 仅做认证/CSRF 边界检查并创建任务；服务生成稳定 `thread_id`、带 `workflow_architecture_version=2` 的输入快照、`TaskDispatchOutbox` 和 `queued` 进度，随后一次提交。[`tasks/router.py:97-125`](../../backend/src/teaching_learning/tasks/router.py#L97) [`tasks/service.py:213-257`](../../backend/src/teaching_learning/tasks/service.py#L213)
2. outbox 扫描以 `FOR UPDATE SKIP LOCKED` 领取待派发项，并把固定 `delivery_id` 发给 Celery；超时仍为 `queued` 的任务可重新投递同一 delivery。[`workflows/outbox_jobs.py:64-100`](../../backend/src/teaching_learning/workflows/outbox_jobs.py#L64) [`workflows/outbox_jobs.py:103-136`](../../backend/src/teaching_learning/workflows/outbox_jobs.py#L103)
3. Celery 使用 late acknowledgement、worker 丢失拒绝和预取 1；worker 打开 PostgreSQL saver 后调用 `run_delivery`。[`celery_app.py:17-31`](../../backend/src/teaching_learning/celery_app.py#L17) [`celery_app.py:35-50`](../../backend/src/teaching_learning/celery_app.py#L35)
4. `run_delivery` 以任务 advisory lock 串行化，保存 `TaskDelivery` 后通过 `WorkflowRunner.invoke` 将认证资料和任务快照传入图；runner 使用 `thread_config(thread_id)` 执行。[`workflows/jobs.py:295-359`](../../backend/src/teaching_learning/workflows/jobs.py#L295) [`workflows/jobs.py:414-420`](../../backend/src/teaching_learning/workflows/jobs.py#L414)
5. 能力图例如审批节点调用 LangGraph `interrupt()`，将 `kind`、线程、任务和版本放入等待载荷；此处的状态保存由已编译图上的 checkpointer 完成，项目随后把中断表面化为 `waiting_approval`/`waiting_answer`。[`workflows/common/capabilities/approval_graph.py:32-63`](../../backend/src/teaching_learning/workflows/common/capabilities/approval_graph.py#L32) [`workflows/common/runner.py:97-138`](../../backend/src/teaching_learning/workflows/common/runner.py#L97)

### 读取/恢复路径：审批事件（已追踪）

1. 审批服务以 task advisory transaction lock 验证当前所有者、当前版本和 `waiting_approval` 状态；写入审批、审计、待发 resume outbox 与 `queued` 进度后一次提交。[`approvals/service.py:253-355`](../../backend/src/teaching_learning/approvals/service.py#L253)
2. resume outbox 记录任务、内容版本、唯一事件键和受限大小的 JSON 载荷；发布器锁定 pending 行后生成 `ResumeEnvelope` 并送入 Celery。[`approvals/models.py:198-232`](../../backend/src/teaching_learning/approvals/models.py#L198) [`workflows/outbox_jobs.py:139-167`](../../backend/src/teaching_learning/workflows/outbox_jobs.py#L139)
3. worker 从 `Task.thread_id` 重建 V2 `ResumeEvent`（包含服务器取得的 `actor_id`），以相同 `thread_id` 调用 runner 的 `Command(resume=...)`；不直接把前端请求当作 checkpoint 恢复内容。[`tasks/events.py:46-68`](../../backend/src/teaching_learning/tasks/events.py#L46) [`workflows/jobs.py:421-465`](../../backend/src/teaching_learning/workflows/jobs.py#L421) [`celery_app.py:58-76`](../../backend/src/teaching_learning/celery_app.py#L58)
4. 图内 `ResumeEvent.matches()` 再比较线程、任务、版本、操作者、类型和已消费事件 ID；成功后追加 `processed_event_ids`。[`workflows/common/capabilities/approval_graph.py:42-63`](../../backend/src/teaching_learning/workflows/common/capabilities/approval_graph.py#L42)

答题恢复沿同一模型：评分、答案、薄弱项与 `AttemptResumeOutbox` 在一个事务中保存；发布时仅由服务端答案表计算错题 ID，图只接受匹配的 `attempt_scored` 事件。[`assessments/service.py:189-310`](../../backend/src/teaching_learning/assessments/service.py#L189) [`workflows/outbox_jobs.py:170-222`](../../backend/src/teaching_learning/workflows/outbox_jobs.py#L170) [`workflows/student/teacher_homework_graph.py:51-89`](../../backend/src/teaching_learning/workflows/student/teacher_homework_graph.py#L51)

## 存储、生命周期与作用域

### 作用域与状态

- checkpoint 作用域是单一 `thread_id`，而 `Task.thread_id` 是唯一列；新任务统一按 `task-{UUID}` 创建，因此设计上是一任务一线程，而非用户全局会话。[`assessments/models.py:110-118`](../../backend/src/teaching_learning/assessments/models.py#L110) [`tasks/service.py:222-244`](../../backend/src/teaching_learning/tasks/service.py#L222)
- checkpoint 内状态是 JSON-safe 的身份/任务快照、模式、输入/检索结果、版本、等待原因、结果及事件去重表，而非 ORM 对象。父状态的具体字段见前述教师/学生 state 定义；`snapshot_invocation` 还深复制并以 `JsonValue` 验证调用输入。[`workflows/common/runner.py:33-64`](../../backend/src/teaching_learning/workflows/common/runner.py#L33)
- `ContentVersion` 是独立的不可变业务快照，按 `(task_id, version_number)` 唯一并可指向同任务父版本；它不等同于框架 checkpoint。[`approvals/models.py:44-86`](../../backend/src/teaching_learning/approvals/models.py#L44)

### 生命周期

- 生产 runner 每次 `async with` 打开 saver、`setup()` 后编译图，并在退出时释放连接；持久化恢复跨 runner 连接依赖同一 PostgreSQL 数据库和同一 `thread_id`，而不是 Python 进程内对象。[`workflows/common/runner.py:158-176`](../../backend/src/teaching_learning/workflows/common/runner.py#L158)
- 单元/局部集成测试使用 `InMemorySaver`，只验证同一测试进程中新的图实例可恢复，不能证明重启后持久化。[`tests/integration/test_student_interrupt_resume.py:13-36`](../../backend/tests/integration/test_student_interrupt_resume.py#L13)
- 任务删除是软删除，只允许特定教师终态/草稿任务；worker 对已软删除任务返回 `deleted`，以确认滞留消息。未发现项目代码删除 LangGraph checkpoint 的调用，也未发现 TTL、归档或按用户擦除 checkpoint 的策略。[`tasks/service.py:604-655`](../../backend/src/teaching_learning/tasks/service.py#L604) [`workflows/jobs.py:328-337`](../../backend/src/teaching_learning/workflows/jobs.py#L328)
- Compose 将 PostgreSQL 和 Redis 分别挂载命名卷，符合 checkpoint/业务库与队列的持久化部署基础；但 checkpoint 数据表名、迁移和清理策略属于第三方 saver，仓库未定义。[`docker-compose.yml:2-29`](../../docker-compose.yml#L2)

## 配置入口

配置没有单独的 `MEMORY_*` 或 checkpoint 保留期参数。`database_url` 和 `redis_url` 是必填设置；`PostgresWorkflowRunner` 将 SQLAlchemy 风格 URL 转为 saver 所需的 `postgresql://` URL。架构版本在新任务快照中固定为 2，运行时仍保留 legacy factory 以选择历史图。[`config.py:20-34`](../../backend/src/teaching_learning/config.py#L20) [`workflows/jobs.py:267-271`](../../backend/src/teaching_learning/workflows/jobs.py#L267) [`workflows/common/runtime.py:22-29`](../../backend/src/teaching_learning/workflows/common/runtime.py#L22)

依赖明确声明 `langgraph` 和 `langgraph-checkpoint-postgres`，但版本范围为而非锁死版本（完整解析版本应以 `uv.lock` 为准）。[`pyproject.toml:10-31`](../../backend/pyproject.toml#L10)

## 一致性、并发与安全

| 关注点 | 已有措施 | 证据 |
| --- | --- | --- |
| 同一任务并发 | `run_delivery` 以 PostgreSQL advisory lock 串行化；进度事件也以 task advisory transaction lock 分配递增 ID。 | [`workflows/jobs.py:305-327`](../../backend/src/teaching_learning/workflows/jobs.py#L305) [`tasks/events.py:144-173`](../../backend/src/teaching_learning/tasks/events.py#L144) |
| 消息重投/重复恢复 | `TaskDelivery.resume_event_id` 唯一，已完成 delivery 直接返回旧结果；状态内还有 `processed_event_ids`。 | [`tasks/models.py:126-150`](../../backend/src/teaching_learning/tasks/models.py#L126) [`workflows/jobs.py:320-327`](../../backend/src/teaching_learning/workflows/jobs.py#L320) |
| outbox 多 worker | 待发扫描使用 `FOR UPDATE SKIP LOCKED`；固定 delivery ID 支撑重放。 | [`workflows/outbox_jobs.py:103-136`](../../backend/src/teaching_learning/workflows/outbox_jobs.py#L103) |
| 恢复授权/绑定 | 角色父图验证认证角色与任务类型；resume 事件必须绑定线程、任务、版本、actor 和类型。 | [`workflows/common/contracts/context.py:39-67`](../../backend/src/teaching_learning/workflows/common/contracts/context.py#L39) [`workflows/common/contracts/events.py:61-80`](../../backend/src/teaching_learning/workflows/common/contracts/events.py#L61) |
| 前端暴露面 | task detail 只用业务读模型拼装结果，注释明确不暴露 LangGraph 内部状态；父图终态也做字段白名单投影。 | [`tasks/service.py:438-483`](../../backend/src/teaching_learning/tasks/service.py#L438) [`workflows/common/role_parent.py:62-69`](../../backend/src/teaching_learning/workflows/common/role_parent.py#L62) |
| 用户动作完整性 | 审批与答题分别以事务写业务结果和 resume outbox；审批/错题选择具幂等键与请求哈希。 | [`approvals/service.py:263-352`](../../backend/src/teaching_learning/approvals/service.py#L263) [`tasks/service.py:668-738`](../../backend/src/teaching_learning/tasks/service.py#L668) |

## 测试证据

| 覆盖 | 证据与结论 |
| --- | --- |
| 进程内 checkpoint 恢复 | 学生答题与教师审批测试以同一 `InMemorySaver`、新图实例、同一 thread 配置恢复，并断言状态/版本不重复。[`tests/integration/test_student_interrupt_resume.py:13-36`](../../backend/tests/integration/test_student_interrupt_resume.py#L13) [`tests/integration/test_teacher_interrupt_resume.py:14-40`](../../backend/tests/integration/test_teacher_interrupt_resume.py#L14) |
| PostgreSQL 跨连接恢复 | 测试跨三个 `PostgresWorkflowRunner` 实例恢复学生，覆盖重复恢复；另覆盖教师批准与拒绝产生新版本。注意它导入的是 `workflows/legacy` 图，故不能单独证明 V2 角色父图的 PostgreSQL 恢复。[`tests/integration/test_checkpoint_recovery.py:10-18`](../../backend/tests/integration/test_checkpoint_recovery.py#L10) [`tests/integration/test_checkpoint_recovery.py:75-151`](../../backend/tests/integration/test_checkpoint_recovery.py#L75) |
| V2 事件适配/授权 | 使用 `InMemorySaver` 的 V2 教师父图测试验证 V2 信封可恢复嵌入 legacy 能力图；学生父图拒绝教师上下文。[`tests/unit/workflows/test_role_parent_graphs.py:103-169`](../../backend/tests/unit/workflows/test_role_parent_graphs.py#L103) |
| 新学生能力等待点 | 自主习题和教师作业 runtime 测试用内存 saver 覆盖进入答题等待。[`tests/unit/workflows/test_student_exercise_runtime.py:107-155`](../../backend/tests/unit/workflows/test_student_exercise_runtime.py#L107) |
| API 所有权/幂等/删除 | API 测试声明覆盖 owner scope、软删除、人工恢复及错题选择幂等。[`tests/api/test_tasks.py:221-435`](../../backend/tests/api/test_tasks.py#L221) |

### 本次执行的验证

- 已通过：在 `backend/` 下执行 `.\\.venv\\Scripts\\python.exe -m pytest -c pyproject.toml tests/integration/test_student_interrupt_resume.py tests/integration/test_teacher_interrupt_resume.py tests/unit/workflows/test_role_parent_graphs.py tests/unit/workflows/test_student_exercise_runtime.py --basetemp=.pytest-tmp-agent-memory`，结果为 **11 passed, 1 warning**。警告来自 LangGraph 的 `allowed_objects` 默认值即将变化，不影响此次断言。
- 未完成：执行 `tests/integration/test_checkpoint_recovery.py` 的 PostgreSQL 跨连接验证在 124 秒后超时，未产生测试结果；本报告不将其视为通过。未启动、重配或修改 Docker/数据库服务以排除此环境问题。

## 设计优点

- 将短暂控制流状态（checkpoint）与业务事实（版本、审批、作答）拆开；业务事实可审计，工作流不必直接信任客户端恢复载荷。
- 以 task/thread/version/actor/event 的多重绑定和双层去重（delivery 表 + 状态内事件 ID）减少重投导致的重复副作用。
- outbox、行锁/advisory lock、Celery late ack 与 PostgreSQL-first 进度流形成可恢复的异步执行边界。
- 角色/任务白名单和最终输出投影将 checkpoint 内部状态收窄在后端。

## 风险、缺口与待验证

1. **无长期 Agent memory 产品能力。**未发现跨任务偏好、摘要、对话消息、自动检索或遗忘机制；若产品要求个性化/跨会话记忆，需另行定义数据模型、授权、注入策略、可见性和删除流程，不能把现有 checkpoint 误当作该能力。
2. **checkpoint 生命周期不可见。**仓库没有 checkpoint TTL、清理、归档、用户数据删除、按 task 软删联动或灾难恢复演练；软删后的 checkpoint 很可能继续占用后端空间（项目代码中未发现删除调用）。需先确认第三方 saver API/表，再设计可审计的保留和清理作业。
3. **生产 V2 恢复测试缺口。**PostgreSQL 跨连接测试使用 legacy 父图，V2 测试用 `InMemorySaver`；建议增加真实 PostgreSQL 下 V2 教师、学生、审批、答题、错题选择和重复事件的恢复矩阵。
4. **第三方 schema/兼容性待验证。**`saver.setup()` 在 runner 打开时调用，而仓库 Alembic 迁移未管理其 schema；依赖升级、数据库权限不足或并发首次启动时的行为需要在部署环境中验证。[`workflows/common/runner.py:158-163`](../../backend/src/teaching_learning/workflows/common/runner.py#L158)
5. **状态尺寸治理不完整。**业务 JSON 有若干大小约束（如内容版本 256 KiB、resume outbox 8 KiB），但未发现 checkpoint state 的项目级大小上限、敏感字段分类或 redaction 策略；大型 `course_chunks`/草稿进入 state 时会影响数据库体积与恢复性能。[`approvals/models.py:62-65`](../../backend/src/teaching_learning/approvals/models.py#L62) [`approvals/models.py:206-209`](../../backend/src/teaching_learning/approvals/models.py#L206)

## 结论

当前设计已经形成可靠的**任务范围 checkpoint + 业务事实持久化 + 事件驱动恢复**闭环：写入路径由任务快照和 saver 支撑，读取路径由同一线程、服务器持久化 outbox、事件匹配和并发控制支撑。应在文档、接口和后续需求中将它称为“工作流执行状态/检查点”，避免与尚未实现的长期 Agent memory 混淆。下一优先级是明确第三方 checkpoint 的保留/清理与备份策略，并补足 V2 PostgreSQL 端到端恢复测试。
