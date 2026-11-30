from __future__ import annotations

import re
import unicodedata


def normalise_text(text: str | None) -> str:
    return unicodedata.normalize("NFKC", text or "")


_PREAMBLE = re.compile(
    r"^\s*(?:(?:sure|certainly|okay|of course)[!.,]?\s+)?"
    r"(?:here is|here's|below is|đây là|dưới đây là)\b[^:\n]{0,120}:\s*",
    re.IGNORECASE,
)


def clean_summary(text: str | None) -> str:
    from .writing_style import tidy_prose
    text = text or ""
    stripped = _PREAMBLE.sub("", text, count=1)
    return tidy_prose(stripped if stripped.strip() else text)
