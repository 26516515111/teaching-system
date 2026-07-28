"""Deterministic artifact rendering and persistence contracts."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from html import unescape
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from docx import Document
from pptx import Presentation
from pydantic import ValidationError
from pypdf import PdfReader
from sqlalchemy.exc import IntegrityError

from teaching_learning.artifacts.docx import DocxRenderer
from teaching_learning.artifacts.markdown import MarkdownRenderer
from teaching_learning.artifacts.models import Artifact, ArtifactFormat
from teaching_learning.artifacts.pdf import RendererUnavailableError, WeasyPrintRenderer
from teaching_learning.artifacts.pptx import PptxRenderer
from teaching_learning.artifacts.service import (
    ApprovedContent,
    ArtifactService,
    CitationResolutionError,
    SqlAlchemyArtifactRepository,
)
from teaching_learning.identity.models import UserRole
from teaching_learning.providers.storage import LocalObjectStorage
from teaching_learning.workflows.content_models import VersionedContent

VERSION_ID = UUID("12345678-1234-5678-1234-567812345678")

MARKDOWN_ESCAPE = re.compile(r"\\([\\`*{}\[\]()#+\-.!_|>~^$])")


def markdown_visible_text(data: bytes) -> str:
    return unescape(MARKDOWN_ESCAPE.sub(r"\1", data.decode("utf-8")))


def test_weasyprint_python_constraints_match_verified_environment() -> None:
    expected = {
        "Brotli": "1.2.0",
        "cffi": "2.1.0",
        "cssselect2": "0.9.0",
        "fonttools": "4.63.0",
        "Pillow": "12.3.0",
        "pydyf": "0.11.0",
        "Pyphen": "0.17.2",
        "tinycss2": "1.5.1",
        "tinyhtml5": "2.1.0",
        "weasyprint": "66.0",
        "webencodings": "0.5.1",
        "zopfli": "0.4.3",
    }
    constraints = (Path(__file__).parents[3] / "constraints.txt").read_text(
        encoding="utf-8"
    )
    locked = {
        package.casefold(): locked_version
        for line in constraints.splitlines()
        if "==" in line
        for package, locked_version in [line.split("==", maxsplit=1)]
    }

    for package, expected_version in expected.items():
        assert locked.get(package.casefold()) == expected_version
        try:
            installed_version = version(package)
        except PackageNotFoundError:
            installed_version = "missing"
        assert installed_version == expected_version


def student_content() -> VersionedContent:
    return VersionedContent.model_validate(
        {
            "content_type": "student_review",
            "content": {
                "audience": "student",
                "title": "Newton Laws",
                "sections": [{"heading": "Core idea", "body": "Force changes motion."}],
            },
        }
    )


def chinese_student_content() -> VersionedContent:
    return VersionedContent.model_validate(
        {
            "content_type": "student_review",
            "content": {
                "audience": "student",
                "title": "中文教学资料",
                "sections": [{"heading": "力学", "body": "力改变物体的运动状态。"}],
            },
        }
    )


def test_pdf_embeds_verified_noto_font_and_extracts_chinese() -> None:
    approved = ApprovedContent.from_version(VERSION_ID, chinese_student_content())

    rendered = WeasyPrintRenderer().render(approved)
    reader = PdfReader(BytesIO(rendered))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    font_names: list[str] = []
    embedded = False
    for page in reader.pages:
        fonts = page["/Resources"]["/Font"].get_object()
        for font_reference in fonts.values():
            font = font_reference.get_object()
            font_names.append(str(font.get("/BaseFont", "")))
            for descendant_reference in font.get("/DescendantFonts", []):
                descendant = descendant_reference.get_object()
                descriptor_reference = descendant.get("/FontDescriptor")
                if descriptor_reference is None:
                    continue
                descriptor = descriptor_reference.get_object()
                embedded = embedded or any(
                    key in descriptor
                    for key in ("/FontFile", "/FontFile2", "/FontFile3")
                )

    assert "中文教学资料" in text
    assert "力改变物体的运动状态。" in text
    normalized_names = [re.sub("[^a-z]", "", name.casefold()) for name in font_names]
    assert any("notosanssc" in name for name in normalized_names), font_names
    assert embedded


@pytest.mark.parametrize("font_state", ["missing", "wrong_hash"])
def test_pdf_rejects_unavailable_or_unverified_font(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, font_state: str
) -> None:
    monkeypatch.setenv("CONDA_PREFIX", str(tmp_path))
    if font_state == "wrong_hash":
        font_path = tmp_path / "fonts" / "NotoSansCJKsc-VF.ttf"
        font_path.parent.mkdir(parents=True)
        font_path.write_bytes(b"not the approved font")

    with pytest.raises(RendererUnavailableError, match="renderer_unavailable"):
        WeasyPrintRenderer().render(
            ApprovedContent.from_version(VERSION_ID, chinese_student_content())
        )


def test_pdf_is_byte_stable_across_independent_processes() -> None:
    code = """
import hashlib
from uuid import UUID
from teaching_learning.artifacts.models import ApprovedContent
from teaching_learning.artifacts.pdf import WeasyPrintRenderer
from teaching_learning.workflows.content_models import VersionedContent
version = VersionedContent.model_validate({
    'content_type': 'student_review',
    'content': {
        'audience': 'student',
        'title': '中文教学资料',
        'sections': [{'heading': '力学', 'body': '力改变物体的运动状态。'}],
    },
})
approved = ApprovedContent.from_version(
    UUID('12345678-1234-5678-1234-567812345678'), version
)
print(hashlib.sha256(WeasyPrintRenderer().render(approved)).hexdigest())
"""
    digests = [
        subprocess.run(
            [sys.executable, "-c", code],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        for _ in range(2)
    ]

    assert len(digests[0]) == 64
    assert digests[0] == digests[1]


def teacher_content(*, citation_id: str = "source-1") -> VersionedContent:
    return VersionedContent.model_validate(
        {
            "content_type": "teacher_material",
            "content": {
                "audience": "teacher",
                "title": "Newton Laws",
                "objectives": ["Explain force"],
                "lesson": {
                    "sections": [
                        {
                            "heading": "Lesson first",
                            "body": "Teach force before acceleration.",
                            "objectives": ["Explain force"],
                            "citations": [citation_id],
                        },
                        {
                            "heading": "Lesson second",
                            "body": "Then connect force and motion.",
                            "objectives": ["Connect ideas"],
                            "citations": [citation_id],
                        },
                    ]
                },
                "slides": [
                    {
                        "title": "Slide first",
                        "bullets": ["Force changes motion"],
                        "speaker_notes": "Say the first note.",
                        "lesson_section": "Lesson first",
                        "citations": [citation_id],
                    },
                    {
                        "title": "Slide second",
                        "bullets": ["F equals m a"],
                        "speaker_notes": "Say the second note.",
                        "lesson_section": "Lesson second",
                        "citations": [citation_id],
                    },
                ],
                "citations": [
                    {"id": "source-1", "source": "Physics text", "locator": "p. 7"}
                ],
            },
        }
    )


def test_student_markdown_treats_structured_text_as_literal() -> None:
    payload = student_content().model_dump(mode="python")
    content = payload["content"]
    assert isinstance(content, dict)
    injection = "<img src=x> ![x](https://evil.test/a)"
    content["title"] = injection
    content["sections"] = [{"heading": injection, "body": injection}]
    approved = ApprovedContent.from_version(
        VERSION_ID, VersionedContent.model_validate(payload)
    )

    markdown = MarkdownRenderer().render(approved).decode("utf-8")

    assert "<img" not in markdown
    assert "![x](" not in markdown
    assert "&lt;img src=x&gt;" in markdown
    assert r"\!\[x\]\(https://evil\.test/a\)" in markdown


def test_teacher_markdown_escapes_every_structured_text_group() -> None:
    payload = teacher_content().model_dump(mode="python")
    content = payload["content"]
    assert isinstance(content, dict)
    injection = "<img src=x> ![x](https://evil.test/a)"
    citation_id = "![ref](https://evil.test/ref)"
    content.update(
        title=injection,
        objectives=[injection],
        lesson={
            "sections": [
                {
                    "heading": injection,
                    "body": injection,
                    "objectives": [injection],
                    "citations": [citation_id],
                }
            ]
        },
        slides=[
            {
                "title": injection,
                "bullets": [injection],
                "speaker_notes": injection,
                "lesson_section": injection,
                "citations": [citation_id],
            }
        ],
        citations=[
            {
                "id": citation_id,
                "source": injection,
                "locator": injection,
            }
        ],
    )
    approved = ApprovedContent.from_version(
        VERSION_ID, VersionedContent.model_validate(payload)
    )

    markdown = MarkdownRenderer().render(approved).decode("utf-8")

    assert "<img" not in markdown
    assert "![x](" not in markdown
    assert "](https://evil" not in markdown
    assert markdown.count("&lt;img src=x&gt;") >= 8
    assert r"\!\[ref\]\(https://evil\.test/ref\)" in markdown


@pytest.mark.parametrize(
    ("duplicate_kind", "expected_error"),
    [
        ("definition", "duplicate_citation_id"),
        ("lesson_reference", "duplicate_citation_reference"),
        ("slide_reference", "duplicate_citation_reference"),
    ],
)
def test_teacher_content_rejects_ambiguous_duplicate_citations(
    duplicate_kind: str, expected_error: str
) -> None:
    payload = teacher_content().model_dump(mode="python")
    content = payload["content"]
    assert isinstance(content, dict)
    if duplicate_kind == "definition":
        citations = content["citations"]
        assert isinstance(citations, list)
        citations.append(dict(citations[0]))
    elif duplicate_kind == "lesson_reference":
        lesson = content["lesson"]
        assert isinstance(lesson, dict)
        lesson["sections"][0]["citations"].append("source-1")  # type: ignore[index,union-attr]
    else:
        slides = content["slides"]
        assert isinstance(slides, list)
        slides[0]["citations"].append("source-1")  # type: ignore[index,union-attr]

    with pytest.raises(ValidationError, match=expected_error):
        VersionedContent.model_validate(payload)


@pytest.mark.parametrize(
    ("renderer", "parser_text"),
    [
        (MarkdownRenderer(), markdown_visible_text),
        (
            WeasyPrintRenderer(),
            lambda data: "\n".join(
                page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages
            ),
        ),
        (
            DocxRenderer(),
            lambda data: "\n".join(
                paragraph.text for paragraph in Document(BytesIO(data)).paragraphs
            ),
        ),
        (
            PptxRenderer(),
            lambda data: "\n".join(
                shape.text
                for slide in Presentation(BytesIO(data)).slides
                for shape in slide.shapes
                if hasattr(shape, "text")
            ),
        ),
    ],
)
def test_renderers_repeat_exact_bytes_and_include_traceable_content(
    renderer: object, parser_text: object
) -> None:
    approved = ApprovedContent.from_version(VERSION_ID, teacher_content())
    first = renderer.render(approved)  # type: ignore[attr-defined]
    second = renderer.render(approved)  # type: ignore[attr-defined]
    text = parser_text(first)  # type: ignore[operator]

    assert first == second
    for sentinel in (
        str(VERSION_ID),
        "Newton Laws",
        "Lesson first",
        "Teach force before acceleration.",
        "Physics text",
        "p. 7",
    ):
        assert sentinel in text


def test_teacher_output_preserves_lesson_slide_and_note_order() -> None:
    approved = ApprovedContent.from_version(VERSION_ID, teacher_content())
    markdown = MarkdownRenderer().render(approved).decode()
    slides = Presentation(BytesIO(PptxRenderer().render(approved)))
    slide_text = [
        "\n".join(shape.text for shape in slide.shapes if hasattr(shape, "text"))
        for slide in slides.slides
    ]
    notes = [slide.notes_slide.notes_text_frame.text for slide in slides.slides]

    assert markdown.index("Lesson first") < markdown.index("Lesson second")
    assert markdown.index("Slide first") < markdown.index("Slide second")
    assert [text.splitlines()[0] for text in slide_text[1:3]] == [
        "Slide first",
        "Slide second",
    ]
    assert "Say the first note." in notes[1]
    assert "Say the second note." in notes[2]


def test_unresolved_teacher_citation_fails_closed() -> None:
    with pytest.raises(CitationResolutionError, match="unresolved_citation"):
        ApprovedContent.from_version(VERSION_ID, teacher_content(citation_id="missing"))


class FakeRepository:
    def __init__(self, approved: ApprovedContent) -> None:
        self.approved = approved
        self.artifacts: dict[tuple[UUID, ArtifactFormat], Artifact] = {}
        self.fail_save_for: ArtifactFormat | None = None

    async def get_approved_content(
        self, source_version_id: UUID, actor_id: UUID
    ) -> ApprovedContent | None:
        if source_version_id != self.approved.source_version_id:
            return None
        return self.approved

    async def find_artifact(
        self, source_version_id: UUID, artifact_format: ArtifactFormat
    ) -> Artifact | None:
        return self.artifacts.get((source_version_id, artifact_format))

    async def save_artifact(self, artifact: Artifact) -> Artifact:
        if artifact.format is self.fail_save_for:
            raise RuntimeError("database unavailable")
        self.artifacts[(artifact.source_version_id, artifact.format)] = artifact
        return artifact


@pytest.mark.asyncio
async def test_service_maps_role_formats_and_is_idempotent(tmp_path: object) -> None:
    actor_id = uuid4()
    approved = ApprovedContent.from_version(
        VERSION_ID, teacher_content(), owner_role=UserRole.TEACHER
    )
    repository = FakeRepository(approved)
    service = ArtifactService(repository, LocalObjectStorage(tmp_path))  # type: ignore[arg-type]

    first = await service.render_approved(VERSION_ID, actor_id)
    second = await service.render_approved(VERSION_ID, actor_id)

    assert [item.format for item in first] == [
        ArtifactFormat.DOCX,
        ArtifactFormat.PPTX,
    ]
    assert [item.id for item in second] == [item.id for item in first]
    assert all(item.source_version_id == VERSION_ID for item in first)


@pytest.mark.asyncio
async def test_failed_format_can_retry_without_rewriting_success(
    tmp_path: object,
) -> None:
    actor_id = uuid4()
    approved = ApprovedContent.from_version(
        VERSION_ID, student_content(), owner_role=UserRole.STUDENT
    )
    repository = FakeRepository(approved)
    repository.fail_save_for = ArtifactFormat.PDF
    service = ArtifactService(repository, LocalObjectStorage(tmp_path))  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="database unavailable"):
        await service.render_approved(VERSION_ID, actor_id)
    markdown = repository.artifacts[(VERSION_ID, ArtifactFormat.MARKDOWN)]
    repository.fail_save_for = None
    retried = await service.render_approved(VERSION_ID, actor_id)

    assert [item.format for item in retried] == [
        ArtifactFormat.MARKDOWN,
        ArtifactFormat.PDF,
    ]
    assert retried[0].id == markdown.id
    assert LocalObjectStorage(tmp_path).exists(retried[1].storage_key)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_database_failure_keeps_content_addressed_object_without_record(
    tmp_path: object,
) -> None:
    approved = ApprovedContent.from_version(VERSION_ID, student_content())
    repository = FakeRepository(approved)
    repository.fail_save_for = ArtifactFormat.MARKDOWN
    storage = LocalObjectStorage(tmp_path)  # type: ignore[arg-type]
    service = ArtifactService(repository, storage)

    with pytest.raises(RuntimeError, match="database unavailable"):
        await service.render_approved(VERSION_ID, uuid4())

    assert any(tmp_path.rglob("*.*"))  # type: ignore[union-attr]
    assert repository.artifacts == {}


class WinnerAppearsRepository(FakeRepository):
    async def save_artifact(self, artifact: Artifact) -> Artifact:
        winner = Artifact(
            id=uuid4(),
            source_version_id=artifact.source_version_id,
            format=artifact.format,
            storage_key=artifact.storage_key,
            sha256=artifact.sha256,
            mime_type=artifact.mime_type,
            size_bytes=artifact.size_bytes,
        )
        self.artifacts[(winner.source_version_id, winner.format)] = winner
        raise RuntimeError("transaction lost after concurrent winner")


@pytest.mark.asyncio
async def test_loser_never_deletes_concurrent_winners_shared_object(
    tmp_path: object,
) -> None:
    approved = ApprovedContent.from_version(VERSION_ID, student_content())
    repository = WinnerAppearsRepository(approved)
    storage = LocalObjectStorage(tmp_path)  # type: ignore[arg-type]
    service = ArtifactService(repository, storage)

    with pytest.raises(RuntimeError, match="concurrent winner"):
        await service.render_approved(VERSION_ID, uuid4())

    winner = repository.artifacts[(VERSION_ID, ArtifactFormat.MARKDOWN)]
    winner_bytes = storage.get_bytes(winner.storage_key)
    assert len(winner_bytes) == winner.size_bytes
    assert hashlib.sha256(winner_bytes).hexdigest() == winner.sha256


class CapturingSession:
    def __init__(self) -> None:
        self.statement = ""

    async def scalar(self, statement: object) -> None:
        self.statement = str(statement)


@pytest.mark.asyncio
async def test_download_query_binds_owner_role_and_exact_approved_reviewer() -> None:
    session = CapturingSession()
    repository = SqlAlchemyArtifactRepository(session)  # type: ignore[arg-type]

    assert await repository.get_downloadable_artifact(uuid4(), uuid4()) is None
    normalized = " ".join(session.statement.split())

    assert "users.role = tasks.owner_role" in normalized
    assert "approvals.reviewer_id" in normalized
    assert "approvals.decision" in normalized
    assert "artifacts.id" in normalized


class RacingSession:
    def __init__(self, winner: Artifact) -> None:
        self.winner = winner
        self.rolled_back = False

    def add(self, artifact: Artifact) -> None:
        del artifact

    async def commit(self) -> None:
        raise IntegrityError("INSERT artifacts", {}, RuntimeError("duplicate"))

    async def rollback(self) -> None:
        self.rolled_back = True

    async def scalar(self, statement: object) -> Artifact:
        del statement
        return self.winner


@pytest.mark.asyncio
async def test_repository_recovers_concurrent_same_format_winner() -> None:
    winner = Artifact(
        id=uuid4(),
        source_version_id=VERSION_ID,
        format=ArtifactFormat.MARKDOWN,
        storage_key="objects/aa/" + "a" * 64 + ".md",
        sha256="a" * 64,
        mime_type="text/markdown; charset=utf-8",
        size_bytes=1,
    )
    session = RacingSession(winner)
    repository = SqlAlchemyArtifactRepository(session)  # type: ignore[arg-type]
    candidate = Artifact(
        id=uuid4(),
        source_version_id=VERSION_ID,
        format=ArtifactFormat.MARKDOWN,
        storage_key=winner.storage_key,
        sha256=winner.sha256,
        mime_type=winner.mime_type,
        size_bytes=winner.size_bytes,
    )

    persisted = await repository.save_artifact(candidate)

    assert persisted.id == winner.id
    assert session.rolled_back
