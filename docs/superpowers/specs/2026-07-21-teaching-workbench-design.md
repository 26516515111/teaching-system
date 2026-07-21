# Teaching Workbench Visual Design

## Intent

The platform serves teachers preparing lessons and students reviewing them. Its
single visual job is to make the next learning action and its supporting
materials easy to identify without obscuring the existing workflow.

## Direction

The interface uses a focused teaching-workbench character rather than a generic
dashboard. Ink green anchors navigation and active work, mist white keeps long
reading surfaces quiet, warm orange reserves emphasis for state and action, and
slate carries secondary information.

| Token | Value | Use |
| --- | --- | --- |
| Ink | `#183b35` | navigation, headings, primary actions |
| Paper | `#f6f8f5` | page background |
| Clay | `#d66b3d` | attention and workflow accents |
| Slate | `#56635f` | supporting text |
| Line | `#d8dfda` | boundaries and controls |

Typography uses the system CJK UI stack for readable Chinese text, with a
monospaced utility stack for codes, task state and artifact metadata. The
layout remains a three-part workbench on wide screens: stable course
navigation, a spacious central work surface, and a concise contextual rail.
On narrow screens it becomes a linear flow.

## Signature Element

Task views use a vertical workflow rail: state marks and connecting rules make
the sequence from input to generated result visible at a glance. It expresses a
real teaching process, instead of adding decorative ornament.

## Constraints

- Preserve routes, APIs, role behavior, existing text, `aria-*` attributes and
  test identifiers.
- Keep native dialogs and existing focus-return behavior.
- Provide visible focus states, responsive layouts and reduced-motion support.
- Do not add network fonts, image assets, new dependencies or new product
  workflows.
