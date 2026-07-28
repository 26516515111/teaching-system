"""Canonical supported document formats shared by upload and ingestion."""

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
TEXT_MIME = "text/plain"
MARKDOWN_MIME = "text/markdown"

SUPPORTED_DOCUMENT_TYPES = {
    PDF_MIME: ".pdf",
    DOCX_MIME: ".docx",
    PPTX_MIME: ".pptx",
    TEXT_MIME: ".txt",
    MARKDOWN_MIME: ".md",
}
