"""Read text from resume files.

DOCX tables are not included; resumes laid out in tables should be exported to
PDF or plain text before parsing.
"""

from pathlib import Path


def read_resume_text(path: str) -> str:
    p = Path(path)
    ext = p.suffix.lower()

    if ext == ".pdf":
        from pypdf import PdfReader

        text = "\n".join(
            page.extract_text() or "" for page in PdfReader(str(p)).pages
        )
    elif ext == ".docx":
        from docx import Document

        text = "\n".join(
            paragraph.text for paragraph in Document(str(p)).paragraphs
        )
    elif ext in (".txt", ".md"):
        text = p.read_text(encoding="utf-8")
    else:
        raise ValueError(f"Unsupported file type: {ext}")

    if not text.strip():
        raise ValueError("No text found. If this is a scanned PDF, it needs OCR first.")

    return text
