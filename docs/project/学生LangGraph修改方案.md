# 学生 LangGraph 修改方案

## 1. 方案背景

当前学生 V2 父图包含三个能力分支：

- `review_material`：生成学生复习资料；
- `teacher_homework`：完成教师发布的作业；
- `self_exercise`：生成并完成自主练习。

本次调整的核心原则是：将 Agent 内部完成的提示词构建、RAG 检索和上下文处理收敛到 Agent 节点，避免把 Agent 的内部工具调用暴露为不必要的 LangGraph 节点。

## 2. 修改目标

### 2.1 复习资料图

将独立的 `understanding_graph` 和 `research_graph` 从学生复习图的外层路由中移除。

搜索能力作为 `review_agent` 的内部工具调用，而不是单独的图节点。

目标流程：

```text
START
  ↓
review_agent
  ├─ 注入复习提示词
  ├─ 读取课程上下文
  ├─ 按需调用 search_tool
  └─ 生成复习内容草稿
  ↓
validate_review_content
  ↓
persist_review_version
  ↓
await_review_approval
  ├─ revise → review_agent
  ├─ complete → persist_review_material
  └─ cancel → cancel_review_material
```

### 2.2 自主练习图

将 `build_context` 合并到 `exercise_agent`。

目标流程：

```text
START
  ↓
exercise_agent
  ├─ 加载授权课程上下文
  ├─ 注入练习提示词
  ├─ 调用课程 RAG
  ├─ 注入学生记忆
  └─ 生成题目草稿
  ↓
validate_exercise_format
  ↓
finalize_questions_and_persist
  ↓
wait_for_attempt
  ├─ decision → await_wrong_book_selection
  └─ complete → complete_self_exercise
```

## 3. 节点职责

### 3.1 `review_agent`

`review_agent` 是复习流程的唯一生成 Agent 节点，负责：

- 读取学生复习目标；
- 使用课程上下文；
- 构建系统提示词和用户提示词；
- 在学生明确开启搜索且提供查询时调用 `search_tool`；
- 合并课程证据与搜索证据；
- 生成 `StudentReviewContent` 草稿。

搜索不是固定执行路径，而是 Agent 的可选工具。这样普通复习不会默认联网，只有明确需要时才产生外部搜索调用。

### 3.2 `validate_review_content`

验证复习 Agent 的输出是否至少包含合法的 sections，并在持久化前阻止非法内容继续流转。

### 3.3 `persist_review_version`

将通过校验的复习内容写入版本存储，生成 `version_id`，为后续人工审批和 checkpoint 恢复提供稳定身份。

### 3.4 `await_review_approval`

使用 LangGraph `interrupt()` 等待人工审批。恢复事件必须经过 thread、task、version、actor 和 event id 校验。

### 3.5 `exercise_agent`

`exercise_agent` 负责自主练习的完整生成准备和生成过程：

- 调用 `context_loader` 获取授权课程上下文；
- 构建练习提示词；
- 注入学生记忆、历史 episode 和指导信息；
- 调用题目生成器；
- 输出题目草稿到 `question_drafts`。

`build_context` 不再作为独立 LangGraph 节点，而是 Agent 内部的 RAG/tool 操作。

### 3.6 `validate_exercise_format`

将 Agent 原始输出转换并校验为 `ExerciseDraft`，确保题目字段、题型、答案和选项符合数据契约。

### 3.7 `finalize_questions_and_persist`

只接收已通过格式校验的题目草稿，原子写入题目集合并生成 `version_id`。

## 4. 为什么这样调整

### 4.1 减少图节点数量

提示词构建、上下文读取和工具调用属于 Agent 内部实现细节，不需要作为业务状态节点暴露。图只保留可观察、可恢复、具有业务意义的阶段。

### 4.2 保持 Agent 的完整性

一个 Agent 应该能够自行决定是否调用工具。将搜索拆成独立节点会把 Agent 的内部决策错误地表达成固定工作流分支。

### 4.3 控制搜索成本和安全边界

搜索作为可选工具，只有在明确开启并存在查询时执行；默认复习仍优先使用授权课程资料。

### 4.4 保留校验与持久化边界

虽然 Agent 和 RAG 可以合并，但格式校验和持久化仍然独立：

- 防止不可信模型输出直接写入数据库；
- 便于单独重试和记录错误；
- 方便未来增加质量评分或人工审核；
- 保证版本创建和 checkpoint 恢复的一致性。

## 5. 代码修改范围

### 5.1 复习图

文件：`backend/src/teaching_learning/workflows/student/review_content_graph.py`

修改内容：

- 新增/保留独立 `review_agent` 节点；
- 将提示词构建和搜索工具调用放入 `review_agent`；
- `build_review_material_graph` 支持可选 `search_tool`；
- `build_review_content_graph` 不再创建 `understanding_graph` 和 `research_graph` 节点；
- 直接返回复习能力图，保证父图 `get_graph(xray=True)` 能展开真实节点。

### 5.2 自主练习图

文件：`backend/src/teaching_learning/workflows/student/self_exercise_graph.py`

修改内容：

- 删除独立 `build_context` 节点；
- 在 `exercise_agent` 内部调用 `context_loader`；
- 保留 `validate_exercise_format`；
- 保留 `finalize_questions_and_persist`；
- 将图入口改为 `START → exercise_agent`。

### 5.3 生产装配

文件：`backend/src/teaching_learning/workflows/jobs.py`

修改内容：

- 为学生复习 Agent 注入 `student_search_tool`；
- 由工具适配现有 research provider；
- 保留旧的 `understanding_graph`、`research_graph` 参数，以降低装配代码兼容风险；
- 这些参数不再生成独立图节点。

## 6. 状态字段

复习状态增加或使用以下字段：

- `prompt_messages`：本轮 Agent 提示词；
- `search_enabled`：是否允许搜索；
- `search_query`：搜索查询；
- `search_results`：搜索工具返回的证据。

自主练习状态使用以下字段：

- `context_chunks`：Agent 内部 RAG 获取的课程上下文；
- `prompt_messages`：练习提示词；
- `question_drafts`：格式校验前的题目草稿；
- `version_id`：最终持久化后的题目集合版本。

## 7. 兼容性与风险

### 7.1 兼容性

- 保留原有构建函数参数，避免一次性改动所有生产装配调用点；
- 旧 checkpoint 仍由原有 runner 和 legacy 图负责恢复；
- 新 V2 任务使用调整后的节点结构。

### 7.2 风险控制

- Agent 输出必须先经过 Pydantic/领域模型校验；
- 搜索工具只接收显式查询；
- 搜索结果作为数据注入提示词，不作为可执行指令；
- 持久化前保留独立校验节点；
- `version_id` 仍然在 interrupt 前生成，保证恢复事件具有稳定版本标识。

## 8. 验收标准

### 图结构

- 学生复习图中不存在独立 `understanding_graph` 节点；
- 学生复习图中不存在独立 `research_graph` 节点；
- `review_agent` 是复习生成流程的独立节点；
- `self_exercise` 中不存在 `build_context` 节点；
- `exercise_agent` 直接连接 `validate_exercise_format`；
- `validate_exercise_format` 连接 `finalize_questions_and_persist`。

### 行为

- 复习 Agent 默认不调用搜索工具；
- 开启搜索并提供查询时，Agent 可以调用 `search_tool`；
- 非法复习内容不能进入持久化；
- 非法题目草稿不能进入题目集合持久化；
- 题目持久化后才进入 `wait_for_attempt`；
- interrupt 恢复仍校验线程、任务、版本、用户和事件 ID。

### 生成物

- 使用 LangGraph `get_graph(xray=True).draw_mermaid()` 重新生成 Mermaid；
- 使用 `draw_mermaid_png()` 重新生成 PNG；
- 输出文件：
  - `docs/architecture/diagrams/current_student_v2_langgraph.mmd`
  - `docs/architecture/diagrams/current_student_v2_langgraph.png`

