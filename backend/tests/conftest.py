"""Pytest configuration and database isolation for backend tests."""

import os
from collections.abc import AsyncIterator, Callable
from io import BytesIO
from pathlib import Path

import pytest
import pytest_asyncio
from docx import Document as WordDocument
from pptx import Presentation
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
)
from sqlalchemy.ext.asyncio import AsyncSession

os.environ.setdefault("APP_SECRET_KEY", "test-secret-not-for-production")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://teaching_learning:teaching_learning@127.0.0.1:15432/"
    "teaching_learning_test",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6393/0")

from teaching_learning.db import get_engine  # noqa: E402


@pytest.fixture
def sample_pdf_bytes() -> bytes:
    """Return a minimal PDF containing extractable text without external tools."""

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_reference = writer._add_object(font)  # noqa: SLF001
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_reference})}
    )
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 72 720 Td (Vector spaces are useful.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)  # noqa: SLF001
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.fixture
def sample_docx_bytes() -> bytes:
    """Return an in-memory DOCX with two traceable paragraphs."""

    document = WordDocument()
    document.add_heading("Linear Algebra", level=1)
    document.add_paragraph("Matrices encode linear transformations.")
    output = BytesIO()
    document.save(output)
    return output.getvalue()


@pytest.fixture
def sample_pptx_bytes() -> bytes:
    """Return an in-memory PPTX with one text slide."""

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Eigenvalues"
    slide.placeholders[1].text = "Eigenvectors retain their direction."
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


@pytest.fixture
def fixture_path(
    tmp_path: Path,
    sample_pdf_bytes: bytes,
    sample_docx_bytes: bytes,
    sample_pptx_bytes: bytes,
) -> Callable[[str], Path]:
    """Materialize deterministic parser samples through one path loader."""

    samples = {
        "sample.pdf": sample_pdf_bytes,
        "sample.docx": sample_docx_bytes,
        "sample.pptx": sample_pptx_bytes,
        "sample.txt": b"First line\n\nThird line\n",
        "sample.md": (
            b"# Algebra\n\nVector spaces.\n\n## Bases\nA basis spans a space.\n"
        ),
    }

    def load(name: str) -> Path:
        try:
            data = samples[name]
        except KeyError as error:
            raise ValueError(f"unknown parser fixture: {name}") from error
        path = tmp_path / name
        path.write_bytes(data)
        return path

    return load


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Yield a session whose writes are discarded after each test."""

    async with get_engine().connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
