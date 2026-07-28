"""Deterministic PPTX rendering with stable slide and note ordering."""

from io import BytesIO

from pptx import Presentation
from pptx.presentation import Presentation as PresentationType

from teaching_learning.artifacts.docx import FIXED_DATE, canonicalize_ooxml
from teaching_learning.artifacts.models import ApprovedContent
from teaching_learning.workflows.content_models import (
    StudentReviewContent,
    TeacherMaterialContent,
)


class PptxRenderer:
    def render(self, approved: ApprovedContent) -> bytes:
        content = approved.version.content
        presentation = Presentation()
        properties = presentation.core_properties
        properties.title = content.title
        properties.author = "TeachingLearning"
        properties.identifier = str(approved.source_version_id)
        properties.created = FIXED_DATE
        properties.modified = FIXED_DATE
        title_slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        title_slide.shapes.title.text = content.title
        title_slide.placeholders[
            1
        ].text = f"Source version: {approved.source_version_id}"
        if isinstance(content, StudentReviewContent):
            for section in content.sections:
                self._add_slide(presentation, section.heading, [section.body], "")
        elif isinstance(content, TeacherMaterialContent):
            for slide in content.slides:
                self._add_slide(
                    presentation,
                    slide.title,
                    list(slide.bullets),
                    slide.speaker_notes,
                )
            lesson_lines = [
                f"{section.heading}: {section.body}"
                for section in content.lesson.sections
            ]
            self._add_slide(presentation, "Lesson plan", lesson_lines, "")
            references = [
                f"[{citation.id}] {citation.source} — {citation.locator}"
                for citation in approved.citations
            ]
            self._add_slide(presentation, "References", references, "")
        output = BytesIO()
        presentation.save(output)
        return canonicalize_ooxml(output.getvalue())

    @staticmethod
    def _add_slide(
        presentation: PresentationType, title: str, bullets: list[str], notes: str
    ) -> None:
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = title
        text_frame = slide.placeholders[1].text_frame
        text_frame.clear()
        for index, bullet in enumerate(bullets):
            paragraph = (
                text_frame.paragraphs[0] if index == 0 else text_frame.add_paragraph()
            )
            paragraph.text = bullet
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
