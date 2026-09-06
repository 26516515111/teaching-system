# TeachingLearning 黑盒与白盒测试报告

- 测试日期：2026-08-14
- 平台：Windows，Conda `Teach`，Docker Compose，Chrome + Playwright Chromium
- 结论：核心教师/学生业务链、API、工作流、构建与类型检查均通过；发现并修复 7 类功能或测试稳定性问题。仓库仍有既有格式门禁欠账，详见“遗留项”。

## 测试结果矩阵

| 范围 | 结果 | 证据 |
| --- | --- | --- |
| 后端 pytest | 通过 | 551 passed，1 skipped，74.37s |
| 新增可复用根测试 | 通过 | 5 passed：健康、匿名鉴权、教师/学生登录、ORM mapper 启动检查 |
| 后端定向回归 | 通过 | 29 passed：课程分析、LLM 生成器、新增根测试 |
| 后端 mypy strict | 通过 | 150 个源文件，0 errors |
| 后端 compileall | 通过 | 无错误 |
| 前端 ESLint | 通过（1 warning） | 0 errors；`router.tsx` 有 Fast Refresh warning |
| 前端 TypeScript | 通过 | `tsc --noEmit` |
| 前端 Vitest | 通过 | 11 files，56 tests |
| 前端生产构建 | 通过 | Vite 8.1.4，1886 modules transformed |
| Playwright E2E | 通过 | 2/2：学生审批并下载 Markdown/PDF；教师审批并下载 DOCX |
| Compose 服务 | 通过 | API、frontend、PostgreSQL、Redis、worker 全部 healthy |
| 教师 HTTP smoke | 通过 | 创建、运行、审批、完成、DOCX 下载 |
| 学生 HTTP smoke | 通过 | 创建、审批、完成、Markdown/PDF 下载 |
| PDF/字体渲染 | 通过 | 容器内 WeasyPrint 与固定字体生成 PDF 成功 |
| Chrome 真实 UI | 通过 | 教师、学生完整主链及两项缺陷回归通过 |

## 黑盒测试覆盖

### 教师链路

1. 使用 `mvp_teacher` 登录。
2. 进入 `MVP Science`，创建“黑盒测试-光合作用-20260814”。
3. 验证 worker 从 queued/running 推进到 waiting_approval。
4. 在审批队列批准，任务达到 completed/100%。
5. 验证 DOCX 下载接口返回成功，Chrome 收到下载事件。

任务：`ab98d4be-9871-4e2b-9ae3-6f97deaffd94`。

### 学生链路

1. 使用 `mvp_student` 登录。
2. 进入 `MVP Science`，创建“黑盒测试-向量复习-20260814”。
3. 验证生成、审批、完成全过程。
4. 验证 Markdown 174 B、PDF 6076 B 均由服务返回 HTTP 200。
5. 修复后验证审批队列显示真实主题，不再显示“未命名主题”。
6. 在 `MEMORY_ENABLED=false` 下打开完成任务，确认不再显示“无法载入历史”。

任务：`e97961ed-52dc-4c77-8609-ea0d9d2f780c`。

Chrome 扩展曾报告 `Download 52 failed`，但对应 Markdown/PDF 请求均为 HTTP 200 且字节数正确；该现象属于扩展保存层限制，不是应用下载失败。Playwright 的三种产物下载均已再次通过。

## 发现并修复的问题

1. **Seed 独立启动时 SQLAlchemy mapper 配置失败**
   - 现象：`Task` 引用 `task_branches`，但 seed 入口未注册 memory models，Compose API 启动失败。
   - 修复：seed 启动时显式导入 memory models。
   - 回归：`test/test_bootstrap_models.py`。

2. **Windows 本地 API 登录返回 500**
   - 现象：Uvicorn 0.51 在 Windows 使用 Proactor 事件循环，Psycopg async 明确拒绝该循环。
   - 修复：新增 `teaching_learning.api_cli`，在 Uvicorn 创建服务器循环前注入 Selector loop factory；`make local-api` 与黑盒夹具使用该入口。
   - 回归：真实子进程 API 的教师/学生登录测试。

3. **学生复习任务主题显示为“未命名主题”**
   - 根因：学生任务写入 `learning_goal`，多个列表只读取 `topic`。
   - 修复：统一 `taskTopic()`，按 `topic → learning_goal → question_text` 读取，并应用到审批、课程、教师/学生主页。
   - 回归：Vitest 与 Chrome 审批页均通过。

4. **记忆功能关闭时误报历史加载故障**
   - 根因：后端按设计返回 `agent_memory_disabled`，前端把所有错误都渲染为告警；运行时错误对象的原型也不能可靠用于 `instanceof`。
   - 修复：仅对稳定机器码 `detail/code=agent_memory_disabled` 隐藏可选历史面板，其他错误仍显示告警。
   - 回归：Vitest 与 Chrome 完成任务页均通过。

5. **测试子进程导入不稳定**
   - 现象：知识摄取测试启动 Python 子进程时未继承项目 `PYTHONPATH`。
   - 修复：夹具显式组合 `backend/src` 与现有 `PYTHONPATH`。

6. **HTTPX 受系统代理污染本地测试**
   - 现象：回环请求可能被系统 `127.0.0.1:7897` 代理接管。
   - 修复：黑盒测试和两套 smoke client 使用 `trust_env=False`。

7. **后端严格类型检查失败**
   - 现象：课程分析与 legacy generator 有 4 个 mypy 错误。
   - 修复：保存并缩窄 JSON snapshot 值，再执行字符串/映射操作。
   - 结果：mypy strict 150 个源文件全部通过。

此外，黑盒夹具原先把 Uvicorn 输出接到无人消费的 PIPE，Windows 管道填满后会让请求假性超时；已改为临时文件，既避免阻塞又保留失败诊断。

## 可复用测试资产

- `test/test_blackbox_api.py`：独立 API 子进程的公共 HTTP 契约与登录链。
- `test/test_bootstrap_models.py`：seed 入口的 ORM mapper 完整性检查。
- `frontend/tests/task-meta.test.ts`：任务主题字段兼容性。
- `frontend/tests/task-memory.test.tsx`：记忆开关与历史面板行为。
- `frontend/tests/helpers.tsx`：可配置的 memory-disabled API mock。

## 遗留项

这些问题不影响本轮功能测试结论，但会使仓库的全量样式门禁失败：

- 前端 Prettier：24 个既有文件待格式化；本轮新增测试与组件已单独通过 Prettier。
- 后端 Ruff lint：13 项（1 个乱码长注释、12 个既有测试导入排序）。
- 后端 Ruff format：49 个既有文件待格式化。
- ESLint：`frontend/src/app/router.tsx` 有 1 个非阻断 Fast Refresh warning。
- LangGraph 依赖发出 1 个 `allowed_objects` 默认值待变更 warning；现有项目过滤策略使 `pytest -W error` 仍通过。

未批量执行格式化，以避免在当前包含大量用户未提交改动的工作区制造大面积无关 diff。

## 最终结论

核心功能稳定性门禁通过：后端 551 项、前端 56 项、Playwright 2 条旅程、新增 5 项黑盒/启动测试、教师与学生 smoke、真实 Chrome 主链、产物下载与 PDF 渲染均成功。已发现的功能性缺陷均完成修复并有自动化或真实 UI 回归覆盖。
