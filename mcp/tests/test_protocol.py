from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent


def _text_payload(result: object) -> object:
    content = getattr(result, "content")
    assert content and isinstance(content[0], TextContent)
    return json.loads(content[0].text)


def _text_payloads(result: object) -> list[object]:
    content = getattr(result, "content")
    assert content and all(isinstance(item, TextContent) for item in content)
    return [json.loads(item.text) for item in content]


async def test_research_stdio_initialize_list_and_call(tmp_path: Path) -> None:
    environment = os.environ.copy()
    environment["TL_MCP_FAKE_SEARCH"] = "true"
    environment["TL_MCP_OUTPUT_DIR"] = str(tmp_path)
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "teaching_learning_mcp", "research"],
        env=environment,
    )

    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            initialized = await session.initialize()
            tools = await session.list_tools()
            result = await session.call_tool(
                "web_search", {"query": "quadratic functions", "max_results": 2}
            )

    assert initialized.serverInfo.name == "TeachingLearning Research"
    assert [tool.name for tool in tools.tools] == ["web_search"]
    assert result.isError is False
    payloads = _text_payloads(result)
    assert len(payloads) == 2
    assert all(isinstance(item, dict) for item in payloads)


async def test_document_stdio_initialize_list_and_call(tmp_path: Path) -> None:
    environment = os.environ.copy()
    environment["TL_MCP_OUTPUT_DIR"] = str(tmp_path)
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "teaching_learning_mcp", "document"],
        env=environment,
    )

    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            initialized = await session.initialize()
            tools = await session.list_tools()
            word = await session.call_tool(
                "create_word_document",
                {
                    "title": "MCP lesson",
                    "sections": [{"heading": "Goal", "body": "Verify MCP output."}],
                },
            )
            pdf = await session.call_tool(
                "create_pdf_document",
                {
                    "title": "MCP lesson",
                    "sections": [{"heading": "Goal", "body": "Verify MCP output."}],
                },
            )

    assert initialized.serverInfo.name == "TeachingLearning Document"
    assert {tool.name for tool in tools.tools} == {
        "create_word_document",
        "create_pdf_document",
    }
    assert word.isError is False and pdf.isError is False
    word_path = Path(str(_text_payload(word)["path"]))  # type: ignore[index]
    pdf_path = Path(str(_text_payload(pdf)["path"]))  # type: ignore[index]
    assert word_path.read_bytes().startswith(b"PK")
    assert pdf_path.read_bytes().startswith(b"%PDF-")
