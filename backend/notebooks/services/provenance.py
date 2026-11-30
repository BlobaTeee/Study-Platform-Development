from __future__ import annotations

import re

_WS = re.compile(r"\s+")
EXCERPT_LIMIT = 1500


def _fold(text: str) -> str:
    return _WS.sub(" ", (text or "")).strip().lower()


def source_of(passage: str, sources: list[tuple[int, str]]) -> int | None:
    needle = _fold(passage)
    if not needle:
        return None
    hits = [sid for sid, text in sources if needle in _fold(text)]
    return hits[0] if len(hits) == 1 else None


def excerpt_of(passage: str, limit: int = EXCERPT_LIMIT) -> str:
    text = (passage or "").strip()
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = max(head.rfind(". "), head.rfind(".\n"), head.rfind("!"), head.rfind("?"))
    return head[: cut + 1] if cut > limit // 2 else head.rstrip()
