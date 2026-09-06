# Agent Memory 三级分层与 LangGraph 原生记忆融合实施计划（已归档）

> 状态：已归档，不作为实施依据  
> 日期：2026-08-11  
> 原因：旧计划使用 ORM Memory Catalog 和旧 E-R 模型，已被 Store / Checkpoint 架构取代。

## 规范基线

当前实现以 [Store / Checkpoint 原生三级存储架构](./agent-memory-store-checkpoint-three-layer-architecture.md) 为唯一规范：

| 层级 | 逻辑职责 | 物理实现 |
| --- | --- | --- |
| 一级 | Semantic Memory | `AsyncPostgresStore` |
| 二级 | Episodic Memory | `AsyncPostgresStore` |
| 三级 | Working State / Execution Checkpoint Memory | LangGraph State + `AsyncPostgresSaver` |

SQLAlchemy ORM 仅保存 Task、反馈、回滚、内容版本和业务副作用等关系型业务事实；不承载一级或二级 Agent Memory。

在线用户偏好 Consolidation 使用：

```text
current_profile + current_episode + allowed_semantic_keys
```

Consolidation 不传入历史 Episode、检索上下文、完整 State 或 checkpoint。

## 关联文档

- [Store / Checkpoint 原生三级存储架构](./agent-memory-store-checkpoint-three-layer-architecture.md)：当前架构与实施基线。
- [Episodic / Semantic Memory 理论评审](./agent-memory-episodic-semantic-analysis.md)：记忆理论、Episode、Consolidation 和 Prompt 设计。

旧 ORM Memory Catalog、旧 E-R 图、旧 Alembic 迁移和旧分阶段实施计划已删除，防止其进入后续实现上下文。
