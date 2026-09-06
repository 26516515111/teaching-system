# LangGraph 工作流改版实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 将课程资料上传、任务契约、课程 RAG、Plan/Question Agent 与外部依赖韧性统一到改版文档定义的工作流边界。

**Architecture:** 先固定可复用的 RAG/约束/熔断深模块和请求契约，再改上传与任务服务，最后把 Teacher 图和前端接入。保留 Self Exercise 的旧生成器，仅替换 Teacher Exercise 的 course_material 路径。

**Tech Stack:** Python, FastAPI, SQLAlchemy, LangGraph/LangChain, Pydantic, React, TypeScript, pytest, Vitest.

---

### Task 1: 固定任务与 RAG 契约
- [x] 扩展任务 schema，支持 `plan_prompt`、`knowledge_scope`、`generation_options`，并校验课程文件范围。
- [x] 增加 `CourseRagQuery`、`TrustedCourseKnowledgeScope`、`KnowledgeEvidence` 与检索适配器接口。
- [x] 为题目草稿增加 `bloom_level`、`evidence_ids` 兼容字段。

### Task 2: 上传同步终态与检索适配
- [x] 让课程上传在响应前等待 ingestion graph terminal success，并将失败映射为 422/503。
- [x] 增加全课程/指定文件 READY 检索边界并在任务创建时执行权限校验。

### Task 3: Provider 与 Tool 韧性
- [x] 实现注入 clock/sleep 的 LLM 重试与模型级 CLOSED/OPEN/HALF_OPEN 熔断。
- [x] 实现按 agent/tool/course 隔离的 ToolCircuitBreaker 与结构化错误消息。

### Task 4: Teacher Plan/Question Agent 图
- [x] 增加状态、constraints、session seed、prompt、parser、validator 和 RAG tool 模块。
- [x] 将 Plan 图改为 `START -> plan_agent`，将 course_material 直接路由到 Question Agent，并保留人工审批/持久化边界。

### Task 5: 运行时、前端与回归验证
- [x] 统一 runtime 注入与首次 invoke/resume 语义，移除普通周期摄取调度。
- [x] 更新两套前端创建任务 payload 与同步上传状态。
- [x] 运行后端/前端针对性测试并修复回归。
