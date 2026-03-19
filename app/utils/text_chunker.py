from __future__ import annotations

import re
from typing import List, Tuple


def build_chunks_from_pages(
    pages: List[str], max_chunk_chars: int = 1200
) -> Tuple[List[str], List[int]]:
    chunks: List[str] = []
    chunk_pages: List[int] = []

    for page_index, page_text in enumerate(pages):
        cleaned = _cleanup(page_text)
        if not cleaned:
            continue
        sentences = _split_sentences(cleaned)
        for sentence in sentences:
            if not sentence:
                continue
            if not _has_readable_chars(sentence):
                continue
            if len(sentence) <= max_chunk_chars:
                chunks.append(sentence)
                chunk_pages.append(page_index)
            else:
                for segment in _split_long(sentence, max_chunk_chars):
                    if _has_readable_chars(segment):
                        chunks.append(segment)
                        chunk_pages.append(page_index)

    return chunks, chunk_pages


def chunk_text(text: str, max_chunk_chars: int = 1200) -> List[str]:
    cleaned = _cleanup(text)
    if not cleaned:
        return []

    sentences = _split_sentences(cleaned)
    chunks: List[str] = []

    for sentence in sentences:
        if not sentence:
            continue
        if not _has_readable_chars(sentence):
            continue
        if len(sentence) <= max_chunk_chars:
            chunks.append(sentence)
        else:
            chunks.extend(_split_long(sentence, max_chunk_chars))

    return chunks


def _cleanup(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    collapsed = []
    for para in paragraphs:
        para = " ".join([line.strip() for line in para.split("\n") if line.strip()])
        collapsed.append(para)
    return "\n\n".join(collapsed).strip()


def _split_sentences(text: str) -> List[str]:
    parts = re.findall(r"[^。！？.!?]+[。！？.!?]?", text)
    return [p.strip() for p in parts if p.strip()]


def _split_long(text: str, max_len: int) -> List[str]:
    segments = []
    buffer = ""
    for ch in text:
        buffer += ch
        if len(buffer) >= max_len:
            segments.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        segments.append(buffer.strip())
    return segments


def _has_readable_chars(text: str) -> bool:
    return re.search(r"[A-Za-z0-9\u4e00-\u9fff]", text) is not None
