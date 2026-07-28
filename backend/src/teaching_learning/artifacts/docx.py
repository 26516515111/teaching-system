"""Deterministic DOCX rendering."""

from datetime import UTC, datetime
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from docx import Document

from teaching_learning.artifacts.models import ApprovedContent
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)

FIXED_DATE = datetime(2000, 1, 1, tzinfo=UTC)
FIXED_ZIP_TIME = (2000, 1, 1, 0, 0, 0)


def canonicalize_ooxml(data: bytes) -> bytes:
    source = BytesIO(data)
    output = BytesIO()
    with (
        ZipFile(source) as archive,
        ZipFile(output, "w", ZIP_DEFLATED, compresslevel=9) as normalized,
    ):
        for name in sorted(archive.namelist()):
            original = archive.getinfo(name)
            info = ZipInfo(name, FIXED_ZIP_TIME)
            info.compress_type = ZIP_DEFLATED
            info.external_attr = original.external_attr
            info.create_system = original.create_system
            normalized.writestr(info, archive.read(name))
    return output.getvalue()


class DocxRenderer:
    def render(self, approved: ApprovedContent) -> bytes:
        content = approved.version.content
        document = Document()
        properties = document.core_properties
        properties.title = content.title
        properties.author = "TeachingLearning"
        properties.identifier = str(approved.source_version_id)
        properties.created = FIXED_DATE
        properties.modified = FIXED_DATE
        properties.last_printed = FIXED_DATE
        document.add_heading(content.title, level=0)
        document.add_paragraph(f"Source version: {approved.source_version_id}")
        if isinstance(content, StudentReviewContent):
            for section in content.sections:
                document.add_heading(section.heading, level=1)
                document.add_paragraph(section.body)
        elif isinstance(content, TeacherMaterialContent):
            document.add_heading("Objectives", level=1)
            for objective in content.objectives:
                document.add_paragraph(objective, style="List Bullet")
            document.add_heading("Lesson plan", level=1)
            for lesson_section in content.lesson.sections:
                document.add_heading(lesson_section.heading, level=2)
                document.add_paragraph(lesson_section.body)
                for objective in lesson_section.objectives:
                    document.add_paragraph(f"Objective: {objective}")
                for citation_id in lesson_section.citations:
                    document.add_paragraph(f"Citation: [{citation_id}]")
            document.add_heading("Slides and speaker notes", level=1)
            for slide in content.slides:
                document.add_heading(slide.title, level=2)
                for bullet in slide.bullets:
                    document.add_paragraph(bullet, style="List Bullet")
                document.add_paragraph(f"Speaker notes: {slide.speaker_notes}")
            document.add_heading("References", level=1)
            for citation_ref in approved.citations:
                document.add_paragraph(
                    f"[{citation_ref.id}] {citation_ref.source} — "
                    f"{citation_ref.locator}"
                )
        output = BytesIO()
        document.save(output)
        return canonicalize_ooxml(output.getvalue())
