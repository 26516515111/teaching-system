# Agent Memory 的 Episodic / Semantic Memory 理论评审

> **后续已确认架构决策：**[Store / Checkpoint 原生三级存储架构](./agent-memory-store-checkpoint-three-layer-architecture.md)。该决策将 checkpoint 明确归入三级 Execution Checkpoint Memory，并以 PostgresStore 分别承载一级 Semantic Memory 和二级 Episodic Memory；与本文早期映射冲突时，以该决策为准。
>
> 评审对象：[Agent Memory 三级分层与 LangGraph 原生记忆融合实施计划](./agent-memory-langgraph-native-integration-plan.md)
>
> 文档性质：架构补充意见，不修改当前业务代码。本文借用认知科学术语建立工程模型，不主张软件 Memory 与人脑机制一一对应。

## 1. 结论

当前方案的工程分层基本成立，但应把“三级”理解为**生命周期与存储职责分层**，而不是三种认知记忆类型。更准确的映射是：

| 当前层级 | 理论角色 | 评价 |
| --- | --- | --- |
| 一级：用户画像 | Semantic Memory（语义记忆） | 基本匹配。标签、权重和稳定偏好是从具体 Task 中抽象出的跨事件知识 |
| 二级：Task 目录、分支、反馈、恢复点 | Episodic Memory（情景记忆） | 部分匹配。它保留“某次任务发生了什么”，但目前缺少面向检索与学习的 Episode 摘要 |
| 三级：LangGraph State / checkpoint | Working Memory 的执行持久化 | checkpoint 是 State 的恢复快照，不等同于 Episode；其中可能包含工作状态、输入、输出和控制信息 |

因此建议保持“逻辑三级、物理融合”的总体方案，同时增加一条正交的认知分类轴：

```text
存储/生命周期轴：一级（跨 Task） -> 二级（Task 持久） -> 三级（当前运行）
认知/用途轴：    Semantic       <- consolidation <- Episodic <- Working State
```

最重要的补充不是再增加一种数据库，而是把 **Episode 形成、Semantic consolidation、选择性检索和遗忘** 四个流程定义清楚。

## 2. 理论边界

Tulving 对两类陈述性记忆的经典区分是：Episodic Memory 保存具有时间和情境定位的事件经历；Semantic Memory 保存不依赖某一次具体经历的一般知识。后续记忆系统研究继续强调，不同记忆系统虽然交互，但具有不同的获取、表达和使用方式。[Tulving, 1985](https://doi.org/10.1037/h0080017) [Squire, 2004](https://doi.org/10.1146/annurev.neuro.27.070203.144130)

对本项目而言：

- “用户在 Task A 中选择了更短的教案，并点赞”是 Episodic 事实；
- “用户通常偏好简洁教案，权重 0.72”是 Semantic 结论；
- “当前正在生成教案，已得到章节列表”是 Working State；
- “checkpoint 123 保存了上述 State”是持久化事实，不是新的认知类别。

Complementary Learning Systems 理论提出，快速记录具体经历和缓慢提炼一般规律是互补过程；工程上对应“二级快速追加 Task Episode，一级受控合并稳定画像”。这也说明不应把一次点赞直接当作永久且高置信的用户真相。[McClelland, McNaughton & O'Reilly, 1995](https://doi.org/10.1037/0033-295X.102.3.419)

LangGraph 官方文档所说的 thread-scoped short-term memory 和 cross-thread long-term memory是工程作用域划分。Checkpointer 持久化 thread 状态，Store 面向跨 thread 数据；它们与 Episodic/Semantic 的关系是可实现映射，而非理论同义词。[Persistence](https://docs.langchain.com/oss/python/langgraph/persistence) [Memory](https://docs.langchain.com/oss/python/langgraph/add-memory)

## 3. 对当前方案的分析

### 3.1 一级画像符合 Semantic Memory，但要避免“标签即事实”

一级 Semantic Memory 使用 `AsyncPostgresStore` 的版本化 Item 表达结构化语义：

- profile 是用户范围的长期知识容器；
- version 提供一致的语义视图和可回退能力；
- label 表达规范化偏好、权重和置信度；
- Task 开始时把固定版本投影为 snapshot，避免运行中画像漂移。

主要问题是：LLM 生成的标签本质上是**从 Episode 推断的假设**，不是客观事实。`weight` 也不应同时承担“偏好强度、模型置信度、出现频率”三种含义，否则后续无法解释变化。

建议明确三个独立维度：

| 维度 | 含义 | 示例 |
| --- | --- | --- |
| `preference_weight` | 该偏好对生成策略的影响强度 | 0.70 |
| `confidence` | 系统相信该判断正确的程度 | 0.55 |
| `support_count` | 有多少个独立正向 Episode 支持它 | 2 |

用户显式编辑的标签还应有 `origin=user_explicit` 和 `pinned=true`，其优先级高于 LLM 推断，不能被后台衰减或自动冲突合并覆盖。

### 3.2 二级记录具备 Episodic 骨架，但机器恢复记录不等于可用 Episode

现有二级设计已经保存 Task、分支、节点、反馈、人工干预和副作用，能够回答：

- 谁在什么 Task 中做了什么；
- 当时采用了哪一版画像；
- 工作流经过哪些节点；
- 用户在哪个结果上点赞；
- 可以从哪个 checkpoint 恢复。

这些字段具备 Episode 的人物、时间、上下文、行为和结果骨架。但 NodeRun 投影与 checkpoint 主要为调试和恢复设计，粒度过细、噪声大、结构随图版本变化，不适合直接注入 LLM，也不适合直接做向量检索。

建议新增一个**逻辑 Episode 投影**，写入 `AsyncPostgresStore` 的 Episodic namespace。ORM branch 仅保存 Episode 引用和生命周期状态，不复制完整 Episode：

```json
{
  "schema_version": 1,
  "task_type": "lesson_plan_generation",
  "user_intent": "生成一节 45 分钟课程",
  "constraints": ["初中", "简洁"],
  "interventions": ["用户要求缩短课堂活动"],
  "outcome": "completed",
  "feedback": "positive",
  "preference_evidence": ["偏好更短的活动说明"],
  "source_restore_point_id": "..."
}
```

该投影是 Episode 的检索视图，不取代节点目录、业务事实或 checkpoint。摘要可以重建，关键字段必须通过 ID 指回原始 Task、branch、feedback 和 checkpoint。

### 3.3 三级应正式命名为 Working State

当前 State 承担节点间通信、并行合并、interrupt 输入和当前推理上下文，符合工作记忆的工程角色。建议文档和代码命名使用 `runtime_state` / `working_context`，避免称为“三级长期记忆”。

State 设计应遵守：

- 只放后续节点确实需要的数据；
- 大对象保存业务 ID 或对象存储引用，而非反复复制正文；
- 将身份事实、用户偏好、任务输入和节点临时结果分字段；
- 限制 prompt 注入预算，不能因为 checkpoint 可持久化就无限增长 State；
- Task 结束后，只有 checkpoint 保留策略和 Episode 投影决定其持久生命周期。

## 4. 建议补充的记忆形成流程

### 4.0 在线 Consolidation 的证据范围

在线画像更新采用增量模式：**当前 Episode + 当前 Semantic Profile**。历史 Episode 在正常点赞流程中不重新参与聚合，因为它们已经通过此前的 consolidation 反映在当前画像的 `support_count`、`confidence` 和 `preference_weight` 中。每次重新加入历史 Episode 会重复计算旧证据，并可能造成偏好权重虚假放大。

**架构不变量：Consolidation 阶段完全不传入历史 Episode。** 历史 Episode 只在 Task 创建和执行前的检索阶段使用，检索结果直接注入当前 Task State；画像更新 LLM 只能接收当前用户画像、当前 Task Episode 和允许使用的语义键词表。

职责划分如下：

```text
历史 Episode -> 当前 Task 检索和上下文辅助
当前 Task 完成 -> 生成当前 Episode
当前 Episode + 当前画像 -> 增量更新画像版本
```

当前 Task 在执行前只是检索查询，不是新的画像证据；在 Task 完成并获得真实结果、程序校验和用户反馈后，才转化为可用于 consolidation 的 Episodic Memory。

Consolidation 的输入契约固定为：

```python
{
    "current_profile": ...,
    "current_episode": ...,
    "allowed_semantic_keys": ...,
}
```

以下内容禁止传入 Consolidation LLM：

```python
{
    "historical_episodes": ...,
    "retrieved_episode_context": ...,
    "full_checkpoint": ...,
    "full_runtime_state": ...,
}
```

这样可以避免历史证据被重复计数、旧 Episode 被误认为当前行为，并限制画像更新 LLM 的上下文规模和隐私暴露面。

历史检索上下文属于工作流 State，不属于传给 Consolidation LLM 的 `current_episode`。当前 Episode 只包含本 Task 的事实证据，例如：

```json
{
  "evidence": [
    {
      "type": "user_instruction",
      "value": "活动说明简洁一些",
      "eligible_for_consolidation": true
    },
    {
      "type": "actual_result",
      "value": "生成了简洁版教案",
      "eligible_for_consolidation": true
    },
    {
      "type": "user_feedback",
      "value": "positive",
      "eligible_for_consolidation": true
    },
  ]
}
```

只有 `user_instruction`、`actual_result`、`user_feedback` 以及经过程序校验的业务结果可以进入当前 Episode 的证据计算。历史检索结果、LLM 推断和系统提示不得写入 Consolidation payload。

在线流程应固定为：

1. 读取当前画像的 active version。
2. 按用户、租户、任务类型和权限范围检索历史 Episode。
3. 将有限的画像快照和历史 Episode 摘要注入当前 Task。
4. Task 完成后记录当前真实结果、人工干预、程序校验和用户反馈。
5. 从当前 Task 生成当前 Episode。
6. 只使用当前 Episode 中标记为 `eligible_for_consolidation=true` 的证据，结合当前画像执行增量更新。
7. 发生真实语义变化时创建新的 Semantic Profile Item version；历史 Episode 不在这次请求中重新计数。

历史 Episode 仅在以下离线场景重新参与聚合：画像损坏后的重建、画像算法升级后的回填，以及长期偏好冲突分析。离线重建必须使用独立的 `rebuild_run_id`，不能与在线版本更新混用。

### 4.1 Episode 形成

每个 Task branch 完成、失败、取消或停在关键人工干预点时，生成或更新 Episode 投影：

```text
Task/branch 事实 + node runs + intervention + outcome + feedback
                              |
                              v
                 deterministic field extraction
                              |
                              v
                     Episode projection
```

Episode 由确定性代码从数据库事实和工作流事件生成，不在此阶段调用 LLM。意图、约束和偏好候选由后续 Consolidation LLM 从 Episode 中提取；LLM 不得改写 outcome、feedback、时间、用户或来源 ID。

### 4.2 从 Episodic 到 Semantic 的 consolidation

保持已确定的产品规则：点踩只记录反馈，不更新画像；点赞触发当前 Episode 的画像候选生成。但“触发”不等于“无条件写入”。在线流程只处理当前 Episode，推荐步骤：

1. 点赞使当前 Episode 获得 `eligible_for_profile_update=true`；点踩仍不触发画像更新。
2. LLM 只读取 `current_profile`、`current_episode` 和 `allowed_semantic_keys`，输出 `add/update/noop` 候选；Consolidation 请求中不得包含历史 Episode、Task State 或检索结果。
3. 规则层校验标签字典、敏感类别、幅度上限和幂等键。
4. 将当前 Episode 的证据强度合并到现有标签的累计统计中：新偏好第一次出现时低置信写入；后续 Task 的当前 Episode 再次支持时增加 `support_count`、置信度和有限权重。
5. 与现有标签冲突时保留当前值，产生待合并候选或按显式规则降权，不能让 LLM 静默覆盖。
6. 只有实际语义变化才创建新的 Semantic Profile Item version；`noop` 只写结构化日志。

推荐把 LLM 输出限定为：

```json
{
  "decision": "update",
  "candidates": [
    {
      "semantic_key": "output.lesson_plan.verbosity",
      "candidate_value": [
        {
          "value": "concise",
          "support_type": "support",
          "evidence_ids": ["current_instruction", "current_result", "current_feedback"],
          "reason": "用户要求简洁并对结果点赞"
        }
      ],
      "recommended_value": "concise",
      "requires_user_confirmation": false
    }
  ],
  "reason": "当前 Task 提供了明确的正向偏好证据"
}
```

`candidate_value` 必须是数组，因为同一个 `semantic_key` 可能同时出现多个候选值。例如，用户可能要求整体简洁，但要求活动步骤详细；也可能在同一 Task 中先后表达相反要求。模型不得静默丢弃冲突值。

`support_type` 表示当前 Episode 相对于该 `semantic_key` 当前画像值的语义关系：`support` 表示强化或一致，`conflict` 表示支持其他值、可能与当前画像冲突。它不是用户点赞/点踩字段；点踩仍按产品规则不触发画像更新。

LLM 只负责输出语义候选和证据引用，不负责决定最终画像数值。`evidence_strength`、`confidence`、`preference_weight_delta`、版本创建和数据库写入由程序规则完成。历史 Episode 仅在当前 Task 的检索阶段使用，不传入 Consolidation。

### 4.2.1 Structured Output Schema 字段说明

建议使用 Pydantic `Field(description=...)` 生成结构化输出 Schema。字段描述应精简，只保留字段含义和关键约束；详细业务流程写在独立的系统规则中，避免 Schema 重复消耗 Token。

```python
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PreferenceCandidateValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(
        description="规范化的候选偏好值，如 concise、detailed。",
    )
    support_type: Literal["support", "conflict"] = Field(
        description="相对当前画像值的关系：支持或冲突；不是点赞/点踩。",
    )
    evidence_ids: list[str] = Field(
        description="当前 Task 有效证据 ID；不得引用历史上下文。",
    )
    reason: str = Field(
        description="基于当前证据的简短理由。",
    )


class PreferenceCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_key: str = Field(
        description="稳定的偏好键，如 output.lesson_plan.verbosity。",
    )
    candidate_value: list[PreferenceCandidateValue] = Field(
        description="该偏好键的候选值数组，保留冲突候选。",
        min_length=1,
    )
    recommended_value: str | None = Field(
        default=None,
        description="建议采用的候选值；无法判断时为 null。",
    )
    requires_user_confirmation: bool = Field(
        description="存在冲突或歧义时为 true。",
    )


class ProfileConsolidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["add", "update", "noop", "validate"] = Field(
        description="画像操作建议：新增、更新、不变或待确认。",
    )
    candidates: list[PreferenceCandidate] = Field(
        description="当前 Task 提取出的偏好候选列表。",
    )
    reason: str = Field(
        description="本次判断的简短说明。",
    )
```

### 4.2.2 Consolidation LLM 最终 Prompt

调用方负责筛选输入、构造当前画像和 Episode、限制可用词表、执行 Structured Output 校验。Prompt 只定义偏好提炼方法和判断原则；字段枚举及字段含义由前述 `Field(description=...)` Schema 定义，不在 Prompt 中重复。

```text
你是用户偏好候选提取器。

你的任务是：
从当前 Task Episode 中提取用户偏好，
将偏好规范化为预定义的 semantic_key 和 candidate_value，
并返回结构化结果。

提炼流程：

1. 识别偏好表达：
   找出表达用户偏好的谓词、情态词和评价词。

2. 分析句法依存关系：
   确定偏好表达所修饰的中心对象及其依存关系。

3. 提取属性和值：
   从中心对象中识别被描述的偏好属性及其候选值。

4. 分析语义范围：
   识别否定、程度、比较和转折关系的作用范围。

5. 分析语义角色：
   确定用户、偏好对象、偏好属性和偏好值之间的关系。

6. 进行语义归一化：
   将同义表达映射到预定义的 semantic_key 和 candidate_value。

7. 绑定证据：
   将每个候选值绑定到对应的 evidence_id。

8. 保留多值和冲突：
   保留不同属性维度，以及同一属性下的多个候选值和冲突候选。

提炼原则：

1. 以当前 Episode 中的用户明确表达为主要偏好证据；
2. 使用当前 Task 的实际结果和用户反馈验证偏好，但不单独创造未经用户表达的长期偏好；
3. 不同语义维度分别提炼，不合并为同一个 semantic_key；
4. 同一 semantic_key 存在多个合理值时全部保留，不静默丢弃冲突；
5. 每个候选值必须能够回溯到对应的 evidence_id；
6. 无法提炼出有效偏好时返回 noop。
```

### 4.3 检索与注入

一级和二级不应采用相同的检索策略：

| Memory | 默认检索 | 注入方式 |
| --- | --- | --- |
| Semantic profile | Task 创建时按用户读取当前 active version | 结构化、固定预算、生成 Task snapshot |
| 当前 Task Episode | 按 `task_id + active_branch` 精确读取 | resume/回滚界面和必要节点使用 |
| 历史相似 Episodes | 默认关闭；仅在明确需要“借鉴历史任务”时启用 | 先 metadata 过滤，再向量召回少量 Episode 摘要 |
| checkpoint | 按 thread/checkpoint ID 精确恢复 | 交给 LangGraph，不进入通用 RAG |

如果使用当前项目的 PostgreSQL/pgvector 能力，向量索引对象应是脱敏的 Episode 摘要或用户知识 chunk，并以 `user_id`、`task_type`、权限范围和时间窗先过滤。不要向量化完整 checkpoint、完整 State 或 saver 私有 blob；这些内容结构不稳定、噪声高且扩大敏感数据暴露面。

## 5. 遗忘、冲突与治理

### 5.1 不同 Memory 使用不同保留策略

- Working State：进程内临时对象随 run 结束释放；已固化部分服从 checkpoint 保留策略。
- 原始 checkpoint：按恢复与审计需要保留，例如普通 checkpoint 90 天，命名恢复点随 Task 保留。
- Episode 投影：随 Task 生命周期保留；Task 擦除时删除，归档时不可再用于在线个性化检索。
- Semantic version：保留当前版本、被活跃 Task snapshot 引用的版本和有限历史；旧版本按现有墓碑策略清理。
- Semantic label：显式用户偏好不自动衰减；推断偏好可根据长期未确认降低 confidence，但不应仅因时间自动反转含义。

### 5.2 冲突优先级

建议固定以下优先级，避免不同节点自行判断：

```text
用户本次 Task 的明确要求
  > 用户显式维护且启用的画像标签
  > 当前 Task 固定画像快照
  > 检索到的历史 Episode 线索
  > 模型默认行为
```

本次 Task 指令只覆盖本 Task，不自动反写全局画像。只有用户点赞且 consolidation 规则通过，才可能成为新的 Semantic Memory。

### 5.3 用户可见与可控

画像 UI 至少应展示标签值、是否由系统推断、影响强度、最近确认时间和启用状态，并允许禁用、删除和显式修改。Episode 历史和 checkpoint 恢复点属于 Task 页面；二者不要混在画像页面中。

“用户删除标签”应留下不含原内容的抑制标记或短期 tombstone，防止同一历史 Episode 被后台重放后立即重新生成相同标签。用户整体验证删除仍按方案同时清理 profile、Task Memory、向量索引和 saver thread。

## 6. 最小化数据结构补充

在不改变 Store namespace 的前提下，建议首期只增加以下 Item 字段：

### Semantic Profile Item

- `semantic_key`：稳定、受控的语义键，不把自然语言标签当主键；
- `preference_weight`：影响强度；
- `confidence`：推断可信度；
- `support_count`：独立正向 Episode 数；
- `origin`：`user_explicit | inferred`；
- `pinned`：是否禁止自动修改；
- `last_confirmed_at`：最近一次正向证据时间；
- `last_source_task_id`：最近来源 Task，可空。

### Episodic Episode Item

- `episode_summary`：带 `schema_version` 的 Episode 投影；
- `episode_status`：`pending | ready | failed | stale`；
- `episode_generated_at`：生成时间；
- `eligible_for_profile_update`：是否满足画像更新入口条件。

### ORM Feedback Fact

- 保留现有 positive/negative；
- 增加唯一幂等约束，保证同一最终结果的重复点赞只触发一次 consolidation；
- 画像更新引用必须关联具体 feedback 和 branch，不能只关联 Task。

首期不建议新增通用 `memory_events` 表，也不建议把 `memory_profile_change_audits` 恢复为业务表。现有节点、分支、反馈和 checkpoint 已是权威原始记录；Episode 是面向读取的投影，画像变化审计继续走结构化日志。

## 7. 对实施计划的调整

建议在原六阶段中加入以下验收项，而不改变总体顺序：

1. 阶段 1：为 `semantic_key`、`confidence`、`support_count` 和 Episode 投影预留 schema。
2. 阶段 2：明确 State 中 `user_memory_context` 是 Semantic snapshot，不是用户全部历史。
3. 阶段 3：验证 checkpoint、NodeRun 和 Episode 投影三者可互相追溯，但不复制完整 State。
4. 阶段 4：回滚只改变 Task branch，不回滚当前全局 Semantic profile；新分支仍使用 Task 创建时的固定快照，除非产品明确允许用户刷新画像。
5. 阶段 5：实现受控 consolidation，区分 weight、confidence 和 support count，加入冲突与 pinned 规则。
6. 阶段 6：分别执行 checkpoint、Episode、semantic version 和向量索引的保留/删除策略。

测试至少增加：

- 单次点赞只产生低置信候选或有限权重变化；
- 重复 delivery/重复点赞不会重复增加 `support_count`；
- 两个相反 Episode 不会让画像来回覆盖；
- 用户显式 pinned 标签不会被 LLM 更新；
- Task 回滚不会改变全局画像，也不会把旧分支反馈误用于新分支；
- 历史 Episode 检索始终先按 `user_id` 和权限过滤；
- 删除 Task 后对应 Episode 向量同步清理；
- checkpoint 清理不破坏仍需保留的 Episode 业务摘要。

## 8. 最终建议

保留当前三级架构，但在概念上正式采用以下定义：

- 一级是 **Semantic Profile Memory**；
- 二级是 **Episodic Task Memory + LangGraph execution persistence**；
- 三级是 **Working State**；
- `checkpoint` 是三级 Working State 的持久化机制；二级 Episode 仅保存其逻辑引用，不复制 checkpoint；
- `consolidation` 是唯一允许把 Task Episode 转成全局用户画像的写入口。

这项修订不会推翻现有 PostgreSQL、SQLAlchemy 或 `AsyncPostgresSaver` 方案，却能避免后续把恢复数据、用户经历和稳定偏好混为一谈。建议先把这些术语、字段语义和 consolidation 契约写入 ADR，再进入数据库迁移。

## 9. 资料依据

- Endel Tulving, [Memory and Consciousness](https://doi.org/10.1037/h0080017), *Canadian Psychology*, 1985：episodic/semantic 系统及其意识形式的经典区分。
- Larry R. Squire, [Memory Systems of the Brain: A Brief History and Current Perspective](https://doi.org/10.1146/annurev.neuro.27.070203.144130), *Annual Review of Neuroscience*, 2004：多记忆系统及其关系综述。
- James L. McClelland, Bruce L. McNaughton, Randall C. O'Reilly, [Why There Are Complementary Learning Systems in the Hippocampus and Neocortex](https://doi.org/10.1037/0033-295X.102.3.419), *Psychological Review*, 1995：快速情景学习与渐进语义整合的互补学习框架。
- LangGraph 官方文档，[Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)：checkpointer、thread、checkpoint、pending writes 和 Store 的职责。
- LangGraph 官方文档，[Memory](https://docs.langchain.com/oss/python/langgraph/add-memory)：thread 级短期记忆与跨 thread 长期记忆的工程划分。
