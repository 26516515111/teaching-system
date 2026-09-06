from __future__ import annotations

import hashlib
from pathlib import Path
from zipfile import ZipFile

from teaching_learning_mcp.config import Settings
from teaching_learning_mcp.documents import DocumentTools
from teaching_learning_mcp.models import Section
from teaching_learning_mcp.server import build_server


def sections() -> list[Section]:
    return [
        Section(heading="Objective", body="Understand quadratic functions."),
        Section(heading="Activity", body="Plot y = x^2 and discuss the graph."),
    ]


def settings(tmp_path: Path) -> Settings:
    return Settings(
        search_api_key=None,
        search_base_url="https://api.tavily.com",
        search_timeout_seconds=15,
        fake_search=True,
        output_dir=tmp_path,
        pdf_font_path=None,
    )


async def test_create_word_document_returns_real_docx(tmp_path: Path) -> None:
    tools = DocumentTools(output_dir=tmp_path)

    result = await tools.create_word_document(
        "Quadratic Functions", sections(), filename="lesson/plan.docx"
    )

    path = Path(str(result["path"]))
    assert path.parent == tmp_path.resolve()
    assert "/" not in path.name
    assert path.suffix == ".docx"
    assert result["size_bytes"] == path.stat().st_size
    assert result["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    with ZipFile(path) as archive:
        assert "word/document.xml" in archive.namelist()


async def test_create_pdf_document_returns_real_pdf(tmp_path: Path) -> None:
    tools = DocumentTools(output_dir=tmp_path)

    result = await tools.create_pdf_document("Quadratic Functions", sections())

    path = Path(str(result["path"]))
    assert path.read_bytes().startswith(b"%PDF-")
    assert result["mime_type"] == "application/pdf"
    assert result["size_bytes"] == path.stat().st_size


async def test_document_server_registers_only_document_tools(tmp_path: Path) -> None:
    server = build_server("document", settings(tmp_path))

    registered = await server.list_tools()

    assert {tool.name for tool in registered} == {
        "create_word_document",
        "create_pdf_document",
    }
