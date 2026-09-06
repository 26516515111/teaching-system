# Research and Document MCP Services Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 仅在 `/mcp` 内实现可独立运行和验证的搜索 MCP 与 Word/PDF 文档 MCP。

**Architecture:** `research-mcp` 只负责有界网页搜索，`document-mcp` 只负责将已确定的结构化内容渲染为本地 DOCX/PDF。两者不导入、不修改也不接入现有 backend/frontend/LangGraph，通过同一 CLI 选择不同 MCP 进程。

**Tech Stack:** Python 3.12, MCP Python SDK/FastMCP, httpx, pydantic, python-docx, ReportLab, pytest

---

### Task 1: Independent package

- [x] 创建 `mcp/pyproject.toml`、包入口和本地忽略规则。
- [x] 实现仅从 `TL_MCP_*` 环境变量读取的配置，不读取主程序配置。

### Task 2: Research MCP

- [x] 实现 `web_search(query, max_results)`，校验查询长度、结果数、HTTPS Provider 和最大响应大小。
- [x] 实现必须显式开启的离线验证模式，使 MCP 黑盒测试不依赖外部密钥或网络。
- [x] 测试正常结果、无效参数、Provider 错误和返回结构。

### Task 3: Document MCP

- [x] 实现 `create_word_document(title, sections, filename)`。
- [x] 实现 `create_pdf_document(title, sections, filename)`。
- [x] 输出只能写入 `TL_MCP_OUTPUT_DIR`，用随机 artifact ID 避免覆盖，返回路径、MIME、字节数和 SHA-256。
- [x] 测试 DOCX ZIP 结构、PDF 文件头、元数据和文件名安全。

### Task 4: MCP protocol verification

- [x] 实现 `research` / `document` 显式服务选择和 stdio/streamable-http 运输参数。
- [x] 编写独立 README 和 MCP 客户端配置示例。
- [x] 运行 ruff、mypy、pytest。
- [x] 用 MCP SDK 客户端分别完成 `initialize`、`tools/list`和 `tools/call`，确认搜索返回结果且 Word/PDF 真实生成。

## Self-review

- 修改范围只在 `/mcp`。
- 只有两个 MCP 服务，两者不互相调用。
- 搜索工具不写文件；文档工具不访问网络。
- MCP 仅返回工具结果；未实现主程序的 `ToolMessage` 适配或 LangGraph 迁移。
