# Word and PPT Prompt Quality Design

## Goal

Improve teacher-material generation so that the same validated Chinese content
produces a formal Word lesson document and a concise, teachable PowerPoint deck.

## Boundaries

The LLM continues to return only the existing JSON schema. DOCX and PPTX remain
deterministic renderer outputs. Student review generation remains unchanged.

## Generation Contract

The teacher prompt requires Chinese content, evidence-bounded claims, measurable
learning objectives, a coherent lesson sequence, stable citation identifiers, and
complete speaker notes. It distinguishes Word-oriented lesson detail from
PPT-oriented concise presentation text.

## Quality Contract

The quality check rejects a teacher draft when a Word lesson section has no
substantive body, an objective is not mapped to a section, citations cannot be
resolved, a slide does not map to a lesson section, speaker notes are empty, or a
slide exceeds the presentation density budget. The issue identifiers are returned
to the generator's existing retry context.

## Presentation Budget

Each slide has 1 to 5 bullets. Each bullet is at most 80 characters, and each
speaker note is at most 1,200 characters. The existing schema limits remain as
safety caps for legacy content; the smaller quality budget applies to LLM output.

## Rendering

The document renderer uses its existing title, objectives, lesson-plan, slide-notes
and references hierarchy. The presentation renderer uses its existing title slide,
content slides, lesson-plan slide and references slide. No binary content, layout
markup, or unverified external references are accepted from the LLM.

## Tests

Unit tests assert that the prompt describes the Word/PPT contract and that the
quality check reports sparse lesson sections, overly dense slides, and overlong
slide bullets. Existing valid fixtures continue to pass.
