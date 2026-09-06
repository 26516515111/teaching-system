# Agent 用户偏好与 Task Checkpoint 回滚设计方案

> 状态：设计稿（建议先完成 Spike，再分阶段实现）
>
> 依据：当前仓库源码、数据库模型、测试和已完成的 Agent memory 调查；不修改现有业务代码。

## 1. 目标与边界

本方案为每个 Agent 任务增加两种能力：

1. 用户可以显式维护结构化偏好，例如语言、解释层级、输出格式和教师表达风格。
2. 每个 Task 可以浏览可恢复的 checkpoint，创建命名恢复点，并从历史恢复点生成新的执行分支。

这里的“回滚”是**从历史 checkpoint 分叉并继续执行**，不是删除或覆盖历史状态，也不是撤销已经产生的审批、作答、内容版本或外部副作用。业务事实保持追加式审计；Task 读模型只显示当前 active attempt。

非目标：自动推断偏好、跨用户共享记忆、把对话或完整 checkpoint 作为长期记忆、legacy 图的可分叉回滚、原地覆盖 checkpoint。

## 2. 当前实现约束

现有 Task 创建流程在同一事务中生成 `task-{UUID}` 的 `thread_id`、JSON 输入快照、dispatch outbox 和初始进度：[tasks/service.py:204-258](../../backend/src/teaching_learning/tasks/service.py#L204)。`WorkflowRunner.invoke` 和 `resume` 均通过同一个 `thread_id` 配置调用图：[workflows/common/runner.py:23-94](../../backend/src/teaching_learning/workflows/common/runner.py#L23)。生产 runner 在生命周期内创建 `AsyncPostgresSaver`、执行 `setup()` 并编译 V2/legacy 图：[workflows/common/runner.py:141-188](../../backend/src/teaching_learning/workflows/common/runner.py#L141)。

当前 `User` 已有 `grade`、`learning_level`、`subject`、`teaching_grade`、`teaching_style` 等注册资料字段，但没有版本化、同意和审计语义：[identity/models.py:22-45](../../backend/src/teaching_learning/identity/models.py#L22)。Task 只有一个唯一 `thread_id` 和输入快照：[assessments/models.py:45-125](../../backend/src/teaching_learning/assessments/models.py#L45)。因此需要增加执行分支身份，不能把当前 Task 状态简单覆盖为“回滚后状态”。

设计还必须承认 saver 与业务库不是一个事务：worker 先运行图，随后提交 Task、delivery 和进度投影；两者之间存在短暂不一致窗口：[workflows/jobs.py:302-355](../../backend/src/teaching_learning/workflows/jobs.py#L302)。第三方 saver 的 checkpoint 表也不应由 Alembic 直接读写。

## 3. 总体架构

```mermaid
flowchart LR
  U[用户偏好设置] --> PR[PreferenceRegistry]
  PR --> PV[(偏好同意/版本表)]
  T[Task] --> A[(WorkflowAttempt)]
  A --> B[(PreferenceBinding)]
  A --> CD[CheckpointDirectory]
  CD --> S[AsyncPostgresSaver adapter]
  W[Celery worker] --> RC[RollbackCoordinator]
  RC -->|同一 thread + checkpoint_id 分叉| S
  RC --> O[(rollback/execution outbox)]
  O --> W
  W --> G[WorkflowRunner]
  G -->|新分支| A
  T --> RM[Task read model: active attempt]
```

模块职责：

- `PreferenceRegistry`：验证 key、管理 consent、生成不可变版本、把版本绑定到 attempt，并输出受预算限制的 `PersonalizationContext`。
- `CheckpointDirectory`：通过 saver 公共接口枚举和精确读取 checkpoint，维护任务级引用、命名、摘要和修复状态；不暴露原始 state。
- `RollbackCoordinator`：在现有 Task advisory lock 和 outbox seam 上校验回滚资格、创建新 attempt、执行 checkpoint fork、切换 active attempt，并处理幂等和失败恢复。

三个模块都是深模块：调用者只学习少量接口，scope 合并、权限、版本冻结、第三方 saver 配置、并发和错误状态留在实现内部。生产使用 PostgreSQL/saver adapter，测试使用内存 adapter；两种 adapter 使 seam 真实且可测试。

## 4. 用户偏好设计

### 4.1 数据模型

不要继续扩展 `users` 的列，也不要使用一个无 schema 的“用户 prompt”。新增：

```text
preference_consents
  id, user_id, purpose, policy_version, granted_at, revoked_at, created_at

user_preferences
  id, user_id, scope_kind(user|course), scope_id, key, status,
  current_version, created_at, updated_at, revoked_at

user_preference_versions
  id, preference_id, version, value_jsonb, value_hash,
  source(explicit_user|confirmed_import), consent_id, created_by_id, created_at

workflow_attempt_preference_bindings
  attempt_id, preference_version_id, preference_key, scope_rank, bound_at

agent_control_audit_events
  id, actor_id, action, target_type, target_id, request_hash,
  before_version, after_version, value_hash, created_at
```

约束：

- `user_preferences` 唯一键为 `(user_id, scope_kind, scope_id, key)`；user scope 将 `scope_id` 固定为 `user_id`，避免 PostgreSQL `NULL` 唯一性漏洞。
- `user_preference_versions` 唯一 `(preference_id, version)`，版本内容 append-only，修改只能产生新版本。
- `scope_kind=course` 必须验证教师拥有课程或学生具有 active membership；当前仓库没有 Tenant 实体，不伪造 `tenant_id`。
- MVP 只允许注册表中的低敏感结构化 key：`output_language`、`explanation_level`、`response_format`、`teaching_style`、`feedback_strictness` 等。
- 每项值有类型、枚举和长度限制；拒绝自由文本指令、健康/身份敏感信息和未确认的自动推断。

### 4.2 接口

```python
class PreferenceRegistry(Protocol):
    async def change(self, actor: User, command: PreferenceChange) -> PreferenceVersion: ...
    async def revoke_or_erase(
        self, actor: User, preference_id: UUID, mode: Literal["revoke", "erase"]
    ) -> None: ...
    async def bind_for_attempt(
        self, task: Task, attempt_id: UUID, owner: User
    ) -> PreferenceBindingSet: ...
    async def resolve_prompt_context(
        self, attempt_id: UUID, now: datetime
    ) -> PersonalizationContext: ...
```

`bind_for_attempt` 在首次执行前记录用户/课程 scope 的具体版本 ID。普通偏好更新只影响新 attempt；同一 attempt 始终使用绑定版本，保证重试和回滚可复现。`resolve_prompt_context` 每次注入前重新检查 consent：撤销或擦除后返回空上下文，不继续使用已撤销偏好。

### 4.3 注入 seam

偏好不写入 `Task.input_snapshot`、`authenticated_profile` 或 LangGraph state，避免把可变个性化资料混入 checkpoint。worker 在 delivery 开始时解析 attempt binding，通过 `PersonalizedChatProvider` adapter 包装现有 `ChatProvider`，由统一 `PromptPolicy` 渲染：

```python
class PromptPolicy(Protocol):
    def render(
        self,
        template_id: str,
        base_messages: list[Message],
        context: PersonalizationContext,
    ) -> list[Message]: ...
```

优先级固定为：系统/安全约束 > 任务与课程事实 > 审批/作答事件 > 用户偏好。偏好只作为有界、分隔的数据块，不能成为 system instruction。MVP 限制为最多 12 项、每项 160 字符、总计 1,500 字符或约 400 token；裁剪次数写入审计，不记录原始敏感值。

当前 `_profile()` 会把 `learning_level`、`teaching_style` 等资料交给 `snapshot_invocation`，后者将完整 `authenticated_profile` 放入图 state：[workflows/jobs.py:279-289](../../backend/src/teaching_learning/workflows/jobs.py#L279) [workflows/common/runner.py:33-64](../../backend/src/teaching_learning/workflows/common/runner.py#L33)。因此 V3 状态契约必须改为最小 `ActorClaims(user_id, role)`；课程和任务事实按 ID 或必要快照传入，偏好只存在于 invocation runtime context。legacy checkpoint 不原地改写，继续按旧图读取并受整 thread 保留/清理策略管理。

## 5. Checkpoint 目录设计

### 5.1 原始状态与目录元数据分离

LangGraph saver 继续作为 checkpoint 原始状态的唯一来源。`CheckpointDirectory` 只保存可审计引用和安全摘要：

```text
workflow_attempts
  id, task_id, attempt_number, thread_id, architecture_version, role,
  status, source_attempt_id, forked_from_checkpoint_ref_id,
  head_checkpoint_ref_id, preference_binding_revision, created_by_id, created_at

task_checkpoint_refs
  id, task_id, attempt_id, thread_id, checkpoint_ns, checkpoint_id,
  parent_checkpoint_id, source, step, checkpoint_ts,
  summary_jsonb, state_digest, observed_at, catalog_status

task_checkpoint_labels
  id, task_id, checkpoint_ref_id, name, note, created_by_id,
  created_at, revoked_at
```

约束：

- `(thread_id, checkpoint_ns, checkpoint_id)` 唯一；`checkpoint_id` 必须来自 saver，应用不得生成。
- `summary_jsonb` 只允许状态白名单：节点、等待原因、Task/版本/attempt ID、公开结果摘要；不保存 `channel_values`、pending writes、认证 profile、答案或完整对话。
- 目录缺失时由 `repair(task_id)` 使用 saver 的 `alist`/`aget_tuple` 修复，不把第三方私有表当作应用契约。
- 用户可命名恢复点，但删除名称只撤销目录标签，不删除历史 checkpoint。

目录同步器在每次图调用返回后枚举“上次已观察 head 之后”的全部 checkpoint，而不是只记录最终 head；若进程在调用中崩溃，repair job 会补齐 saver 已成功写入但尚未进入目录的记录。这样能覆盖每个 Task 的完整图历史，同时不要求业务代码直接读取第三方表。

### 5.2 目录接口

```python
class CheckpointDirectory(Protocol):
    async def list(self, task_id: UUID, attempt_id: UUID | None = None) -> list[CheckpointSummary]: ...
    async def preview(self, checkpoint_ref_id: UUID) -> CheckpointPreview: ...
    async def label(self, command: NameCheckpoint) -> CheckpointLabel: ...
    async def repair(self, task_id: UUID) -> RepairResult: ...
```

`list` 和 `preview` 只能经过 owner/course scope；API 永不返回 saver blob。自动目录记录只在图调用成功后生成，稳定恢复点需满足“无运行中 delivery、状态可公开投影、图版本可用”条件。

## 6. 回滚与执行分支

### 6.1 数据模型

为 Task 增加 `active_attempt_id`、`runtime_revision`、`control_state`；为 delivery、resume outbox、进度、`ContentVersion`、Approval、AssessmentAttempt、Artifact 和错题保存逐步增加 `workflow_attempt_id`。

新增：

```text
rollback_requests
  id, task_id, source_attempt_id, target_checkpoint_ref_id,
  expected_active_attempt_id, expected_head_ref_id,
  idempotency_key, request_hash, status, error, created_by_id, created_at

workflow_execution_outbox
  id, rollback_request_id, target_attempt_id, status, published_at

workflow_effects
  id, task_id, attempt_id, checkpoint_ref_id, effect_key, kind,
  resource_type, resource_id, reversibility, status, details_hash, created_at
```

`workflow_effects` 是回滚安全判断的登记账本。所有内容版本、审批、评分、错题、制品和外部调用必须由各自 adapter 登记 effect；未登记的副作用默认为 `unknown`，MVP 拒绝回滚。

### 6.2 状态机

```text
active attempt (waiting|completed|failed)
  -> rollback_pending
  -> target attempt initializing
  -> queued -> running
  -> waiting|completed|failed
```

回滚只能从已停止的 attempt 发起；`queued`、`running`、软删除 Task 或有未处理不可逆副作用时返回 `409`。原 attempt 标记 `superseded`，历史 checkpoint 和业务事实保留。

### 6.3 端到端流程

1. API 以现有 owner scope、CSRF、Task advisory lock 验证请求，要求 `expected_active_attempt_id`、`expected_head_ref_id` 和 `Idempotency-Key`。
2. `RollbackCoordinator` 预览目标 ref，检查 Task/attempt/role/architecture version、business baseline hash 和 `workflow_effects`。
3. 一个事务写入 `rollback_requests`、目标 attempt、继承的 preference bindings、持久审计和 `workflow_execution_outbox`，并将 `control_state` 设为 `rollback_pending`。审批、答题和人工 resume 在此期间返回 `409`。
4. worker 在同一 Task advisory lock 下，通过 runner 的新接口，以 `thread_id + checkpoint_ns + checkpoint_id` 精确定位目标，而不是继续使用“同一 thread 的最新 checkpoint”。
5. 通过 LangGraph `aupdate_state(..., as_node="__copy__")` 或锁定版本验证过的等价接口创建 fork；返回的新 config 作为目标 attempt 的 head。不得复制第三方 saver 表或跨 thread 重写 state。
6. fork 成功后在业务事务中切换 `Task.active_attempt_id`、标记源 attempt 为 `superseded`、记录 head ref、发布 continuation outbox；后续 invoke/resume 都带 attempt/head 信息。
7. 新分支产生新的 ContentVersion/Approval/AssessmentAttempt 等事实，原记录只读保留；Task read model 仅投影 active attempt。

为阻断旧消息，所有 delivery、resume event 和 outbox 增加 `attempt_id` 与 `runtime_revision`。回滚成功后 revision 递增，旧 revision 的 worker 投递直接标记 `stale_attempt`，不调用图。

### 6.4 失败语义

- saver fork 成功但业务提交失败：rollback marker + repair job 找到已创建的 fork ref，重试复用，不创建第二分支。
- fork 失败：active attempt 不变，rollback request 标为 failed，历史仍可继续。
- 新分支执行失败：只标记目标 attempt failed，不删除源状态。
- business baseline 变化：返回 `rollback_stale_business_state`，要求重新 preview。
- worker 重投或重复 API：request/outbox/delivery 以 attempt + event/request ID 幂等。

## 7. API 草案

```text
GET    /api/me/preferences
PUT    /api/me/preferences/{key}              Idempotency-Key
POST   /api/me/preference-consent
DELETE /api/me/preference-consent
DELETE /api/me/preferences/{preference_id}?mode=revoke|erase

GET    /api/tasks/{task_id}/checkpoints
GET    /api/tasks/{task_id}/checkpoints/{checkpoint_ref_id}
POST   /api/tasks/{task_id}/checkpoints/{checkpoint_ref_id}/labels
DELETE /api/tasks/{task_id}/checkpoint-labels/{label_id}
POST   /api/tasks/{task_id}/rollback               Idempotency-Key
```

回滚请求：

```json
{
  "checkpoint_ref_id": "uuid",
  "expected_attempt_id": "uuid",
  "expected_head_checkpoint_ref_id": "uuid",
  "inherit_preference_bindings": true
}
```

写请求返回 `202` 和 rollback request/target attempt 标识；SSE 复用现有 Task progress 投影。任何接口均不允许客户端提交 checkpoint state 或 `Command(resume)` 原始载荷。

## 8. 实施顺序

1. 添加偏好 consent、版本、binding、key registry 和持久审计；暂不自动迁移 User 画像字段。
2. 添加 `workflow_attempts`、Task active attempt、checkpoint refs/labels 和 effect ledger；现有 Task 回填 attempt 1。
3. 实现 saver adapter、目录 repair 和只读 API；先验证列举、精确读取和摘要脱敏。
4. 让 delivery、resume outbox、进度和业务事实携带 attempt/revision；保留 task-only adapter 直到历史消息清空。
5. 覆盖内容、审批、评分、错题、制品和外部调用的 effect 登记。
6. 完成 rollback request/outbox/worker 和状态机，feature flag 只对通过 Spike 的 V2 图开启。
7. 完成历史数据 backfill、非空/外键/唯一约束，再考虑 legacy 的只读目录。

## 9. 验收标准

### 偏好

- 用户/课程 scope 合并、越权拒绝、版本更新、同一 attempt 版本冻结、consent 撤销和 erase 后不再注入。
- PromptPolicy 执行优先级、长度/token 预算、转义和裁剪审计；偏好值不出现在 checkpoint 或 API 原始 state。
- 同一用户更新偏好与 worker resume 并发时，attempt 仍使用绑定版本。

### Checkpoint 与回滚

- V2 teacher/student 在真实 PostgreSQL 下可枚举、命名、精确 preview；重启后目录可 repair。
- 命名、失败重试和回滚不减少、不更新历史 checkpoint。
- 回滚创建唯一 target attempt，源 attempt 可审计，Task 只投影 active attempt。
- 并发 rollback、审批/答题、重复 delivery 和 API 幂等均只有一个有效分支。
- saver 成功/业务提交失败、业务提交成功/worker 失败、分支失败和 stale baseline 均有确定状态。
- ContentVersion、Approval、AssessmentAttempt、Artifact、WrongBook effect 不被删除或覆盖。
- owner、课程成员、无关用户、软删除 Task 的访问矩阵全部有 API 测试。

## 10. 必做 Spike 与风险

在开启回滚 feature flag 前，必须用当前锁定依赖和真实 PostgreSQL 验证：

1. `aupdate_state(source_config, None, as_node="__copy__")` 是否保留 pending interrupt/writes、生成 `source="fork"` 并返回可继续执行的新 config。
2. fork 后 `ainvoke(None, config=...)` 和 `Command(resume=...)` 在审批/答题等待点的语义。
3. `aget_state_history`/`alist` 对 `checkpoint_ns`、嵌套子图、顺序和 parent 映射的行为。
4. runner 如何取得本 attempt 的精确 head，避免无 `checkpoint_id` 查询把其他分支误当成 head。
5. saver durability、catalog repair、业务提交和进程崩溃之间的恢复边界。
6. `adelete_thread()` 的整 thread 清理范围，以及软删除、保留期和法定保留策略。

主要风险是第三方 saver 只提供整 thread 删除、checkpoint schema 不由 Alembic 管理，以及 checkpoint 与业务副作用无法共享事务。MVP 应拒绝未登记 effect 的回滚，并优先完成 V2 PostgreSQL 恢复矩阵。

MVP 保留策略应明确为：Task 存续期间保留整条 thread；软删除后目录和回滚接口立即不可访问，经过配置化保留期且不存在 legal hold、活动 attempt 或待处理 outbox 时，后台作业调用 saver 的整 thread 删除能力并写持久审计。由于当前公共能力不支持安全的单 checkpoint 删除，不能承诺通过删除标签或过期目录记录释放原始 checkpoint 空间。
