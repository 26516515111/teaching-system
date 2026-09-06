# Agent Memory：Store / Checkpoint 原生三级存储架构决策

> 状态：已确认，作为后续实现基线  
> 日期：2026-08-11  
> 适用项目：TeachingLearning  
> 决策范围：Agent Memory 的逻辑分层、物理存储、回滚与历史 Review  
> 关联文档：[三级分层与 LangGraph 原生记忆融合实施计划](./agent-memory-langgraph-native-integration-plan.md)、[Episodic / Semantic Memory 理论评审](./agent-memory-episodic-semantic-analysis.md)

## 1. 决策结论

采用 LangGraph 原生 `Store + Checkpointer + State` 构建三级 Memory：

| 层级 | 逻辑职责 | 物理实现 | 核心数据 |
| --- | --- | --- | --- |
| 一级 Semantic Memory | 跨 Task 的抽象知识 | `AsyncPostgresStore` | 用户偏好标签、Agent Guidance |
| 二级 Episodic Memory | 可理解、可检索的具体任务经历 | `AsyncPostgresStore` | Task Episode、Instance-level Critique、反馈与干预摘要、checkpoint 引用 |
| 三级 Working State / Execution Checkpoint Memory | 当前执行现场及其可恢复历史 | LangGraph State + `AsyncPostgresSaver` | State、messages、channel versions、pending writes、interrupt、checkpoint 历史 |

业务数据库继续通过 SQLAlchemy ORM 保存 Task 所有权、反馈事实、回滚请求、内容版本和副作用等关系型业务事实。ORM 不属于三级 Agent Memory 的替代实现，而是业务事实来源。

本决策覆盖旧方案中的以下表述：

- checkpoint 不再归入二级 Episodic Memory，而归入三级 Execution Checkpoint Memory；
- 二级 Memory 不再自建完整 State 快照或以 ORM Memory Catalog 作为主要载体，只使用 PostgresStore 保存 Episode 投影；
- 一级 Semantic Memory 使用 PostgresStore，不以本地 Markdown 或独立文件为载体；
- 历史 Review 从 checkpoint 公共接口投影生成，不能直接查询或展示 saver 私有表；
- 用户回滚以原生 checkpoint 为精确状态来源，并创建新分支，不覆盖旧历史。

## 2. 分层原则

三级结构同时按抽象程度和运行职责划分：

```text
具体执行                                                         抽象知识
Working State / Checkpoint -> Task Episode / Critique -> Semantic Memory
         三级                        二级                   一级
```

- 一级回答“跨任务已经学到了什么”；
- 二级回答“某次任务发生了什么，以及如何解释”；
- 三级回答“当时机器处于什么状态，以及如何恢复”。

checkpoint 虽然持久化在 PostgreSQL 中，但其内容是 Working State 的历史快照，因此逻辑上属于三级。存储介质是否落盘不决定 Memory 层级，数据的用途和抽象程度才决定层级。

## 3. 一级 Semantic Memory

### 3.1 User Profile Semantic Memory

保存已经完成 consolidation 的用户偏好标签，不保存原始对话或全部 Episode。

推荐 namespace：

```python
("memory", "semantic", "user_profile", tenant_id, user_id)
```

推荐每个 `semantic_key` 保存为独立 Store Item：

```json
{
  "semantic_key": "lesson_plan.verbosity",
  "value": "concise",
  "scope": "lesson_plan_generation",
  "origin": "inferred",
  "status": "active",
  "pinned": false,
  "profile_version": 3,
  "source_episode_refs": ["episode_123"],
  "created_at": "...",
  "updated_at": "..."
}
```

设计约束：

- `user_id` 和 `tenant_id` 必须来自认证上下文，不能接受模型输出；
- 用户显式设置的 `pinned` 标签优先于系统推断标签；
- 当前 Task 的明确指令优先于全局用户标签；
- 标签写入只能通过用户显式编辑或 Episode consolidation；
- 新 Task 只加载与 `task_type/scope` 相关的 active 标签；
- Task 创建时形成固定语义快照，运行中不因全局画像更新而漂移。

### 3.2 Agent Guidance Semantic Memory

保存经过多 Episode 归纳和验证的跨任务策略，不与用户画像共用 namespace。

推荐 namespace：

```python
("memory", "semantic", "agent_guidance", tenant_id, task_type)
```

Store Item 示例：

```json
{
  "guidance_key": "lesson_plan.allocate_time_first",
  "version": 3,
  "rule": "生成教学活动前，先分配各阶段时间预算",
  "applicability": {
    "duration_limited": true
  },
  "status": "active",
  "support_count": 12,
  "contradiction_count": 1,
  "source_episode_refs": ["episode_a", "episode_b"],
  "source_agent_version": "...",
  "activated_at": "..."
}
```

Guidance 生命周期：

```text
candidate -> validating -> active -> deprecated/retired
```

LLM 归纳结果不能直接进入 `active`。候选规则必须经过去重、冲突检查、离线回放或评估，避免错误经验污染所有后续 Task。

## 4. 二级 Episodic Memory

二级只使用 `AsyncPostgresStore` 保存适合读取、检索和 consolidation 的 Episode 投影。二级不复制完整 State、message channel、interrupt 或 pending writes。

### 4.1 Task Episode

推荐 namespace：

```python
("memory", "episodic", "episodes", tenant_id, user_id, task_type)
```

Episode 示例：

```json
{
  "schema_version": 1,
  "episode_id": "episode_123",
  "task_id": "task_123",
  "branch_id": "branch_2",
  "task_type": "lesson_plan_generation",
  "intent": "生成45分钟初中数学教案",
  "constraints": ["45分钟", "简洁"],
  "interventions": ["用户要求缩短课堂活动"],
  "outcome": "completed",
  "failure_category": null,
  "feedback": "positive",
  "salience": 0.82,
  "critique_refs": ["critique_456"],
  "checkpoint_refs": {
    "start": "checkpoint_001",
    "before_intervention": "checkpoint_005",
    "completed": "checkpoint_009"
  },
  "occurred_at": "..."
}
```

Episode 是人类可理解、可检索的读取投影。它不取代 Task、反馈、审批和内容版本等业务事实；确定性字段由业务数据库和工作流结果生成，Consolidation LLM 仅负责受 Schema 约束的偏好候选提取。

### 4.2 Instance-level Critique

推荐 namespace：

```python
("memory", "episodic", "critiques", tenant_id, user_id, task_id)
```

Critique 示例：

```json
{
  "critique_id": "critique_456",
  "episode_id": "episode_123",
  "branch_id": "branch_2",
  "node_key": "generate_activities",
  "critique_type": "constraint_violation",
  "observation": "活动总时长58分钟，超过45分钟限制",
  "root_cause_hypothesis": "生成活动前未建立时间预算",
  "recommendation": "先分配各阶段时间，再生成活动",
  "evidence_refs": [
    {"type": "node_run", "id": "node_run_789"},
    {"type": "user_intervention", "id": "rollback_321"}
  ],
  "confidence": 0.82,
  "severity": "medium",
  "generalization_candidate": true,
  "critic_model": "...",
  "critic_prompt_version": "...",
  "status": "active"
}
```

Critique 是对事实的可修正解释，不是事实本身。其实现必须遵守：

- 程序校验结果、业务事实和用户明确反馈优先于 LLM 判断；
- `observation` 与 `root_cause_hypothesis` 分离；
- 每个结论绑定真实 `evidence_refs`；
- 相同 `node_run + critique_type + critic_version` 幂等；
- 重新分析生成新版本或 superseding item，不静默覆盖历史；
- Critique 可以用于当前受控重试和 Guidance consolidation，但不能未经验证直接成为 Guidance。

### 4.3 Episode 检索

检索前先按 `tenant_id + user_id + task_type + permission scope` 硬过滤，再计算：

```text
score = w_recency * recency
      + w_relevance * relevance
      + w_salience * salience
```

- `recency` 使用指数衰减；
- `relevance` 使用当前 Working State 检索摘要与 Episode 摘要的向量相似度；
- `salience` 由确定性事件信号与受限 LLM 评分共同产生；
- relevance 必须设置最低门槛，高显著性不能让无关 Episode 进入上下文；
- checkpoint blob、完整 State 和完整 prompt 不进入向量索引。

检索阈值和 consolidation 阈值必须分开：前者决定召回哪些 Episode，后者决定证据是否足以形成 Semantic Memory。

## 5. 三级 Working State / Execution Checkpoint Memory

三级由当前 LangGraph State 与 `AsyncPostgresSaver` 共同实现，不建立独立 Store namespace。

### 5.1 当前 State

State 可以包含：

```text
task_id / branch_id
task_input
user_memory_context
retrieved_guidance
current structured outputs
processed event IDs
node temporary results
```

其中：

- `user_memory_context` 是从一级选择并固定的用户标签快照；
- `retrieved_guidance` 是与当前 Task 相关的 Guidance 快照及版本引用；
- 临时结果只保留后续节点需要的数据；
- 大对象优先保存业务 ID 或外部对象引用；
- 身份权限事实不得来自 Memory 标签；
- 节点不能从 State 直接修改全局 Semantic Memory。

### 5.2 Checkpoint

在 superstep 边界，`AsyncPostgresSaver` 持久化：

- State/channel values；
- channel versions 与 versions seen；
- pending writes；
- interrupt；
- next nodes；
- checkpoint metadata 和父 checkpoint 关系；
- 必要的子图状态。

业务代码不得复制完整 checkpoint 到 Store 或 ORM，也不得直接依赖 saver 私有表。Store 中只保存逻辑引用：

```json
{
  "thread_id": "...",
  "checkpoint_ns": "...",
  "checkpoint_id": "..."
}
```

## 6. 基于 checkpoint 的回滚

checkpoint 是回滚的唯一执行状态来源。推荐流程：

1. 用户在历史 Review 中选择可恢复 checkpoint；
2. 服务端使用 Task 所有权校验用户权限；
3. 通过 LangGraph 公共接口确认 checkpoint 存在；
4. 检查 graph/runtime 版本、root superstep 完整性和业务副作用；
5. 创建新的业务 branch 和 rollback request；
6. 从目标 checkpoint replay，或在白名单字段上执行 `update_state` 后 fork；
7. 新执行写入新 checkpoint 链；
8. 原分支、旧 checkpoint 和旧 Episode 保持不变。

```text
原分支：CP1 -> CP2 -> CP3 -> CP4
                       \
新分支：                CP3 -> CP5 -> CP6
```

人工干预前的完整 root superstep checkpoint 默认标记为可选恢复点。并行节点的单个局部更新不能被误当成独立可恢复点。

回滚只改变 Task 分支，不自动回滚或修改全局 User Profile 和 Agent Guidance。当前 Task 默认继续使用创建时固定的 Semantic snapshot，除非产品后续显式增加“刷新画像”操作。

## 7. 基于 checkpoint 的历史 Review

前端不能查询 saver 私有表或直接展示原始 checkpoint JSON。增加只读 `CheckpointHistoryReader` Adapter，通过 LangGraph 公共 State History 接口生成稳定投影：

```text
list_history(thread_id)
get_checkpoint(checkpoint_id)
extract_message_delta(previous, current)
extract_state_diff(previous, current)
build_review_timeline(thread_id)
check_restorability(checkpoint_id)
```

Review Item 示例：

```json
{
  "checkpoint_id": "checkpoint_005",
  "created_at": "...",
  "node": "generate_activities",
  "status": "interrupted",
  "messages_added": [
    {
      "id": "message_uuid",
      "role": "assistant",
      "content": "已生成课堂活动方案"
    }
  ],
  "state_changes": [
    {"field": "activities", "change": "created"}
  ],
  "restorable": true,
  "non_restorable_reason": null
}
```

若每个 checkpoint 的 `messages` 是累计数组，Review 必须按稳定 `message_id` 计算增量，不能直接拼接各 checkpoint，否则消息会重复。消息进入 State 时应生成稳定 ID、时间和来源节点。

Review 只展示经过白名单和脱敏处理的内容：消息增量、关键 State 差异、节点状态、人工干预和可恢复性。内部 prompt、密钥、工具认证参数和无关临时字段不得展示。

## 8. ORM 业务数据库边界

“二级 Memory 只使用 Store”不表示所有 Task 数据迁入 Store。以下关系型业务事实仍使用 ORM：

| 数据 | 权威来源 | 原因 |
| --- | --- | --- |
| Task 所有权、用户权限 | ORM | 外键、鉴权和跨表约束 |
| 点赞/点踩事实 | ORM | 幂等、唯一约束和业务统计 |
| 回滚请求与 branch | ORM | 事务、并发控制和生命周期 |
| 内容版本、审批状态 | ORM | 领域一致性 |
| 业务副作用 | ORM | 防止回放时重复执行 |
| Semantic/Episodic Memory | PostgresStore | 跨 thread 读取、namespace 与语义检索 |
| 完整执行状态 | PostgresSaver | LangGraph 原生恢复语义 |

业务事实可以投影到 Episode，但 Store 投影不反向成为点赞、权限、审批或副作用的权威来源。

ORM 不应为 LangGraph saver 私有表建立外键。关联使用 `task_id/thread_id/checkpoint_ns/checkpoint_id` 逻辑引用，并通过公开接口验证。

## 9. 总体架构

```mermaid
flowchart TD
    USER["用户"]

    subgraph L1["一级 Semantic Memory · PostgresStore"]
        PROFILE["User Profile Labels"]
        GUIDANCE["Agent Guidance"]
    end

    subgraph L2["二级 Episodic Memory · PostgresStore"]
        EPISODE["Task Episodes"]
        CRITIQUE["Instance Critiques"]
        EPREF["Checkpoint References"]
    end

    subgraph L3["三级 Working / Checkpoint Memory · PostgresSaver"]
        STATE["LangGraph State"]
        MESSAGES["Message History"]
        INTERRUPT["Interrupt / Pending Writes"]
        HISTORY["Checkpoint History"]
    end

    subgraph BIZ["业务数据库 · SQLAlchemy ORM"]
        TASK["Task / Ownership"]
        FEEDBACK["Feedback"]
        ROLLBACK["Rollback Request / Branch"]
        EFFECTS["Business Effects"]
    end

    PROFILE --> STATE
    GUIDANCE --> STATE
    STATE --> HISTORY
    MESSAGES --> HISTORY
    INTERRUPT --> HISTORY
    HISTORY --> EPREF
    EPREF --> EPISODE
    EPISODE --> CRITIQUE
    FEEDBACK --> EPISODE

    USER --> ROLLBACK
    ROLLBACK --> EPREF
    EPREF --> HISTORY
    HISTORY --> STATE

    TASK --> STATE
    EFFECTS --> ROLLBACK
```

## 10. 记忆形成和使用流程

### 10.1 新 Task

```text
读取 User Profile + 适用 Guidance
                  ↓
生成固定 Semantic snapshot
                  ↓
注入 LangGraph State
                  ↓
每个 superstep 由 PostgresSaver 保存 checkpoint
```

### 10.2 Task 完成或发生关键干预

```text
业务事实 + checkpoint 引用 + 用户反馈
                  ↓
生成结构化 Episode
                  ↓
必要时生成 Instance Critique
                  ↓
写入 Episodic PostgresStore
```

### 10.3 Semantic consolidation

```text
current_profile + current_episode
             ↓
Consolidation LLM：候选提取
             ↓
程序层：证据聚合与版本更新
             ↓
User Profile
```

用户点赞触发用户画像候选生成；点踩只保存反馈，不修改画像。在线 Consolidation 不接收历史 Episode。Agent Guidance 的历史 Episode / Critique 聚合属于独立的离线流程，必须经过独立验证门槛。

## 11. 实施改动点

1. 增加 `AsyncPostgresStore` 生命周期管理，与现有 `AsyncPostgresSaver` 分离初始化和健康检查。
2. 建立统一 Memory namespace 生成器，所有 namespace 强制带受信任的 tenant/user/task scope。
3. 实现 `SemanticMemoryRepository`：用户画像、Guidance、版本和启停规则。
4. 实现 `EpisodicMemoryRepository`：Episode、Critique、检索和 checkpoint 引用。
5. 实现 `CheckpointHistoryReader`：历史列表、消息增量、State 差异、脱敏和可恢复性判断。
6. Runner 在 Task 开始时读取并冻结 Semantic snapshot，节点只读取 State 中的副本。
7. Task 完成、失败、回滚或关键人工干预时投影 Episode；不复制完整 checkpoint。
8. 回滚服务通过 saver 公共接口恢复 checkpoint，并创建新业务分支。
9. 保留 ORM 中的 Task、feedback、rollback、effect 等业务事实，删除或取消原计划中重复保存完整 State 的 Memory 表。
10. 为 Store、Saver 和 ORM 建立统一用户擦除协调流程，但保持三者独立的事实边界。

实施前先完成 Spike，验证当前锁定 LangGraph/Postgres 版本的 Store 初始化、namespace/search、向量索引、State History、checkpoint replay、`update_state` fork 和删除接口契约。

## 12. 验收标准

1. 新 Task 能跨 thread 读取用户标签和适用 Guidance，并形成固定快照。
2. 二级 Episode 与 Critique 只存入 PostgresStore，不复制完整 State。
3. 每个 Episode 可追溯到 Task、branch 和一个或多个有效 checkpoint 引用。
4. worker 重启后可由 PostgresSaver 精确恢复 interrupt 和 pending state。
5. Review 时间线不会重复累计消息，也不会暴露非白名单 State 字段。
6. 用户只能查看和回滚属于自己的 Task checkpoint。
7. 回滚创建新分支，旧 checkpoint、旧 Episode 和原业务历史保持不变。
8. 不完整并行更新、已清理 checkpoint、版本不兼容或存在不可逆副作用时，恢复点显示明确不可用原因。
9. Store 不作为 Task 所有权、点赞、审批和业务副作用的权威来源。
10. 删除用户时同时处理 Semantic Store、Episodic Store、Saver thread、向量索引和 ORM 业务数据。
11. Redis 不可用时，Store 读取、checkpoint 恢复和历史 Review 仍然正确工作。
12. 所有 Memory 访问均通过公开 Adapter，不直接查询 LangGraph Store/Saver 私有表。

## 13. 最终架构约束

```text
一级 Semantic Memory
    = AsyncPostgresStore

二级 Episodic Memory
    = AsyncPostgresStore

三级 Working State / Execution Checkpoint Memory
    = LangGraph State + AsyncPostgresSaver

业务事实
    = SQLAlchemy ORM
```

checkpoint 是回滚和执行恢复的唯一机器状态来源；Episode 是历史检索与反思的可理解投影；Semantic Memory 是经过 consolidation 的跨 Task 结论。任何一层都不得复制另一层的完整权威数据。
