# Agent Memory Three-Layer Architecture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 TeachingLearning 中实现基于 `AsyncPostgresStore + AsyncPostgresSaver + LangGraph State + SQLAlchemy ORM` 的三级 Agent Memory、用户反馈画像更新、checkpoint 历史 Review 与分支回滚。

**Architecture:** 一级 Semantic Memory 和二级 Episodic Memory 使用 `AsyncPostgresStore`；三级 Working/Checkpoint Memory 使用 LangGraph State 与 `AsyncPostgresSaver`；Task 权限、branch、feedback、rollback、outbox 和副作用继续以 ORM 为事实来源。所有 Store/Saver 操作隐藏在深 Module 后面，LangGraph 节点只读取冻结到 State 的 Memory snapshot，在线 consolidation 只处理当前 Episode。

**Tech Stack:** Python 3.12、FastAPI、SQLAlchemy 2、Alembic、Celery、LangGraph 0.6.11、langgraph-checkpoint-postgres 3.0.5、PostgreSQL/pgvector、Pydantic 2、React、TypeScript、TanStack Query、Vitest。

---

## 0. 实施边界与规范

实现前必须阅读：

- `docs/project/agent-memory-store-checkpoint-three-layer-architecture.md`
- `docs/project/agent-memory-episodic-semantic-analysis.md`
- `backend/src/teaching_learning/workflows/common/runner.py`
- `backend/src/teaching_learning/workflows/jobs.py`
- `backend/src/teaching_learning/tasks/service.py`
- `backend/src/teaching_learning/assessments/models.py`

必须保持以下不变量：

1. 一级 Semantic 和二级 Episodic 使用 PostgresStore。
2. checkpoint 属于三级，是完整执行恢复的唯一状态来源。
3. ORM 不复制完整 State、checkpoint 或 Episode。
4. 点赞触发画像候选；点踩只保存业务反馈。
5. 在线 consolidation 输入固定为当前画像、当前 Episode、允许 semantic key。
6. 历史 Episode 只用于 Task 开始时检索，不能传入 consolidation。
7. 回滚创建新 branch，不覆盖旧 checkpoint、Episode 或业务历史。
8. 当前项目 embedding 固定 4096 维，首期使用 flat 精确检索，不创建未经验证的 HNSW。
9. 只有 V2 新 Task 启用 Memory；legacy Task 保持只读兼容。
10. `tenant_id` 与 `user_id` 只能由认证上下文构造为 `MemoryScope`；请求体、Task input、模型输出和部署配置均不得覆盖身份作用域。
11. Episode 必须达到 `ready` 后才能执行画像 consolidation；同一 outbox 中并列发布不构成顺序保证。
12. Profile 的新增、编辑、删除和 consolidation 都通过不可变 revision + manifest 原子切换，不得原地删除 active revision Item。

## 1. 文件结构

新增后端文件：

```text
backend/src/teaching_learning/memory/
├── __init__.py
├── backend.py
├── namespaces.py
├── schemas.py
├── semantic_registry.py
├── prompt_context.py
├── semantic.py
├── episodic.py
├── episode_projection.py
├── structured_chat.py
├── consolidation.py
├── history.py
├── rollback.py
├── models.py
├── outbox.py
├── jobs.py
├── router.py
├── retention.py
└── cli.py
```

新增前端文件：

```text
frontend/src/features/memory/ProfileMemoryPage.tsx
frontend/src/features/memory/ProfileLabelEditor.tsx
frontend/src/features/tasks/TaskFeedbackControls.tsx
frontend/src/features/tasks/CheckpointHistoryPanel.tsx
frontend/src/features/tasks/RollbackDialog.tsx
```

Module Interface：

```python
class SemanticMemory:
    async def load_task_snapshot(self, *, scope: MemoryScope, task_type: str) -> SemanticSnapshot: ...
    async def list_profile(self, *, scope: MemoryScope) -> UserProfileView: ...
    async def apply_user_edit(self, command: ProfileEdit) -> ProfileUpdateResult: ...
    async def apply_consolidation(self, command: ConsolidationCommand) -> ProfileUpdateResult: ...


class EpisodicMemory:
    async def project_episode(self, facts: EpisodeFacts) -> Episode: ...
    async def get_episode(self, *, scope: MemoryScope, ref: EpisodeRef) -> Episode | None: ...
    async def search(self, query: EpisodeQuery) -> list[RetrievedEpisode]: ...


class CheckpointHistoryReader:
    async def list_history(self, task: OwnedTask, *, limit: int, before: str | None) -> ReviewPage: ...
    async def check_restorability(self, task: OwnedTask, checkpoint_id: str) -> Restorability: ...


class RollbackCoordinator:
    async def request(self, command: RollbackCommand) -> RollbackRequest: ...
    async def execute(self, request_id: UUID) -> RollbackOutcome: ...


@dataclass(frozen=True)
class MemoryScope:
    """只能由认证 Adapter 创建，Memory Module 的调用者不能自行拼接身份字段。"""
    tenant_id: UUID
    user_id: UUID
```

`MemoryScope` 是认证与 Memory Module 之间的唯一身份 seam。FastAPI route、Celery job 和 workflow job 都必须通过 `AuthenticatedMemoryScopeFactory` 从已验证的用户、Task 所有权或受签名 job payload 恢复该对象；`MEMORY_TENANT_SCOPE` 不参与权限或 namespace 构造。

## Task 1: 固定 PostgresStore / Saver 公共契约

**Files:**
- Create: `backend/tests/integration/test_memory_store_contract.py`
- Create: `backend/tests/integration/test_checkpoint_time_travel_contract.py`
- Create: `docs/architecture/adr/001-agent-memory-store-saver-contract.md`

- [ ] **Step 1: 编写 Store setup、精确读写、搜索和删除失败测试**

```python
@pytest.mark.asyncio
async def test_postgres_store_supports_4096_dimension_flat_search(
    postgres_url: str,
    fake_embedding_provider: FakeEmbeddingProvider,
) -> None:
    async def embed(texts: list[str]) -> list[list[float]]:
        return await fake_embedding_provider.embed(texts)

    manager = AsyncPostgresStore.from_conn_string(
        postgres_url,
        index={
            "dims": 4096,
            "embed": embed,
            "distance_type": "cosine",
            "ann_index_config": {"kind": "flat"},
        },
    )
    async with manager as store:
        await store.setup()
        namespace = ("memory", "episodic", "episodes", "default", "user-1", "lesson_plan")
        await store.aput(
            namespace,
            "episode:1",
            {"intent": "简洁教案", "summary": "用户偏好简洁输出"},
            index=["intent", "summary"],
        )
        result = await store.asearch(namespace, query="简短教案", limit=3)
        assert [item.key for item in result] == ["episode:1"]
        await store.adelete(namespace, "episode:1")
        assert await store.aget(namespace, "episode:1") is None
```

- [ ] **Step 2: 运行 Store 契约测试并确认它在 setup 或 fixture 缺失处失败**

Run: `cd backend; uv run pytest tests/integration/test_memory_store_contract.py -v`

Expected: FAIL，错误明确指出缺少 `postgres_url`/fixture 或 Store 初始化契约尚未接入；不能以 skip 通过。

- [ ] **Step 3: 编写 checkpoint history、fork 和 thread 删除契约测试**

```python
@pytest.mark.asyncio
async def test_checkpoint_can_fork_without_overwriting_history(postgres_saver: object) -> None:
    graph = build_contract_graph(checkpointer=postgres_saver)
    base = {"configurable": {"thread_id": "memory-contract-thread"}}
    await graph.ainvoke({"value": 1, "branch_id": "branch-1"}, config=base)
    history = [snapshot async for snapshot in graph.aget_state_history(base)]
    target = history[-1]
    fork = await graph.aupdate_state(
        target.config,
        {"branch_id": "branch-2", "value": 10},
        as_node="increment",
    )
    await graph.ainvoke(None, config=fork)
    final_history = [snapshot async for snapshot in graph.aget_state_history(base)]
    assert any(item.values.get("branch_id") == "branch-1" for item in final_history)
    assert any(item.values.get("branch_id") == "branch-2" for item in final_history)
```

- [ ] **Step 4: 实现测试 fixture 和最小 contract graph**

```python
class ContractState(TypedDict):
    value: int
    branch_id: str


def build_contract_graph(*, checkpointer: object) -> object:
    graph = StateGraph(ContractState)
    graph.add_node("increment", lambda state: {"value": state["value"] + 1})
    graph.add_edge(START, "increment")
    graph.add_edge("increment", END)
    return graph.compile(checkpointer=checkpointer)
```

- [ ] **Step 5: 运行两个契约测试**

Run: `cd backend; uv run pytest tests/integration/test_memory_store_contract.py tests/integration/test_checkpoint_time_travel_contract.py -v`

Expected: PASS；测试输出确认 flat search、history、fork 和 delete thread 公共接口可用。

- [ ] **Step 6: 写 ADR 固定验证结果**

```markdown
# ADR-001: Agent Memory Store/Saver Contract

- Semantic/Episodic 使用 AsyncPostgresStore。
- Working checkpoint 使用 AsyncPostgresSaver。
- Episode 向量首期使用 4096 维 flat search。
- 业务代码只使用 aget/aput/asearch/adelete、aget_state_history、aupdate_state 和 adelete_thread。
- 不查询 Store/Saver 私有表。
```

- [ ] **Step 7: 提交契约 Spike**

```powershell
git add backend/tests/integration/test_memory_store_contract.py backend/tests/integration/test_checkpoint_time_travel_contract.py docs/architecture/adr/001-agent-memory-store-saver-contract.md
git commit -m "test: lock agent memory store and saver contracts"
```

## Task 2: 增加 Memory 配置、namespace 和 Schema

**Files:**
- Create: `backend/src/teaching_learning/memory/__init__.py`
- Create: `backend/src/teaching_learning/memory/namespaces.py`
- Create: `backend/src/teaching_learning/memory/scope.py`
- Create: `backend/src/teaching_learning/memory/schemas.py`
- Create: `backend/src/teaching_learning/memory/semantic_registry.py`
- Modify: `backend/src/teaching_learning/config.py`
- Test: `backend/tests/unit/memory/test_namespaces.py`
- Test: `backend/tests/unit/memory/test_scope.py`
- Test: `backend/tests/unit/memory/test_schemas.py`
- Test: `backend/tests/unit/test_config.py`

- [ ] **Step 1: 写 namespace 信任边界测试**

```python
def test_episode_namespace_is_server_scoped() -> None:
    builder = MemoryNamespace()
    scope = MemoryScope(tenant_id=TENANT_ID, user_id=USER_ID)
    assert builder.episodes(scope=scope, task_type="lesson_plan") == (
        "memory", "episodic", "episodes", str(TENANT_ID), str(USER_ID), "lesson_plan"
    )


def test_namespace_rejects_unknown_task_type() -> None:
    builder = MemoryNamespace()
    with pytest.raises(ValueError, match="invalid_memory_task_type"):
        builder.episodes(scope=authenticated_scope(), task_type="../../other-user")


def test_scope_factory_ignores_request_identity_fields() -> None:
    scope = AuthenticatedMemoryScopeFactory().from_user(
        authenticated_user(tenant_id=TENANT_ID, user_id=USER_ID),
        untrusted={"tenant_id": str(OTHER_TENANT), "user_id": str(OTHER_USER)},
    )
    assert scope == MemoryScope(tenant_id=TENANT_ID, user_id=USER_ID)
```

- [ ] **Step 2: 运行 namespace 测试确认失败**

Run: `cd backend; uv run pytest tests/unit/memory/test_namespaces.py -v`

Expected: FAIL with `ModuleNotFoundError: teaching_learning.memory.namespaces`。

- [ ] **Step 3: 实现唯一 namespace builder**

```python
ALLOWED_TASK_TYPES = frozenset({
    "student_review", "teacher_prep", "lesson_plan", "teacher_exercise",
    "review_material", "teacher_homework", "self_exercise",
})


@dataclass(frozen=True)
class MemoryNamespace:
    def episodes(self, *, scope: MemoryScope, task_type: str) -> tuple[str, ...]:
        if task_type not in ALLOWED_TASK_TYPES:
            raise ValueError("invalid_memory_task_type")
        return (
            "memory", "episodic", "episodes",
            str(scope.tenant_id), str(scope.user_id), task_type,
        )

    def user_profile(self, *, scope: MemoryScope) -> tuple[str, ...]:
        return ("memory", "semantic", "user_profile", str(scope.tenant_id), str(scope.user_id))

    def agent_guidance(self, *, tenant_id: UUID, task_type: str) -> tuple[str, ...]:
        if task_type not in ALLOWED_TASK_TYPES:
            raise ValueError("invalid_memory_task_type")
        return ("memory", "semantic", "agent_guidance", str(tenant_id), task_type)

    def critiques(self, *, scope: MemoryScope, task_id: UUID) -> tuple[str, ...]:
        return ("memory", "episodic", "critiques", str(scope.tenant_id), str(scope.user_id), str(task_id))
```

- [ ] **Step 4: 写严格 Store Item Schema 测试**

```python
def test_profile_label_separates_weight_confidence_and_support() -> None:
    label = ProfileLabel.model_validate({
        "schema_version": 1,
        "semantic_key": "output.lesson_plan.verbosity",
        "value": "concise",
        "scope": "lesson_plan",
        "origin": "inferred",
        "status": "active",
        "pinned": False,
        "profile_revision": 1,
        "preference_weight": 0.5,
        "confidence": 0.55,
        "support_count": 1,
        "contradiction_count": 0,
        "source_episode_refs": ["episode-1"],
    })
    assert label.preference_weight == 0.5
    assert label.confidence == 0.55
    assert label.support_count == 1
```

- [ ] **Step 5: 实现 Pydantic Schema 和 semantic registry**

```python
class ProfileLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    semantic_key: str
    value: str
    scope: str
    origin: Literal["user_explicit", "inferred"]
    status: Literal["active", "disabled"] = "active"
    pinned: bool = False
    profile_revision: int = Field(ge=1)
    preference_weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    support_count: int = Field(ge=0)
    contradiction_count: int = Field(ge=0)
    last_confirmed_at: datetime | None = None
    last_source_task_id: UUID | None = None
    source_episode_refs: list[str] = Field(default_factory=list, max_length=20)


class ProfileManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    active_revision: int = Field(ge=0)
    active_semantic_keys: list[str]
    content_hash: str
    updated_at: datetime


class SemanticSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    profile_revision: int | None
    labels: list[ProfileLabel]
    guidance: list[dict[str, JsonValue]] = Field(default_factory=list)
    captured_at: datetime
    snapshot_hash: str
    degraded: bool = False

    @classmethod
    def empty(cls) -> "SemanticSnapshot":
        captured = utc_now()
        return cls(
            profile_revision=None,
            labels=[],
            captured_at=captured,
            snapshot_hash=sha256(b"[]").hexdigest(),
        )

    @classmethod
    def build(cls, revision: int, labels: list[ProfileLabel]) -> "SemanticSnapshot":
        ordered = sorted(labels, key=lambda item: item.semantic_key)
        encoded = json.dumps(
            [item.model_dump(mode="json") for item in ordered],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return cls(
            profile_revision=revision,
            labels=ordered,
            captured_at=utc_now(),
            snapshot_hash=sha256(encoded.encode()).hexdigest(),
        )


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_id: str
    type: Literal["user_instruction", "actual_result", "user_feedback", "business_validation"]
    value: str
    eligible_for_consolidation: bool


class CheckpointRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: str
    checkpoint_ns: str = ""
    checkpoint_id: str


class Episode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    episode_id: UUID
    task_id: UUID
    branch_id: UUID
    user_id: UUID
    task_type: str
    intent: str
    constraints: list[str]
    interventions: list[dict[str, JsonValue]]
    evidence: list[EvidenceItem]
    outcome: Literal["completed", "failed", "needs_attention", "cancelled"]
    outcome_summary: str
    feedback: Literal["positive", "negative"] | None
    feedback_id: UUID | None = None
    salience: float = Field(ge=0, le=1)
    checkpoint_refs: dict[str, CheckpointRef | None]
    projection_revision: int = Field(ge=1)
    episode_status: Literal["pending", "ready", "failed", "stale"]
    episode_generated_at: datetime
    eligible_for_profile_update: bool = False
    task_archived: bool = False
    occurred_at: datetime


class RetrievedEpisode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    episode_id: UUID
    scope: MemoryScope
    task_type: str
    summary: str
    episode_status: Literal["ready"]
    task_archived: bool = False
    relevance: float = Field(ge=0, le=1)
    recency: float = Field(ge=0, le=1)
    salience: float = Field(ge=0, le=1)
    final_score: float = Field(default=0, ge=0, le=1)


class EpisodeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: UUID
    task_type: str
    text: str
    limit: int = Field(ge=1, le=10)
    relevance_threshold: float = Field(ge=0, le=1)


SEMANTIC_REGISTRY = {
    "output.lesson_plan.verbosity": SemanticDefinition(
        scopes=frozenset({"lesson_plan", "teacher_prep"}),
        values=frozenset({"concise", "detailed"}),
    ),
    "output.exercise.difficulty": SemanticDefinition(
        scopes=frozenset({"teacher_exercise", "self_exercise"}),
        values=frozenset({"easy", "medium", "hard"}),
    ),
}
```

- [ ] **Step 6: 增加 Settings 并验证边界**

```python
memory_enabled: bool = False
memory_episode_retrieval_enabled: bool = False
memory_episode_top_k: Annotated[int, Field(ge=1, le=10)] = 3
memory_episode_relevance_threshold: Annotated[float, Field(ge=0, le=1)] = 0.72
memory_context_max_chars: PositiveInt = 16_384
memory_profile_max_weight_delta: Annotated[float, Field(gt=0, le=0.1)] = 0.05
memory_profile_initial_confidence: Annotated[float, Field(gt=0, le=1)] = 0.55
```

- [ ] **Step 7: 运行单元测试**

Run: `cd backend; uv run pytest tests/unit/memory/test_namespaces.py tests/unit/memory/test_scope.py tests/unit/memory/test_schemas.py tests/unit/test_config.py -v`

Expected: PASS。

- [ ] **Step 8: 提交配置和契约类型**

```powershell
git add backend/src/teaching_learning/config.py backend/src/teaching_learning/memory backend/tests/unit/memory backend/tests/unit/test_config.py
git commit -m "feat: define agent memory namespaces and schemas"
```

## Task 3: 建立 ORM branch、feedback、rollback 和 outbox

**Files:**
- Create: `backend/src/teaching_learning/memory/models.py`
- Create: `backend/alembic/versions/0017_agent_memory_business_facts.py`
- Modify: `backend/src/teaching_learning/assessments/models.py`
- Modify: `backend/alembic/env.py`
- Test: `backend/tests/integration/test_memory_business_models.py`

- [ ] **Step 1: 写跨 Task branch 关联必须失败的数据库测试**

```python
async def test_feedback_cannot_reference_another_tasks_branch(session: AsyncSession) -> None:
    first, second = await create_two_owned_tasks(session)
    second_branch = await create_initial_branch(session, second)
    session.add(TaskFeedback(
        task_id=first.id,
        branch_id=second_branch.id,
        actor_id=first.owner_id,
        rating="positive",
        target_kind="task_result",
        target_ref="result-1",
        result_fingerprint="0" * 64,
        idempotency_key="feedback-cross-task",
        request_hash="1" * 64,
        episode_id=uuid4(),
        profile_update_status="pending",
    ))
    with pytest.raises(IntegrityError):
        await session.commit()
```

- [ ] **Step 2: 运行测试确认模型不存在**

Run: `cd backend; uv run pytest tests/integration/test_memory_business_models.py -v`

Expected: FAIL with import/model error。

- [ ] **Step 3: 实现四个 ORM Model**

```python
class TaskBranch(UUIDTimestampMixin, Base):
    __tablename__ = "task_branches"
    __table_args__ = (
        UniqueConstraint("task_id", "branch_no", name="uq_task_branches_number"),
        UniqueConstraint("task_id", "id", name="uq_task_branches_task_id_id"),
        ForeignKeyConstraint(
            ["task_id", "parent_branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_branches_parent_same_task",
            ondelete="RESTRICT",
        ),
        CheckConstraint("branch_no > 0", name="ck_task_branches_number_positive"),
    )
    task_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="CASCADE"))
    branch_no: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_branch_id: Mapped[UUID | None] = mapped_column(Uuid)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    fork_checkpoint_ns: Mapped[str | None] = mapped_column(String(255))
    fork_checkpoint_id: Mapped[str | None] = mapped_column(String(255))
    runtime_revision: Mapped[str] = mapped_column(String(100), nullable=False)
    created_by_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaskFeedback(UUIDTimestampMixin, Base):
    __tablename__ = "task_feedback"
    __table_args__ = (
        ForeignKeyConstraint(
            ["task_id", "branch_id"],
            ["task_branches.task_id", "task_branches.id"],
            name="fk_task_feedback_branch_same_task",
            ondelete="CASCADE",
        ),
        UniqueConstraint("actor_id", "idempotency_key", name="uq_task_feedback_actor_key"),
        UniqueConstraint(
            "task_id", "branch_id", "actor_id", "target_kind", "target_ref",
            name="uq_task_feedback_target",
        ),
        UniqueConstraint(
            "task_id", "branch_id", "actor_id", "target_kind", "result_fingerprint",
            name="uq_task_feedback_result_fingerprint",
        ),
        CheckConstraint("rating IN ('positive', 'negative')", name="ck_task_feedback_rating"),
    )
    task_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    branch_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rating: Mapped[str] = mapped_column(String(16), nullable=False)
    target_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    target_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    result_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    episode_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    profile_update_status: Mapped[str] = mapped_column(String(32), nullable=False)
    profile_revision: Mapped[int | None] = mapped_column(Integer)


class TaskRollbackRequest(UUIDTimestampMixin, Base):
    __tablename__ = "task_rollback_requests"
    __table_args__ = (
        UniqueConstraint("task_id", "actor_id", "idempotency_key", name="uq_task_rollback_key"),
        CheckConstraint("mode IN ('replay', 'patch')", name="ck_task_rollback_mode"),
    )
    task_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    source_branch_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    new_branch_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    target_thread_id: Mapped[str] = mapped_column(String(100), nullable=False)
    target_checkpoint_ns: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    target_checkpoint_id: Mapped[str] = mapped_column(String(255), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    input_patch: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    runtime_revision: Mapped[str] = mapped_column(String(100), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    error: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MemoryWorkOutbox(UUIDTimestampMixin, Base):
    __tablename__ = "memory_work_outbox"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_memory_work_outbox_dedupe"),
        Index("ix_memory_work_outbox_pending", "status", "next_attempt_at"),
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    task_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("tasks.id", ondelete="CASCADE"))
    branch_id: Mapped[UUID | None] = mapped_column(Uuid)
    feedback_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("task_feedback.id", ondelete="CASCADE"))
    depends_on_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("memory_work_outbox.id", ondelete="RESTRICT")
    )
    user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    last_error: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
```

dispatcher 只领取 `depends_on_id IS NULL` 或依赖行已为 `completed` 的记录；依赖行为 `failed/dead` 时，下游保持 `blocked` 并报警，不能把“同一事务插入两行”解释为执行顺序。

- [ ] **Step 4: 给 Task 增加 active branch 关系**

```python
active_branch_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
```

迁移中增加：

```python
op.create_unique_constraint("uq_tasks_id_owner_id", "tasks", ["id", "owner_id"])
op.add_column("tasks", sa.Column("active_branch_id", sa.Uuid(), nullable=True))
```

- [ ] **Step 5: 编写 0017 回填初始 branch**

```python
op.execute("""
INSERT INTO task_branches (
    id, task_id, branch_no, reason, status, runtime_revision,
    created_by_id, created_at, updated_at
)
SELECT
    gen_random_uuid(), id, 1, 'initial',
    CASE WHEN status = 'failed' THEN 'failed'
         WHEN status = 'completed' THEN 'completed'
         ELSE 'active' END,
    CASE WHEN input_snapshot->>'workflow_architecture_version' = '2' THEN 'v2' ELSE 'legacy' END,
    owner_id, created_at, updated_at
FROM tasks
""")
op.execute("""
UPDATE tasks SET active_branch_id = task_branches.id
FROM task_branches
WHERE task_branches.task_id = tasks.id AND task_branches.branch_no = 1
""")
```

- [ ] **Step 6: 运行迁移往返和模型测试**

Run: `cd backend; uv run alembic upgrade head; uv run pytest tests/integration/test_memory_business_models.py -v; uv run alembic downgrade -1; uv run alembic upgrade head`

Expected: 全部 PASS；downgrade/upgrade 不影响既有 Task 行。

- [ ] **Step 7: 提交 ORM 骨架**

```powershell
git add backend/src/teaching_learning/memory/models.py backend/src/teaching_learning/assessments/models.py backend/alembic/env.py backend/alembic/versions/0017_agent_memory_business_facts.py backend/tests/integration/test_memory_business_models.py
git commit -m "feat: add task branch and memory business facts"
```

## Task 4: 实现 MemoryBackend 和进程生命周期

**Files:**
- Create: `backend/src/teaching_learning/memory/backend.py`
- Create: `backend/src/teaching_learning/memory/cli.py`
- Modify: `backend/src/teaching_learning/workflows/common/runner.py`
- Test: `backend/tests/integration/test_memory_backend.py`

- [ ] **Step 1: 写 backend 打开 Store/Saver 且关闭资源的测试**

```python
async def test_memory_backend_opens_store_and_saver(postgres_url: str) -> None:
    backend = MemoryBackend(postgres_url, embedding_provider=FakeEmbeddingProvider())
    async with backend.open(setup=True) as opened:
        assert opened.store is not None
        assert opened.saver is not None
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/integration/test_memory_backend.py -v`

Expected: FAIL with `MemoryBackend` import error。

- [ ] **Step 3: 实现 backend context manager**

```python
@dataclass(frozen=True)
class OpenedMemoryBackend:
    store: AsyncPostgresStore
    saver: AsyncPostgresSaver


class MemoryBackend:
    def __init__(self, postgres_url: str, *, embedding_provider: EmbeddingProvider) -> None:
        self._postgres_url = postgres_url
        self._embedding_provider = embedding_provider

    @asynccontextmanager
    async def open(self, *, setup: bool = False) -> AsyncIterator[OpenedMemoryBackend]:
        async def embed(texts: list[str]) -> list[list[float]]:
            return await self._embedding_provider.embed(texts)

        store_manager = AsyncPostgresStore.from_conn_string(
            self._postgres_url,
            index={
                "dims": self._embedding_provider.dimension,
                "embed": embed,
                "distance_type": "cosine",
                "ann_index_config": {"kind": "flat"},
            },
        )
        saver_manager = AsyncPostgresSaver.from_conn_string(self._postgres_url)
        async with store_manager as store, saver_manager as saver:
            if setup:
                await store.setup()
                await saver.setup()
            yield OpenedMemoryBackend(store=store, saver=saver)
```

- [ ] **Step 4: 增加 setup/health CLI**

```python
async def setup_memory() -> None:
    settings = get_settings()
    backend = build_memory_backend(settings)
    async with backend.open(setup=True) as opened:
        await opened.store.alist_namespaces(limit=1)


if __name__ == "__main__":
    asyncio.run(setup_memory())
```

- [ ] **Step 5: 从 Runner 删除每 delivery 的无条件 setup**

将 `PostgresWorkflowRunner.__aenter__` 中 `await saver.setup()` 改为仅由显式 `setup_on_open` 配置控制；生产默认 false，测试可 true。

- [ ] **Step 6: 运行 backend 和 checkpoint 回归测试**

Run: `cd backend; uv run pytest tests/integration/test_memory_backend.py tests/integration/test_checkpoint_recovery.py -v`

Expected: PASS。

- [ ] **Step 7: 提交生命周期 Module**

```powershell
git add backend/src/teaching_learning/memory/backend.py backend/src/teaching_learning/memory/cli.py backend/src/teaching_learning/workflows/common/runner.py backend/tests/integration/test_memory_backend.py
git commit -m "feat: add postgres memory backend lifecycle"
```

## Task 5: 实现 SemanticMemory 和固定 snapshot

**Files:**
- Create: `backend/src/teaching_learning/memory/semantic.py`
- Create: `backend/src/teaching_learning/memory/prompt_context.py`
- Test: `backend/tests/unit/memory/test_semantic.py`
- Test: `backend/tests/unit/memory/test_prompt_context.py`

- [ ] **Step 1: 写空画像和 scope 过滤测试**

```python
async def test_load_task_snapshot_filters_labels_by_scope(store: InMemoryStore) -> None:
    memory = SemanticMemory(store, MemoryNamespace("default"))
    user_id = uuid4()
    await seed_profile(memory, user_id, {
        "output.lesson_plan.verbosity": "concise",
        "output.exercise.difficulty": "hard",
    })
    snapshot = await memory.load_task_snapshot(scope=scope_for(user_id), task_type="lesson_plan")
    assert [item.semantic_key for item in snapshot.labels] == [
        "output.lesson_plan.verbosity"
    ]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/unit/memory/test_semantic.py -v`

Expected: FAIL with SemanticMemory import error。

- [ ] **Step 3: 实现 manifest + immutable version 读取**

```python
async def load_task_snapshot(self, *, user_id: UUID, task_type: str) -> SemanticSnapshot:
    namespace = self._namespaces.user_profile(scope=scope)
    manifest_item = await self._store.aget(namespace, "manifest")
    if manifest_item is None:
        return SemanticSnapshot.empty()
    manifest = ProfileManifest.model_validate(manifest_item.value)
    labels: list[ProfileLabel] = []
    for semantic_key in manifest.active_semantic_keys:
        item = await self._store.aget(
            namespace,
            f"version:{manifest.active_revision}:label:{semantic_key}",
        )
        if item is None:
            raise RuntimeError("profile_manifest_incomplete")
        label = ProfileLabel.model_validate(item.value)
        definition = SEMANTIC_REGISTRY.get(label.semantic_key)
        if definition is not None and task_type in definition.scopes and label.status == "active":
            labels.append(label)
    return SemanticSnapshot.build(manifest.active_revision, labels)
```

- [ ] **Step 4: 写 prompt 优先级和预算测试**

```python
def test_prompt_context_prefers_task_input_and_respects_budget() -> None:
    rendered = MemoryPromptContext(max_chars=200).render(
        task_input={"verbosity": "detailed"},
        snapshot=semantic_snapshot("concise"),
        episodes=[retrieved_episode("concise")],
    )
    assert "本次任务明确要求: detailed" in rendered
    assert len(rendered) <= 200
```

- [ ] **Step 5: 实现唯一 Memory-to-prompt renderer**

```python
@dataclass(frozen=True)
class MemoryPromptContext:
    max_chars: int

    def render(self, *, task_input: dict[str, object], snapshot: SemanticSnapshot, episodes: list[RetrievedEpisode]) -> str:
        sections = [
            self._task_requirements(task_input),
            self._profile(snapshot),
            self._episodes(episodes),
        ]
        return "\n\n".join(section for section in sections if section)[: self.max_chars]
```

- [ ] **Step 6: 运行 Semantic 单元测试**

Run: `cd backend; uv run pytest tests/unit/memory/test_semantic.py tests/unit/memory/test_prompt_context.py -v`

Expected: PASS。

- [ ] **Step 7: 提交 Semantic Module**

```powershell
git add backend/src/teaching_learning/memory/semantic.py backend/src/teaching_learning/memory/prompt_context.py backend/tests/unit/memory/test_semantic.py backend/tests/unit/memory/test_prompt_context.py
git commit -m "feat: load fixed semantic memory snapshots"
```

## Task 6: 创建初始 branch 并把 snapshot 注入 V2 State

**Files:**
- Modify: `backend/src/teaching_learning/tasks/service.py`
- Modify: `backend/src/teaching_learning/workflows/common/runner.py`
- Modify: `backend/src/teaching_learning/workflows/jobs.py`
- Modify: `backend/src/teaching_learning/workflows/teacher/teacher_state.py`
- Modify: `backend/src/teaching_learning/workflows/student/student_state.py`
- Test: `backend/tests/api/test_tasks.py`
- Test: `backend/tests/unit/workflows/test_memory_context.py`

- [ ] **Step 1: 写 Task 与 initial branch 同事务创建测试**

```python
async def test_create_task_creates_initial_active_branch(client: AsyncClient, session: AsyncSession) -> None:
    response = await create_lesson_plan_task(client)
    task_id = UUID(response.json()["id"])
    task = await session.get(Task, task_id)
    branch = await session.get(TaskBranch, task.active_branch_id)
    assert branch is not None
    assert branch.task_id == task.id
    assert branch.branch_no == 1
    assert branch.reason == "initial"
```

- [ ] **Step 2: 运行 API 测试确认失败**

Run: `cd backend; uv run pytest tests/api/test_tasks.py::test_create_task_creates_initial_active_branch -v`

Expected: FAIL because active branch is not created。

- [ ] **Step 3: 在 create_task 事务中创建 branch**

```python
branch = TaskBranch(
    task_id=task.id,
    branch_no=1,
    parent_branch_id=None,
    reason="initial",
    status="active",
    runtime_revision=f"workflow-v{workflow_architecture_version}",
    created_by_id=user.id,
)
session.add(branch)
await session.flush()
task.active_branch_id = branch.id
```

- [ ] **Step 4: 写 State snapshot 注入测试**

```python
async def test_v2_invoke_freezes_memory_context(recording_graph: RecordingGraph) -> None:
    runner = WorkflowRunner(recording_graph)
    await runner.invoke(
        profile={"id": "user-1", "role": "teacher"},
        task_input={"task_type": "lesson_plan"},
        thread_id="task-1",
        branch_id="branch-1",
        semantic_snapshot=semantic_snapshot("concise"),
        retrieved_episodes=[],
    )
    assert recording_graph.input["branch_id"] == "branch-1"
    assert recording_graph.input["memory_snapshot_meta"]["profile_revision"] == 1
```

- [ ] **Step 5: 修改 State 和 snapshot_invocation**

```python
branch_id: str
user_memory_context: dict[str, JsonValue]
retrieved_guidance: list[dict[str, JsonValue]]
retrieved_episode_context: list[dict[str, JsonValue]]
memory_snapshot_meta: dict[str, JsonValue]
```

`snapshot_invocation` 只从方法参数写入上述字段，不能从 `task_input` 读取同名值。

- [ ] **Step 6: 让 jobs.py 仅在初次 V2 invoke 加载 snapshot**

```python
semantic_snapshot = await semantic_memory.load_task_snapshot(
    user_id=owner.id,
    task_type=task.task_type,
)
raw_result = await runner.invoke(
    profile=_profile(owner),
    task_input=task_input,
    thread_id=task.thread_id,
    branch_id=str(task.active_branch_id),
    semantic_snapshot=semantic_snapshot,
    retrieved_episodes=[],
)
```

普通 `resume` 保持从 checkpoint 恢复，不重新调用 `load_task_snapshot`。

- [ ] **Step 7: 运行 Task、Runner 和 checkpoint 回归测试**

Run: `cd backend; uv run pytest tests/api/test_tasks.py tests/unit/workflows/test_memory_context.py tests/integration/test_checkpoint_recovery.py -v`

Expected: PASS。

- [ ] **Step 8: 提交 State 集成**

```powershell
git add backend/src/teaching_learning/tasks/service.py backend/src/teaching_learning/workflows/common/runner.py backend/src/teaching_learning/workflows/jobs.py backend/src/teaching_learning/workflows/teacher/teacher_state.py backend/src/teaching_learning/workflows/student/student_state.py backend/tests/api/test_tasks.py backend/tests/unit/workflows/test_memory_context.py
git commit -m "feat: freeze semantic memory into workflow state"
```

## Task 7: 让现有生成器消费统一 MemoryPromptContext

**Files:**
- Modify: `backend/src/teaching_learning/workflows/common/contracts/exercises.py`
- Modify: `backend/src/teaching_learning/workflows/legacy/generators.py`
- Modify: `backend/src/teaching_learning/workflows/legacy/teacher_state.py`
- Modify: `backend/src/teaching_learning/workflows/exercise_generation.py`
- Modify: `backend/src/teaching_learning/workflows/legacy/teacher_nodes.py`
- Modify: `backend/src/teaching_learning/workflows/teacher/exercise_graph.py`
- Modify: `backend/src/teaching_learning/workflows/student/self_exercise_graph.py`
- Test: `backend/tests/unit/workflows/test_memory_prompt_integration.py`

- [ ] **Step 1: 写教案 prompt 优先级测试**

```python
async def test_teacher_generator_marks_memory_as_preferences_not_facts() -> None:
    provider = RecordingChatProvider()
    generator = make_teacher_content_generator(provider)
    await generator(
        teacher_state(
            task_input={"topic": "分数", "verbosity": "detailed"},
            user_memory_context=semantic_context("concise"),
            retrieved_episode_context=[episode_context("过去偏好简洁")],
        )
    )
    prompt = provider.messages[-1]["content"]
    assert "本次任务明确要求" in prompt
    assert "用户偏好参考" in prompt
    assert "历史任务线索，不是课程事实" in prompt
    assert prompt.index("本次任务明确要求") < prompt.index("用户偏好参考")
```

- [ ] **Step 2: 运行 prompt 集成测试确认失败**

Run: `cd backend; uv run pytest tests/unit/workflows/test_memory_prompt_integration.py -v`

Expected: FAIL，因为现有 generator 尚未调用 `MemoryPromptContext.render()`。

- [ ] **Step 3: 给教案 generator 注入 renderer**

```python
def make_teacher_content_generator(
    provider: ChatProvider,
    *,
    memory_prompt: MemoryPromptContext | None = None,
) -> TeacherContentGenerator:
    renderer = memory_prompt or MemoryPromptContext(max_chars=16_384)

    async def generate(state: TeacherPreparationState) -> dict[str, object]:
        memory_context = renderer.render(
            task_input=dict(state.get("task_input", {})),
            snapshot=SemanticSnapshot.from_state(state.get("user_memory_context", {})),
            episodes=RetrievedEpisode.from_state_list(
                state.get("retrieved_episode_context", [])
            ),
        )
        prompt = build_teacher_prompt(state, memory_context=memory_context)
        return await invoke_teacher_content(provider, prompt, state)

    return generate
```

同时在 `TeacherPreparationState` 增加共享字段，使父图进入教案子图时能够传递冻结快照：

```python
task_input: dict[str, JsonValue]
user_memory_context: dict[str, JsonValue]
retrieved_episode_context: list[dict[str, JsonValue]]
memory_snapshot_meta: dict[str, JsonValue]
```

- [ ] **Step 4: 在教案 prompt 中建立独立 Memory 区域**

```python
def build_teacher_prompt(
    state: TeacherPreparationState,
    *,
    memory_context: str,
) -> str:
    return (
        f"课程主题：{state['topic']}\n"
        f"本次任务约束：{json.dumps(state.get('task_input', {}), ensure_ascii=False)}\n\n"
        "以下内容只用于输出风格和流程偏好，不得作为课程事实或引用来源：\n"
        f"{memory_context}\n"
    )
```

- [ ] **Step 5: 扩展既有 QuestionGenerator Interface**

```python
class QuestionGenerator(Protocol):
    def __call__(
        self,
        *,
        context_chunks: list[dict[str, object]],
        question_types: list[str],
        difficulty: str,
        question_count: int,
        memory_context: str,
    ) -> Awaitable[list[ExerciseDraft]]: ...
```

- [ ] **Step 6: 让两个出题图渲染并传递 memory_context**

```python
memory_context = MemoryPromptContext(max_chars=16_384).render(
    task_input=dict(state.get("task_input", {})),
    snapshot=SemanticSnapshot.from_state(state.get("user_memory_context", {})),
    episodes=RetrievedEpisode.from_state_list(
        state.get("retrieved_episode_context", [])
    ),
)
drafts = await question_generator(
    context_chunks=state.retrieved_chunks,
    question_types=state.question_types,
    difficulty=state.difficulty,
    question_count=state.question_count,
    memory_context=memory_context,
)
```

在 teacher/student exercise 子图 State 中增加 `task_input`、`user_memory_context` 和 `retrieved_episode_context` 共享字段。`ChatExerciseGenerator.__call__` 将非空 `memory_context` 写入 prompt 的独立 `output_preferences` 字段；`DeterministicExerciseGenerator.__call__` 接受并 `del memory_context`，保持离线结果稳定。

- [ ] **Step 7: 验证无画像时 prompt 行为兼容**

```python
async def test_empty_memory_does_not_add_memory_section() -> None:
    provider = RecordingChatProvider()
    generator = make_teacher_content_generator(provider)
    await generator(teacher_state(user_memory_context={}, retrieved_episode_context=[]))
    assert "用户偏好参考" not in provider.messages[-1]["content"]
```

- [ ] **Step 8: 运行生成器和现有 LLM 回归测试**

Run: `cd backend; uv run pytest tests/unit/workflows/test_memory_prompt_integration.py tests/unit/workflows/test_llm_generators.py tests/unit/workflows/test_exercise_generation.py -v`

Expected: PASS；Memory 为空时现有输出契约不变。

- [ ] **Step 9: 提交 prompt 集成**

```powershell
git add backend/src/teaching_learning/workflows/common/contracts/exercises.py backend/src/teaching_learning/workflows/legacy/generators.py backend/src/teaching_learning/workflows/legacy/teacher_state.py backend/src/teaching_learning/workflows/exercise_generation.py backend/src/teaching_learning/workflows/legacy/teacher_nodes.py backend/src/teaching_learning/workflows/teacher/exercise_graph.py backend/src/teaching_learning/workflows/student/self_exercise_graph.py backend/tests/unit/workflows/test_memory_prompt_integration.py
git commit -m "feat: apply memory context to workflow prompts"
```

## Task 8: 实现 Episode 投影和 Memory outbox

**Files:**
- Create: `backend/src/teaching_learning/memory/episodic.py`
- Create: `backend/src/teaching_learning/memory/episode_projection.py`
- Create: `backend/src/teaching_learning/memory/outbox.py`
- Create: `backend/src/teaching_learning/memory/jobs.py`
- Modify: `backend/src/teaching_learning/workflows/jobs.py`
- Modify: `backend/src/teaching_learning/celery_app.py`
- Test: `backend/tests/unit/memory/test_episode_projection.py`
- Test: `backend/tests/integration/test_memory_outbox.py`

- [ ] **Step 1: 写确定性 Episode ID 和白名单投影测试**

```python
def test_episode_projection_is_deterministic_and_excludes_state() -> None:
    facts = episode_facts(task_id=TASK_ID, branch_id=BRANCH_ID)
    first = EpisodeProjection().build(facts)
    second = EpisodeProjection().build(facts)
    assert first.episode_id == second.episode_id
    payload = first.model_dump(mode="json")
    assert "full_state" not in payload
    assert "authenticated_profile" not in payload
```

- [ ] **Step 2: 运行投影测试确认失败**

Run: `cd backend; uv run pytest tests/unit/memory/test_episode_projection.py -v`

Expected: FAIL with EpisodeProjection import error。

- [ ] **Step 3: 实现 EpisodeProjection**

```python
EPISODE_NAMESPACE_UUID = UUID("a73f7fd5-7345-4cf8-8414-ec2145587cf8")


def episode_id(task_id: UUID, branch_id: UUID) -> UUID:
    return uuid5(EPISODE_NAMESPACE_UUID, f"{task_id}:{branch_id}")


class EpisodeProjection:
    def build(self, facts: EpisodeFacts) -> Episode:
        return Episode(
            episode_id=episode_id(facts.task_id, facts.branch_id),
            task_id=facts.task_id,
            branch_id=facts.branch_id,
            user_id=facts.user_id,
            task_type=facts.task_type,
            intent=facts.allowed_input.intent,
            constraints=facts.allowed_input.constraints,
            interventions=facts.interventions,
            evidence=facts.eligible_evidence,
            outcome=facts.outcome,
            feedback=facts.feedback,
            feedback_id=facts.feedback_id,
            checkpoint_refs=facts.checkpoint_refs,
            projection_revision=facts.projection_revision,
            episode_status="ready",
            episode_generated_at=utc_now(),
            eligible_for_profile_update=(facts.feedback == "positive"),
            task_archived=False,
        )
```

- [ ] **Step 4: 实现 EpisodicMemory 幂等 upsert**

```python
async def project_episode(self, facts: EpisodeFacts) -> Episode:
    episode = self._projection.build(facts)
    namespace = self._namespaces.episodes(
        scope=facts.scope,
        task_type=episode.task_type,
    )
    await self._store.aput(
        namespace,
        f"episode:{episode.episode_id}",
        episode.model_dump(mode="json"),
        index=["intent", "constraints[*]", "interventions[*].summary", "outcome_summary"],
    )
    return episode
```

- [ ] **Step 5: 写 terminal Task 同事务创建 outbox 测试**

```python
async def test_completed_delivery_enqueues_episode_projection(session: AsyncSession) -> None:
    await complete_delivery(session, TASK_ID)
    row = await session.scalar(select(MemoryWorkOutbox).where(
        MemoryWorkOutbox.task_id == TASK_ID,
        MemoryWorkOutbox.kind == "episode_project",
    ))
    assert row is not None
    assert row.status == "pending"


@pytest.mark.parametrize("terminal_status", ["completed", "failed", "needs_attention", "cancelled"])
async def test_terminal_branch_enqueues_episode_projection(
    session: AsyncSession, terminal_status: str
) -> None:
    await finish_branch(session, TASK_ID, status=terminal_status)
    assert await pending_episode_projection(session, TASK_ID) is not None


async def test_key_intervention_enqueues_episode_projection(session: AsyncSession) -> None:
    await record_key_intervention(session, TASK_ID, kind="manual_feedback")
    assert await pending_episode_projection(session, TASK_ID) is not None
```

- [ ] **Step 6: 在 Task 完成/失败/取消/needs_attention 或关键人工干预提交前写 outbox**

```python
session.add(MemoryWorkOutbox(
    kind="episode_project",
    task_id=task.id,
    branch_id=task.active_branch_id,
    user_id=task.owner_id,
    dedupe_key=f"episode:{task.id}:{task.active_branch_id}:{delivery.delivery_id}",
    status="pending",
))
```

- [ ] **Step 7: 增加 Celery 投影 task 和发布恢复**

```python
@celery_app.task(name="teaching_learning.project_memory_episode", acks_late=True)
def project_memory_episode_message(outbox_id: str) -> None:
    from teaching_learning.memory.jobs import project_episode
    asyncio.run(project_episode(UUID(outbox_id)))
```

- [ ] **Step 8: 运行投影和 outbox 测试**

Run: `cd backend; uv run pytest tests/unit/memory/test_episode_projection.py tests/integration/test_memory_outbox.py -v`

Expected: PASS；Store 失败时 outbox 保持可重试。

- [ ] **Step 9: 提交 Episode 纵切**

```powershell
git add backend/src/teaching_learning/memory/episodic.py backend/src/teaching_learning/memory/episode_projection.py backend/src/teaching_learning/memory/outbox.py backend/src/teaching_learning/memory/jobs.py backend/src/teaching_learning/workflows/jobs.py backend/src/teaching_learning/celery_app.py backend/tests/unit/memory/test_episode_projection.py backend/tests/integration/test_memory_outbox.py
git commit -m "feat: project task episodes through durable outbox"
```

## Task 9: 增加完成任务的点赞/点踩

**Files:**
- Modify: `backend/src/teaching_learning/tasks/schemas.py`
- Modify: `backend/src/teaching_learning/tasks/router.py`
- Modify: `backend/src/teaching_learning/tasks/service.py`
- Test: `backend/tests/api/test_task_feedback.py`

- [ ] **Step 1: 写 completed-only 和点踩无 consolidation 测试**

```python
async def test_negative_feedback_does_not_enqueue_consolidation(client: AsyncClient, session: AsyncSession) -> None:
    task = await completed_owned_task(session)
    response = await client.post(
        f"/api/tasks/{task.id}/feedback",
        headers={"Idempotency-Key": "feedback-negative-1"},
        json={"rating": "negative"},
    )
    assert response.status_code == 201
    assert response.json()["profile_update_status"] == "not_requested"
    count = await session.scalar(select(func.count()).select_from(MemoryWorkOutbox).where(
        MemoryWorkOutbox.kind == "profile_consolidate"
    ))
    assert count == 0
```

- [ ] **Step 2: 运行测试确认 404/路由缺失**

Run: `cd backend; uv run pytest tests/api/test_task_feedback.py -v`

Expected: FAIL because feedback route is missing。

- [ ] **Step 3: 增加严格请求/响应 Schema**

```python
class TaskFeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: Literal["positive", "negative"]


class TaskFeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    task_id: UUID
    branch_id: UUID
    rating: Literal["positive", "negative"]
    profile_update_status: str
    created_at: datetime
```

- [ ] **Step 4: 实现 completed-only、fingerprint 和幂等写入**

```python
if task.status != "completed" or task.active_branch_id is None:
    raise TaskFeedbackStateError("task_feedback_requires_completed_task")
fingerprint = sha256(canonical_json(latest_delivery.result).encode()).hexdigest()
feedback = TaskFeedback(
    task_id=task.id,
    branch_id=task.active_branch_id,
    actor_id=user.id,
    rating=rating,
    target_kind="task_result",
    target_ref=str(latest_delivery.delivery_id),
    result_fingerprint=fingerprint,
    idempotency_key=idempotency_key,
    request_hash=request_hash,
    episode_id=episode_id(task.id, task.active_branch_id),
    profile_update_status="pending" if rating == "positive" else "not_requested",
)
```

positive 同事务创建 `episode_project` 和依赖它的 `profile_consolidate` outbox，后者的 `depends_on_id` 指向前者；negative 只创建/更新 Episode，不创建 consolidation。dispatcher 只有在 Episode 投影完成后才发布 consolidation。

```python
episode_work = MemoryWorkOutbox(kind="episode_project", ...)
session.add(episode_work)
await session.flush()
session.add(MemoryWorkOutbox(
    kind="profile_consolidate",
    feedback_id=feedback.id,
    depends_on_id=episode_work.id,
    dedupe_key=f"profile:{feedback.id}:{PROFILE_ALGORITHM_VERSION}",
    status="blocked",
))
```

- [ ] **Step 5: 增加路由和审计事件**

```python
@router.post("/{task_id}/feedback", response_model=TaskFeedbackResponse, status_code=201)
async def create_task_feedback_route(
    task_id: UUID,
    request: TaskFeedbackRequest,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
    idempotency_key: IdempotencyKey,
) -> object:
    return await create_task_feedback(
        session, user, task_id=task_id,
        rating=request.rating, idempotency_key=idempotency_key,
    )
```

- [ ] **Step 6: 运行反馈 API 测试**

Run: `cd backend; uv run pytest tests/api/test_task_feedback.py -v`

Expected: PASS，包含 owner isolation、重复 key、重复结果和非 completed 状态。

- [ ] **Step 7: 提交 feedback 业务事实**

```powershell
git add backend/src/teaching_learning/tasks/schemas.py backend/src/teaching_learning/tasks/router.py backend/src/teaching_learning/tasks/service.py backend/tests/api/test_task_feedback.py
git commit -m "feat: record task result feedback"
```

## Task 10: 实现 current-Episode-only consolidation

**Files:**
- Create: `backend/src/teaching_learning/memory/structured_chat.py`
- Create: `backend/src/teaching_learning/memory/consolidation.py`
- Modify: `backend/src/teaching_learning/memory/semantic.py`
- Modify: `backend/src/teaching_learning/memory/jobs.py`
- Test: `backend/tests/unit/memory/test_consolidation.py`
- Test: `backend/tests/integration/test_profile_consolidation.py`

- [ ] **Step 1: 写 payload 禁止历史 Episode 的测试**

```python
async def test_consolidation_payload_contains_only_current_episode() -> None:
    provider = RecordingStructuredChatProvider(result=noop_result())
    consolidator = ProfileConsolidator(provider=provider, semantic=semantic_fake(), episodic=episodic_fake())
    await consolidator.consolidate(feedback_id=FEEDBACK_ID)
    payload = provider.last_payload
    assert set(payload) == {"current_profile", "current_episode", "allowed_semantic_keys"}
    assert "historical_episodes" not in json.dumps(payload)
    assert "retrieved_episode_context" not in json.dumps(payload)


async def test_consolidation_waits_until_current_episode_is_ready() -> None:
    episodic = episodic_fake(status="pending")
    with pytest.raises(RetryableMemoryWork, match="episode_not_ready"):
        await ProfileConsolidator(..., episodic=episodic).consolidate(feedback_id=FEEDBACK_ID)


def test_conflicting_candidate_does_not_increment_support() -> None:
    current = profile_label(value="concise", support_count=3, contradiction_count=0)
    result = merge_candidate(
        current,
        candidate(value="detailed", support_type="conflict", evidence_ids=["current_instruction"]),
        source=source_fact(),
    )
    assert result.value == "concise"
    assert result.support_count == 3
    assert result.contradiction_count == 1
    assert result.confidence < current.confidence
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/unit/memory/test_consolidation.py -v`

Expected: FAIL with ProfileConsolidator import error。

- [ ] **Step 3: 实现 Structured Output Schema**

```python
class PreferenceCandidateValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str
    support_type: Literal["support", "conflict"]
    evidence_ids: list[str] = Field(min_length=1)
    reason: str


class PreferenceCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    semantic_key: str
    candidate_value: list[PreferenceCandidateValue] = Field(min_length=1)
    recommended_value: str | None = None
    requires_user_confirmation: bool


class ProfileConsolidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["add", "update", "noop", "validate"]
    candidates: list[PreferenceCandidate]
    reason: str
```

- [ ] **Step 4: 实现 StructuredChatProvider Interface 与生产/Fake Adapter**

```python
class StructuredChatProvider(Protocol):
    async def ainvoke_structured(
        self,
        *,
        messages: Sequence[Mapping[str, str]],
        output_model: type[T],
    ) -> T: ...
```

生产 Adapter 使用 provider JSON Schema；不支持时只允许 JSON mode + 一次 Pydantic 修复重试，禁止 Markdown code-fence 提取。Adapter 实现固定为：

```python
class PydanticStructuredChatAdapter:
    def __init__(self, chat: ChatProvider) -> None:
        self._chat = chat

    async def ainvoke_structured(
        self,
        *,
        messages: Sequence[Mapping[str, str]],
        output_model: type[T],
    ) -> T:
        schema_instruction = {
            "role": "system",
            "content": "只返回满足以下 JSON Schema 的 JSON："
            + json.dumps(output_model.model_json_schema(), ensure_ascii=False),
        }
        raw = await self._chat.ainvoke([schema_instruction, *messages])
        try:
            return output_model.model_validate_json(raw)
        except ValidationError:
            repaired = await self._chat.ainvoke([
                schema_instruction,
                *messages,
                {"role": "assistant", "content": raw},
                {"role": "user", "content": "上次输出不符合 Schema。只返回修正后的 JSON。"},
            ])
            return output_model.model_validate_json(repaired)
```

- [ ] **Step 5: 实现 deterministic merge**

```python
def apply_candidate(
    current: ProfileLabel | None,
    candidate: PreferenceCandidate,
    *,
    source: ConsolidationSource,
) -> ProfileLabelDraft | None:
    definition = SEMANTIC_REGISTRY.get(candidate.semantic_key)
    if definition is None or candidate.requires_user_confirmation:
        return None
    if current is not None and current.pinned:
        return None
    values = [item for item in candidate.candidate_value if item.value in definition.values]
    evidence_ids = {item.evidence_id for item in source.eligible_evidence}
    if not values or any(not set(item.evidence_ids) <= evidence_ids for item in values):
        return None
    value = candidate.recommended_value
    if value is None or value not in {item.value for item in values}:
        return None
    if current is None:
        if any(item.support_type == "conflict" for item in values):
            return None
        return ProfileLabelDraft.inferred(
            candidate.semantic_key,
            value,
            preference_weight=0.5,
            confidence=0.55,
            support_count=1,
            contradiction_count=0,
            last_confirmed_at=source.feedback_created_at,
            last_source_task_id=source.task_id,
        )
    supports_current = any(
        item.value == current.value and item.support_type == "support" for item in values
    )
    conflicts_current = any(
        item.value != current.value or item.support_type == "conflict" for item in values
    )
    if conflicts_current:
        return current.model_copy(update={
            "contradiction_count": current.contradiction_count + 1,
            "confidence": max(0.0, current.confidence - 0.05),
            "last_source_task_id": source.task_id,
        })
    if not supports_current:
        return None
    return current.supported_copy(
        preference_weight=min(1.0, current.preference_weight + 0.05),
        confidence=min(1.0, current.confidence + 0.05),
        support_count=current.support_count + 1,
        last_confirmed_at=source.feedback_created_at,
        last_source_task_id=source.task_id,
    )
```

`ProfileConsolidator` 在构造 payload 前必须精确读取 `scope + episode_id + branch_id`，验证 `episode_status == "ready"`、`eligible_for_profile_update == true`、Episode 的 feedback ID/branch 与 ORM Feedback 一致，并把 `current_episode.evidence` 过滤为 `eligible_for_consolidation=true`。pending/缺失 Episode 是可重试错误，不得落为 `noop`；身份、branch 或 feedback 不一致是永久完整性错误并报警。

- [ ] **Step 6: 实现 feedback 幂等和 manifest 切换**

在 `feedback_id + algorithm_version` 已 applied/noop 时直接返回；按 user advisory lock 重读 manifest，写不可变 label Item，再切换 manifest，最后更新 feedback status：

```python
async def apply_consolidation(self, command: ConsolidationCommand) -> ProfileUpdateResult:
    async with self._profile_lock(command.scope):
        current = await self.list_profile(scope=command.scope)
        updated = merge_profile(current, command.result, command.source_episode_id)
        if updated.content_hash == current.content_hash:
            return ProfileUpdateResult.noop(current.revision)
        revision = current.revision + 1
        namespace = self._namespaces.user_profile(scope=command.scope)
        for label in updated.labels:
            await self._store.aput(
                namespace,
                f"version:{revision}:label:{label.semantic_key}",
                label.model_copy(update={"profile_revision": revision}).model_dump(mode="json"),
                index=False,
            )
        await self._store.aput(
            namespace,
            "manifest",
            ProfileManifest.from_labels(revision, updated.labels).model_dump(mode="json"),
            index=False,
        )
        return ProfileUpdateResult.applied(revision)
```

- [ ] **Step 7: 运行 consolidation 测试**

Run: `cd backend; uv run pytest tests/unit/memory/test_consolidation.py tests/integration/test_profile_consolidation.py -v`

Expected: PASS；覆盖 positive、negative 不调用、noop、pinned、冲突、重复 delivery 和并发版本。

- [ ] **Step 8: 提交画像闭环**

```powershell
git add backend/src/teaching_learning/memory/structured_chat.py backend/src/teaching_learning/memory/consolidation.py backend/src/teaching_learning/memory/semantic.py backend/src/teaching_learning/memory/jobs.py backend/tests/unit/memory/test_consolidation.py backend/tests/integration/test_profile_consolidation.py
git commit -m "feat: consolidate positive task feedback into profile"
```

## Task 11: 增加用户画像读取、编辑、锁定和删除

**Files:**
- Create: `backend/src/teaching_learning/memory/router.py`
- Modify: `backend/src/teaching_learning/main.py`
- Modify: `backend/src/teaching_learning/memory/semantic.py`
- Test: `backend/tests/api/test_memory_profile.py`

- [ ] **Step 1: 写 owner profile CRUD 测试**

```python
async def test_user_can_pin_and_delete_profile_label(client: AsyncClient) -> None:
    patch = await client.patch(
        "/api/memory/profile/output.lesson_plan.verbosity",
        json={"value": "concise", "enabled": True, "pinned": True},
    )
    assert patch.status_code == 200
    assert patch.json()["origin"] == "user_explicit"
    assert patch.json()["pinned"] is True
    deleted = await client.delete("/api/memory/profile/output.lesson_plan.verbosity")
    assert deleted.status_code == 204
```

- [ ] **Step 2: 运行测试确认路由缺失**

Run: `cd backend; uv run pytest tests/api/test_memory_profile.py -v`

Expected: FAIL/404。

- [ ] **Step 3: 实现 profile router**

```python
router = APIRouter(prefix="/api/memory", tags=["memory"])


@router.get("/profile", response_model=UserProfileView)
async def get_profile(user: CurrentUser, memory: MemoryDependency) -> object:
    return await memory.semantic.list_profile(scope=memory_scope.from_user(user))


@router.patch("/profile/{semantic_key}", response_model=ProfileLabelView)
async def edit_profile(
    semantic_key: str,
    request: ProfileEditRequest,
    user: CurrentUser,
    _csrf: CsrfToken,
    memory: MemoryDependency,
) -> object:
    return await memory.semantic.apply_user_edit(
        ProfileEdit(scope=memory_scope.from_user(user), semantic_key=semantic_key, **request.model_dump())
    )
```

- [ ] **Step 4: 删除标签时原子创建新 revision 并写 suppression Item**

```python
async with self._profile_lock(command.scope):
    current = await self.list_profile(scope=command.scope)
    remaining = [item for item in current.labels if item.semantic_key != semantic_key]
    revision = current.revision + 1
    namespace = self._namespaces.user_profile(scope=command.scope)
    for label in remaining:
        await self._store.aput(
            namespace,
            f"version:{revision}:label:{label.semantic_key}",
            label.model_copy(update={"profile_revision": revision}).model_dump(mode="json"),
            index=False,
        )
    await self._store.aput(
        namespace,
        f"suppression:{semantic_key}",
        ProfileSuppression(
            semantic_key=semantic_key,
            reason="user_deleted",
            expires_at=utc_now() + timedelta(days=90),
        ).model_dump(mode="json"),
        index=False,
    )
    await self._store.aput(
        namespace,
        "manifest",
        ProfileManifest.from_labels(revision, remaining).model_dump(mode="json"),
        index=False,
    )
```

旧 revision Item 不在请求路径删除，由 retention 在确认没有活跃 Task snapshot 引用后清理。测试必须模拟删除后立即读取、并发 consolidation 和旧 snapshot resume：新读取不再包含标签，consolidation 受 suppression 阻止，旧 Task 仍能使用原 revision。

- [ ] **Step 5: 注册 router 并运行 API 测试**

Run: `cd backend; uv run pytest tests/api/test_memory_profile.py -v`

Expected: PASS；未知 key 返回 422，Store 不可用返回 503，不伪装空画像。

- [ ] **Step 6: 提交 Profile API**

```powershell
git add backend/src/teaching_learning/memory/router.py backend/src/teaching_learning/main.py backend/src/teaching_learning/memory/semantic.py backend/tests/api/test_memory_profile.py
git commit -m "feat: expose user-controlled memory profile"
```

## Task 12: 实现 checkpoint 历史 Review

**Files:**
- Create: `backend/src/teaching_learning/memory/history.py`
- Modify: `backend/src/teaching_learning/memory/router.py`
- Modify: `backend/src/teaching_learning/workflows/common/runtime.py`
- Test: `backend/tests/unit/memory/test_checkpoint_history.py`
- Test: `backend/tests/api/test_task_history.py`

- [ ] **Step 1: 写累计 State diff 不重复和脱敏测试**

```python
def test_history_projection_whitelists_state_and_diffs_messages() -> None:
    previous = state_snapshot(messages=[message("m1", "first")], values={"status": "running"})
    current = state_snapshot(
        messages=[message("m1", "first"), message("m2", "second")],
        values={"status": "completed", "authenticated_profile": {"email": "secret"}},
    )
    item = CheckpointReviewProjector().project(previous, current)
    assert [message.id for message in item.messages_added] == ["m2"]
    assert "authenticated_profile" not in {change.field for change in item.state_changes}


def test_history_redacts_message_and_tool_secrets_recursively() -> None:
    current = state_snapshot(messages=[message(
        "m1",
        "token=secret@example.com",
        tool_calls=[{"args": {"authorization": "Bearer secret", "query": "safe"}}],
    )])
    item = CheckpointReviewProjector(redactor=SharedRedactor()).project(None, current)
    rendered = item.model_dump_json()
    assert "secret@example.com" not in rendered
    assert "Bearer secret" not in rendered
    assert "safe" in rendered


def test_message_envelope_has_stable_audit_fields() -> None:
    envelope = checkpoint_message("assistant", "done", source_node="generate_activities")
    assert envelope.id
    assert envelope.created_at.tzinfo is not None
    assert envelope.source_node == "generate_activities"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/unit/memory/test_checkpoint_history.py -v`

Expected: FAIL with projector import error。

- [ ] **Step 3: 实现 HistoryReader 白名单投影**

```python
REVIEW_STATE_FIELDS = frozenset({
    "status", "waiting_reason", "version_id", "approved_version_id",
    "quality_issues", "attention_summary", "branch_id",
})

REVIEW_MESSAGE_FIELDS = frozenset({"id", "role", "content", "created_at", "source_node"})


async def list_history(self, task: OwnedTask, *, limit: int, before: str | None) -> ReviewPage:
    graph = self._runtime.graph(task.owner_role, task.workflow_architecture_version)
    config = thread_config(task.thread_id)
    snapshots = [item async for item in graph.aget_state_history(config, limit=limit + 1)]
    return self._project_page(task, snapshots, before=before, limit=limit)
```

`CheckpointReviewProjector` 必须复用 `shared.redaction.SharedRedactor`，先按 `REVIEW_MESSAGE_FIELDS` 投影，再递归脱敏字符串、嵌套 tool call 和 metadata。Workflow 在消息进入 State 时统一包装稳定 UUID、UTC 时间和 `source_node`；Reader 不允许临时生成 ID，否则分页和相邻 checkpoint 的增量去重不稳定。

- [ ] **Step 4: 实现可恢复性检查**

```python
if snapshot.config["configurable"].get("checkpoint_ns") not in {None, ""}:
    return Restorability.no("checkpoint_not_root")
if task.runtime_revision != expected_runtime_revision(snapshot):
    return Restorability.no("checkpoint_version_incompatible")
if not snapshot.metadata.get("root_superstep_complete", False):
    return Restorability.no("checkpoint_superstep_incomplete")
if snapshot.metadata.get("pending_writes") or snapshot.metadata.get("write_errors"):
    return Restorability.no("checkpoint_pending_writes")
if snapshot.metadata.get("parallel_barrier_open", False):
    return Restorability.no("checkpoint_parallel_update_incomplete")
if await self._effects.has_irreversible_effect_after(task.id, checkpoint_id):
    return Restorability.no("checkpoint_after_irreversible_effect")
return Restorability.yes()
```

`root_superstep_complete`、`parallel_barrier_open` 等字段由项目的 runtime Adapter 根据 LangGraph 公共 `StateSnapshot`/metadata、`next`、parent config 和公开 pending-write 信息计算为 `CheckpointIntegrity`，业务代码不读取 saver 私有表。契约 Spike 必须先验证当前锁定版本能提供这些信号；无法证明完整性的 checkpoint 默认不可恢复，而不是乐观放行。

- [ ] **Step 5: 增加 owner-scoped history 路由**

```python
@router.get("/tasks/{task_id}/history", response_model=ReviewPage)
async def list_task_history(
    task_id: UUID,
    session: DbSession,
    user: CurrentUser,
    memory: MemoryDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before_checkpoint_id: str | None = None,
) -> object:
    task = await get_owned_task(session, user, task_id)
    return await memory.history.list_history(task, limit=limit, before=before_checkpoint_id)
```

- [ ] **Step 6: 运行 Review 测试**

Run: `cd backend; uv run pytest tests/unit/memory/test_checkpoint_history.py tests/api/test_task_history.py -v`

Expected: PASS；甲用户请求乙用户 Task 返回 404，响应不含原始 State。

- [ ] **Step 7: 提交 HistoryReader**

```powershell
git add backend/src/teaching_learning/memory/history.py backend/src/teaching_learning/memory/router.py backend/src/teaching_learning/workflows/common/runtime.py backend/tests/unit/memory/test_checkpoint_history.py backend/tests/api/test_task_history.py
git commit -m "feat: expose safe checkpoint review history"
```

## Task 13: 实现 checkpoint fork 回滚

**Files:**
- Create: `backend/src/teaching_learning/memory/rollback.py`
- Modify: `backend/src/teaching_learning/memory/router.py`
- Modify: `backend/src/teaching_learning/memory/jobs.py`
- Modify: `backend/src/teaching_learning/celery_app.py`
- Test: `backend/tests/unit/memory/test_rollback.py`
- Test: `backend/tests/integration/test_checkpoint_rollback.py`
- Test: `backend/tests/api/test_task_rollback.py`

- [ ] **Step 1: 写不可恢复 checkpoint 不创建 branch 的测试**

```python
async def test_rejected_rollback_does_not_create_branch(coordinator: RollbackCoordinator) -> None:
    before = await count_branches(TASK_ID)
    with pytest.raises(RollbackRejectedError, match="checkpoint_not_root"):
        await coordinator.request(rollback_command(checkpoint_ns="child"))
    assert await count_branches(TASK_ID) == before
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend; uv run pytest tests/unit/memory/test_rollback.py -v`

Expected: FAIL with RollbackCoordinator import error。

- [ ] **Step 3: 实现 request 校验和同事务 branch 创建**

```python
restorability = await self._history.check_restorability(task, command.checkpoint_id)
if not restorability.restorable:
    raise RollbackRejectedError(restorability.reason)
new_branch = TaskBranch(
    task_id=task.id,
    branch_no=await self._next_branch_no(task.id),
    parent_branch_id=task.active_branch_id,
    reason="rollback",
    status="active",
    fork_checkpoint_ns=command.checkpoint_ns,
    fork_checkpoint_id=command.checkpoint_id,
    runtime_revision=task.runtime_revision,
    created_by_id=command.actor_id,
)
session.add(new_branch)
await session.flush()
task.active_branch_id = new_branch.id
```

- [ ] **Step 4: 实现白名单 patch**

```python
ROLLBACK_PATCH_FIELDS = frozenset({"manual_review_feedback"})
unknown = set(command.input_patch) - ROLLBACK_PATCH_FIELDS
if unknown:
    raise RollbackRejectedError("rollback_patch_not_allowed")
```

- [ ] **Step 5: 实现 aupdate_state fork 和继续执行**

```python
target = {
    "configurable": {
        "thread_id": request.target_thread_id,
        "checkpoint_ns": request.target_checkpoint_ns,
        "checkpoint_id": request.target_checkpoint_id,
    }
}
fork_config = await graph.aupdate_state(
    target,
    {"branch_id": str(request.new_branch_id), **request.input_patch},
    as_node=request.as_node,
)
result = await graph.ainvoke(None, config=fork_config)
```

首期只开放契约 Spike 已证明安全的 replay/patch；`resume_intervention` 在独立测试通过前不加入请求枚举。

- [ ] **Step 6: 增加 rollback API/outbox/Celery task**

```python
@router.post("/tasks/{task_id}/rollbacks", response_model=RollbackResponse, status_code=202)
async def request_task_rollback(
    task_id: UUID,
    request: RollbackRequest,
    user: CurrentUser,
    session: DbSession,
    _csrf: CsrfToken,
    idempotency_key: IdempotencyKey,
    memory: MemoryDependency,
) -> object:
    return await memory.rollback.request_from_api(
        session=session, user=user, task_id=task_id,
        request=request, idempotency_key=idempotency_key,
    )
```

- [ ] **Step 7: 运行回滚测试**

Run: `cd backend; uv run pytest tests/unit/memory/test_rollback.py tests/integration/test_checkpoint_rollback.py tests/api/test_task_rollback.py -v`

Expected: PASS；旧 branch/history 保留，新 branch 有新 checkpoint 链，重复 key 不重复 fork。

- [ ] **Step 8: 提交回滚纵切**

```powershell
git add backend/src/teaching_learning/memory/rollback.py backend/src/teaching_learning/memory/router.py backend/src/teaching_learning/memory/jobs.py backend/src/teaching_learning/celery_app.py backend/tests/unit/memory/test_rollback.py backend/tests/integration/test_checkpoint_rollback.py backend/tests/api/test_task_rollback.py
git commit -m "feat: fork workflow branches from checkpoints"
```

## Task 14: 增加 Episode 检索但保持默认关闭

**Files:**
- Modify: `backend/src/teaching_learning/memory/episodic.py`
- Modify: `backend/src/teaching_learning/workflows/jobs.py`
- Test: `backend/tests/unit/memory/test_episode_retrieval.py`

- [ ] **Step 1: 写 user/task-type 硬隔离和 relevance 门槛测试**

```python
async def test_episode_search_filters_before_ranking() -> None:
    result = await episodic.search(EpisodeQuery(
        scope=MemoryScope(tenant_id=TENANT_A, user_id=USER_A),
        task_type="lesson_plan",
        text="简洁教学活动",
        limit=3,
        relevance_threshold=0.72,
    ))
    assert all(item.user_id == USER_A for item in result)
    assert all(item.task_type == "lesson_plan" for item in result)
    assert all(item.relevance >= 0.72 for item in result)


async def test_archived_task_episode_is_never_returned() -> None:
    result = await episodic.search(query_for(USER_A, task_type="lesson_plan"))
    assert all(item.episode_status == "ready" for item in result)
    assert all(not item.task_archived for item in result)
```

- [ ] **Step 2: 运行测试确认 search 尚未实现**

Run: `cd backend; uv run pytest tests/unit/memory/test_episode_retrieval.py -v`

Expected: FAIL with missing search behavior。

- [ ] **Step 3: 实现 exact namespace + 三因子排序**

```python
raw = await self._store.asearch(
    self._namespaces.episodes(scope=query.scope, task_type=query.task_type),
    query=query.text,
    filter={"episode_status": "ready", "task_archived": False},
    limit=min(query.limit * 4, 40),
)
candidates = [self._to_retrieved(item) for item in raw]
eligible = [item for item in candidates if item.relevance >= query.relevance_threshold]
for item in eligible:
    item.final_score = 0.50 * item.relevance + 0.30 * item.recency + 0.20 * item.salience
return sorted(eligible, key=lambda item: item.final_score, reverse=True)[: query.limit]
```

- [ ] **Step 4: 仅在 feature flag 开启时注入首次 V2 invoke**

```python
retrieved = []
if settings.memory_episode_retrieval_enabled:
    retrieved = await episodic.search(build_episode_query(task, owner))
```

- [ ] **Step 5: 运行检索和 State 回归测试**

Run: `cd backend; uv run pytest tests/unit/memory/test_episode_retrieval.py tests/unit/workflows/test_memory_context.py -v`

Expected: PASS；默认配置下 `retrieved_episode_context=[]`。

- [ ] **Step 6: 提交受控检索**

```powershell
git add backend/src/teaching_learning/memory/episodic.py backend/src/teaching_learning/workflows/jobs.py backend/tests/unit/memory/test_episode_retrieval.py
git commit -m "feat: add opt-in episodic memory retrieval"
```

## Task 15: 增加 Critique 与受控 Agent Guidance

**Files:**
- Create: `backend/src/teaching_learning/memory/critique.py`
- Create: `backend/src/teaching_learning/memory/guidance.py`
- Modify: `backend/src/teaching_learning/memory/schemas.py`
- Modify: `backend/src/teaching_learning/memory/episodic.py`
- Modify: `backend/src/teaching_learning/memory/semantic.py`
- Modify: `backend/src/teaching_learning/memory/jobs.py`
- Test: `backend/tests/unit/memory/test_critique.py`
- Test: `backend/tests/unit/memory/test_guidance.py`

- [ ] **Step 1: 写 Critique 事实与假设必须分离的测试**

```python
def test_critique_requires_evidence_for_observation() -> None:
    with pytest.raises(ValidationError):
        InstanceCritique.model_validate({
            "schema_version": 1,
            "critique_id": str(uuid4()),
            "episode_id": str(uuid4()),
            "branch_id": str(uuid4()),
            "node_key": "generate_activities",
            "critique_type": "constraint_violation",
            "observation": "活动时长超过限制",
            "root_cause_hypothesis": "生成前没有预算",
            "recommendation": "先分配时间",
            "evidence_refs": [],
            "confidence": 0.8,
            "severity": "medium",
            "generalization_candidate": True,
            "status": "active",
        })
```

- [ ] **Step 2: 运行 Critique 测试确认 Schema 缺失**

Run: `cd backend; uv run pytest tests/unit/memory/test_critique.py -v`

Expected: FAIL with InstanceCritique import error。

- [ ] **Step 3: 实现 Critique Schema 和幂等 key**

```python
class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["node_run", "quality_check", "user_intervention", "rollback"]
    id: str


class InstanceCritique(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    critique_id: UUID
    episode_id: UUID
    branch_id: UUID
    node_key: str
    critique_type: str
    observation: str
    root_cause_hypothesis: str
    recommendation: str
    evidence_refs: list[EvidenceRef] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    severity: Literal["low", "medium", "high"]
    generalization_candidate: bool
    critic_model: str
    critic_prompt_version: str
    status: Literal["active", "superseded", "rejected"]


def critique_key(node_run_id: str, critique_type: str, critic_version: str) -> str:
    digest = sha256(f"{node_run_id}:{critique_type}:{critic_version}".encode()).hexdigest()
    return f"critique:{digest}"


class CritiqueCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trigger: Literal["quality_check_failed", "needs_attention", "rollback_with_reason"]
    user_id: UUID
    task_id: UUID
    branch_id: UUID
    episode_id: UUID
    node_run_id: str
    node_key: str
    critique_type: str
    observation: str
    root_cause_hypothesis: str
    recommendation: str
    evidence_refs: list[EvidenceRef] = Field(min_length=1)
    critic_model: str
    critic_prompt_version: str

    def to_critique(self) -> InstanceCritique:
        return InstanceCritique(
            critique_id=uuid5(
                CRITIQUE_NAMESPACE_UUID,
                f"{self.node_run_id}:{self.critique_type}:{self.critic_prompt_version}",
            ),
            episode_id=self.episode_id,
            branch_id=self.branch_id,
            node_key=self.node_key,
            critique_type=self.critique_type,
            observation=self.observation,
            root_cause_hypothesis=self.root_cause_hypothesis,
            recommendation=self.recommendation,
            evidence_refs=self.evidence_refs,
            confidence=0.8,
            severity="medium",
            generalization_candidate=True,
            critic_model=self.critic_model,
            critic_prompt_version=self.critic_prompt_version,
            status="active",
        )
```

- [ ] **Step 4: 实现只由确定性信号触发的 Critique writer**

```python
class CritiqueWriter:
    async def write(self, command: CritiqueCommand) -> InstanceCritique:
        if command.trigger not in {
            "quality_check_failed", "needs_attention", "rollback_with_reason"
        }:
            raise ValueError("critique_trigger_not_allowed")
        critique = command.to_critique()
        namespace = self._namespaces.critiques(
            scope=command.scope,
            task_id=command.task_id,
        )
        await self._store.aput(
            namespace,
            critique_key(command.node_run_id, critique.critique_type, command.critic_prompt_version),
            critique.model_dump(mode="json"),
            index=["observation", "recommendation"],
        )
        return critique
```

- [ ] **Step 5: 写 Guidance 不能直接 active 的测试**

```python
def test_new_guidance_starts_as_candidate() -> None:
    guidance = AgentGuidance.candidate(
        guidance_key="lesson_plan.allocate_time_first",
        task_type="lesson_plan",
        rule="生成活动前先分配时间预算",
        source_critique_refs=["critique-1"],
    )
    assert guidance.status == "candidate"
    with pytest.raises(ValueError, match="guidance_validation_required"):
        guidance.activate(validation=None)
```

- [ ] **Step 6: 实现 Guidance lifecycle 和 validation evidence**

```python
class GuidanceValidation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evaluation_run_id: UUID
    passed_cases: int = Field(ge=1)
    failed_cases: int = Field(ge=0)
    approved_by: UUID | None = None


class CritiqueRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    critique_id: str
    episode_id: UUID
    task_id: UUID


class GuidanceDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    guidance_key: str
    rule: str


class AgentGuidance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    guidance_key: str
    task_type: str
    version: int = Field(ge=1)
    rule: str
    applicability: dict[str, JsonValue]
    status: Literal["candidate", "validating", "active", "deprecated", "retired"]
    support_count: int = Field(ge=1)
    contradiction_count: int = Field(ge=0)
    source_critique_refs: list[str] = Field(min_length=1)
    validation: GuidanceValidation | None = None

    def activate(self, validation: GuidanceValidation | None) -> "AgentGuidance":
        if validation is None or validation.failed_cases > 0:
            raise ValueError("guidance_validation_required")
        return self.model_copy(update={"status": "active", "validation": validation})
```

- [ ] **Step 7: 实现离线 GuidanceCandidateBuilder**

```python
class GuidanceCandidateBuilder:
    async def build(self, *, task_type: str, critique_refs: list[CritiqueRef]) -> AgentGuidance:
        independent_tasks = {ref.task_id for ref in critique_refs}
        if len(independent_tasks) < 3:
            raise ValueError("guidance_requires_three_independent_critiques")
        draft = await self._provider.ainvoke_structured(
            messages=build_guidance_messages(task_type, critique_refs),
            output_model=GuidanceDraft,
        )
        return AgentGuidance.candidate(
            guidance_key=draft.guidance_key,
            task_type=task_type,
            rule=draft.rule,
            source_critique_refs=[ref.critique_id for ref in critique_refs],
        )
```

该 job 不加入在线 feedback outbox；只由显式管理员/离线评估命令触发。

- [ ] **Step 8: 让 Semantic snapshot 只读取 active Guidance**

```python
guidance_items = await self._store.asearch(
    self._namespaces.agent_guidance(tenant_id=tenant_id, task_type=task_type),
    filter={"status": "active"},
    limit=20,
)
guidance = [AgentGuidance.model_validate(item.value) for item in guidance_items]
```

- [ ] **Step 9: 运行 Critique 和 Guidance 测试**

Run: `cd backend; uv run pytest tests/unit/memory/test_critique.py tests/unit/memory/test_guidance.py -v`

Expected: PASS；Critique 不更新 profile，candidate Guidance 不进入 Task snapshot。

- [ ] **Step 10: 提交 Critique/Guidance**

```powershell
git add backend/src/teaching_learning/memory/critique.py backend/src/teaching_learning/memory/guidance.py backend/src/teaching_learning/memory/schemas.py backend/src/teaching_learning/memory/episodic.py backend/src/teaching_learning/memory/semantic.py backend/src/teaching_learning/memory/jobs.py backend/tests/unit/memory/test_critique.py backend/tests/unit/memory/test_guidance.py
git commit -m "feat: add validated critique and guidance memory"
```

## Task 16: 增加前端 Feedback、History、Rollback 和 Profile UI

**Files:**
- Modify: `frontend/src/api/tasks.ts`
- Modify: `frontend/src/app/AppShell.tsx`
- Modify: `frontend/src/features/tasks/TaskConsolePage.tsx`
- Create: `frontend/src/features/tasks/TaskFeedbackControls.tsx`
- Create: `frontend/src/features/tasks/CheckpointHistoryPanel.tsx`
- Create: `frontend/src/features/tasks/RollbackDialog.tsx`
- Create: `frontend/src/features/memory/ProfileMemoryPage.tsx`
- Create: `frontend/src/features/memory/ProfileLabelEditor.tsx`
- Test: `frontend/tests/task-memory.test.tsx`

- [ ] **Step 1: 写 completed-only feedback UI 测试**

```tsx
it("shows one feedback choice only for a completed task", async () => {
  mockTask(completedTask());
  renderTaskConsole();
  await user.click(await screen.findByRole("button", { name: "点赞" }));
  expect(mockFetch).toHaveBeenCalledWith(
    expect.stringContaining("/feedback"),
    expect.objectContaining({ method: "POST" }),
  );
  expect(screen.getByText("已记录你的评价")).toBeInTheDocument();
});
```

- [ ] **Step 2: 运行前端测试确认组件缺失**

Run: `cd frontend; npm test -- --run tests/task-memory.test.tsx`

Expected: FAIL because feedback controls are missing。

- [ ] **Step 3: 增加前端类型和请求函数**

```ts
export type TaskFeedback = {
  id: string;
  task_id: string;
  branch_id: string;
  rating: "positive" | "negative";
  profile_update_status: "not_requested" | "pending" | "applied" | "noop" | "failed";
  created_at: string;
};

export function submitTaskFeedback(taskId: string, rating: "positive" | "negative", key: string) {
  return apiFetch<TaskFeedback>(`/tasks/${taskId}/feedback`, {
    method: "POST",
    headers: { "Idempotency-Key": key },
    body: JSON.stringify({ rating }),
  });
}
```

- [ ] **Step 4: 实现 TaskFeedbackControls**

```tsx
export function TaskFeedbackControls({ taskId, disabled }: Props) {
  const [submitted, setSubmitted] = useState(false);
  const mutation = useMutation({
    mutationFn: (rating: "positive" | "negative") =>
      submitTaskFeedback(taskId, rating, newIdempotencyKey()),
    onSuccess: () => setSubmitted(true),
  });
  if (submitted) return <p role="status">已记录你的评价</p>;
  return <div aria-label="任务评价">
    <button disabled={disabled || mutation.isPending} onClick={() => mutation.mutate("positive")}>点赞</button>
    <button disabled={disabled || mutation.isPending} onClick={() => mutation.mutate("negative")}>点踩</button>
  </div>;
}
```

- [ ] **Step 5: 写 History 和 rollback UI 测试**

```tsx
it("disables rollback for non-restorable checkpoints", async () => {
  mockHistory([{ checkpoint_id: "cp-1", restorable: false, non_restorable_reason: "checkpoint_not_root" }]);
  renderTaskConsole();
  expect(await screen.findByRole("button", { name: "回滚到此处" })).toBeDisabled();
  expect(screen.getByText("该记录不是完整工作流恢复点")).toBeInTheDocument();
});
```

- [ ] **Step 6: 实现 History panel 和 Rollback dialog**

History 只渲染 API 的 `messages_added/state_changes/restorable` 投影；Dialog 只提交 checkpoint ID、允许 patch 和用户 reason，不读取原始 State：

```tsx
export function CheckpointHistoryPanel({ taskId }: { taskId: string }) {
  const history = useQuery({
    queryKey: ["tasks", taskId, "history"],
    queryFn: () => getTaskHistory(taskId),
  });
  if (history.isPending) return <p role="status">正在载入历史…</p>;
  if (history.error) return <p role="alert">无法载入历史。</p>;
  return <ol aria-label="任务历史">
    {history.data.items.map((item) => <li key={item.checkpoint_id}>
      <strong>{item.node ?? "工作流状态"}</strong>
      <time dateTime={item.created_at}>{item.created_at}</time>
      <ul>{item.state_changes.map((change) =>
        <li key={`${item.checkpoint_id}-${change.field}`}>{change.field}: {change.change}</li>
      )}</ul>
      <RollbackDialog taskId={taskId} checkpoint={item} />
    </li>)}
  </ol>;
}


export function RollbackDialog({ taskId, checkpoint }: Props) {
  const [reason, setReason] = useState("");
  const mutation = useMutation({
    mutationFn: () => requestRollback(
      taskId,
      { checkpoint_id: checkpoint.checkpoint_id, mode: "patch", input_patch: {}, reason },
      newIdempotencyKey(),
    ),
  });
  return <form onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }}>
    <label>回滚原因<input value={reason} onChange={(event) => setReason(event.target.value)} /></label>
    <button type="submit" disabled={!checkpoint.restorable || mutation.isPending}>回滚到此处</button>
    {!checkpoint.restorable && <p>{restorabilityLabel(checkpoint.non_restorable_reason)}</p>}
  </form>;
}
```

- [ ] **Step 7: 实现 Profile 页面**

```tsx
export function ProfileLabelEditor({ label, onSave, onDelete }: Props) {
  const [value, setValue] = useState(label.value);
  const [pinned, setPinned] = useState(label.pinned);
  return <form onSubmit={(event) => {
    event.preventDefault();
    onSave({ value, enabled: label.status === "active", pinned });
  }}>
    <dl>
      <dt>来源</dt><dd>{label.origin === "user_explicit" ? "用户设置" : "系统推断"}</dd>
      <dt>影响强度</dt><dd>{formatPercent(label.preference_weight)}</dd>
      <dt>最近确认</dt><dd>{label.last_confirmed_at ?? "尚未确认"}</dd>
      <dt>状态</dt><dd>{label.status === "active" ? "已启用" : "已禁用"}</dd>
    </dl>
    <label>偏好值<input value={value} onChange={(event) => setValue(event.target.value)} /></label>
    <label><input type="checkbox" checked={pinned} onChange={(event) => setPinned(event.target.checked)} />锁定</label>
    <button type="submit">保存</button>
    <button type="button" onClick={onDelete}>删除</button>
  </form>;
}
```

- [ ] **Step 8: 运行前端测试、类型和构建**

Run: `cd frontend; npm test -- --run tests/task-memory.test.tsx; npm run typecheck; npm run build`

Expected: PASS。

- [ ] **Step 9: 提交前端 Memory UI**

```powershell
git add frontend/src/api/tasks.ts frontend/src/app/AppShell.tsx frontend/src/features/tasks/TaskConsolePage.tsx frontend/src/features/tasks/TaskFeedbackControls.tsx frontend/src/features/tasks/CheckpointHistoryPanel.tsx frontend/src/features/tasks/RollbackDialog.tsx frontend/src/features/memory/ProfileMemoryPage.tsx frontend/src/features/memory/ProfileLabelEditor.tsx frontend/tests/task-memory.test.tsx
git commit -m "feat: add task memory controls and history UI"
```

## Task 17: 增加清理、擦除、对账和指标

**Files:**
- Create: `backend/src/teaching_learning/memory/retention.py`
- Modify: `backend/src/teaching_learning/memory/jobs.py`
- Modify: `backend/src/teaching_learning/celery_app.py`
- Modify: `backend/src/teaching_learning/shared/metrics.py`
- Modify: `backend/src/teaching_learning/main.py`
- Test: `backend/tests/integration/test_memory_retention.py`
- Test: `backend/tests/api/test_memory_health.py`

- [ ] **Step 1: 写用户擦除覆盖三种存储的测试**

```python
async def test_user_erase_removes_store_vectors_and_checkpoint_threads(memory_runtime: MemoryRuntime) -> None:
    seeded = await seed_user_memory(memory_runtime)
    await memory_runtime.retention.erase_user(seeded.user_id)
    assert await memory_runtime.semantic.list_profile(scope=seeded.scope) == UserProfileView.empty()
    assert await memory_runtime.episodic.search(seeded.query) == []
    for thread_id in seeded.thread_ids:
        assert await memory_runtime.saver.aget_tuple(thread_config(thread_id)) is None
```

- [ ] **Step 2: 运行测试确认 retention 尚未实现**

Run: `cd backend; uv run pytest tests/integration/test_memory_retention.py -v`

Expected: FAIL with retention import error。

- [ ] **Step 3: 实现枚举删除和 checkpoint retention**

```python
async def erase_user(self, user_id: UUID) -> EraseResult:
    scope = await self._scope_factory.from_owned_user_id(user_id)
    profile_ns = self._namespaces.user_profile(scope=scope)
    await self._delete_namespace_items(profile_ns)
    for task in await self._tasks.list_by_owner(user_id):
        await self._delete_task_episode_namespaces(user_id, task)
        if task.thread_id is not None:
            await self._saver.adelete_thread(task.thread_id)
    return EraseResult(user_id=user_id, completed=True)
```

- [ ] **Step 4: 实现分层 retention、归档过滤和离线重建隔离**

```python
class RetentionPolicy(BaseModel):
    ordinary_checkpoint_days: int = 90
    suppression_days: int = 90


async def cleanup_task(self, task: TaskRetentionView) -> RetentionResult:
    if task.deleted_at is not None:
        await self._delete_task_episode_namespaces(task.scope, task.id)
        await self._delete_task_vectors(task.scope, task.id)
        await self._saver.adelete_thread(task.thread_id)
    elif task.archived_at is not None:
        await self._episodic.mark_task_archived(task.scope, task.id)
    await self._delete_expired_ordinary_checkpoints(
        before=utc_now() - timedelta(days=self._policy.ordinary_checkpoint_days),
        preserve_named=True,
    )
    await self._semantic.delete_unreferenced_versions_only()
    return RetentionResult.completed(task.id)


class OfflineProfileRebuildCommand(BaseModel):
    rebuild_run_id: UUID
    scope: MemoryScope
    reason: Literal["profile_recovery", "algorithm_backfill", "long_term_conflict_analysis"]
```

离线重建写入独立 `rebuild:{rebuild_run_id}:...` staging key；完成验证后才能通过单独管理员命令切换 manifest。它不复用 feedback 的 `profile_consolidate` dedupe key、版本号或在线 outbox。活跃 Task snapshot 引用的 Semantic revision、命名恢复点和其所需 checkpoint 在引用解除前不得清理。

- [ ] **Step 5: 实现对账结果而非静默修复**

```python
@dataclass(frozen=True)
class ReconciliationIssue:
    kind: Literal[
        "missing_episode", "missing_checkpoint", "incomplete_profile_manifest",
        "missing_vector", "stale_deleted_task_episode",
    ]
    task_id: UUID | None
    reference: str
```

自动修复只处理可重建 Episode/vector；缺 checkpoint、manifest 不完整和权限异常必须报警。

- [ ] **Step 6: 增加指标和 health endpoint**

```python
MEMORY_OPERATIONS = Counter(
    "memory_store_operation_total",
    "Memory store operations",
    ["operation", "result"],
)
MEMORY_OUTBOX_PENDING = Gauge(
    "memory_outbox_pending_total",
    "Pending memory outbox rows",
    ["kind"],
)
```

`GET /api/health/memory` 分别验证 Store 精确读取、Saver 公开读取和 vector query；不查询私有表。

- [ ] **Step 7: 增加 Celery 定时任务**

```python
"reconcile-agent-memory": {
    "task": "teaching_learning.reconcile_agent_memory",
    "schedule": 300.0,
},
"cleanup-agent-memory": {
    "task": "teaching_learning.cleanup_agent_memory",
    "schedule": 3600.0,
},
```

- [ ] **Step 8: 运行 retention 和 health 测试**

Run: `cd backend; uv run pytest tests/integration/test_memory_retention.py tests/api/test_memory_health.py -v`

Expected: PASS；覆盖普通 checkpoint 90 天、命名恢复点保留、归档 Episode 不召回、Task 删除级联、活跃 snapshot revision 保留以及 `rebuild_run_id` 与在线版本隔离。

- [ ] **Step 9: 提交运维闭环**

```powershell
git add backend/src/teaching_learning/memory/retention.py backend/src/teaching_learning/memory/jobs.py backend/src/teaching_learning/celery_app.py backend/src/teaching_learning/shared/metrics.py backend/src/teaching_learning/main.py backend/tests/integration/test_memory_retention.py backend/tests/api/test_memory_health.py
git commit -m "feat: add agent memory retention and reconciliation"
```

## Task 18: 完成全量验证和发布文档

**Files:**
- Modify: `README.md`
- Modify: `docs/guides/启动与登录指南.md`
- Create: `docs/guides/agent-memory-operations.md`
- Modify: `.env.local.example`
- Modify: `docker-compose.yml`

- [ ] **Step 1: 写部署顺序文档**

```markdown
## Agent Memory deployment

1. `uv run alembic upgrade head`
2. `uv run python -m teaching_learning.memory.cli`
3. 启动 API 与 worker
4. 调用 `/api/health/memory`
5. 先启用 Semantic read，再启用 Episode projection、feedback、review、rollback
```

- [ ] **Step 2: 补充环境变量**

```dotenv
MEMORY_ENABLED=false
MEMORY_EPISODE_RETRIEVAL_ENABLED=false
MEMORY_EPISODE_TOP_K=3
MEMORY_EPISODE_RELEVANCE_THRESHOLD=0.72
MEMORY_CONTEXT_MAX_CHARS=16384
MEMORY_PROFILE_MAX_WEIGHT_DELTA=0.05
MEMORY_PROFILE_INITIAL_CONFIDENCE=0.55
```

- [ ] **Step 3: 运行后端格式、lint 和类型检查**

Run: `cd backend; uv run ruff format --check src tests; uv run ruff check src tests; uv run mypy src`

Expected: PASS，无新增 warning/error。

- [ ] **Step 4: 运行后端全量测试**

Run: `cd backend; uv run pytest`

Expected: PASS；PostgreSQL 集成测试不 skip Memory 契约。

- [ ] **Step 5: 运行迁移往返**

Run: `cd backend; uv run alembic upgrade head; uv run alembic downgrade -1; uv run alembic upgrade head`

Expected: 三条命令成功，既有 Task 和 checkpoint 数量不变。

- [ ] **Step 6: 运行前端全量验证**

Run: `cd frontend; npm test -- --run; npm run typecheck; npm run build`

Expected: PASS。

- [ ] **Step 7: 执行 Memory smoke test**

Run: `cd backend; uv run python -m teaching_learning.memory.cli`

Expected: 输出 `store=ok saver=ok vector=ok`，且不打印 profile、Episode 或 checkpoint 内容。

- [ ] **Step 8: 检查规范覆盖和占位符**

Run: `python -c "from pathlib import Path; s=Path('docs/project/agent-memory-detailed-change-design.md').read_text(encoding='utf-8').lower(); banned=['t'+'bd','t'+'odo','implement'+' later','fill'+' in details','similar'+' to task']; assert not [x for x in banned if x in s]"`

Expected: 无输出。

- [ ] **Step 9: 提交发布文档**

```powershell
git add README.md docs/guides/启动与登录指南.md docs/guides/agent-memory-operations.md .env.local.example docker-compose.yml
git commit -m "docs: add agent memory deployment guide"
```

## 最终验收清单

- [ ] L1 profile/Guidance 只存在于 PostgresStore。
- [ ] L2 Episode/Critique 只存在于 PostgresStore，且不复制 State。
- [ ] L3 checkpoint 只由 Saver 管理，并能跨 worker 恢复。
- [ ] 新 Task snapshot 固定，resume 和 rollback 不刷新画像。
- [ ] positive feedback 幂等更新画像，negative 不调用 LLM。
- [ ] 所有 Memory namespace 的 tenant/user 均来自认证 `MemoryScope`，跨租户和请求伪造身份测试通过。
- [ ] consolidation 仅在当前 Episode 为 ready 后执行；pending 可重试，依赖失败会阻断并报警。
- [ ] conflict 不增加当前值 support_count，且增加 contradiction_count；多候选证据全部可追溯。
- [ ] Profile 删除通过新 revision + manifest 切换，旧 snapshot 仍可恢复且 suppression 生效。
- [ ] consolidation payload 不含历史 Episode、检索上下文或 checkpoint。
- [ ] checkpoint Review 使用公共接口并完成字段脱敏。
- [ ] 消息具有稳定 ID/时间/来源节点，嵌套 tool call 与 metadata 完成递归脱敏。
- [ ] 只有已证明完整的 root superstep 可恢复，pending writes 和并行局部更新均明确不可恢复。
- [ ] rollback 创建新 branch 和 checkpoint 链，旧历史保持不变。
- [ ] 4096 维 Episode 检索使用已验证 flat 配置。
- [ ] Redis 不可用时 PostgreSQL Memory 事实仍正确。
- [ ] user erase 同时删除 Store Item/vector、Saver thread 和对应 ORM 协调状态。
- [ ] 普通 checkpoint、命名恢复点、归档 Episode、活跃 Semantic revision 和离线 rebuild 分别执行并验证保留策略。
- [ ] 后端 lint/type/test、Alembic 往返、前端 test/type/build 全部通过。

## 规范覆盖矩阵

| 规范要求 | 实施任务 | 验收证据 |
| --- | --- | --- |
| 一级 User Profile 使用 PostgresStore | Task 2、4、5、11 | namespace、Store contract、Profile API 测试 |
| tenant/user 身份只来自认证上下文 | Task 2、5、8、11、14、17 | scope factory、namespace 伪造、跨租户隔离测试 |
| 一级 Agent Guidance 独立 namespace 且验证后激活 | Task 2、5、15 | Guidance lifecycle 和 snapshot 过滤测试 |
| 二级 Task Episode 使用 PostgresStore | Task 8 | Episode projection/outbox 集成测试 |
| 二级 Critique 区分事实与假设 | Task 15 | evidence required、trigger allowlist 测试 |
| Episode 可检索但不复制 checkpoint/State | Task 8、14 | payload 白名单、user scope、relevance 测试 |
| 三级 State + PostgresSaver | Task 1、4、6 | Store/Saver contract 和 recovery 回归测试 |
| 新 Task 固定 Semantic snapshot | Task 5、6 | scope、snapshot hash、resume 不重载测试 |
| 生成器真正消费 Memory 且不把 Episode 当事实 | Task 7 | teacher/exercise prompt 集成测试 |
| 点赞触发画像候选，点踩无画像反应 | Task 9、10 | feedback API 和 provider call-count 测试 |
| 在线 consolidation 不读取历史 Episode | Task 10 | payload exact-key 测试 |
| Episode ready 后才运行 consolidation | Task 3、8、9、10 | outbox dependency、pending retry、failure blocking 测试 |
| weight/confidence/support_count 分离 | Task 2、10 | Schema 和 deterministic merge 测试 |
| support/conflict/multi-value 不静默覆盖 | Task 10 | contradiction、evidence allowlist、多候选测试 |
| pinned 和 suppression 支持用户控制 | Task 10、11 | consolidation pinned、Profile delete 测试 |
| Profile 变更使用 immutable revision + manifest | Task 5、10、11、17 | 删除并发、旧 snapshot、引用版本保留测试 |
| 历史 Review 走公开 checkpoint Interface | Task 1、12 | history contract、脱敏和 owner isolation 测试 |
| 回滚创建新 branch，不覆盖历史 | Task 3、13 | composite FK、fork history、idempotency 测试 |
| 并行/子图/版本/副作用限制可恢复性 | Task 1、12、13 | `Restorability` reason 测试 |
| ORM 保持业务事实权威 | Task 3、8、9、13 | FK、outbox、feedback/rollback 事务测试 |
| 4096 维向量可行性 | Task 1、4、14 | flat search contract 测试 |
| 前端提供评价、画像、历史、手动回滚 | Task 16 | Vitest 用户流程测试 |
| Redis 不成为事实来源 | Task 8、17、18 | outbox 重试和 Redis 故障集成测试 |
| Store/Saver/ORM 删除与保留 | Task 17 | user erase、retention、reconcile 测试 |
| 归档、命名恢复点和离线 rebuild 隔离 | Task 14、17 | archive filter、90 天清理、rebuild_run_id 测试 |
| 运维初始化和发布顺序 | Task 4、18 | CLI smoke、health、迁移往返 |
