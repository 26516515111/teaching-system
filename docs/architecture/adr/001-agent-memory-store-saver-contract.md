# ADR-001: Agent Memory Store/Saver Contract

- Semantic/Episodic 使用 AsyncPostgresStore。
- Working checkpoint 使用 AsyncPostgresSaver。
- Episode 向量首期使用 4096 维 flat 精确搜索，不创建 HNSW。
- 业务代码只使用 aget/aput/asearch/adelete、aget_state_history、aupdate_state 和 adelete_thread。
- 不查询 Store/Saver 私有表。
