from __future__ import annotations

import re

_WHITESPACE = re.compile(r"\s+")
_OUTER_NOISE = re.compile(r"^[\W_]+|[\W_]+$")


def normalize_question(text: str | None) -> str:
    if not text:
        return ""
    folded = _WHITESPACE.sub(" ", text).strip().casefold()
    return _OUTER_NOISE.sub("", folded)


def new_flashcards(items: list[dict], existing_questions: list[str]) -> list[dict]:
    seen = {normalize_question(q) for q in existing_questions}
    seen.discard("")

    fresh = []
    for item in items:
        key = normalize_question(item.get("question"))
        if not key or key in seen:
            continue
        seen.add(key)
        fresh.append(item)
    return fresh
