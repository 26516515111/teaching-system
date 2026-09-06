# Agent Memory 三级分层初步方案

> 状态：初步方案，待确认后再展开为详细设计。
>
> 本文与当前代码实现解耦，只确认产品语义、分层职责、数据流和修改阶段；暂不固定数据库表、API 字段或具体框架接口。

## 1. 总体目标

Agent Memory 分为三级：

1. **一级 Memory：全局用户画像**
   - 持久化到数据库。
   - 跨 Task 共享。
   - 保存结构化用户偏好标签、权重、置信度和版本。

2. **二级 Memory：Task 持久记忆与工作流记录**
   - 持久化到数据库。
   - 只属于单个 Task，但保留该 Task 的完整工作流历史。
   - 保存用户输入、关键节点结果、人工干预、可恢复快照、分支关系和反馈。
   - 是用户随时查看历史和手动回滚的唯一事实来源。

3. **三级 Memory：LangGraph 工作流运行时 Memory**
   - 只存储在当前进程内存中，不写入数据库。
   - 服务于当前一次工作流执行，包括临时 State、节点间传递数据和当前中断状态。
   - worker 或服务进程退出后允许丢失，不作为长期恢复依据。

## 2. 核心设计原则

- 三级 Memory 只负责“正在运行什么”，二级 Memory 负责“已经发生什么以及从哪里可以重新开始”。
- 用户回滚不恢复 LangGraph 内部 checkpoint，而是读取二级 Memory 的应用级快照，创建新执行分支，并构造新的三级运行时。
- “随时回滚”指可以回到任一已提交的二级 Memory 恢复点；不承诺回到节点执行到一半、外部请求进行中或单个 token 生成过程。
- 一级画像、二级 Task 记录和三级运行时采用独立模型、生命周期和权限。
- LLM 只能提出画像标签变更建议，不能直接写一级 Memory。
- 点赞允许触发画像更新；点踩只记录在二级 Memory，不修改一级画像。
- 历史记录采用追加式写入；回滚创建新分支，不覆盖或删除旧分支。

## 3. 一级 Memory：全局用户画像

### 3.1 存储内容

用户画像以结构化标签保存，而不是一段自由文本。每个标签至少包含：

- 标签名称和类型。
- 权重和置信度。
- 来源类型和来源 Task。
- 当前版本、创建时间和更新时间。
- 是否有效以及是否已撤销。

标签示例：输出语言、解释层级、内容难度、输出格式、教师表达风格、反馈严格程度。

敏感身份推断、健康信息、自由文本指令和未确认的自动推断不进入画像。

### 3.2 新 Task 加载

创建新 Task 时：

1. 读取当前用户画像。
2. 根据 Task 类型和课程范围筛选相关标签。
3. 生成本 Task 使用的画像快照。
4. 将画像快照记录到二级 Memory。
5. 启动三级 LangGraph 运行时，将该快照放入初始 State。
6. LLM 调用统一从 State 中读取画像上下文。

同一 Task 固定使用自己的画像快照。用户随后修改全局画像，不改变已经创建的 Task；重新创建 Task 或显式创建新分支时才选择是否使用最新画像。

### 3.3 点赞驱动的画像更新

Task 完成后提供点赞和点踩：

- 点赞：触发画像提炼。
- 点踩：只写入二级 Memory 的任务反馈，不改变画像。
- 未反馈：不执行画像提炼。

点赞后的流程：

1. 读取当前画像、Task 画像快照、任务目标、关键交互和结果摘要。
2. LLM 生成结构化变更候选：新增标签、提高或降低权重、合并标签、保持不变。
3. 规则层校验标签类型、敏感性、置信度和单次权重变化上限。
4. 通过后创建新的画像版本。
5. 将画像变更和来源 Task 写入审计记录。

## 4. 二级 Memory：Task 持久记忆

### 4.1 定位

二级 Memory 不是 LangGraph saver 的内部 checkpoint，而是应用自己定义、可以长期兼容的 Task 历史模型。它必须能够在没有原 LangGraph 内存对象的情况下，重新构造一次工作流执行。

### 4.2 建议保存的信息

每个 Task 保存：

- Task 身份、所有者、类型、课程和创建时的画像快照。
- 工作流架构版本和业务数据版本。
- 每个已提交节点的输入摘要、输出摘要、状态和时间。
- 必要的结构化对话消息或消息引用。
- 人工干预请求、用户输入和处理结果。
- 可恢复快照，包括重新构造 State 所需的白名单字段。
- 恢复点之间的父子关系和分支关系。
- 已产生的内容版本、审批、作答、制品和外部副作用引用。
- 点赞、点踩和画像更新结果。
- 操作者、幂等键和审计信息。

不建议直接保存：认证 token、数据库 session、ORM 对象、工具实例、完整内部 prompt、无法长期兼容的 Python 对象。

### 4.3 工作流记录写入

每个重要节点采用“执行—提交”模式：

1. 从二级 Memory 读取当前分支的最新已提交恢复点。
2. 构造三级运行时 State。
3. 执行一个或一组可控节点。
4. 将节点结果、业务副作用引用和新的可恢复快照原子写入二级 Memory。
5. 提交成功后，新的恢复点才对用户可见。

人工干预前必须写入恢复点：

1. 记录即将进入的人工干预类型和等待原因。
2. 保存重新构造 State 所需的应用级快照。
3. 标记为用户可回滚点。
4. 再等待用户输入。

为了支持“随时回滚”，还应在每个产生稳定业务结果的节点后保存恢复点，而不是只保留最近一个人工干预 checkpoint。

### 4.4 用户手动回滚

用户点击回滚时：

1. 列出当前 Task 所有允许回滚的二级恢复点。
2. 展示时间、节点、人工干预摘要、分支和副作用提示。
3. 用户选择恢复点并确认。
4. 系统验证所有权、Task 状态、恢复点版本和当前是否有运行中的执行。
5. 创建新的 Task 执行分支，引用目标恢复点作为父节点。
6. 从二级快照重新构造新的三级 LangGraph State。
7. 用户重新输入，或从指定节点继续执行。
8. 新分支产生的新记录继续追加到二级 Memory。

旧分支、旧用户输入和旧业务结果保留，不原地修改。Task 默认展示当前活动分支，同时允许用户查看历史分支。

### 4.5 副作用限制

数据库内容版本、审批、作答、下载制品和外部调用不能仅靠恢复 State 撤销。因此二级 Memory 需要登记每一步副作用：

- 可安全重放。
- 不可变但可产生新版本。
- 外部副作用。
- 未知。

回滚后的新分支只能创建新的业务版本，不能删除或覆盖旧事实。存在未登记或不可安全处理的副作用时，系统应提示风险或拒绝回滚。

## 5. 三级 Memory：LangGraph 内存运行时

### 5.1 定位

三级 Memory 是一次执行期间的临时工作区。建议使用 LangGraph 的内存 checkpointer 或直接使用当前 State 运行，不配置数据库 saver。

包含：

- 当前节点和下一节点。
- 当前分支的临时 State。
- 从二级 Memory 加载的画像快照。
- 当前一轮的对话上下文。
- 节点间暂存结果和人工中断信息。

### 5.2 生命周期

1. worker 接到执行请求。
2. 从二级 Memory 读取目标恢复点。
3. 构造新的 LangGraph State 和内存运行时。
4. 执行到下一个稳定提交点或人工干预点。
5. 把可恢复信息写入二级 Memory。
6. 当前执行结束后释放三级 Memory。

如果 worker 在第 4 步崩溃，三级 Memory 可以丢失。重新投递时从最近一次成功提交的二级恢复点重新执行。因此所有节点必须具备幂等键或副作用去重能力。

### 5.3 与二级 Memory 的接口

三级 State 不能直接序列化后整包写入数据库。应由一个转换模块负责：

```text
二级恢复快照 --hydrate--> LangGraph State
LangGraph State --project--> 二级恢复快照
```

`hydrate` 负责版本校验、默认值和数据加载；`project` 只输出稳定、白名单、可长期兼容的字段。LangGraph 内部字段变化不应直接破坏历史 Task 的恢复能力。

## 6. 三级 Memory 的数据流

```text
一级 Memory：全局用户画像（数据库）
              │ 新 Task 读取
              ▼
二级 Memory：Task 创建记录 + 画像快照 + 工作流历史（数据库）
              │ hydrate
              ▼
三级 Memory：LangGraph State / 内存 checkpointer（进程内）
              │ 执行到稳定点
              ▼ project
二级 Memory：追加节点记录与可恢复快照（数据库）
              │
       ┌──────┴─────────┐
       │用户手动回滚     │Task 完成后反馈
       ▼                ▼
新执行分支          点赞 → 画像候选更新 → 一级 Memory 新版本
                        点踩 → 只记录反馈
```

## 7. 建议模块划分

- `ProfileMemory`：读取画像、创建 Task 画像快照、查询版本。
- `PreferenceUpdater`：根据点赞生成和校验标签变更。
- `TaskMemoryStore`：保存 Task 历史、节点记录、恢复快照和分支。
- `StateHydrator`：把二级恢复快照构造为三级 LangGraph State。
- `StateProjector`：把三级 State 投影成稳定的二级恢复快照。
- `TaskRollbackManager`：验证回滚、创建新分支和处理并发。
- `WorkflowEffectLedger`：登记数据库和外部副作用。
- `FeedbackRecorder`：记录点赞、点踩和画像更新结果。
- `PromptContextBuilder`：将画像快照安全注入 LLM。

工作流节点不直接读写画像表，也不直接拼装二级快照；它们只处理 State 和注入的业务接口。

## 8. 数据库区域与存储结构

### 8.1 逻辑区域

建议先使用同一个 PostgreSQL 实例，通过 schema 做逻辑隔离，不在第一阶段拆成多个数据库：

```text
memory_profile   一级 Memory：用户画像、标签版本、画像审计
memory_task      二级 Memory：Task 历史、消息、恢复点、分支、副作用、反馈
业务 schema       用户、课程、内容版本、审批、作答、制品等业务事实
进程内存          三级 Memory：LangGraph State，不进入 PostgreSQL
```

这样可以在一个事务中关联 Task、反馈和画像更新，同时避免 Memory 表与业务表混杂。附件、生成文件和大体积原始文档仍放对象存储，Memory 表只保存引用、摘要和校验值。

所有 Memory 数据以 `users` 为聚合根。关系型数据库通过外键表达“用户子表”结构：

```text
users
├── user_profiles
│   ├── profile_versions
│   │   └── profile_version_labels
│   └── profile_change_audits
├── user_knowledge_bases
│   └── knowledge_documents
│       └── knowledge_chunks (pgvector)
└── task_memories
    ├── task_profile_snapshots
    ├── task_branches
    │   ├── workflow_events
    │   ├── conversation_messages
    │   ├── restore_points
    │   └── workflow_effects
    └── task_feedback
```

根表直接使用 `user_id -> users.id`。高频子表也保存 `user_id`，并使用组合外键，例如 `(task_memory_id, user_id) -> task_memories(id, user_id)`，避免把甲用户的事件、消息或恢复点挂到乙用户的 Task Memory 下。所有查询必须先限定认证用户，再限定 Task、分支或画像。

### 8.2 一级 Memory 表

#### `memory_profile.user_profiles`

表示一个画像根对象，是 `users` 的一级子表：

| 字段 | 说明 |
| --- | --- |
| `id` | 画像 ID |
| `user_id` | 外键关联 `users.id`，与 scope 组成唯一键 |
| `scope_type` | `user` 或 `course` |
| `scope_id` | 用户或课程 ID，避免使用 NULL scope |
| `current_version_id` | 当前有效画像版本 |
| `status` | `active`、`revoked`、`erased` |
| `revision` | 乐观锁版本 |
| `created_at/updated_at` | 时间信息 |

唯一约束：`(user_id, scope_type, scope_id)`。

#### `memory_profile.profile_versions`

每次画像变化创建一个不可变版本，是用户画像的二级子表：

| 字段 | 说明 |
| --- | --- |
| `id` | 版本 ID |
| `user_id` | 所属用户，用于组合外键与权限过滤 |
| `profile_id` | 画像根对象 |
| `version_no` | 递增版本号 |
| `parent_version_id` | 上一版本 |
| `source_type` | `user_edit`、`task_like`、`admin` |
| `source_task_id` | 点赞来源 Task，可为空 |
| `change_summary` | 不含敏感原文的结构化摘要 |
| `created_by_id` | 操作者 |
| `created_at` | 创建时间 |

唯一约束：`(profile_id, version_no)`。

#### `memory_profile.profile_version_labels`

保存某一画像版本下的完整标签集合：

| 字段 | 说明 |
| --- | --- |
| `profile_version_id` | 所属版本 |
| `user_id` | 所属用户，必须与画像版本一致 |
| `label_key` | 稳定标签编码 |
| `label_value` | 受 schema 约束的 JSON 值 |
| `weight` | 建议范围 `0.00–1.00` |
| `confidence` | 建议范围 `0.00–1.00` |
| `source` | 标签来源 |
| `evidence_task_id` | 最近支持该标签的 Task |
| `status` | `active`、`suppressed` |

主键或唯一约束：`(profile_version_id, label_key)`。标签内容采用允许列表，不接受任意 prompt 文本。

#### `memory_profile.profile_change_audits`

追加式记录画像版本变化、点赞来源、规则校验结果、请求幂等键和内容 hash。审计表不重复保存敏感标签原文。

### 8.3 用户 RAG 向量区域

Python 侧统一使用 SQLAlchemy Async ORM 操作 PostgreSQL，使用 Alembic 管理表结构和 `vector` 扩展。普通增删改查和事务通过 ORM 完成；向量距离排序可使用 `pgvector` 的 SQLAlchemy 表达式或经过封装的查询仓储。

默认不为每个用户创建独立 PostgreSQL 数据库或独立向量服务实例，而是在同一 `memory_knowledge` schema 下，通过 `user_id` 外键和组合外键实现逻辑隔离。只有出现强合规、独立密钥或超大租户需求时，才考虑物理分库。

#### `memory_knowledge.user_knowledge_bases`

表示一个用户拥有的 RAG 知识区域：

| 字段 | 说明 |
| --- | --- |
| `id` | 知识库 ID |
| `user_id` | 外键关联 `users.id` |
| `name` | 用户可见名称 |
| `scope_type` | `private` 或 `course` |
| `scope_id` | 用户或课程 ID |
| `embedding_model` | 当前嵌入模型编码 |
| `embedding_dimension` | 向量维度 |
| `status` | active、rebuilding、disabled |
| `created_at/updated_at` | 时间信息 |

唯一约束：`(user_id, scope_type, scope_id, name)`；同时提供 `(id, user_id)` 唯一约束供子表使用组合外键。

#### `memory_knowledge.knowledge_documents`

| 字段 | 说明 |
| --- | --- |
| `id` | 文档 ID |
| `user_id` | 所属用户 |
| `knowledge_base_id` | 所属知识库 |
| `source_type` | upload、task_result、manual_note 等 |
| `source_ref` | 文件或业务对象引用 |
| `title` | 标题 |
| `content_hash` | 文档去重与完整性校验 |
| `status` | pending、ready、failed、deleted |
| `created_at/updated_at` | 时间信息 |

组合外键：`(knowledge_base_id, user_id) -> user_knowledge_bases(id, user_id)`。

#### `memory_knowledge.knowledge_chunks`

| 字段 | 说明 |
| --- | --- |
| `id` | Chunk ID |
| `user_id` | 所属用户，查询必须限定 |
| `knowledge_base_id` | 所属知识库 |
| `document_id` | 所属文档 |
| `chunk_index` | 文档内顺序 |
| `content` | 可检索正文 |
| `content_hash` | Chunk 去重 |
| `embedding` | `vector(N)` |
| `embedding_model` | 生成该向量的模型版本 |
| `metadata` | 有 schema 和大小限制的 JSON |
| `created_at` | 创建时间 |

组合外键必须同时校验 `user_id`、knowledge base 和 document，防止跨用户挂载向量。唯一约束可采用 `(document_id, chunk_index)` 或 `(document_id, content_hash)`。

ORM 模型中的向量字段可以使用：

```python
from pgvector.sqlalchemy import Vector

embedding: Mapped[list[float]] = mapped_column(Vector(1536), nullable=False)
```

RAG 查询必须把用户范围放在仓储接口内部，调用方不能绕过：

```python
async def search_user_knowledge(
    *, user_id: UUID, query_vector: list[float], limit: int
) -> list[KnowledgeHit]:
    statement = (
        select(KnowledgeChunk)
        .where(KnowledgeChunk.user_id == user_id)
        .order_by(KnowledgeChunk.embedding.cosine_distance(query_vector))
        .limit(limit)
    )
```

索引初期使用 `user_id` B-tree 加向量 HNSW/IVFFlat，并根据实际数据量验证带过滤条件的召回率和性能。规模增长后可对 chunks 按用户 hash 或租户分区，但用户量较小时不要提前为每个用户建立物理表或物理索引。

新 Task 启动时，一级画像决定检索偏好和召回预算；RAG 模块始终用认证用户 ID 或经过授权的课程 scope 检索。命中的 chunk ID、分数和引用写入二级 Task Memory，向量本身不复制到 Task 快照，三级 State 只保存本次命中的结构化上下文。

### 8.4 二级 Memory 表

#### `memory_task.task_memories`

一个 Task 对应一个二级 Memory 根对象，是 `users` 的一级子表，同时关联业务 Task：

| 字段 | 说明 |
| --- | --- |
| `id` | Task Memory ID |
| `task_id` | 业务 Task ID，唯一 |
| `user_id` | 外键关联 `users.id`，用于隔离、查询和删除 |
| `active_branch_id` | 当前活动分支 |
| `workflow_schema_version` | 工作流记录契约版本 |
| `state_schema_version` | 恢复快照契约版本 |
| `status` | 当前 Memory 状态 |
| `created_at/updated_at` | 时间信息 |

#### `memory_task.task_profile_snapshots`

保存新 Task 实际使用的画像上下文：

| 字段 | 说明 |
| --- | --- |
| `user_id` | 所属用户，与 Task Memory 组成组合外键 |
| `task_memory_id` | 所属 Task Memory |
| `profile_version_id` | 来源画像版本 |
| `selected_labels` | 经过筛选和预算裁剪的标签 JSON |
| `snapshot_hash` | 内容校验值 |
| `created_at` | 创建时间 |

该表保证 Task 可重复执行。用户执行画像擦除时，必须同时清理或加密销毁这里的副本。

#### `memory_task.task_branches`

每次首次运行或回滚产生一个执行分支：

| 字段 | 说明 |
| --- | --- |
| `id` | 分支 ID |
| `user_id` | 所属用户，与 Task Memory 组成组合外键 |
| `task_memory_id` | 所属 Task |
| `branch_no` | Task 内递增编号 |
| `parent_branch_id` | 来源分支，可为空 |
| `forked_from_restore_point_id` | 回滚目标 |
| `status` | `active`、`completed`、`failed`、`superseded` |
| `runtime_revision` | 阻断旧消息的执行代次 |
| `created_by_id` | 创建者 |
| `created_at` | 创建时间 |

唯一约束：`(task_memory_id, branch_no)`。

#### `memory_task.workflow_events`

追加式保存工作流记录：

| 字段 | 说明 |
| --- | --- |
| `id` | 事件 ID |
| `user_id` | 所属用户，用于 owner scope 与分区 |
| `task_memory_id/branch_id` | 所属 Task 与分支 |
| `sequence_no` | 分支内严格递增序号 |
| `event_type` | 节点开始、完成、人工等待、恢复、回滚等 |
| `node_key` | 稳定节点编码 |
| `actor_type/actor_id` | 系统、用户或 worker |
| `input_summary/output_summary` | 脱敏结构化摘要 |
| `payload` | 有 schema 和大小上限的 JSON |
| `idempotency_key` | 防止重复写入 |
| `created_at` | 创建时间 |

唯一约束：`(branch_id, sequence_no)` 和 `(branch_id, idempotency_key)`。

#### `memory_task.conversation_messages`

消息正文单独保存，避免恢复快照不断复制整段对话：

| 字段 | 说明 |
| --- | --- |
| `id` | 消息 ID |
| `user_id` | 所属用户，用于访问控制和数据擦除 |
| `task_memory_id/branch_id` | 所属范围 |
| `sequence_no` | 对话顺序 |
| `role` | user、assistant、system、tool |
| `content` | 加密或受访问控制的正文 |
| `content_hash` | 完整性校验 |
| `node_key` | 产生消息的节点 |
| `created_at` | 创建时间 |

工具密钥、认证信息和不可展示的内部 prompt 不写入该表。

#### `memory_task.restore_points`

这是用户回滚的核心表：

| 字段 | 说明 |
| --- | --- |
| `id` | 恢复点 ID |
| `user_id` | 所属用户，必须与 Task/分支一致 |
| `task_memory_id/branch_id` | 所属 Task 和分支 |
| `event_sequence_no` | 对应工作流事件位置 |
| `state_schema_version` | 快照 schema 版本 |
| `state_payload` | 可重建 LangGraph State 的白名单 JSON |
| `conversation_cursor` | 对话读取位置，而非复制所有消息 |
| `business_version_refs` | 内容、审批、作答等版本引用 |
| `state_hash` | 快照完整性校验 |
| `restorable` | 当前是否允许回滚 |
| `blocked_reason` | 不可回滚原因 |
| `created_at` | 创建时间 |

恢复点只保存应用级状态，不保存 LangGraph 内部 checkpoint blob。

`state_payload` 可以包含任务目标、当前阶段、必要中间结果 ID、画像快照引用、等待类型和下一步入口；不能包含 ORM、数据库连接、provider 实例或框架内部对象。

#### `memory_task.workflow_effects`

记录每个恢复点附近的副作用：资源类型、资源 ID、幂等键、可重放性和状态。回滚管理器根据该表判断是否允许从某个恢复点创建新分支。

#### `memory_task.task_feedback`

保存点赞/点踩：`user_id`、`task_id`、`branch_id`、`rating`、反馈文本、幂等键、画像更新状态和时间。它是 `users` 与 `task_memories` 的关联子表。只有活动分支完成后才能评价；同一用户对同一完成版本只能存在一个当前反馈。

### 8.5 三级 Memory 的内存区域

三级 Memory 不对应数据库 schema。每次执行使用独立的运行区域：

```text
runtime_key = task_id + branch_id + runtime_revision + delivery_id
```

该区域中保存 LangGraph State、内存 checkpointer、临时消息和节点结果。执行完成、进入稳定等待点或失败后释放。多 worker 之间不共享三级 Memory；任务转移到另一个 worker 时必须从二级恢复点重新 hydrate。

### 8.6 事务边界

建议三个关键事务：

1. **节点提交事务**：写 workflow event、conversation message、restore point、effect 引用，并推进分支 head。
2. **画像更新事务**：锁定画像 revision，写新 profile version 和完整标签集合，再切换 `current_version_id`。
3. **回滚事务**：锁定 Task Memory，验证目标恢复点和当前 head，创建新 branch，递增 runtime revision，再切换 `active_branch_id`。

LLM 调用和外部工具调用不应持有数据库事务。它们完成后以幂等键提交结果；崩溃时从最近一个已提交恢复点重跑。

### 8.7 数据隔离与索引

- 所有 Memory 表必须能够通过外键追溯到 `users.id`。
- 一级根表直接保存 `user_id`；高频子表同时保存 `user_id`，并以组合外键保证与父表一致。
- 所有 Task Memory 子表必须带 `task_memory_id`；分支内表还必须带 `branch_id`。
- 所有向量检索必须携带 `user_id` 或经过验证的课程 scope；不得只按向量相似度做全表查询。
- 主要索引：画像当前版本、Task 活动分支、分支事件序号、恢复点时间、反馈状态和待处理画像更新。
- 初期不分库、不分表；规模增长后优先对 `workflow_events` 和 `conversation_messages` 按时间做范围分区。
- 删除用户时通过 `user_id` 定位一级画像及二级画像快照、消息和恢复点，执行可审计擦除。
- 大文件和制品只保存引用，不写入 Memory JSON。

### 8.8 保留策略

- 一级当前画像保留到用户撤销或账号删除；历史版本按产品合规要求保留。
- 二级活动 Task 和用户命名的恢复点长期保留。
- 用户删除知识库或账号时，文档、chunks 和向量必须级联删除或进入可审计清理任务。
- 普通工作流事件、消息和未命名恢复点按配置保留期归档或删除。
- 删除恢复点前必须确认没有分支、反馈、审计或业务版本引用它。
- 三级 Memory 无保留期，执行结束立即释放。

## 9. 初步修改步骤

### 阶段一：定义稳定契约

1. 定义三级 Memory 的职责和生命周期。
2. 定义二级恢复快照的白名单字段与 schema version。
3. 定义 LangGraph State 与二级快照之间的 hydrate/project 契约。
4. 定义画像标签、权重、置信度和允许类型。
5. 定义稳定恢复点和“随时回滚”的产品边界。

### 阶段二：建设二级 Task Memory

1. 增加 Task 工作流记录、恢复快照、分支和人工干预记录。
2. 增加节点提交和恢复点目录。
3. 增加副作用登记、幂等键和业务版本关联。
4. 增加历史列表、恢复点预览和审计读取。

### 阶段三：切换三级运行时

1. 增加 `StateHydrator` 和 `StateProjector`。
2. 将 LangGraph checkpoint 后端切换为内存实现或无数据库运行方式。
3. worker 每次执行前从二级 Memory 重建 State。
4. 每次稳定节点完成后提交二级快照。
5. 增加崩溃重试和节点副作用去重测试。

### 阶段四：用户回滚

1. 增加恢复点列表和预览。
2. 增加用户手动回滚请求。
3. 创建新分支并从目标快照 hydrate 新 State。
4. 阻断旧分支的延迟消息和重复恢复。
5. 增加回滚后的重新输入和继续执行流程。

### 阶段五：一级画像与反馈闭环

1. 增加画像标签、版本和审计模型。
2. 新 Task 创建时生成画像快照并写入二级 Memory。
3. 增加 Task 点赞/点踩。
4. 点赞触发 LLM 画像候选生成和规则校验。
5. 通过后写入一级 Memory 新版本；点踩仅写二级反馈。

### 阶段六：验证与迁移

1. 验证进程重启后能从二级快照重建三级运行时。
2. 验证任一稳定恢复点均可生成新分支。
3. 验证旧分支事实、审批、作答和制品不被覆盖。
4. 验证点赞更新画像、点踩不改变画像。
5. 验证三级 Memory 不向数据库 saver 写入 LangGraph checkpoint。
6. 为现有 Task 设计兼容读取或一次性迁移策略。

## 10. 待确认的问题

1. 二级 Memory 是否保存所有稳定节点，还是只保存人工干预点和重要业务节点？
2. 对话正文是完整保留，还是只保存结构化消息和摘要？
3. 回滚后默认重新进入人工干预，还是允许从目标节点自动继续？
4. 画像更新是否需要用户再次确认标签候选？
5. 二级 Task 历史和一级画像分别保留多久？
6. 外部副作用存在时，是禁止回滚，还是允许创建新版本并提示用户？

## 11. 初步结论

推荐采用：

- **一级 Memory：数据库中的全局用户画像。**
- **二级 Memory：数据库中的 Task 工作流记录、应用级恢复快照和分支历史。**
- **三级 Memory：仅在内存中的 LangGraph 运行时 State。**

用户回滚依赖二级 Memory 重新构造三级运行时，不依赖 LangGraph 数据库 checkpoint。该方向确认后，再展开数据库模型、接口、状态机、迁移方案和测试矩阵。
