"""Deterministic, offline PDF rendering through a delayed WeasyPrint import."""

from html import escape
from typing import cast

from teaching_learning.artifacts.markdown import MarkdownRenderer
from teaching_learning.artifacts.models import ApprovedContent


class WeasyPrintRenderer:
    def render(self, approved: ApprovedContent) -> bytes:
        from weasyprint import (  # type: ignore[import-untyped]
            CSS,
            HTML,
        )  # delayed: native dependency is format-specific

        markdown = MarkdownRenderer().render(approved).decode("utf-8")
        body = "".join(
            f"<p>{escape(line) or '&nbsp;'}</p>" for line in markdown.splitlines()
        )
        html = (
            "<!doctype html><html><head><meta charset='utf-8'>"
            "<title>Approved teaching artifact</title></head><body>"
            f"{body}</body></html>"
        )
        css = CSS(
            string=(
                "@page { size: A4; margin: 18mm; }"
                "body { font-family: sans-serif; font-size: 11pt; }"
                "p { margin: 0 0 4pt 0; white-space: pre-wrap; }"
            )
        )

        def deny_remote(
            url: str, timeout: int = 10, ssl_context: object = None
        ) -> object:
            del timeout, ssl_context
            raise ValueError(f"external_resource_forbidden:{url}")

        rendered = HTML(string=html, url_fetcher=deny_remote).write_pdf(
            stylesheets=[css]
        )
        return cast(bytes, rendered)
