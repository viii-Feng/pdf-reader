from __future__ import annotations

from dataclasses import dataclass
from typing import List

import fitz


@dataclass
class PdfTextResult:
    pages: List[str]
    full_text: str
    empty_pages: List[int]


def extract_pdf_text(path: str) -> PdfTextResult:
    pages: List[str] = []
    empty_pages: List[int] = []

    with fitz.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            text = page.get_text("text") or ""
            normalized = _normalize_text(text)
            if not normalized.strip():
                empty_pages.append(i)
            pages.append(normalized)

    full_text = "\n\n".join(pages).strip()

    return PdfTextResult(pages=pages, full_text=full_text, empty_pages=empty_pages)


def _normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    normalized = "\n".join(lines)
    paragraphs = [p.strip() for p in normalized.split("\n\n") if p.strip()]
    collapsed = []
    for para in paragraphs:
        para = " ".join([line.strip() for line in para.split("\n") if line.strip()])
        collapsed.append(para)
    return "\n\n".join(collapsed).strip()
