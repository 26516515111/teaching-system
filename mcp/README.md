# TeachingLearning MCP

该目录是与现有 TeachingLearning 主程序隔离的独立 Python 包，目前只包含两个 MCP 服务：

| 服务 | 工具 | 责任边界 |
| --- | --- | --- |
| `research` | `web_search` | 有界网页搜索，不写本地文件 |
| `document` | `create_word_document`, `create_pdf_document` | 离线渲染结构化内容，不访问网络 |

本版本不导入 backend，不访问主程序数据库，也没有修改 LangGraph 或实现 `ToolMessage` 接入。
MCP 工具使用 MCP Python SDK 的官方 `@mcp.tool(...)` 装饰器注册。

## 安装

```powershell
cd mcp
uv sync --extra dev
```

## 配置

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `TL_MCP_SEARCH_API_KEY` | 无 | Tavily API key；正常搜索时必填 |
| `TL_MCP_SEARCH_BASE_URL` | `https://api.tavily.com` | 必须为无认证信息的 HTTPS URL |
| `TL_MCP_SEARCH_TIMEOUT_SECONDS` | `15` | 搜索超时 |
| `TL_MCP_FAKE_SEARCH` | `false` | 只用于离线协议验证 |
| `TL_MCP_OUTPUT_DIR` | 当前目录的 `mcp-output` | DOCX/PDF 唯一写入目录 |
| `TL_MCP_PDF_FONT_PATH` | 自动探测 | 可选的 TTF/TTC 字体，中文 PDF 建议显式配置 |

## 启动

stdio：

```powershell
uv run teaching-learning-mcp research
uv run teaching-learning-mcp document
```

Streamable HTTP（两个服务必须使用不同端口）：

```powershell
uv run teaching-learning-mcp research --transport streamable-http --port 8101
uv run teaching-learning-mcp document --transport streamable-http --port 8102
```

HTTP MCP endpoint 为 `http://127.0.0.1:<port>/mcp`。

## MCP 客户端配置示例

```json
{
  "mcpServers": {
    "teaching-learning-research": {
      "command": "uv",
      "args": [
        "--directory",
        "E:/新建文件夹/LangGraphy/code/TeachingLearning/mcp",
        "run",
        "teaching-learning-mcp",
        "research"
      ],
      "env": {
        "TL_MCP_SEARCH_API_KEY": "${TAVILY_API_KEY}"
      }
    },
    "teaching-learning-document": {
      "command": "uv",
      "args": [
        "--directory",
        "E:/新建文件夹/LangGraphy/code/TeachingLearning/mcp",
        "run",
        "teaching-learning-mcp",
        "document"
      ],
      "env": {
        "TL_MCP_OUTPUT_DIR": "E:/TeachingLearning-MCP-Output"
      }
    }
  }
}
```

## 工具输入与返回

`web_search` 接收 `query` 和 1–3 的 `max_results`，返回标题、URL、摘要和访问时间。

Word/PDF 工具接收结构化内容：

```json
{
  "title": "二次函数教学设计",
  "sections": [
    {"heading": "教学目标", "body": "理解二次函数图像与基本性质。"}
  ],
  "filename": "quadratic-lesson"
}
```

返回 `artifact_id`、`format`、`filename`、绝对路径、MIME type、文件大小和 SHA-256。工具不接收任意输出路径，每次调用都使用新 artifact ID，不覆盖旧文件。
