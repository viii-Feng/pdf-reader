from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass
class AppState:
    file_path: str = ""
    pages: List[str] = field(default_factory=list)
    full_text: str = ""
    speed: float = 1.0
    chunks: List[str] = field(default_factory=list)
    chunk_pages: List[int] = field(default_factory=list)
    current_chunk_index: int = 0
    voice_id: str | None = None
    edge_voice_id: str | None = None
    cjk_chars: int = 0
    latin_words: int = 0
