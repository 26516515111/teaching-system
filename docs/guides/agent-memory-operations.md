# Agent Memory 运维指南

## 部署顺序

1. 执行 `cd backend && uv run alembic upgrade head`。
2. 执行 `uv run python -m teaching_learning.memory.cli`，确认输出仅为 `store=ok saver=ok vector=ok`。
3. 启动 API 与 worker。
4. 调用 `/api/health/memory` 检查公开 Store/Saver 能力。
5. 先启用 Semantic read，再启用 Episode projection、feedback、review、rollback。

Memory 默认关闭。`MEMORY_ENABLED=true` 之前，认证身份必须能够提供不可伪造的 `tenant_id`；不得使用请求字段、Task input、模型输出或部署配置替代认证租户。

## 配置

```dotenv
MEMORY_ENABLED=false
MEMORY_EPISODE_RETRIEVAL_ENABLED=false
MEMORY_EPISODE_TOP_K=3
MEMORY_EPISODE_RELEVANCE_THRESHOLD=0.72
MEMORY_CONTEXT_MAX_CHARS=16384
MEMORY_PROFILE_MAX_WEIGHT_DELTA=0.05
MEMORY_PROFILE_INITIAL_CONFIDENCE=0.55
```

Episode embedding 固定为 4096 维并使用 flat 精确检索。不要创建未经契约测试验证的 HNSW 索引。

## 故障与恢复

- Store 或 Saver 初始化失败时保持 Memory 关闭，不将错误解释为空画像。
- `profile_consolidate` 只能在所依赖的 `episode_project` 完成后发布。
- checkpoint 完整性无法通过公共 StateSnapshot 信息证明时，禁止回滚。
- 用户擦除必须覆盖 Profile/Episode/Critique Store Item、checkpoint thread 和 ORM 协调行。
