"""FastMCP construction and CLI entry point."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import Literal, cast

from mcp.server.fastmcp import FastMCP

from teaching_learning_mcp.config import Settings
from teaching_learning_mcp.documents import DocumentTools
from teaching_learning_mcp.models import Section
from teaching_learning_mcp.research import (
    OfflineSearchBackend,
    ResearchTools,
    TavilySearchBackend,
)

ServiceName = Literal["research", "document"]


def build_server(
    service: ServiceName,
    settings: Settings | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> FastMCP:
    config = settings or Settings.from_env()
    if service == "research":
        backend = (
            OfflineSearchBackend()
            if config.fake_search
            else TavilySearchBackend(
                api_key=config.search_api_key,
                base_url=config.search_base_url,
                timeout=config.search_timeout_seconds,
            )
        )
        research_tools = ResearchTools(backend)
        mcp = FastMCP("TeachingLearning Research", host=host, port=port)

        @mcp.tool(name="web_search")
        async def web_search(
            query: str, max_results: int = 3
        ) -> list[dict[str, object]]:
            """搜索网页并返回有界的标题、URL、摘要和访问时间。"""

            return await research_tools.web_search(query, max_results)

        return mcp
    if service == "document":
        document_tools = DocumentTools(
            output_dir=config.output_dir, pdf_font_path=config.pdf_font_path
        )
        mcp = FastMCP("TeachingLearning Document", host=host, port=port)

        @mcp.tool(name="create_word_document")
        async def create_word_document(
            title: str,
            sections: list[Section],
            filename: str | None = None,
        ) -> dict[str, object]:
            """将结构化标题和章节渲染为 DOCX，并返回制品元数据。"""

            return await document_tools.create_word_document(title, sections, filename)

        @mcp.tool(name="create_pdf_document")
        async def create_pdf_document(
            title: str,
            sections: list[Section],
            filename: str | None = None,
        ) -> dict[str, object]:
            """将结构化标题和章节渲染为 PDF，并返回制品元数据。"""

            return await document_tools.create_pdf_document(title, sections, filename)

        return mcp
    raise ValueError(f"unknown_service:{service}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a TeachingLearning MCP service")
    parser.add_argument("service", choices=("research", "document"))
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    if args.port < 1 or args.port > 65_535:
        raise SystemExit("port must be between 1 and 65535")
    service = cast(ServiceName, args.service)
    server = build_server(service, host=args.host, port=args.port)
    server.run(transport=args.transport)
